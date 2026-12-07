"""Keys, passwords and tokens belong in environments, never in requests or collections: those go to GitHub.

issues() lists the places in a request or collection that hold a real key (the same rule as GitHub's check,
team.secrets_in). move_to_env() swaps each one for a {{variable}} and keeps the value in the environment as a
secret. clean() swaps every key in a whole collection for a {{variable}} and keeps no value (Postman imports
and `python -m restclient.key_guard --clean`). clean_folder() does the same to the files on disk: the app
runs it on the shared collections folder every time it loads them. main() is the git pre-commit step
(.githooks/pre-commit): it swaps the keys out of the files being committed, so none reaches GitHub.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import collection_files as cf
from . import team
from .models import KV, Collection, Environment, Request
from .secret_store import AUTH_SECRET_FIELDS

_VAR_FOR_AUTH = {"key_value": "api_key"}


@dataclass
class Issue:
    label: str  # e.g. "Body (form): client_secret"
    var: str = ""  # the {{variable}} it becomes; "" = can't be moved for you (a key inside the body text)
    value: str = ""
    apply: Callable[[str], None] | None = None  # puts the {{variable}} in its place


def _var_name(key: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(key).lower()).strip("_") or "secret"


def secret_variable(key: str) -> bool:  # same rule as team.secrets_in for collection variables
    return team.secret_variable(key)


def _auth_issues(auth, out: list[Issue]) -> None:
    for f in AUTH_SECRET_FIELDS:
        value = getattr(auth, f, "")
        if team._real(value):
            out.append(Issue(f"Auth: {f}", _VAR_FOR_AUTH.get(f, f), value,
                             lambda v, f=f: setattr(auth, f, v)))


def _kv_issues(rows: list[KV], where: str, is_secret: Callable[[str], bool], out: list[Issue],
               keep_name: bool = False) -> None:
    for kv in rows:
        if is_secret(kv.key) and team._real(kv.value):
            if keep_name:  # a collection variable: requests already use {{its name}}, so only the value moves
                out.append(Issue(f"{where}: {kv.key}", kv.key, kv.value, lambda v, kv=kv: setattr(kv, "value", "")))
            else:
                out.append(Issue(f"{where}: {kv.key}", _var_name(kv.key), kv.value,
                                 lambda v, kv=kv: setattr(kv, "value", v)))


def issues(obj: Request | Collection) -> list[Issue]:
    """Every place in this request (or the collection's own settings) that holds a real key."""
    out: list[Issue] = []
    if isinstance(obj, Collection) or obj.auth.type != "inherit":  # 'Inherit' isn't written to the file
        _auth_issues(obj.auth, out)
    if isinstance(obj, Collection):
        _kv_issues(obj.variables, "Variables", secret_variable, out, keep_name=True)
        return out
    _kv_issues(obj.params, "Params", team._secret_name, out)
    _kv_issues(obj.headers, "Headers", lambda k: bool(team._SECRET_HEADER.match(str(k))), out)
    _kv_issues(obj.form, "Body (form)", team._secret_name, out)
    body = cf.request_to_file(obj, strip_secrets=False).get("body")
    for name in team.secrets_in({"body": body}) if body else []:
        out.append(Issue(f"Body: {name.removeprefix('body ')}"))
    return out


def blocked(issue: Issue, env: Environment | None) -> str:
    """Why this one can't be moved into the environment for you ("" = it can)."""
    if not issue.var:
        return "inside the body text: replace it there by hand"
    if env is None:
        return "pick an environment first"
    have = next((v for v in env.variables if v.key == issue.var), None)
    if have and team._real(have.value) and have.value != issue.value:
        return f"your environment already has a different {{{{{issue.var}}}}}"
    return ""


def move_to_env(found: list[Issue], env: Environment) -> list[str]:
    """Put each key into the environment (as a secret) and a {{variable}} in its place. Returns the names moved."""
    moved = []
    for issue in found:
        if blocked(issue, env):
            continue
        have = next((v for v in env.variables if v.key == issue.var), None)
        if have is None:
            env.variables.append(KV(issue.var, issue.value, True, True))
        else:
            have.value, have.enabled, have.secret = issue.value, True, True
        issue.apply("{{" + issue.var + "}}")
        moved.append(issue.var)
    return moved


def clean(c: Collection) -> tuple[list[str], list[str]]:
    """Swap every real key in a collection (its settings and every request) for a {{variable}}. The values are
    dropped, never kept or shown: each person keeps their own in their district connection.
    Returns (what was swapped, what must be fixed by hand: a key inside a body's text)."""
    swapped, by_hand = [], []
    places = [("Collection settings", c)] + [(" / ".join(trail + [r.name]), r) for trail, r in c.walk()]
    for where, obj in places:
        for issue in issues(obj):
            if issue.var and issue.apply:
                issue.apply("{{" + issue.var + "}}")
                swapped.append(f"{where}: {issue.label} -> {{{{{issue.var}}}}}")
            else:
                by_hand.append(f"{where}: {issue.label}")
    return swapped, by_hand


def _swap_in_file(data: dict) -> tuple[list[str], list[str]]:
    """The same swap as clean(), made straight in one file's data, so nothing else in the file changes.
    Returns (what was swapped, what GitHub's check still finds: a key inside a body's text)."""
    swapped = []
    auth = data.get("auth") if isinstance(data.get("auth"), dict) else {}
    for f in AUTH_SECRET_FIELDS:
        if team._real(auth.get(f)):
            var = _VAR_FOR_AUTH.get(f, f)
            auth[f] = "{{" + var + "}}"
            swapped.append(f"Auth: {f} -> {{{{{var}}}}}")
    rules = (("headers", "Headers", lambda k: bool(team._SECRET_HEADER.match(str(k)))),
             ("params", "Params", team._secret_name), ("form", "Body (form)", team._secret_name))
    for field, where, is_secret in rules:
        for row in data.get(field) or []:
            if isinstance(row, dict) and is_secret(row.get("key", "")) and team._real(row.get("value")):
                var = _var_name(row.get("key", ""))
                row["value"] = "{{" + var + "}}"
                swapped.append(f"{where}: {row.get('key')} -> {{{{{var}}}}}")
    for row in data.get("variables") or []:  # requests already use {{its name}}: only the value goes
        if isinstance(row, dict) and secret_variable(row.get("key", "")) and team._real(row.get("value")):
            row["value"] = ""
            swapped.append(f"Variables: {row.get('key')} -> {{{{{row.get('key')}}}}}")
    return swapped, [f"Body: {name.removeprefix('body ')}" for name in team.secrets_in(data)]


def clean_folder(folder: Path) -> tuple[list[str], list[str]]:
    """Swap every real key in the request files under a folder (one collection, or the whole collections folder)
    for a {{variable}}. Only the files that hold a key are written, and only those fields change: no file is
    deleted, renamed or re-saved, so a file the app can't load and every body stay exactly as they were."""
    folder = Path(folder)
    base = folder.parent if cf.is_collection_dir(folder) else folder
    swapped, by_hand = [], []
    for path in sorted(folder.rglob("*.json")):
        rel = path.relative_to(base)
        if any(part.startswith((".", "~")) for part in rel.parts):
            continue
        where = " / ".join(rel.parts[:-1] + (("Collection settings",) if path.name == cf.COLLECTION_META
                                               else (path.stem,)))
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            by_hand.append(f"{where}: this file won't load, so it was not checked")
            continue
        if not isinstance(data, dict):
            continue
        s, h = _swap_in_file(data)
        if s:
            cf._write_text(path, cf.dumps(data))
        swapped += [f"{where}: {x}" for x in s]
        by_hand += [f"{where}: {x}" for x in h]
    return swapped, by_hand


CLEAN_DONE = """
Swapped {n} key(s) for {{{{variables}}}} in the request files:
{swapped}

Next:
  1. Each person puts their own values for these in their district connection (Environments tab).
  2. Commit and push the changed files.
  3. These keys were saved on GitHub, so ask the district for new ones.
"""


def clean_command(folder: str) -> int:
    if not Path(folder).is_dir():
        print(f"There is no folder named {folder} here. Run this from the app folder.")
        return 1
    swapped, by_hand = clean_folder(Path(folder))
    if swapped:
        print(CLEAN_DONE.format(n=len(swapped), swapped="\n".join(f"  {x}" for x in swapped)))
    if by_hand:
        print("Fix these by hand, in the app:\n" + "\n".join(f"  {x}" for x in by_hand))
    if not swapped and not by_hand:
        print(f"No keys found in {folder}.")
    return 1 if by_hand else 0


# ------------------------------------------------------------------ git pre-commit step
MESSAGE = """
==================================================================
  STOP: NOT COMMITTED. A real key, password or token is typed
  inside a request's body. Requests are shared with the whole
  team on GitHub.
==================================================================

{found}

How to fix it, in the app:
  1. Open each request above.
  2. In the body, type a variable instead of the key,
     for example {{{{password}}}}.
  3. Put the real key in your district connection, with the
     lock on.
  4. Save, then commit again.
"""

CLEANED = """
Keys typed into request files were swapped for {{{{variables}}}} before
committing, so they don't go to GitHub:
{swapped}
Put your own values in your district connection (Environments tab).
"""


def _git_out(*args: str) -> str:
    return subprocess.run(["git", "-c", "core.quotepath=off", *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace").stdout


def _staged_paths() -> list[str]:
    return [p for p in _git_out("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z").split("\0")
            if p.startswith(team.PREFIX) and p.endswith(".json")]


def clean_staged() -> list[str]:
    """Swap the keys out of the request files about to be committed, and out of the same files on disk, so the
    commit goes through without them. Returns what was swapped (names only, never a value)."""
    swapped = []
    for path in _staged_paths():
        try:
            data = json.loads(_git_out("show", f":{path}"))
        except ValueError:
            continue
        found = _swap_in_file(data)[0] if isinstance(data, dict) else []
        if not found:
            continue
        mode = (_git_out("ls-files", "-s", "--", path).split() or ["100644"])[0]
        blob = subprocess.run(["git", "hash-object", "-w", "--stdin"], input=cf.dumps(data).encode("utf-8"),
                              capture_output=True).stdout.decode().strip()
        if not blob or subprocess.run(["git", "update-index", "--cacheinfo", f"{mode},{blob},{path}"],
                                      capture_output=True).returncode:
            continue  # couldn't swap it: staged_problems() stops the commit instead
        swapped += [f"  {team.label(path)}: {x}" for x in found]
        try:
            disk = json.loads(Path(path).read_text(encoding="utf-8"))
            if isinstance(disk, dict) and _swap_in_file(disk)[0]:
                cf._write_text(Path(path), cf.dumps(disk))
        except (OSError, ValueError):
            pass
    return swapped


def staged_problems() -> list[str]:
    """Request files about to be committed that hold a real key."""
    found = []
    for path in _staged_paths():
        try:
            data = json.loads(_git_out("show", f":{path}"))
        except ValueError:
            continue  # a broken file: GitHub's check reports those
        bad = team.secrets_in(data) if isinstance(data, dict) else []
        if bad:
            found.append(f"  {team.label(path)}: {', '.join(str(b) for b in bad)}")
    return found


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["--clean"]:
        return clean_command(argv[1] if len(argv) > 1 else "collections")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(errors="replace")  # some consoles can't show every character
    swapped = clean_staged()
    if swapped:
        sys.stderr.write(CLEANED.format(swapped="\n".join(swapped)))
    found = staged_problems()  # what can't be swapped for you: a key inside a body's text
    if not found:
        return 0
    sys.stderr.write(MESSAGE.format(found="\n".join(found)))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
