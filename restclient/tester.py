"""Collection Tester: check request files and send the read-only requests to see which ones work.

Two parts:
  * check_folder / check_collection: no network. Finds files that won't load, keys or personal data saved in a
    file, empty URLs, broken JSON bodies and hard-coded ids. The tests run check_folder on the repo's
    collections/ folder, so a broken collection is caught before anyone pulls it.
  * run_tests: sends each GET request with the chosen environment, the same way the Request tab does (the same
    auth, keys and variables). Requests that change data are never sent. Nothing from the responses is kept.
"""

from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import cleaner, privacy, redact
from . import collection_files as cf
from .config import Settings
from .engine import execute, new_session
from .models import Collection, Environment, Request
from .variables import auth_strings, effective_auth, find_vars, missing_variables

PASS, WARN, FAIL, SKIP = "pass", "warn", "fail", "skip"
OUTCOME_LABELS = {PASS: "Works", WARN: "Check", FAIL: "Broken", SKIP: "Not sent"}
READ_METHODS = ("GET", "HEAD", "OPTIONS")


@dataclass
class Finding:
    collection: str
    where: str  # "Folder / Request name", or a file name
    level: str  # "error" (must fix) or "warning"
    message: str
    request_id: str = ""


def check_folder(folder: Path) -> list[Finding]:
    """Check every collection in a collections folder, straight from the files."""
    out: list[Finding] = []
    for path in sorted(p for p in Path(folder).iterdir() if p.is_dir()):
        if cf.is_collection_dir(path):
            out += check_path(path)
        elif any(path.rglob("*.json")):
            out.append(Finding(path.name, path.name, "error",
                               f"Not a collection: {cf.COLLECTION_META} is missing from the folder."))
    return out


def check_path(path: Path) -> list[Finding]:
    """Check one collection folder, straight from its files."""
    try:
        c, problems = cf.read_collection(path)
    except Exception as exc:
        return [Finding(path.name, cf.COLLECTION_META, "error", f"Won't load: {exc}")]
    out = [Finding(c.name, p.split(":")[0], "error", f"Won't load: {p}") for p in problems]
    for file in sorted(path.rglob("*.json")):
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue  # already reported by read_collection
        if isinstance(data, dict) and cf.has_plain_secrets(data):
            out.append(Finding(c.name, file.relative_to(path).as_posix(), "error",
                               "Has a real key, secret or personal data in it. Replace it with a {{variable}} "
                               "and keep the value in your environment."))
    return out + check_collection(c)


def check_collection(c: Collection) -> list[Finding]:
    """Problems in a loaded collection (no network)."""
    out: list[Finding] = []
    ids: dict[str, str] = {}
    for trail, r in c.walk():
        where = " / ".join(trail + [r.name])
        if r.id in ids:
            out.append(Finding(c.name, where, "error", f"Same id as '{ids[r.id]}'. Give one of them a new id.", r.id))
        ids[r.id] = where
        if not r.url.strip():
            out.append(Finding(c.name, where, "error", "The URL is empty.", r.id))
        if r.body_mode == "json" and r.body.strip():
            try:
                json.loads(_without_vars(r.body))
            except ValueError as exc:
                out.append(Finding(c.name, where, "warning", f"The JSON body isn't valid JSON ({exc}).", r.id))
    for fix in cleaner.find_fixes(c):
        out.append(Finding(c.name, fix.label, "warning",
                           f"Hard-coded {fix.what}: {fix.value}. Use {{{{{fix.var}}}}} instead "
                           "(Tools > Collection Cleaner).", fix.request_id))
    return out


def _without_vars(text: str) -> str:
    """{{var}} written as a bare JSON value ("id": {{user_id}}) is fine once it's filled in."""
    return re.sub(r"\{\{[^}]+\}\}", "0", text)


# ====================================================================== sending
@dataclass
class TestResult:
    request_id: str
    label: str
    method: str
    url: str
    outcome: str
    message: str
    status: int | None = None
    elapsed_ms: int = 0

    def as_row(self) -> dict:
        return {"request": self.label, "method": self.method, "result": OUTCOME_LABELS[self.outcome],
                "outcome": self.outcome, "status": self.status or "", "message": self.message,
                "time": f"{self.elapsed_ms} ms" if self.elapsed_ms else "", "id": self.request_id}


def changes_data(r: Request) -> bool:
    return r.method.upper() not in READ_METHODS or "changes data" in (r.description or "").lower()


def skip_reason(r: Request, c: Collection, env: Environment | None) -> str:
    """Why a request won't be sent, or "" when it can be."""
    if changes_data(r):
        return f"Not sent: {r.method.upper()} can change data. Test it by hand in the Request tab."
    missing = sorted(missing_variables(r, c, env))
    if missing:
        auth_vars = set().union(*(find_vars(s) for s in auth_strings(effective_auth(r, c, env)))) \
            if effective_auth(r, c, env).type != "none" else set()
        keys = [v for v in missing if v in auth_vars]
        names = ", ".join("{{%s}}" % v for v in (keys or missing))
        if keys:
            return f"Not sent: the sign-in needs {names}. Add it to your environment."
        return f"Not sent: needs {names}. Add it to your environment."
    return ""


def judge(status: int | None, error: str | None) -> tuple[str, str]:
    """(outcome, plain message) for a response."""
    if error:
        if "token request" in error.lower() or "oauth" in error.lower():
            return FAIL, "Sign-in failed: " + error[:200]
        return FAIL, error[:240]
    if status is None:
        return FAIL, "No response"
    if 200 <= status < 300:
        return PASS, "Works"
    if status == 401:
        return FAIL, "401: sign-in was refused. Check the keys in your environment."
    if status == 403:
        return FAIL, "403: these keys aren't allowed to do this (or the URL is for another district)."
    if status == 404:
        return WARN, "404 not found: the id in your environment may not exist here, or the URL is wrong."
    if status in (400, 422):
        return WARN, f"{status}: the server didn't accept it. Check the params and body."
    if status == 405:
        return FAIL, "405: the server doesn't allow this method on this URL. The URL or method is wrong."
    if status == 429:
        return WARN, "429: too many requests. Run it again in a minute."
    if status >= 500:
        return FAIL, f"{status}: server error."
    return WARN, f"Got {status}."


def run_tests(c: Collection, reqs: list[tuple[str, Request]], env: Environment | None, settings: Settings,
              on_result: Callable[[TestResult], None] | None = None, cancel: threading.Event | None = None,
              delay_ms: int = 300) -> list[TestResult]:
    """Send each request that can be sent safely. reqs: (label, request) pairs."""
    session = new_session()
    secrets = env.secret_values() if env else []
    results: list[TestResult] = []
    refused = 0  # sign-in refused several times in a row: stop, so the account isn't locked out
    for label, r in reqs:
        if cancel and cancel.is_set():
            break
        reason = skip_reason(r, c, env)
        if not reason and refused >= 3:
            reason = "Not sent: sign-in was refused 3 times in a row, so the test stopped sending."
        if reason:
            res = TestResult(r.id, label, r.method.upper(), r.url, SKIP, reason)
        else:
            attempt = 0
            while True:
                rr, out = execute(r, c, env, settings, session=session, all_pages=False)
                if out.status == 429 and attempt < 2:
                    attempt += 1
                    time.sleep(2 * attempt)
                    continue
                break
            outcome, message = judge(out.status, out.error)
            refused = refused + 1 if out.status == 401 or (out.error and outcome == FAIL
                                                           and message.startswith("Sign-in")) else 0
            hide = secrets + rr.auth.secret_values()
            res = TestResult(r.id, label, rr.method, redact.redact(out.url or rr.url, hide), outcome,
                             privacy.mask_text(redact.redact(message, hide), True), out.status, out.elapsed_ms)
            if delay_ms:
                time.sleep(delay_ms / 1000)
        results.append(res)
        if on_result:
            on_result(res)
    return results


def summary(results: list[TestResult]) -> str:
    counts = {k: sum(1 for r in results if r.outcome == k) for k in OUTCOME_LABELS}
    return " · ".join(f"{counts[k]} {OUTCOME_LABELS[k].lower()}" for k in (PASS, WARN, FAIL, SKIP))
