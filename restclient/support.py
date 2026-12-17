"""Everyday support helpers: plain-English error tips, "copy for ticket", connection tests,
recent lookups (kept on this computer only) and summarising a data file for the assistant.
"""

from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from . import engine, privacy, redact, vault
from .config import Settings, app_home
from .models import KV, Collection, Environment, Request
from .variables import auth_strings, build_scope, effective_auth, find_vars, request_variables, substitute


# ================================================================== error tips ===
_OR_LISTS = {"orgs", "schools", "users", "students", "teachers", "classes", "courses", "academicsessions", "terms",
             "gradingperiods", "enrollments", "demographics"}


def not_found_tip(url: str) -> str:
    """Why a 404 happened, from the address: a OneRoster list with no API path, or a list that isn't there."""
    path = urlparse(url or "").path.rstrip("/")
    parts = path.lower().split("/")
    last, before = parts[-1], (parts[-2] if len(parts) > 1 else "")
    nested = before not in ("", "oneroster", "rostering") and not re.fullmatch(r"v\d+p\d+", before)
    if len(parts) > 1 and parts[1] in _OR_LISTS:  # e.g. https://server/orgs: right after the domain
        return ("Nothing at this address: oneroster_base_url is missing the API path. Use the full address "
                "from the district's SIS, e.g. https://server/ims/oneroster/v1p1 (PowerSchool).")
    if "/oneroster" not in path.lower():
        return "Not found: that id doesn't exist here (or it belongs to another district), or the URL path is wrong."
    if last in _OR_LISTS and nested:
        return ("Not found: that id doesn't exist here (or it belongs to another district), or this SIS doesn't "
                "offer this list.")
    if last in _OR_LISTS:
        return ("Nothing at this address. This list has no id, so the address is wrong: check oneroster_base_url "
                "against the district's SIS, and that the district's OneRoster API is turned on.")
    return "Not found: that id doesn't exist here (or it belongs to another district), or the URL path is wrong."


@dataclass
class NotFound:
    """Why a OneRoster request got a 404, found by asking the same server a few small questions."""
    tip: str
    address: str = ""  # an address that does answer
    variable: str = ""  # the variable that holds the address, when it can be changed for you


_OR_ENDINGS = ("/ims/oneroster/v1p1", "/ims/oneroster/rostering/v1p2", "/ims/oneroster/v1p2")
_OR_ONE = {"orgs": "org", "schools": "school", "users": "user", "students": "student", "teachers": "teacher",
           "classes": "class", "courses": "course", "academicsessions": "academic session", "terms": "term",
           "gradingperiods": "grading period", "enrollments": "enrollment", "demographics": "user"}
_OR_ALL = {"orgs": "All orgs", "schools": "All schools", "users": "All users", "students": "All students",
           "teachers": "All teachers", "classes": "All classes", "courses": "All courses",
           "academicsessions": "All academic sessions", "terms": "All terms", "enrollments": "All enrollments",
           "demographics": "All users"}


def _list_start(segments: list[str]) -> int | None:
    """Where the OneRoster part of an address starts: the first /orgs, /schools, /users... (None = not OneRoster)."""
    return next((i for i, s in enumerate(segments) if i and s.lower() in _OR_LISTS), None)


def why_not_found(req: Request, c: Collection | None, env: Environment | None, settings: Settings,
                  res: engine.Result, session=None) -> NotFound | None:
    """A 404 on a OneRoster list can mean three things, and the address alone can't say which. This asks the same
    server, with the same sign-in, up to a few one-record GETs and says which it is: the connection's address is
    wrong (and which address does answer), an id isn't in this district, or the SIS doesn't have this list.
    None = not a OneRoster GET, or the checks themselves couldn't be made."""
    if res.status != 404 or req.method.upper() != "GET":
        return None
    url = urlparse(res.url or "")
    segments = url.path.split("/")
    at = _list_start(segments)
    if at is None:
        return None
    origin, path = f"{url.scheme}://{url.netloc}", "/".join(segments[:at])
    tail = [s for s in segments[at:] if s]
    session = session or engine.new_session()

    def ask(address: str) -> int | None:
        probe = req.clone(new_identity=True)
        probe.url, probe.params, probe.body_mode, probe.fetch_all_pages = address, [KV("limit", "1")], "none", False
        return engine.execute(probe, c, env, settings, session=session, all_pages=False)[1].status

    # 1. Does the address lead to OneRoster at all? Every OneRoster server has /orgs and /schools.
    answers: list[int | None] = []
    for name in ("orgs", "schools"):
        if tail != [name] and 200 not in answers:
            answers.append(ask(f"{origin}{path}/{name}"))
    if any(a not in (200, 404) for a in answers):
        return None  # sign-in refused, server error, no connection: the usual tips cover those
    template = [s for s in urlparse(re.sub(r"\{\{\s*([\w.\-]+)\s*\}\}", r"__\1__", req.url)).path.split("/")]
    t_at = _list_start(template)
    names = [s for s in template[t_at:] if s] if t_at is not None else []  # the request's own words for each part
    if 200 in answers:
        # 2. The address is right. Is each id there?
        pairs = [(tail[i], tail[i + 1], i + 1) for i in range(0, len(tail) - 1, 2)]
        for kind, value, pos in pairs:
            only_this = len(tail) == 2  # the request itself was "get this one": its 404 is the answer
            status = 404 if only_this else ask(f"{origin}{path}/{kind}/{value}")
            if status == 404:
                var = names[pos] if len(names) == len(tail) and re.fullmatch(r"__[\w.\-]+__", names[pos]) else ""
                where = f" (your {{{{{var[2:-2]}}}}})" if var else ""
                return NotFound(f"The address and sign-in work, but this district's SIS has no "
                                f"{_OR_ONE.get(kind.lower(), 'record')} with the id \"{value}\"{where}. "
                                f"Send \"{_OR_ALL.get(kind.lower(), 'the list')}\" and copy a sourcedId from the answer.")
            if status != 200:
                return None
        if len(tail) % 2 == 0:
            return None
        shape = "/" + "/".join(s if i % 2 == 0 else "{id}" for i, s in enumerate(tail))
        works = "The address, sign-in and id all work" if pairs else "The address and sign-in work"
        plain = _OR_ALL.get(tail[-1].lower())
        instead = f" Use \"{plain}\" instead." if pairs and plain else ""
        return NotFound(f"{works}, but this district's SIS doesn't have this list ({shape}).{instead}")
    # 3. The address is wrong. Which one on this server does answer?
    low = path.lower()
    roots = [path[:low.rfind("/ims")] if "/ims" in low else path.rstrip("/")]
    roots += [""] if roots[0] else []
    newer = "v1p2" in low or (c is not None and "1.2" in c.name)
    endings = (_OR_ENDINGS[1], _OR_ENDINGS[2], _OR_ENDINGS[0]) if newer else _OR_ENDINGS
    tries = [origin + root + end for root in roots for end in endings if root + end != path][:6]
    m = re.match(r"\s*\{\{\s*([\w.\-]+)\s*\}\}/*([^/?]*)", req.url)
    holder = m.group(1) if m and m.group(2).lower() in _OR_LISTS and env is not None and any(
        v.key == m.group(1) and v.enabled for v in env.variables) else ""
    named = f"{{{{{holder}}}}}" if holder else "The address"
    for address in tries:
        if ask(address + "/orgs") == 200:
            return NotFound(f"{named} doesn't lead to the OneRoster API on this server. This address answers: "
                            f"{address}", address, holder)
    return NotFound(f"{named} doesn't lead to the OneRoster API, and the usual addresses on this server don't "
                    f"answer either (/ims/oneroster/v1p1, /ims/oneroster/rostering/v1p2). Copy the full address "
                    f"from the district's SIS, and check its OneRoster API is turned on.")


def token_tip(error: str) -> str:
    """Sign-in (token) failed: what the token server said, and what it means, in one line."""
    m = re.search(r"HTTP (\d{3})\s*(.*)", error or "", re.S)
    if not m:
        if "token url is empty" in (error or "").lower():
            return "Sign-in failed: the token URL is empty. Set token_url in your district connection."
        return ("Sign-in failed: couldn't reach the token server. Check token_url in your district connection "
                "(and your VPN). " + (error or "")[:200])
    code, said = int(m.group(1)), " ".join(m.group(2).split())[:200]
    low = said.lower()
    if "invalid_client" in low or code == 401:
        meaning = ("the client ID or secret is wrong. Copy them again from the district's SIS (no spaces), "
                   "and check they're for this server")
    elif "scope" in low:
        meaning = "the server wants a scope. Add a variable named scope to your district connection"
    elif code == 404:
        meaning = "the token URL is wrong (e.g. PowerSchool: https://SERVER/oauth/access_token)"
    elif code == 403:
        meaning = "the keys are right but the API app is turned off or not allowed in the district's SIS"
    elif "grant" in low:
        meaning = "the server doesn't accept this sign-in type (client credentials)"
    elif code >= 500:
        meaning = "the token server had an error. Try again in a few minutes"
    else:
        meaning = "check token_url, client_id and client_secret in your district connection"
    return f"Sign-in failed (token server said HTTP {code}: {said}): {meaning}."


def error_tip(res: engine.Result, auth_type: str = "") -> str:
    """One line on what a failed call means and what to try next ('' for a success)."""
    if res.error:
        e = res.error.lower()
        if e.startswith("unknown variable"):
            return "Some {{variables}} have no value. Pick the right environment, or click a red variable to set it."
        if "ssl" in e or "certificate" in e:
            return ("Secure connection problem. On the company network turn on 'Use system certificates' in "
                    "Settings and restart the app.")
        if "timed out" in e:
            return "The server took too long. Try again; for big lists turn off 'All pages' or add a limit."
        if "oauth 2.0 token" in e:
            return token_tip(res.error)
        if any(w in e for w in ("name or service not known", "nodename nor servname", "getaddrinfo",
                                "failed to resolve", "no such host")):
            return "The server name can't be found. Check the base URL in the environment for typos."
        if "connection" in e and ("refused" in e or "reset" in e or "aborted" in e):
            return "Couldn't connect. Check the base URL, your internet / VPN, and that the server is up."
        if "url is empty" in e:
            return "Type a URL, or pick a saved request on the left."
        return ""
    status = res.status or 0
    if status < 400:
        return ""
    signed = auth_type in ("oauth1", "oauth2")
    tips = {
        400: "The server didn't accept the request: check the ids, parameters and body.",
        401: ("The key/secret was rejected. Check you picked the right district environment and that its key "
              "and secret are for this server" + (" (OAuth 1.0 also fails if this computer's clock is wrong)."
                                                   if auth_type == "oauth1" else ".")),
        403: ("The credentials work but aren't allowed to do this. The API app may lack this permission, or "
              "the user is in a school the key can't see."),
        404: not_found_tip(res.url),
        405: "This server doesn't allow that method on this URL: check GET/POST/PUT.",
        409: "Conflict: it already exists or clashes with another record (e.g. a duplicate unique id).",
        415: "The server doesn't accept that body format: check the Content-Type and body type.",
        422: "The data was understood but rejected: a field is missing or has an invalid value.",
        429: "Too many requests: wait a minute, or add a delay in the Bulk Runner.",
        500: "The server had an error. Try again; if it keeps happening, copy for a ticket and escalate.",
        502: "The server (or a proxy) is having trouble. Try again in a few minutes.",
        503: "The server is busy or down for maintenance. Try again later.",
        504: "The server took too long to answer. Try again; for big lists add a limit.",
    }
    tip = tips.get(status) or ("The server had an error. Try again later." if status >= 500 else
                               "The server rejected the request: the response body usually says why.")
    if status in (401, 403) and not signed and auth_type in ("", "none"):
        tip += " This request sends no credentials at all: check its Auth tab."
    return f"{status}: {tip}"


# ============================================================ copy for ticket ===
def key_fields(data, limit: int = 15) -> list[tuple[str, str]]:
    """The interesting top-level values of a response, for a ticket."""
    if isinstance(data, dict) and len(data) == 1:
        (key, inner), = data.items()
        if isinstance(inner, (dict, list)):  # OneRoster wraps things: {"user": {...}} / {"users": [...]}
            data = inner
    if isinstance(data, list):
        out = [("items returned", str(len(data)))]
        for i, item in enumerate(data[:5], 1):
            if isinstance(item, dict):
                ident = item.get("sourcedId") or item.get("id") or item.get("uid") or ""
                name = item.get("name") or item.get("title") or item.get("name_display") or \
                    " ".join(str(item.get(k, "")) for k in ("givenName", "familyName")).strip() or \
                    " ".join(str(item.get(k, "")) for k in ("name_first", "name_last")).strip()
                out.append((f"item {i}", " · ".join(str(x) for x in (ident, name) if x)))
        return out
    if isinstance(data, dict):
        out = []
        for k, v in data.items():
            if isinstance(v, (dict, list)) or v in (None, ""):
                continue
            out.append((k, str(v)[:120]))
            if len(out) >= limit:
                break
        return out
    return []


def ticket_text(title: str, environment: str, rr: engine.ResolvedRequest, res: engine.Result,
                auth_type: str = "", hide_personal: bool = True, case: str = "", meaning: str = "") -> str:
    """A summary to paste into a ticket. Keys and secrets are always hidden; personal data unless
    hide_personal=False (the "Show personal data" setting, for internal tickets). meaning = the tip on screen,
    when the app found out more than the status code says (see why_not_found)."""
    lines = [f"Case: {case}"] if case else []
    lines += [f"Request: {res.method or rr.method} {title}",
             f"Environment: {environment or '(none)'}",
             f"URL: {res.url or rr.url}",
             f"When: {datetime.now():%Y-%m-%d %H:%M} (local time)"]
    if res.error:
        lines.append(f"Result: ERROR - {res.error}")
    else:
        lines.append(f"Result: {res.status} {res.reason} in {res.elapsed_ms} ms")
    tip = meaning or error_tip(res, auth_type)
    if tip:
        lines.append(f"Meaning: {tip}")
    if res.note:
        lines.append(f"Note: {res.note}")
    fields = key_fields(privacy.mask(res.json(), hide_personal)) if not res.error else []
    if fields:
        lines.append("Key fields:")
        lines += [f"  {k}: {v}" for k, v in fields]
    elif res.text and not res.error and res.status and res.status >= 400:
        lines.append("Response: " + " ".join(privacy.mask_text(res.text, hide_personal).split())[:400])
    return redact.redact("\n".join(lines), rr.auth.secret_values())


# ============================================================ connection test ===
HEALTH_NAMES = re.compile(r"who am i|app-user-info|all orgs|all schools|list schools|academic sessions", re.I)


def pick_health_request(collections: list[Collection], environment: Environment) -> tuple[Collection, Request] | None:
    """A harmless GET that works with this environment and needs no ids (e.g. 'Who am I', 'All orgs')."""
    from .assistant import matching_collections  # shares the "which collections fit this district" logic

    class _WS:  # matching_collections only needs .collections and .environment()
        def __init__(self):
            self.collections = collections

        def environment(self, _):
            return environment

    fits = matching_collections(_WS(), environment.name)
    if len(fits) == len(collections) and len(collections) > 1:
        return None  # nothing in this environment points at a collection: can't tell what to test
    best = None
    for c in fits:
        for _, r in c.walk():
            if r.method != "GET" or request_missing(r, c, environment):
                continue
            if HEALTH_NAMES.search(r.name) or HEALTH_NAMES.search(r.url):
                return c, r
            best = best or (c, r)
    return best


def request_missing(r: Request, c: Collection, env: Environment) -> set[str]:
    from .variables import missing_variables

    return missing_variables(r, c, env)


@dataclass
class HealthResult:
    ok: bool
    summary: str
    tip: str = ""
    request: str = ""


def health_check(collections: list[Collection], environment: Environment, settings: Settings) -> HealthResult:
    picked = pick_health_request(collections, environment)
    if picked is None:
        return HealthResult(False, "Nothing to test with",
                            "Fill in this environment's base URL and keys first: nothing in it matches a collection yet.")
    c, r = picked
    probe = r.clone()
    if not any(p.key == "limit" for p in probe.params):
        probe.params.append(KV("limit", "1"))  # keep it tiny
    rr, res = engine.execute(probe, c, environment, settings, all_pages=False)
    label = f"{c.name}: {c.request_label(r)}"
    if res.ok:
        return HealthResult(True, f"Connected ({res.status} {res.reason}, {res.elapsed_ms} ms)", request=label)
    auth = effective_auth(r, c, environment).type
    summary = f"Failed: {res.status} {res.reason}".strip() if not res.error else "Failed: couldn't connect"
    why = why_not_found(r, c, environment, settings, res)
    tip = why.tip if why else error_tip(res, auth) or res.error or ""
    return HealthResult(False, summary, redact.redact(tip), label)


# ============================================================= recent lookups ===
RECENT_FILE = "recent_lookups.json"  # in the app folder (~/SchoologyAPIClient), never in the repo
RECENT_KEEP = 30
_recent_lock = threading.Lock()
_SECRET_NAMES = ("secret", "password", "token", "api_key", "apikey", "key")


def recent_path() -> Path:
    return app_home() / RECENT_FILE


def _connection_names(request: Request, c: Collection | None, env: Environment | None) -> set[str]:
    """Variables that belong to the district connection (URLs, keys), not to the lookup itself."""
    keep: set[str] = set()
    for text in auth_strings(effective_auth(request, c, env)):
        keep |= find_vars(text)
    for holder in (c, env):
        for v in (holder.variables if holder else []):
            if v.secret or v.value.strip().lower().startswith(("http://", "https://")) \
                    or any(h in v.key.lower() for h in _SECRET_NAMES):
                keep.add(v.key)
    return keep


def bake(request: Request, c: Collection | None, env: Environment | None) -> tuple[Request, dict]:
    """A copy of the request with the ids it used filled in (user_id -> 12345), keeping the base URL and
    credentials as {{variables}} so nothing secret is stored. Returns (copy, the ids used)."""
    keep = _connection_names(request, c, env)
    scope = build_scope(c, env)
    used = {n: scope[n] for n in sorted(request_variables(request, c, env)) if n in scope and n not in keep}
    baked = request.clone(new_identity=True)
    fill = lambda text: substitute(text or "", used)  # noqa: E731 - leaves every other {{variable}} alone
    baked.url, baked.body = fill(baked.url), fill(baked.body)
    for kv in baked.params + baked.headers + baked.form:
        kv.key, kv.value = fill(kv.key), fill(kv.value)
    if baked.auth.type not in ("inherit", "none"):
        from .models import Auth

        baked.auth = Auth(type="inherit")  # its own credentials aren't stored; re-runs use the saved request's
    return baked, used


def load_recent() -> list[dict]:
    try:
        data = json.loads(vault.read_text(recent_path()))
        return data if isinstance(data, list) else []
    except (OSError, ValueError, vault.VaultError):
        return []


def record_lookup(request: Request, c: Collection | None, env: Environment | None, res: engine.Result,
                  previous: dict | None = None, case: str = "") -> None:
    """Remember a sent request under Recent. previous = the Recent entry it was re-run from (keeps its name/ids)."""
    baked, used = bake(request, c, env)
    data = baked.to_dict()
    same_lookup = previous is not None and previous.get("request", {}).get("url") == data["url"]
    entry = {
        "when": datetime.now().isoformat(timespec="seconds"),
        "case": case,
        "environment": env.name if env else "",
        "environment_id": env.id if env else "",
        "collection_id": c.id if c else "",
        "collection": c.name if c else "",
        "request_id": previous.get("request_id", request.id) if same_lookup else request.id,
        "label": previous.get("label") if same_lookup else
        c.request_label(request) if c and c.find_container(request.id) is not None else request.name,
        "method": request.method,
        "values": (previous.get("values") or {}) if same_lookup else {k: redact.redact(v) for k, v in used.items()},
        "status": res.status if not res.error else "error",
        "request": json.loads(redact.redact(json.dumps(data))),
    }
    key = (entry["environment_id"], entry["collection_id"], data["method"], data["url"],
           json.dumps(data["params"]), data["body"])
    with _recent_lock:
        items = [e for e in load_recent()
                 if (e.get("environment_id"), e.get("collection_id"), e.get("request", {}).get("method"),
                     e.get("request", {}).get("url"), json.dumps(e.get("request", {}).get("params")),
                     e.get("request", {}).get("body")) != key]
        items.insert(0, entry)
        vault.write_text(recent_path(), json.dumps(items[:RECENT_KEEP], indent=2, ensure_ascii=False))


def clear_recent() -> None:
    with _recent_lock:
        recent_path().unlink(missing_ok=True)


def recent_title(entry: dict) -> str:
    values = ", ".join(f"{k}={v}" for k, v in (entry.get("values") or {}).items())
    return f"{entry.get('label', '?')}" + (f"  ({values})" if values else "")


def age_text(iso: str) -> str:
    try:
        seconds = (datetime.now() - datetime.fromisoformat(iso)).total_seconds()
    except (TypeError, ValueError):
        return ""
    for size, unit in ((86400, "d"), (3600, "h"), (60, "m")):
        if seconds >= size:
            return f"{int(seconds // size)}{unit} ago"
    return "just now"


# ========================================================== data attachments ===
ATTACH_TYPES = (".csv", ".tsv", ".txt", ".json", ".md", ".log")
ATTACH_CHARS = 8000  # ~2-3k tokens: enough to reason about, small enough for a laptop model


def summarize_attachment(name: str, data: bytes, limit: int = ATTACH_CHARS) -> tuple[str, str]:
    """Turn an exported query result (CSV/JSON/text) into text for the assistant.
    Returns (text for the model, short description for the screen)."""
    lower = name.lower()
    if lower.endswith((".csv", ".tsv")):
        from .runner import read_csv_bytes

        columns, rows = read_csv_bytes(data)
        header = ",".join(columns)
        stats = column_summary(columns, rows)
        limit = max(limit - len(stats), limit // 2)
        body, shown = [], 0
        size = len(header)
        for row in rows:
            line = ",".join(_csv_cell(row.get(c, "")) for c in columns)
            if size + len(line) + 1 > limit:
                break
            body.append(line)
            size += len(line) + 1
            shown += 1
        note = f"{len(rows)} rows, {len(columns)} columns" + (f" (first {shown} rows shown to the AI)"
                                                              if shown < len(rows) else "")
        return (f"Columns: {header}\nRows: {len(rows)}\nCounted by the app (exact, use these numbers):\n{stats}\n\n"
                + "\n".join([header] + body)), note
    text = data.decode("utf-8-sig", errors="replace")
    if lower.endswith(".json"):
        try:
            text = json.dumps(json.loads(text), indent=1, ensure_ascii=False)
        except ValueError:
            pass
    cut = len(text) > limit
    return text[:limit] + ("\n... [cut]" if cut else ""), f"{len(text):,} characters" + (" (shortened)" if cut else "")


def column_summary(columns: list[str], rows: list[dict], max_values: int = 12) -> str:
    """Exact counts small models get wrong: blanks per column, and how often each value appears in
    columns with few distinct values (role, school, status, ...)."""
    from collections import Counter

    lines = []
    for col in columns:
        values = [str(r.get(col, "")).strip() for r in rows]
        blank = sum(1 for v in values if not v)
        counts = Counter(v for v in values if v)
        parts = [f"{blank} rows have no {col}"] if blank else []
        if counts and len(counts) <= max_values and len(counts) < len(rows):
            parts += [f"{n} rows have {col} = {v}" for v, n in counts.most_common()]
        elif counts:
            parts.append(f"{len(counts)} different values")
        lines.append(f"- {col}: " + ("; ".join(parts) or "all blank"))
    return "\n".join(lines)


def _csv_cell(value: str) -> str:
    value = str(value)
    return '"' + value.replace('"', '""') + '"' if any(ch in value for ch in ',"\n') else value
