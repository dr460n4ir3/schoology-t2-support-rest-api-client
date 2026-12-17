"""A troubleshooting log that is safe to share: what the app really sent and got back, with every district
detail removed.

Server names, keys, ids and any word the app doesn't know are replaced by their length (<host>, <12 chars>).
What stays is what explains a failure: the request as it is written ({{variables}} and all), the shape of the
address that went out (standard API words such as /ims/oneroster/v1p1/orgs are kept), where each variable's
value came from and what is odd about it, how the request signed in, every redirect, and the server's answer.
"""

from __future__ import annotations

import platform
import re
from datetime import datetime
from urllib.parse import urlsplit

from . import __version__, engine, privacy, redact
from .config import Settings
from .models import Collection, Environment, Request
from .variables import auth_strings, effective_auth, find_vars, is_unset

# Words that are the same for every district, so they say nothing about one.
_SAFE_WORDS = {
    "ims", "oneroster", "rostering", "gradebook", "resources", "api", "v1", "v2", "v3", "oauth", "oauth2", "token",
    "access_token", "connect", "campus", "ws", "rest", "orgs", "schools", "users", "students", "teachers", "classes",
    "courses", "academicsessions", "terms", "gradingperiods", "enrollments", "demographics", "lineitems", "results",
    "categories", "sections", "groups", "me", "app-user-info",
}
_SAFE_PARAMS = {"limit", "offset", "sort", "orderby", "fields", "start", "page", "per_page"}
_SHOWN_HEADERS = ("content-type", "server", "www-authenticate", "location", "x-total-count", "via",
                  "x-powered-by", "x-aspnet-version", "cf-ray", "retry-after")
_STANDARD_SCOPE = re.compile(r"^https://purl\.imsglobal\.org/spec/or/v1p[12]/scope/[a-z.\-]+$")


def _word(text: str) -> str:
    if text.lower() in _SAFE_WORDS or re.fullmatch(r"v\d+p\d+", text.lower()) or re.fullmatch(r"\{\{[^{}]+\}\}", text):
        return text
    return f"<{len(text)} chars>"


def shape(address: str) -> str:
    """An address with the district taken out: https://<host>/<8 chars>/ims/oneroster/v1p1/orgs?limit=100"""
    address = address or ""
    if not address.strip():
        return "(empty)"
    parts = urlsplit(address.strip())
    if not parts.scheme or not parts.netloc:
        return f"<{len(address.strip())} chars, not a full address: no https:// at the start>"
    host = "<host>" + (":<port>" if parts.port else "")
    if re.fullmatch(r"[\d.]+", parts.hostname or ""):
        host = "<ip address>" + (":<port>" if parts.port else "")
    path = "/".join(_word(seg) if seg else "" for seg in parts.path.split("/"))
    out = f"{parts.scheme}://{host}{path}"
    if parts.query:
        pairs = []
        for part in parts.query.split("&"):
            k, eq, v = part.partition("=")
            pairs.append(k + eq + (v if k.lower() in _SAFE_PARAMS and re.fullmatch(r"[\w,.\-]*", v) else _word(v) if v else ""))
        out += "?" + "&".join(pairs)
    return out


def _oddities(value: str, is_address: bool) -> list[str]:
    odd = []
    if value != value.strip():
        odd.append("has a space at the start or end")
    if re.search(r"[\r\n\t]", value):
        odd.append("has a line break or tab in it")
    if " " in value.strip():
        odd.append("has a space inside it")
    if any(ord(ch) > 126 for ch in value):
        odd.append("has a non-English or invisible character")
    if value.strip()[:1] in "\"'" or value.strip()[-1:] in "\"'":
        odd.append("has quote marks around it")
    if is_address:
        v = value.strip()
        if v.endswith("/"):
            odd.append("ends with /")
        if not re.match(r"^https?://", v, re.I):
            odd.append("does not start with https://")
        if "?" in v:
            odd.append("has a ?query in it")
        if "//" in v.split("://", 1)[-1]:
            odd.append("has // in the path")
    return odd


def _variables(req: Request, c: Collection | None, env: Environment | None, auth) -> list[str]:
    texts = [req.url, req.body] + [x for kv in req.params + req.headers + req.form if kv.enabled
                                   for x in (kv.key, kv.value)] + auth_strings(auth)
    names = sorted({n for t in texts for n in find_vars(t or "")} - {""}, key=str.lower)
    in_env = {v.key: v for v in (env.variables if env else []) if v.enabled and v.key}
    in_col = {v.key: v for v in (c.variables if c else []) if v.enabled and v.key}
    secrets = {v.value.strip() for v in list(in_env.values()) + list(in_col.values())
               if v.secret and len(v.value.strip()) >= 4}
    lines = []
    for name in names:
        if name.startswith("$"):
            continue
        kv, where = None, "NOT SET anywhere"
        if name in in_env and not is_unset(in_env[name].value):
            kv, where = in_env[name], "district connection"
        elif name in in_col and not is_unset(in_col[name].value):
            kv, where = in_col[name], "collection"
        elif name in in_env or name in in_col:
            where = "blank (in the " + ("district connection" if name in in_env else "collection") + ")"
        if kv is None:
            lines.append(f"  {{{{{name}}}}}: {where}")
            continue
        value = kv.value
        looks_like_address = bool(re.match(r"^\s*https?://", value, re.I)) or bool(re.search(r"url|domain|host", name, re.I))
        what = shape(value) if looks_like_address and not kv.secret else f"<{len(value.strip())} chars>"
        notes = _oddities(value, looks_like_address)
        if kv.secret:
            notes.insert(0, "marked secret 🔒")
        if not kv.secret and value.strip() in secrets:
            notes.append("SAME VALUE AS A SECRET in this connection (a key pasted in the wrong box?)")
        if "{{" in value:
            notes.append("uses another variable: " + ", ".join("{{%s}}" % n for n in sorted(find_vars(value))))
        both = name in in_env and name in in_col and not is_unset(in_col[name].value) and where == "district connection"
        if both:
            notes.append("also set in the collection (the district connection wins)")
        lines.append(f"  {{{{{name}}}}}: from the {where} = {what}" + ("  ← " + "; ".join(notes) if notes else ""))
    return lines or ["  (the request uses no variables)"]


def _sign_in(req: Request, c: Collection | None, env: Environment | None, rr: engine.ResolvedRequest) -> list[str]:
    auth = effective_auth(req, c, env)
    if auth is req.auth and req.auth.type != "inherit":
        where = "the request's own Auth tab"
    elif env is not None and auth is env.auth:
        where = "the district connection (How it signs in)"
    elif c is not None and auth is c.auth:
        where = "the collection's Auth tab"
    else:
        where = "nowhere"
    a = rr.auth
    lines = [f"  Type: {a.type} (set on {where})"]
    if req.auth.type not in ("inherit", auth.type) or (auth is not req.auth and req.auth.type != "inherit"):
        lines.append(f"  The request's own Auth tab says {req.auth.type}; it is not used here")
    if a.type == "oauth2":
        key = engine._token_key(a)
        found = engine._scope_found.get(key, "")
        scope = a.scope or found
        lines.append(f"  Token URL: {shape(a.token_url)}")
        lines.append(f"  Client ID: <{len(a.client_id)} chars>   Client secret: <{len(a.client_secret)} chars>")
        if not scope:
            lines.append("  Scope: none sent (the token server did not ask for one)")
        else:
            shown = " ".join(s if _STANDARD_SCOPE.match(s) else f"<{len(s)} chars>" for s in scope.split())
            lines.append(f"  Scope: {shown}" + ("  (found by the app: the server refused a sign-in without one)"
                                                if not a.scope else "  (set by you)"))
        lines.append("  Key and secret sent in: " + ("the form body" if a.client_auth == "body" or key in engine._body_found
                                                     else "a Basic header"))
        lines.append("  Token: " + ("got one" if key in engine._token_cache else "none (sign-in failed or was not tried)"))
    elif a.type == "oauth1":
        lines.append(f"  Consumer key: <{len(a.consumer_key)} chars>   Consumer secret: <{len(a.consumer_secret)} chars>"
                     f"   Signature: {a.signature_method or 'HMAC-SHA1'}")
    elif a.type == "bearer":
        lines.append("  Token: " + (f"from the request '{a.token_from}'" if a.token_from else f"<{len(a.token)} chars>, typed in"))
    return lines


def troubleshooting_log(req: Request, c: Collection | None, env: Environment | None, rr: engine.ResolvedRequest,
                        res: engine.Result, settings: Settings, tip: str = "") -> str:
    """Everything that explains why a request failed, with nothing in it that names the district."""
    auth = effective_auth(req, c, env)
    out = ["Troubleshooting log (server names, keys, ids and personal data are removed)",
           f"App: v{__version__} · Python {platform.python_version()} · {platform.system()} {platform.release()}",
           f"When: {datetime.now():%Y-%m-%d %H:%M} (local time)",
           f"SSL check: {'on' if settings.verify_ssl else 'OFF'} · Timeout: {settings.timeout_seconds} s",
           "",
           "REQUEST AS IT IS WRITTEN",
           f"  Collection: {'built-in ' + c.name if c and c.name in ('OneRoster 1.1', 'OneRoster 1.2', 'Schoology API') else 'your own / imported' if c else '(none)'}",
           f"  {req.method.upper()} {redact.redact(req.url)}",
           f"  All pages: {'on' if req.fetch_all_pages else 'off'}"]
    for kv in req.params:
        value = kv.value if kv.key.lower() in _SAFE_PARAMS or "{{" in kv.value else f"<{len(kv.value)} chars>"
        out.append(f"  Param {'[on] ' if kv.enabled else '[off]'} {kv.key} = {value}")
    twice = sorted({kv.key for kv in req.params if kv.enabled and
                    sum(1 for o in req.params if o.enabled and o.key == kv.key) > 1})
    if twice:
        out.append("  ← the same param is on twice: " + ", ".join(twice))
    for kv in req.headers:
        if kv.enabled:
            out.append(f"  Header {kv.key} = " + (kv.value if kv.key.lower() in ("accept", "content-type") else f"<{len(kv.value)} chars>"))
    out += ["", "VARIABLES IT USES", *_variables(req, c, env, auth),
            "", "SIGN-IN", *_sign_in(req, c, env, rr),
            "", "WHAT WENT OUT"]
    sent = res.url or rr.url
    out.append(f"  {res.method or rr.method} {shape(sent)}")
    path = urlsplit(sent).path
    if "//" in path:
        out.append("  ← the address has // in it")
    if re.search(r"(/ims/oneroster.*){2,}", path, re.I):
        out.append("  ← /ims/oneroster is in the address twice (it is in the variable AND in the request)")
    if "%7B%7B" in sent.upper() or "{{" in sent:
        out.append("  ← a {{variable}} was sent as text, not filled in")
    for name, value in (res.request_headers or {}).items():
        low = name.lower()
        if low == "authorization":
            out.append(f"  Authorization: {value.split(' ')[0]} <hidden>")
        elif low in ("accept", "content-type", "user-agent", "accept-encoding"):
            out.append(f"  {name}: {value}")
    hops = getattr(res, "hops", None) or []
    if len(hops) > 1:
        out.append("  Redirects followed:")
        out += [f"    {status} {shape(url)}" for status, url in hops]
    out += ["", "WHAT CAME BACK"]
    if res.error:
        out.append("  ERROR: " + _clean(res.error, rr, 600))
    else:
        out.append(f"  {res.status} {res.reason} in {res.elapsed_ms} ms, {res.size} bytes")
        for name, value in (res.headers or {}).items():
            if name.lower() in _SHOWN_HEADERS:
                out.append(f"  {name}: " + (shape(value) if name.lower() == "location" else _clean(value, rr, 200)))
        if res.status and res.status >= 400 and res.text:
            if res.json() is not None:
                out.append("  Body (first 600 characters): " + _clean(" ".join(res.text.split()), rr, 600))
            else:  # an error page: only its title and headings, the rest could hold anything
                heads = re.findall(r"(?is)<(title|h1|h2)[^>]*>(.*?)</\1>", res.text)
                words = " | ".join(" ".join(re.sub(r"<[^>]+>", " ", h).split()) for _, h in heads[:4])
                kind = "an HTML page" if "<html" in res.text.lower() or heads else "plain text"
                out.append(f"  Body: {kind}, not JSON" + (f". Its title/headings: {_clean(words, rr, 300)}" if words
                                                         else f", {len(res.text)} characters"))
        elif res.text:
            data = res.json()
            keys = ", ".join(list(data)[:8]) if isinstance(data, dict) else type(data).__name__
            out.append(f"  Body: not shown (it worked). Top-level: {keys}")
    if tip:
        out.append("  App's message: " + _clean(tip, rr, 400))
    return "\n".join(out)


def _clean(text: str, rr: engine.ResolvedRequest, limit: int) -> str:
    """Server text with keys, personal data and every address in it reduced to its shape."""
    text = redact.redact(privacy.mask_text(text or "", True), rr.auth.secret_values())
    text = re.sub(r"https?://[^\s\"'<>)]+", lambda m: shape(m.group(0)), text)
    host = urlsplit(rr.url).hostname or ""
    if host:
        text = re.sub(re.escape(host), "<host>", text, flags=re.I)
    return text[:limit]
