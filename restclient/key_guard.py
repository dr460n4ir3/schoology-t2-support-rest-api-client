"""Keys, passwords and tokens belong in environments, never in requests or collections: those go to GitHub.

issues() lists the places in a request or collection that hold a real key (the same rule as GitHub's check,
team.secrets_in). move_to_env() swaps each one for a {{variable}} and keeps the value in the environment as a
secret. main() is the git pre-commit check (.githooks/pre-commit): it stops a commit with a key in it.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from dataclasses import dataclass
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
    return any(w in str(key).lower() for w in ("secret", "password", "token", "key"))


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


# ------------------------------------------------------------------ git pre-commit check
MESSAGE = """
==================================================================
  STOP: NOT COMMITTED. A real key, password or token is typed into
  a request. Requests are shared with the whole team on GitHub.
==================================================================

{found}

How to fix it, in the app:
  1. Open each request above.
  2. In that field, type a variable instead of the key,
     for example {{{{client_secret}}}}.
  3. Put the real key in your environment, with the lock on.
  4. Save, then commit again.

Opening the request and clicking Save also offers to move the
keys into your environment for you.
"""


def _git_out(*args: str) -> str:
    return subprocess.run(["git", "-c", "core.quotepath=off", *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace").stdout


def staged_problems() -> list[str]:
    """Request files about to be committed that hold a real key."""
    found = []
    for path in _git_out("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z").split("\0"):
        if not (path.startswith(team.PREFIX) and path.endswith(".json")):
            continue
        try:
            data = json.loads(_git_out("show", f":{path}"))
        except ValueError:
            continue  # a broken file: GitHub's check reports those
        bad = team.secrets_in(data) if isinstance(data, dict) else []
        if bad:
            found.append(f"  {team.label(path)}: {', '.join(str(b) for b in bad)}")
    return found


def main() -> int:
    found = staged_problems()
    if not found:
        return 0
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(errors="replace")  # some consoles can't show every character
    sys.stderr.write(MESSAGE.format(found="\n".join(found)))
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
