"""The web UI (NiceGUI). Runs locally and opens in the browser at http://127.0.0.1:<port>.

Layout:  header (title, version, environment picker, Tools menu, settings)  |  left: collections tree
         main tabs: Request · Bulk Runner · Environments
         Tools menu (a tab shows while open): AI Assistant · Collection Tester · Collection Cleaner · Database ·
         AI setup & Help
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

from nicegui import app, run, ui

from . import APP_BYLINE, APP_NAME, __version__, cases, cleaner, copilot_setup, diagnose, engine, guide, key_guard, launcher, \
    local_data, postman, privacy, redact, runner, secret_store, support, team, tester, updater, vault
from .assistant import MAX_TOOL_ROUNDS, Assistant, strip_thinking
from .config import app_home, load_settings, resource_dir, save_settings
from .knowledge import SUPPORTED as KB_TYPES, open_kb
from . import ollama_service
from .ollama import DOWNLOAD_URL as OLLAMA_DOWNLOAD_URL, Ollama, OllamaError
from .models import (AUTH_TYPES, BODY_MODES, METHODS, OAUTH1_SIGNATURES, KV, Auth, Collection, Environment,
                     Folder, Request)
from .variables import effective_auth, is_unset, missing_variables, request_variables
from .workspace import Workspace

log = logging.getLogger(__name__)

WS: Workspace = None  # type: ignore[assignment]  # created in start()
PORT = 8765  # the port this copy is running on (set in start(); used to restart after an update)
STARTED = str(time.time())  # changes on every start: the page uses it to notice the app restarted
DB_RUNNER = launcher.StepRunner()  # one per app, so a page reload keeps the sign-in output

METHOD_COLORS = {"GET": "text-green-8", "POST": "text-orange-9", "PUT": "text-blue-8", "PATCH": "text-purple-7",
                 "DELETE": "text-red-8", "HEAD": "text-grey-7", "OPTIONS": "text-grey-7"}
WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


# ===================================================================== small helpers ===
def ui_state_file() -> Path:
    return app_home() / "ui_state.json"


def load_ui_state() -> dict:
    try:
        return json.loads(ui_state_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_ui_state(**changes) -> None:
    state = load_ui_state()
    state.update(changes)
    try:
        ui_state_file().write_text(json.dumps(state, indent=2), encoding="utf-8")
    except OSError:
        pass


def method_label(method: str, cls: str = "") -> None:
    ui.label(method).classes(f"{METHOD_COLORS.get(method, '')} text-xs font-bold font-mono {cls}")


# Postman-style {{variable}} highlighting for any ui.input with the "rc-vars" class.
# A transparent "mirror" div is laid over the input and draws the same text with coloured
# {{variables}} (green = set, red = not set, purple = dynamic). Hovering shows the value;
# clicking a variable (or a [data-rc-var] chip) emits "rc_var_click" so Python can open the editor.
VAR_HIGHLIGHT_HTML = r"""
<style>
  .rc-hl-mirror { position: absolute; pointer-events: none; overflow: hidden; display: flex;
                  align-items: center; box-sizing: border-box; color: var(--rc-fg, #1f2328); z-index: 1; }
  .rc-hl-mirror > span.rc-txt { white-space: pre; flex: none; }
  input.rc-hl-active { color: transparent !important; caret-color: var(--rc-fg, #1f2328); }
  .rc-var { border-radius: 3px; }
  .rc-var-ok { color: #0b6e4f; background: rgba(16, 163, 107, .14); }
  .rc-var-missing { color: #c62828; background: rgba(229, 57, 53, .14); }
  .rc-var-dyn { color: #7b1fa2; background: rgba(142, 36, 170, .12); }
  .body--dark .rc-var-ok { color: #4ade9b; background: rgba(74, 222, 155, .14); }
  .body--dark .rc-var-missing { color: #ff7b72; background: rgba(255, 123, 114, .16); }
  .body--dark .rc-var-dyn { color: #d2a8ff; background: rgba(210, 168, 255, .14); }
  .rc-var-tip { position: fixed; z-index: 9999; max-width: 460px; padding: 6px 10px; border-radius: 6px;
                background: #24292f; color: #fff; font-size: 12px; line-height: 1.4; pointer-events: none;
                white-space: pre-wrap; word-break: break-all; display: none;
                box-shadow: 0 4px 12px rgba(0,0,0,.2); }
  .rc-var-tip b { font-family: ui-monospace, monospace; }
  .rc-chip { display: inline-block; cursor: pointer; font-family: ui-monospace, monospace; font-size: 12px;
             padding: 1px 8px; border-radius: 10px; margin: 0 4px 2px 0; }
  .rc-chip:hover { filter: brightness(.92); text-decoration: underline; }
</style>
<script>
(() => {
  window.rcVars = {};
  window.rcSetVars = (v) => {
    window.rcVars = v || {};
    document.querySelectorAll('.rc-vars input').forEach(i => { i._rcLast = null; });
  };
  const RE = /\{\{\s*([^{}]+?)\s*\}\}/g;
  const esc = s => s.replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
  const cls = n => n.startsWith('$') ? 'rc-var-dyn' : (n in window.rcVars ? 'rc-var-ok' : 'rc-var-missing');
  function toHtml(text) {
    let out = '', last = 0, m;
    RE.lastIndex = 0;
    while ((m = RE.exec(text)) !== null) {
      out += esc(text.slice(last, m.index)) +
        `<span class="rc-var ${cls(m[1])}" data-var="${esc(m[1])}">${esc(m[0])}</span>`;
      last = m.index + m[0].length;
    }
    return out + esc(text.slice(last)) + ' ';
  }
  function sync(inp) {
    const show = inp.type !== 'password' && inp.value.includes('{{') && inp.offsetWidth > 0;
    let m = inp._rcMirror;
    if (!show) {
      if (m) { m.style.display = 'none'; inp.classList.remove('rc-hl-active'); }
      inp._rcLast = null;
      return;
    }
    const parent = inp.parentElement;
    if (!m || !m.isConnected) {
      if (getComputedStyle(parent).position === 'static') parent.style.position = 'relative';
      m = document.createElement('div');
      m.className = 'rc-hl-mirror';
      m.innerHTML = '<span class="rc-txt"></span>';
      parent.appendChild(m);
      inp._rcMirror = m;
      ['scroll', 'input', 'keyup', 'mouseup', 'select'].forEach(ev =>
        inp.addEventListener(ev, () => { sync(inp); m.scrollLeft = inp.scrollLeft; }));
    }
    const cs = getComputedStyle(inp);
    Object.assign(m.style, {
      display: 'flex', left: inp.offsetLeft + 'px', top: inp.offsetTop + 'px',
      width: inp.offsetWidth + 'px', height: inp.offsetHeight + 'px', font: cs.font,
      letterSpacing: cs.letterSpacing, paddingLeft: cs.paddingLeft, paddingRight: cs.paddingRight,
    });
    if (inp._rcLast !== inp.value) {
      m.firstChild.innerHTML = toHtml(inp.value);
      inp._rcLast = inp.value;
    }
    inp.classList.add('rc-hl-active');
    m.scrollLeft = inp.scrollLeft;
  }
  setInterval(() => document.querySelectorAll('.rc-vars input').forEach(sync), 250);

  function hit(e) {
    const inp = e.target;
    if (!(inp instanceof HTMLInputElement) || !inp._rcMirror || inp._rcMirror.style.display === 'none') return null;
    const box = inp._rcMirror.getBoundingClientRect();
    for (const s of inp._rcMirror.querySelectorAll('.rc-var')) {
      const r = s.getBoundingClientRect();
      if (e.clientX >= Math.max(r.left, box.left) && e.clientX <= Math.min(r.right, box.right) &&
          e.clientY >= box.top && e.clientY <= box.bottom) return {name: s.dataset.var, rect: r};
    }
    return null;
  }
  const tip = document.createElement('div');
  tip.className = 'rc-var-tip';
  if (document.body) document.body.appendChild(tip);
  else document.addEventListener('DOMContentLoaded', () => document.body.appendChild(tip));
  function describe(name) {
    if (name.startsWith('$')) return `<b>{{${esc(name)}}}</b>\nDynamic: a new value is generated every time you send.`;
    const v = window.rcVars[name];
    if (!v) return `<b>{{${esc(name)}}}</b> is not set.\nClick to set it.`;
    return `<b>{{${esc(name)}}}</b> = ${esc(v.value)}\n${esc(v.src)} · click to edit`;
  }
  document.addEventListener('mousemove', (e) => {
    const chip = e.target.closest && e.target.closest('[data-rc-var]');
    const h = chip ? {name: chip.dataset.rcVar, rect: chip.getBoundingClientRect()} : hit(e);
    if (e.target instanceof HTMLInputElement && e.target._rcMirror) e.target.style.cursor = h ? 'pointer' : '';
    if (!h) { tip.style.display = 'none'; return; }
    tip.innerHTML = describe(h.name);
    tip.style.display = 'block';
    tip.style.left = Math.min(h.rect.left, window.innerWidth - tip.offsetWidth - 8) + 'px';
    tip.style.top = (h.rect.bottom + 6) + 'px';
  });
  const popOpen = () => { const p = document.querySelector('.rc-var-pop'); return p && p.offsetParent !== null ? p : null; };
  document.addEventListener('click', (e) => {
    const chip = e.target.closest && e.target.closest('[data-rc-var]');
    const h = chip ? {name: chip.dataset.rcVar, rect: chip.getBoundingClientRect()} : hit(e);
    if (!h) return;
    tip.style.display = 'none';
    const x = Math.max(8, Math.min(h.rect.left, window.innerWidth - 450));
    const y = Math.min(h.rect.bottom, window.innerHeight - 260);
    emitEvent('rc_var_click', {name: h.name, x: Math.round(x), y: Math.round(y)});
  });
  // close the variable editor on Escape or a click elsewhere
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && popOpen()) emitEvent('rc_var_close'); });
  document.addEventListener('mousedown', (e) => {
    const p = popOpen();
    if (!p || p.contains(e.target) || (e.target.closest && e.target.closest('[data-rc-var]')) || hit(e)) return;
    emitEvent('rc_var_close');
  });
})();
</script>
"""

SECRET_HINTS = ("secret", "password", "token", "api_key", "apikey")


class KVEditor:
    """Editable table of key/value rows (params, headers, form fields, variables)."""

    def __init__(self, items: list[KV], on_change=None, secrets: bool = False,
                 key_label: str = "Key", value_label: str = "Value", add_label: str = "Add row"):
        self.items = items
        self.on_change = on_change or (lambda: None)
        self.secrets = secrets
        self.key_label, self.value_label, self.add_label = key_label, value_label, add_label
        self.container = ui.column().classes("w-full gap-1")
        self.render()

    def set_items(self, items: list[KV]) -> None:
        self.items = items
        self.render()

    def _changed(self, kv: KV, attr: str, value) -> None:
        setattr(kv, attr, value)
        self.on_change()

    def render(self) -> None:
        self.container.clear()
        with self.container:
            if self.items:
                with ui.row().classes("w-full no-wrap text-xs text-grey-7 gap-2 pl-10"):
                    ui.label(self.key_label).classes("w-1/3")
                    ui.label(self.value_label)
            for kv in self.items:
                with ui.row().classes("w-full items-center no-wrap gap-2"):
                    ui.checkbox(value=kv.enabled, on_change=lambda e, kv=kv: self._changed(kv, "enabled", e.value)) \
                        .props("dense").tooltip("Include this row")
                    ui.input(value=kv.key, placeholder=self.key_label,
                             on_change=lambda e, kv=kv: self._changed(kv, "key", e.value)) \
                        .props("dense outlined").classes("w-1/3 font-mono rc-vars")
                    ui.input(value=kv.value, placeholder=self.value_label, password=kv.secret,
                             password_toggle_button=kv.secret,
                             on_change=lambda e, kv=kv: self._changed(kv, "value", e.value)) \
                        .props("dense outlined").classes("flex-grow font-mono rc-vars")
                    if self.secrets:
                        ui.button(icon="lock" if kv.secret else "lock_open",
                                  on_click=lambda kv=kv: self._toggle_secret(kv)) \
                            .props(f"flat dense round {'color=orange' if kv.secret else 'color=grey'}") \
                            .tooltip("Secret: hidden on screen and never shown to the AI")
                    ui.button(icon="close", on_click=lambda kv=kv: self._remove(kv)) \
                        .props("flat dense round color=grey").tooltip("Remove")
            ui.button(self.add_label, icon="add", on_click=self._add).props("flat dense no-caps color=primary")

    def _toggle_secret(self, kv: KV) -> None:
        kv.secret = not kv.secret
        self.on_change()
        self.render()

    def _add(self) -> None:
        self.items.append(KV())
        self.on_change()
        self.render()

    def _remove(self, kv: KV) -> None:
        self.items.remove(kv)
        self.on_change()
        self.render()


class AuthEditor:
    """Pick an auth type and fill in its fields. {{variables}} are allowed everywhere."""

    def __init__(self, auth: Auth, on_change=None, allowed: list[str] | None = None,
                 inherit_label: str = "Inherit from parent", inherit_hint=None, token_requests=None,
                 override_hint=None):
        self.auth = auth
        self.override_hint = override_hint or (lambda: "")  # why this tab isn't used right now
        self.token_requests = token_requests or (lambda: [])  # request names a bearer token can come from
        self.on_change = on_change or (lambda: None)
        self.allowed = allowed or list(AUTH_TYPES)
        self.inherit_label = inherit_label
        self.inherit_hint = inherit_hint
        self.container = ui.column().classes("w-full gap-2")
        self.render()

    def set_auth(self, auth: Auth) -> None:
        self.auth = auth
        self.render()

    def _field(self, attr: str, label: str, secret: bool = False, hint: str = "") -> None:
        inp = ui.input(label, value=getattr(self.auth, attr), password=secret, password_toggle_button=secret,
                       on_change=lambda e: self._set(attr, e.value)).props("dense outlined") \
            .classes("w-full font-mono rc-vars")
        if hint:
            inp.props(f'hint="{hint}"')

    def _set(self, attr: str, value) -> None:
        setattr(self.auth, attr, value)
        self.on_change()

    def _set_type(self, value: str) -> None:
        self.auth.type = value
        self.on_change()
        self.render()

    def render(self) -> None:
        self.container.clear()
        options = {k: (self.inherit_label if k == "inherit" else v) for k, v in AUTH_TYPES.items() if k in self.allowed}
        with self.container:
            note = self.override_hint()
            if note:
                with ui.row().classes("items-center gap-2 w-full max-w-xl p-2 rounded bg-orange-1"):
                    ui.icon("info", color="orange-9")
                    ui.label(note).classes("text-sm text-orange-10 flex-1")
            ui.select(options, value=self.auth.type if self.auth.type in options else self.allowed[0],
                      label="Auth type", on_change=lambda e: self._set_type(e.value)) \
                .props("dense outlined").classes("w-full max-w-xl")
            a = self.auth
            with ui.column().classes("w-full max-w-xl gap-2"):
                if a.type == "inherit":
                    ui.label(self.inherit_hint() if self.inherit_hint else "Uses the parent's auth.") \
                        .classes("text-grey-7 text-sm")
                elif a.type == "none":
                    ui.label("No Authorization header is added.").classes("text-grey-7 text-sm")
                elif a.type == "bearer":
                    names = sorted((n for n in dict.fromkeys(self.token_requests()) if n),  # likely ones first
                                   key=lambda n: not re.search(r"token|auth|login|sign.?in", n, re.I))
                    if a.token_from and a.token_from not in names:
                        names.append(a.token_from)
                    options = {"": "I fill it in (a {{variable}} or pasted)",
                               **{n: f"Send '{n}' first and use its token" for n in names}}
                    ui.select(options, value=a.token_from or "", label="Get the token from",
                              with_input=True, new_value_mode="add-unique",
                              on_change=lambda e: (self._set("token_from", e.value or ""), self.render())) \
                        .props("dense outlined").classes("w-full") \
                        .tooltip("Like Postman's 'get token' request + script: pick the request that returns the "
                                 "token. It's sent for you, and again when the token runs out.")
                    if a.token_from:
                        ui.label(f"The app sends '{a.token_from}' first and uses the token from its response. "
                                 "Nothing to paste.").classes("text-grey-7 text-sm")
                        self._field("token_field", "Token field (optional)",
                                    hint="Where the token is in that response, e.g. access_token or data.token. "
                                         "Blank: found for you.")
                        ui.button("Forget cached tokens", icon="refresh",
                                  on_click=lambda: (engine.clear_token_cache(), ui.notify("Token cache cleared"))) \
                            .props("flat dense no-caps")
                    else:
                        self._field("token", "Token", secret=True, hint="e.g. {{token}}, set in your environment")
                elif a.type == "basic":
                    self._field("username", "Username")
                    self._field("password", "Password", secret=True)
                elif a.type == "apikey":
                    self._field("key_name", "Key name", hint="e.g. X-API-Key")
                    self._field("key_value", "Key value", secret=True)
                    ui.select({"header": "Header", "query": "Query parameter"}, value=a.key_in, label="Send in",
                              on_change=lambda e: self._set("key_in", e.value)).props("dense outlined")
                elif a.type == "oauth1":
                    ui.label("Two-legged OAuth 1.0. Schoology: HMAC-SHA1 (or PLAINTEXT). "
                             "Some older OneRoster 1.1 servers: HMAC-SHA256.").classes("text-grey-7 text-sm")
                    self._field("consumer_key", "Consumer key", hint="e.g. {{schoology_consumer_key}}")
                    self._field("consumer_secret", "Consumer secret", secret=True)
                    ui.select(OAUTH1_SIGNATURES, value=a.signature_method or "HMAC-SHA1", label="Signature method",
                              on_change=lambda e: self._set("signature_method", e.value)).props("dense outlined")
                    with ui.expansion("Advanced (rarely needed)").classes("w-full text-sm"):
                        self._field("access_token", "Access token (three-legged only)")
                        self._field("token_secret", "Token secret", secret=True)
                        self._field("realm", "Realm")
                elif a.type == "oauth2":
                    ui.label("Client-credentials grant. The token is fetched automatically, cached, and "
                             "refreshed when it expires.").classes("text-grey-7 text-sm")
                    self._field("token_url", "Token URL", hint="e.g. {{token_url}}")
                    self._field("client_id", "Client ID")
                    self._field("client_secret", "Client secret", secret=True)
                    self._field("scope", "Scope (optional)")
                    ui.select({"basic": "Send as Basic auth header (most servers)",
                               "body": "Send client id/secret in the request body"},
                              value=a.client_auth or "basic", label="Client authentication",
                              on_change=lambda e: self._set("client_auth", e.value)).props("dense outlined")
                    ui.button("Forget cached tokens", icon="refresh",
                              on_click=lambda: (engine.clear_token_cache(), ui.notify("Token cache cleared"))) \
                        .props("flat dense no-caps")


class StreamBubble:
    """A chat answer that grows on screen while the model writes it.

    push() is called from the worker thread with each new piece; a UI timer copies the text to the screen.
    Text that looks like a tool call ({...}) or hidden reasoning (<think>) is not shown.
    """

    def __init__(self, page: "ClientPage"):
        self.page = page
        self.parts: list[str] = []
        self.shown = ""
        with page.chat_log:
            self.column = ui.column().classes("w-full gap-1 items-start")
        with self.column:
            with ui.element("div").classes("rc-bot-msg"):
                self.md = ui.markdown("")
            self.timer = ui.timer(0.15, self.update)
        self.column.set_visibility(False)

    def push(self, text: str) -> None:  # worker thread: only appends
        self.parts.append(text)

    def visible_text(self) -> str:
        text = "".join(self.parts)
        text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
        if "<think>" in text:
            text = text[:text.index("<think>")]
        text = text.strip()
        return "" if text.startswith(("{", "[", "```json", "<tool")) else text

    def update(self) -> None:
        text = self.visible_text()
        if text and text != self.shown:
            self.shown = text
            self.md.set_content(text)
            self.column.set_visibility(True)
            self.page.chat_status_label.text = "Writing..."
            self.page.chat_scroll.scroll_to(percent=1.0)

    def finish(self, answer: str, sources: list[dict] | None) -> None:
        self.timer.cancel()
        self.md.set_content(answer or "_(no answer)_")
        self.column.set_visibility(True)
        if sources:
            with self.column:
                self.page.source_chips(sources)

    def remove(self) -> None:
        self.timer.cancel()
        self.column.delete()


# the Tools menu (top right): tab name, menu label, icon
TOOLS = [
    ("Assistant", "AI Assistant", "forum"),
    ("Collection Tester", "Collection Tester", "fact_check"),
    ("Collection Cleaner", "Collection Cleaner", "cleaning_services"),
    ("Database", "Database", "storage"),
    ("AI & Help", "AI setup & Help", "smart_toy"),
]


# ======================================================================= the page ======
class ClientPage:
    def __init__(self):
        state = load_ui_state()
        self.env_id: str | None = state.get("environment") if WS.environment_by_id(state.get("environment")) else None
        self.expanded: set[str] = set(state.get("expanded", []))
        self.filter = ""
        self.current = Request(name="New request")
        self.current_cid: str | None = None
        self.dirty = False
        self._loading = False
        self.last_result: engine.Result | None = None
        self.show_personal = WS.settings.show_personal_data  # personal fields in responses shown right now
        self.last_resolved: engine.ResolvedRequest | None = None
        # each request's own last response, while the app is open (never written to disk); newest last
        self.responses: dict[str, tuple] = {}
        self.found_404: dict[str, tuple] = {}  # per request, after a 404: (what was found, the connection's id)
        # runner state
        self.run_rows: list[dict] = []
        self.run_columns: list[str] = []
        self.run_file = ""
        self.run_results: list[runner.StepResult] = []
        self.run_cancel: threading.Event | None = None
        self.running = False
        self._shown_results = -1
        # collection tester / cleaner state
        self.test_results: list[tester.TestResult] = []
        self.test_findings: list[tester.Finding] = []
        self.test_cancel: threading.Event | None = None
        self.testing = False
        self._test_total = 0
        self._shown_tests = -1
        self.clean_fixes: list[cleaner.Fix] = []
        self.clean_checks: list = []
        self.env_edit: Environment | None = None
        self.env_health: dict[str, support.HealthResult] = {}  # environment id -> last connection test
        self.last_meta: tuple[str, str, str] = ("", "", "")  # (request title, environment, auth type) of last send
        self.update_status: updater.UpdateStatus | None = None
        self.rerun_entry: dict | None = None  # the Recent entry that was loaded last
        case = state.get("case") if isinstance(state.get("case"), dict) else {}
        self.case_no: str = case.get("no", "")  # the support case being worked on ("" = quick request)
        self.case_chosen = bool(case)  # False: ask "which case?" when the page opens
        # environments this person chose to hide from the case list (this computer only; nothing hidden by default)
        self.hidden_envs: set[str] = set(state.get("hidden_environments") or [])
        self._ready = False  # ignore change events fired while the page is still being built

        self.build()
        self._ready = True
        ui.timer(0.3, self.push_var_info, once=True)
        if not self.case_chosen:
            ui.timer(0.5, self.open_case_dialog, once=True)  # first colouring of {{variables}} once the browser is connected

    # ------------------------------------------------------------------ helpers
    def env(self) -> Environment | None:
        return WS.environment_by_id(self.env_id)

    def collection(self) -> Collection | None:
        return WS.collection_by_id(self.current_cid)

    def mark_dirty(self) -> None:
        if self._loading:
            return
        self.dirty = True
        self.dirty_badge.set_visibility(True)
        self.update_var_warning()

    async def prompt(self, title: str, label: str, value: str = "") -> str | None:
        with self.dialog_host, ui.dialog() as d, ui.card().classes("min-w-[400px]"):
            ui.label(title).classes("text-lg font-medium")
            inp = ui.input(label, value=value).props("autofocus outlined dense").classes("w-full")
            inp.on("keydown.enter", lambda: d.submit(inp.value))
            with ui.row().classes("w-full justify-end"):
                ui.button("Cancel", on_click=lambda: d.submit(None)).props("flat no-caps")
                ui.button("OK", on_click=lambda: d.submit(inp.value)).props("no-caps")
        result = await d
        d.delete()
        return result.strip() if isinstance(result, str) and result.strip() else None

    async def confirm(self, title: str, message: str, ok: str = "OK", color: str = "primary") -> bool:
        with self.dialog_host, ui.dialog() as d, ui.card().classes("max-w-xl"):
            ui.label(title).classes("text-lg font-medium")
            ui.markdown(message)
            with ui.row().classes("w-full justify-end"):
                ui.button("Cancel", on_click=lambda: d.submit(False)).props("flat no-caps")
                ui.button(ok, on_click=lambda: d.submit(True)).props(f"no-caps color={color}")
        result = await d
        d.delete()
        return bool(result)

    def show_text(self, title: str, text: str, language: str | None = None) -> None:
        with self.dialog_host, ui.dialog() as d, ui.card().classes("w-[900px] max-w-full"):
            with ui.row().classes("w-full items-center"):
                ui.label(title).classes("text-lg font-medium")
                ui.space()
                ui.button(icon="content_copy", on_click=lambda: (ui.clipboard.write(text), ui.notify("Copied"))) \
                    .props("flat round").tooltip("Copy")
                ui.button(icon="close", on_click=d.close).props("flat round")
            cm = ui.codemirror(text, language=language, line_wrapping=True, theme=self.cm_theme()) \
                .classes("w-full").style("height: 60vh")
            cm.disable()
        d.on("hide", d.delete)
        d.open()

    # =================================================================== layout
    def build(self) -> None:
        ui.colors(primary="#1f6feb")
        # Light / dark theme: Quasar puts "body--dark" on <body> in dark mode; our own colours follow it.
        self.dark = ui.dark_mode(value=bool(load_ui_state().get("dark", False)))
        # The app has its own dark mode: stop the Dark Reader browser extension from re-colouring it
        ui.add_head_html('<meta name="darkreader-lock">')
        ui.add_css("""
            /* Light = pure white surfaces, dark = pure black surfaces (high contrast both ways). */
            :root { color-scheme: light; --rc-bg: #ffffff; --rc-fg: #000000; --rc-panel: #ffffff;
                    --rc-side: #ffffff; --rc-active: #e8f0fe; --rc-border: rgba(0,0,0,.18); --rc-code: #ffffff; }
            :root:has(body.body--dark) { color-scheme: dark; --rc-bg: #000000; --rc-fg: #ffffff;
                    --rc-panel: #000000; --rc-side: #000000; --rc-active: #1f3a5f; --rc-border: rgba(255,255,255,.22);
                    --rc-code: #000000; }
            body.body--dark { --q-dark: #000000; --q-dark-page: #000000; }
            /* Logo: dark S in light mode, white S in dark mode */
            .rc-logo { width: 30px; height: 30px; }
            .rc-logo-dark, body.body--dark .rc-logo-light { display: none; }
            body.body--dark .rc-logo-dark { display: inline-block; }
            body { background: var(--rc-bg) !important; color: var(--rc-fg); }
            .q-card, .q-menu, .q-dialog .q-card, .q-table__container, .q-uploader, .q-expansion-item,
            .q-tab-panels, .q-tab-panel, .q-list, .q-item, .q-stepper, .q-date, .q-time, .q-tooltip--style {
                background-color: var(--rc-panel); color: var(--rc-fg); }
            .q-card--bordered, .q-uploader, .q-table__container { border-color: var(--rc-border) !important; }
            .q-menu, .q-dialog .q-card { border: 1px solid var(--rc-border); }
            .q-field--outlined .q-field__control { background: var(--rc-panel); }
            .body--dark .q-field--outlined .q-field__control:before { border-color: rgba(255,255,255,.35); }
            .q-field__native, .q-field__input, .q-select__dropdown-icon { color: var(--rc-fg) !important; }
            .cm-editor, .cm-gutters, .cm-scroller { background-color: var(--rc-code) !important; }
            .body--dark .cm-gutters { border-right: 1px solid var(--rc-border) !important; }
            .body--dark .cm-activeLine, .body--dark .cm-activeLineGutter { background-color: #111111 !important; }
            .nicegui-code, .nicegui-code pre, .nicegui-code .codehilite { background: var(--rc-code) !important;
                color: var(--rc-fg); border: 1px solid var(--rc-border); }
            .q-uploader__header { background: var(--q-primary); }
            .nicegui-markdown code { word-break: break-all; }
            .q-chip--outline { background: transparent !important; }
            .body--dark .q-badge--outline { background: transparent; }
            .app-header { background: var(--rc-panel) !important; color: var(--rc-fg) !important;
                          border-bottom: 1px solid var(--rc-border); }
            .app-drawer { background: var(--rc-side) !important; }
            .body--dark .text-grey-7 { color: #9da7b3 !important; }
            .body--dark .text-grey-8 { color: #b4bdc7 !important; }
            .body--dark .border, .body--dark .border-b { border-color: var(--rc-border) !important; }
            .nicegui-content { padding: 12px 16px; }
            .cm-editor { height: 100%; font-size: 13px; }
            .req-item { min-height: 28px !important; padding: 0 8px !important; border-radius: 6px; }
            .req-item.active { background: var(--rc-active); }
            .q-expansion-item__container > .q-item { min-height: 32px; padding: 0 4px; }
            .q-drawer .q-scrollarea__container { overflow-x: hidden !important; }
            .q-drawer .q-scrollarea__content { width: 100%; }
            .rc-user-msg { background: var(--q-primary); color: #fff; border-radius: 14px 14px 4px 14px;
                           padding: 8px 12px; max-width: 80%; white-space: pre-wrap; }
            .rc-bot-msg { background: var(--rc-panel); border: 1px solid var(--rc-border); max-width: 92%;
                          border-radius: 14px 14px 14px 4px; padding: 4px 14px; }
            .rc-bot-msg pre { white-space: pre-wrap; }
            /* Guide: "Show me where" puts a red box around a control for a few seconds */
            @keyframes rc-spot { 0%, 100% { box-shadow: 0 0 0 3px #e11d48, 0 0 0 5px rgba(225,29,72,.25); }
                                 50% { box-shadow: 0 0 0 3px #e11d48, 0 0 0 12px rgba(225,29,72,.25); } }
            body .rc-spot.rc-spot { box-shadow: 0 0 0 3px #e11d48, 0 0 0 5px rgba(225,29,72,.25) !important;
                                    border-radius: 6px; animation: rc-spot 1s ease-in-out 6; }
            .q-item.rc-guide-on { background-color: var(--rc-active); font-weight: 600; }
            .rc-guide-body table { border-collapse: collapse; width: 100%; }
            .rc-guide-body th, .rc-guide-body td { text-align: left; vertical-align: top; padding: 6px 10px;
                                                   border-bottom: 1px solid var(--rc-border); }
            .rc-guide-body li { margin: 4px 0; }
        """)
        self.dialog_host = ui.element("div")
        # {{variable}} highlighting + click-to-edit popover (anchored where the variable was clicked)
        ui.add_body_html(VAR_HIGHLIGHT_HTML)
        # A plain fixed-position card (q-menu can't be anchored to an arbitrary point when opened from code).
        # The browser script closes it on Escape / click outside by emitting "rc_var_close".
        self.var_pop = ui.card().classes("rc-var-pop p-0 shadow-lg") \
            .style("position: fixed; z-index: 6000; left: 0; top: 0").props("bordered")
        self.var_pop.set_visibility(False)
        with self.var_pop:
            self.var_menu_body = ui.column().classes("p-3 gap-2 w-[420px]")
        ui.on("rc_var_click", self.on_var_click)
        ui.on("rc_var_close", self.close_var_editor)

        with ui.header(elevated=False).classes("app-header items-center px-3 py-1 gap-2"):
            ui.button(icon="menu", on_click=lambda: self.drawer.toggle()).props("flat round dense")
            ui.element("img").props(f'src="{LOGO_URL}/logo-light.png" alt=""').classes("rc-logo rc-logo-light")
            ui.element("img").props(f'src="{LOGO_URL}/logo-dark.png" alt=""').classes("rc-logo rc-logo-dark")
            with ui.column().classes("gap-0"):
                ui.label(APP_NAME).classes("text-lg font-semibold leading-tight")
                with ui.row().classes("gap-2 items-center no-wrap"):
                    ui.label(APP_BYLINE).classes("text-xs text-grey-7")
                    ui.label(self.version_text()).classes("text-xs text-grey-7") \
                        .tooltip("The app's version, and when this copy last got new code (Update available, "
                                 "GitHub Desktop or git pull)")
            ui.space()
            self.case_btn = ui.button(on_click=self.open_case_dialog).props("outline dense no-caps") \
                .classes("g-case") \
                .tooltip("Start or switch case, or skip it (quick request)")
            self.update_case_button()
            ui.label("Environment").classes("text-sm text-grey-7")
            self.env_select = ui.select({}, value=None, with_input=True, clearable=True,
                                        on_change=self.on_env_change) \
                .props('dense outlined options-dense placeholder="No environment"').classes("w-80")
            self.refresh_env_options()
            with ui.button("Tools", icon="handyman").props("flat dense no-caps icon-right=arrow_drop_down") \
                    .classes("g-tools"):
                with ui.menu():
                    for name, label, icon in TOOLS:
                        with ui.menu_item(on_click=lambda n=name: self.tabs.set_value(n)):
                            with ui.row().classes("items-center gap-3 no-wrap"):
                                ui.icon(icon, size="sm", color="primary")
                                ui.label(label)
            self.update_btn = ui.button("Update available", icon="system_update",
                                        on_click=lambda: self.show_update_dialog(self.update_status)) \
                .props("flat dense no-caps color=positive").tooltip("A newer version of the app is on GitHub")
            self.update_btn.set_visibility(False)
            self.theme_btn = ui.button(on_click=self.toggle_dark).props("flat round dense")
            with self.theme_btn:
                self.theme_tip = ui.tooltip("")
            self.update_theme_button()
            ui.button(icon="settings", on_click=self.open_settings).props("flat round dense").classes("g-settings") \
                .tooltip("Settings")
            ui.button(icon="help_outline", on_click=lambda: self.open_guide()) \
                .props("flat round dense").tooltip("Guide: how to use the app, step by step")
            ui.button(icon="power_settings_new", on_click=self.quit_app).props("flat round dense color=red") \
                .tooltip("Quit the app (closes the background server)")

        with ui.left_drawer(value=True, bordered=True).props("width=330").classes("app-drawer p-2") as self.drawer:
            with ui.row().classes("w-full items-center no-wrap g-tree"):
                ui.label("Collections").classes("text-base font-semibold")
                self.help_button("collections")
                ui.space()
                ui.button(icon="note_add", on_click=self.new_collection).props("flat round dense") \
                    .tooltip("New collection")
                ui.button(icon="upload_file", on_click=self.open_import).props("flat round dense") \
                    .tooltip("Import Postman / exported file")
                # sharing through GitHub from inside the app: off unless "team_sharing": true in settings.json
                self.team_enabled = bool(WS.settings.team_sharing) and team.repo() is not None
                self.team_status, self.team_seen, self.team_busy = None, -1, False
                with ui.button(icon="groups", on_click=self.open_team).props("flat round dense") as team_btn:
                    self.team_badge = ui.badge("", color="primary").props("floating rounded")
                    self.team_tip = ui.tooltip("Team: share request changes through GitHub")
                self.team_badge.set_visibility(False)
                team_btn.set_visibility(self.team_enabled)
                ui.button(icon="refresh", on_click=self.reload_all).props("flat round dense") \
                    .tooltip("Reload from disk")
            ui.input(placeholder="Search requests…", on_change=self.on_filter) \
                .props("dense outlined clearable").classes("w-full mb-1")
            with ui.scroll_area().classes("w-full flex-grow").style("height: calc(100vh - 150px)"):
                self.render_tree()

        with ui.tabs(on_change=self.on_tab_change).classes("w-full").props("align=left no-caps") as self.tabs:
            ui.tab("Request", icon="send")
            ui.tab("Bulk Runner", icon="playlist_play")
            ui.tab("Environments", icon="tune")
            # the tools (top right menu) show a tab only while they are open
            self.tool_tabs = {name: ui.tab(name, label=label, icon=icon) for name, label, icon in TOOLS}
        for tab in self.tool_tabs.values():
            tab.set_visibility(False)
        with ui.tab_panels(self.tabs, value="Request").classes("w-full bg-transparent") \
                .props("keep-alive animated=false"):
            with ui.tab_panel("Request").classes("p-0 pt-2"):
                self.build_request_panel()
            with ui.tab_panel("Bulk Runner").classes("p-0 pt-2"):
                self.build_runner_panel()
            with ui.tab_panel("Environments").classes("p-0 pt-2"):
                self.build_env_panel()
            with ui.tab_panel("Database").classes("p-0 pt-2"):
                self.build_db_panel()
            with ui.tab_panel("Assistant").classes("p-0 pt-2"):
                self.build_assistant_panel()
            with ui.tab_panel("AI & Help").classes("p-0 pt-2"):
                self.build_ai_panel()
            with ui.tab_panel("Collection Tester").classes("p-0 pt-2"):
                self.build_tester_panel()
            with ui.tab_panel("Collection Cleaner").classes("p-0 pt-2"):
                self.build_cleaner_panel()

        ui.timer(0.5, self.poll_runner)
        ui.timer(2, self.say_cleaned)  # keys the app took out of the shared files, on start and on any reload
        if self.team_enabled:
            ui.timer(2, self.team_tick)  # your own edits: local and quick
            ui.timer(600, lambda: self.refresh_team(fetch=True))  # teammates' changes: every 10 minutes
            ui.timer(3, lambda: self.refresh_team(fetch=True), once=True)
        if time.time() - float(load_ui_state().get("update_checked", 0)) > 12 * 3600:
            ui.timer(4, lambda: self.check_updates(quiet=True), once=True)  # quietly, at most twice a day
        if WS.store.load_errors:
            ui.notify("Some files could not be loaded: " + "; ".join(WS.store.load_errors), type="warning",
                      multi_line=True, timeout=10000)
        self.load_request(self.current, None)

    # ================================================================== tools menu
    # ====================================================================== guide
    def help_button(self, topic_id: str, label: bool = False) -> ui.button:
        """A small ? that opens the Guide at one topic (the text is in guide.py). One sits beside every area."""
        t = guide.topic(topic_id)
        btn = ui.button(f"Guide: {t.title}" if label else "", icon="help_outline",
                        on_click=lambda: self.open_guide(topic_id))
        btn.props("flat dense no-caps size=sm color=grey-7" + ("" if label else " round"))
        btn.tooltip(t.summary if label else f"{t.title}: {t.summary}")
        return btn

    def open_guide(self, topic_id: str = "start") -> None:
        """The Guide window: topics on the left, steps on the right, and 'Show me where'."""
        state = {"id": guide.topic(topic_id).id, "words": ""}

        def go(tid: str) -> None:
            state["id"] = tid
            topics.refresh()
            body.refresh()

        def search(words: str) -> None:
            state["words"] = words
            found = guide.find(words)
            if found and state["id"] not in [t.id for t in found]:
                state["id"] = found[0].id
            topics.refresh()
            body.refresh()

        with self.dialog_host, ui.dialog() as d, \
                ui.card().classes("p-0 gap-0").style("width: 980px; max-width: 96vw"):
            with ui.row().classes("w-full items-center no-wrap gap-2 px-4 py-2"):
                ui.icon("help_outline", color="primary", size="sm")
                ui.label("Guide").classes("text-lg font-medium")
                ui.space()
                ui.input(placeholder="Search the guide…", on_change=lambda e: search(e.value or "")) \
                    .props("dense outlined clearable").classes("w-64")
                ui.button(icon="close", on_click=d.close).props("flat round dense")
            ui.separator()
            with ui.row().classes("w-full no-wrap gap-0 items-stretch").style("height: 68vh"):
                with ui.scroll_area().classes("h-full shrink-0").style("width: 270px"):
                    @ui.refreshable
                    def topics() -> None:
                        found = guide.find(state["words"])
                        if not found:
                            ui.label("Nothing matches. Try another word.").classes("text-sm text-grey-7 p-3")
                        with ui.list().props("dense").classes("w-full"):
                            for t in found:
                                with ui.item(on_click=lambda tid=t.id: go(tid)) \
                                        .classes("rc-guide-on" if t.id == state["id"] else ""):
                                    with ui.item_section().props("avatar"):
                                        ui.icon(t.icon, color="primary")
                                    with ui.item_section():
                                        ui.item_label(t.title)
                    topics()
                ui.separator().props("vertical")
                with ui.scroll_area().classes("h-full flex-grow"):
                    @ui.refreshable
                    def body() -> None:
                        t = guide.topic(state["id"])
                        with ui.column().classes("w-full gap-2 p-4 rc-guide-body"):
                            with ui.row().classes("items-center gap-2 no-wrap"):
                                ui.icon(t.icon, color="primary", size="md")
                                ui.label(t.title).classes("text-xl font-semibold")
                            ui.label(t.summary).classes("text-base")
                            with ui.row().classes("items-center gap-2 w-full"):
                                ui.icon("place", color="grey-7", size="xs")
                                ui.label(t.where).classes("text-sm text-grey-7")
                                if t.tab or t.spot:
                                    ui.button("Show me where", icon="my_location",
                                              on_click=lambda: self.show_spot(t, d)) \
                                        .props("outline dense no-caps")
                            ui.markdown(guide.markdown(t)).classes("w-full")
                            if t.see:
                                with ui.row().classes("items-center gap-1"):
                                    ui.label("See also:").classes("text-sm text-grey-7")
                                    for tid in t.see:
                                        ui.button(guide.topic(tid).title, on_click=lambda tid=tid: go(tid)) \
                                            .props("flat dense no-caps")
                    body()
        d.open()

    def show_spot(self, t: guide.Topic, dialog) -> None:
        """Close the Guide, open the topic's tab and put a red box around its control for a few seconds."""
        dialog.close()
        if t.tab:
            self.tabs.set_value(t.tab)
        if t.spot:
            ui.run_javascript(
                "setTimeout(() => document.querySelectorAll(%s).forEach(e => {"
                " if (!e.getClientRects().length) return;"
                " e.scrollIntoView({block: 'nearest'}); e.classList.add('rc-spot');"
                " setTimeout(() => e.classList.remove('rc-spot'), 6000); }), 400)" % json.dumps("." + t.spot))

    def version_text(self) -> str:
        when = updater.last_updated()
        stamp = time.strftime("%b %d, %Y %I:%M %p", time.localtime(when)).replace(" 0", " ") if when else ""
        return f"v{__version__}" + (f" · updated {stamp}" if stamp else "")

    def on_tab_change(self, e) -> None:
        for name, tab in self.tool_tabs.items():
            tab.set_visibility(name == e.value)

    # ------------------------------------------------------------ collection tester
    def build_tester_panel(self) -> None:
        ui.markdown("Checks a collection's request files, then sends its **GET requests** with the environment "
                    "picked at the top, signing in the same way the Request tab does. Requests that can change "
                    "data (POST, PUT, DELETE, or marked *Changes data!*) are never sent. Responses aren't kept.") \
            .classes("text-sm text-grey-8")
        self.help_button("tools", label=True)
        with ui.row().classes("w-full items-end gap-2"):
            self.test_collection = ui.select({c.id: c.name for c in WS.collections}, label="Collection",
                                             on_change=lambda: self.refresh_test_folders()) \
                .props("outlined dense").classes("w-72")
            self.test_folder = ui.select({"": "(whole collection)"}, value="", label="Folder") \
                .props("outlined dense").classes("w-72")
            ui.button("Check files", icon="rule", on_click=self.check_files).props("outline no-caps") \
                .tooltip("Look for problems in the request files without sending anything")
            self.test_btn = ui.button("Run test", icon="play_arrow", on_click=self.start_test) \
                .props("no-caps unelevated")
            self.test_stop = ui.button("Stop", icon="stop", on_click=self.stop_test) \
                .props("no-caps color=red outline")
            self.test_stop.set_visibility(False)
        with ui.row().classes("w-full items-center mt-2"):
            self.test_label = ui.label("").classes("text-sm")
            ui.space()
            self.test_only_problems = ui.switch("Show problems only", on_change=lambda: self.render_tests(True))
        self.test_progress = ui.linear_progress(value=0, show_value=False).classes("w-full")
        self.test_progress.set_visibility(False)
        self.test_table = ui.table(rows=[], columns=[
            {"name": "result", "label": "Result", "field": "result", "align": "left", "sortable": True},
            {"name": "request", "label": "Request (click to open it)", "field": "request", "align": "left",
             "sortable": True, "style": "max-width: 360px; white-space: normal"},
            {"name": "method", "label": "Method", "field": "method", "align": "left"},
            {"name": "status", "label": "Status", "field": "status", "align": "left", "sortable": True},
            {"name": "message", "label": "What happened", "field": "message", "align": "left",
             "style": "max-width: 560px; white-space: normal; word-break: break-word"},
        ], row_key="n", pagination=50).props("dense flat bordered").classes("w-full")
        self.test_table.add_slot("body-cell-result", """
            <q-td :props="props"><q-badge :label="props.value" :color="{Works: 'green', Check: 'orange',
                Broken: 'red', 'Not sent': 'grey'}[props.value] || 'grey'"/></q-td>
        """)
        self.test_table.on("rowClick", self.on_test_click)

    def refresh_test_folders(self) -> None:
        c = WS.collection_by_id(self.test_collection.value)
        opts = {"": "(whole collection)"}
        if c:
            opts.update({f.id: " / ".join(trail) for trail, f in c.folders()})
        self.test_folder.options = opts
        if self.test_folder.value not in opts:
            self.test_folder.value = ""
        self.test_folder.update()

    def _test_collection(self) -> Collection | None:
        c = WS.collection_by_id(self.test_collection.value)
        if c is None:
            ui.notify("Pick a collection first", type="warning")
        return c

    async def check_files(self) -> None:
        c = self._test_collection()
        if c is None:
            return
        if c.path is not None and c.path.is_dir():
            found = await run.io_bound(tester.check_path, c.path)
        else:
            found = tester.check_collection(c)
        self.test_findings, self.test_results, self._test_total = found, [], 0
        self.render_tests(True)
        if not found:
            ui.notify(f"No problems found in the files of {c.name}", type="positive")

    async def start_test(self) -> None:
        c = self._test_collection()
        if c is None or self.testing:
            return
        reqs = cleaner.requests_in(c, self.test_folder.value or None)
        if not reqs:
            ui.notify("No requests to test there", type="warning")
            return
        env = self.env()
        if env is None and not await self.confirm(
                "No environment picked",
                "Pick the environment at the top first: it has the server address and the keys. Without one, "
                "requests that need `{{variables}}` aren't sent.", "Test anyway"):
            return
        self.test_findings, self.test_results = [], []
        self._test_total, self.testing = len(reqs), True
        self.test_cancel = threading.Event()
        self.test_btn.set_visibility(False)
        self.test_stop.set_visibility(True)
        self.test_progress.set_visibility(True)
        try:
            await run.io_bound(tester.run_tests, c, reqs, env, WS.settings, self.test_results.append,
                               self.test_cancel)
        finally:
            self.testing = False
            self.test_btn.set_visibility(True)
            self.test_stop.set_visibility(False)
            self.test_progress.set_visibility(False)
            self.render_tests(True)
        ui.notify("Test finished: " + tester.summary(self.test_results), timeout=4000)

    def stop_test(self) -> None:
        if self.test_cancel:
            self.test_cancel.set()

    def render_tests(self, force: bool = False) -> None:
        n = len(self.test_results) + len(self.test_findings)
        if n == self._shown_tests and not force:
            return
        self._shown_tests = n
        rows = []
        for f in self.test_findings:
            rows.append({"result": "Broken" if f.level == "error" else "Check", "outcome": f.level,
                         "request": f.where, "method": "", "status": "", "message": f.message,
                         "id": f.request_id})
        rows += [r.as_row() for r in self.test_results]
        for i, row in enumerate(rows):
            row["n"] = i
        if self.test_only_problems.value:
            rows = [r for r in rows if r["outcome"] not in (tester.PASS, tester.SKIP)]
        self.test_table.rows = rows
        self.test_table.update()
        if self.test_findings:
            errors = sum(1 for f in self.test_findings if f.level == "error")
            self.test_label.text = (f"File check: {errors} to fix, {len(self.test_findings) - errors} to check")
        elif self._test_total:
            done = len(self.test_results)
            self.test_progress.value = done / self._test_total
            self.test_label.text = (f"{'Testing' if self.testing else 'Done'}: {done} of {self._test_total} · "
                                    + tester.summary(self.test_results))
        else:
            self.test_label.text = ""

    async def on_test_click(self, e) -> None:
        try:
            rid = e.args[1]["id"]
        except (IndexError, KeyError, TypeError):
            return
        c = WS.collection_by_id(self.test_collection.value)
        r = c.find_request(rid) if c and rid else None
        if r is not None:
            await self.open_request(c, r)

    # ------------------------------------------------------------ collection cleaner
    def build_cleaner_panel(self) -> None:
        ui.markdown("Finds ids and server addresses typed straight into request URLs, like `building/12345678`, "
                    "and swaps in a `{{variable}}`, like `building/{{school_id}}`, so the request works in every "
                    "district. Pick an environment at the top first: its values help name the variables.") \
            .classes("text-sm text-grey-8")
        self.help_button("tools", label=True)
        with ui.row().classes("w-full items-end gap-2"):
            self.clean_collection = ui.select({c.id: c.name for c in WS.collections}, label="Collection") \
                .props("outlined dense").classes("w-72")
            ui.button("Scan", icon="search", on_click=self.scan_collection).props("no-caps unelevated")
        self.clean_box = ui.column().classes("w-full gap-1 mt-2")

    def scan_collection(self) -> None:
        c = WS.collection_by_id(self.clean_collection.value)
        if c is None:
            ui.notify("Pick a collection first", type="warning")
            return
        env = self.env()
        self.clean_fixes = cleaner.find_fixes(c, env, WS.collections)
        self.clean_checks = []
        self.clean_box.clear()
        with self.clean_box:
            if not self.clean_fixes:
                with ui.row().classes("items-center gap-2"):
                    ui.icon("check_circle", color="green-7")
                    ui.label(f"Nothing to clean in {c.name}: no ids typed into the URLs.")
                return
            ui.label(f"Found {len(self.clean_fixes)}. Untick anything to leave as it is, and change a variable "
                     "name if you like, then click Apply.").classes("text-sm")
            with ui.row().classes("gap-1"):
                ui.button("Tick all", on_click=lambda: [cb.set_value(True) for cb in self.clean_checks]) \
                    .props("flat dense no-caps")
                ui.button("Untick all", on_click=lambda: [cb.set_value(False) for cb in self.clean_checks]) \
                    .props("flat dense no-caps")
            with ui.grid(columns="auto minmax(200px, 2fr) auto auto auto minmax(160px, 1fr)") \
                    .classes("w-full items-center gap-x-3 gap-y-1 text-sm"):
                for h in ("", "Request", "Where", "Now", "", "Use"):
                    ui.label(h).classes("font-semibold text-grey-7")
                for f in self.clean_fixes:
                    self.clean_checks.append(ui.checkbox(value=True).props("dense"))
                    ui.label(f.label).classes("break-words")
                    ui.label(f.what).classes("text-grey-7")
                    ui.label(f.value).classes("font-mono break-all")
                    ui.icon("arrow_forward", size="xs", color="grey-6")
                    ui.input(value=f.var, on_change=lambda e, f=f: setattr(f, "var", e.value)) \
                        .props('dense outlined prefix="{{" suffix="}}"').classes("w-full")
            self.clean_add_env = None
            if env is not None:
                self.clean_add_env = ui.switch(f"Also put the old values into the environment \"{env.name}\" "
                                               "(only names it doesn't have yet)", value=True).classes("mt-2")
            ui.label("If two requests had different ids and now use the same variable, both use the one in your "
                     "environment.").classes("text-xs text-grey-7")
            with ui.row().classes("w-full justify-end"):
                ui.button("Apply", icon="cleaning_services", on_click=self.apply_clean).props("no-caps unelevated")

    async def apply_clean(self) -> None:
        c = WS.collection_by_id(self.clean_collection.value)
        chosen = [f for f, cb in zip(self.clean_fixes, self.clean_checks) if cb.value]
        if c is None or not chosen:
            ui.notify("Nothing ticked", type="warning")
            return
        if self.dirty and self.current_cid == c.id and any(f.request_id == self.current.id for f in chosen):
            ui.notify(f"Save or discard your changes to {self.current.name} first", type="warning")
            return
        count = len({f.request_id for f in chosen})
        if not await self.confirm(f"Change {count} request{'s' if count != 1 else ''}?",
                                  "The request files in this collection change on this computer. Share them the "
                                  "usual way (commit and push in GitHub Desktop).", "Apply"):
            return
        changed = cleaner.apply_fixes(c, chosen)
        WS.save_collection(c)
        env, added = self.env(), []
        if env is not None and self.clean_add_env is not None and self.clean_add_env.value:
            have = {kv.key for kv in env.variables}
            for f in chosen:
                var = cleaner.clean_var(f.var)
                if f.kind != "host" and var and var not in have:
                    kv = KV(key=var, value=f.value)
                    env.variables.append(kv)
                    if self.env_edit is not None and self.env_edit.id == env.id:
                        self.env_edit.variables.append(copy.copy(kv))  # keep it when the open editor saves
                    have.add(var)
                    added.append(var)
            if added:
                WS.save_environment(env)
                self.render_env_list.refresh()
        self.render_tree.refresh()
        self.refresh_request_options()
        r = c.find_request(self.current.id) if self.current_cid == c.id else None
        if r is not None and not self.dirty:
            self.load_request(r.clone(), c.id)
        self.update_var_warning()
        ui.notify(f"Changed {len(changed)} request(s)"
                  + (f". Added to {env.name}: {', '.join(added)}" if added else ""), type="positive",
                  multi_line=True, timeout=5000)
        self.scan_collection()

    # ================================================================== theme
    def cm_theme(self) -> str:
        return "vscodeDark" if self.dark.value else "basicLight"

    def update_theme_button(self) -> None:
        self.theme_btn.props(f'icon={"light_mode" if self.dark.value else "dark_mode"}')
        self.theme_tip.text = "Switch to light mode" if self.dark.value else "Switch to dark mode"

    def toggle_dark(self) -> None:
        self.dark.value = not self.dark.value
        save_ui_state(dark=self.dark.value)
        self.update_theme_button()
        for el in list(ui.context.client.elements.values()):
            if isinstance(el, ui.codemirror):
                el.theme = self.cm_theme()

    # ===================================================================== cases
    def update_case_button(self) -> None:
        if self.case_no:
            self.case_btn.set_text(f"Case {self.case_no}")
            self.case_btn.props("icon=work color=primary")
        else:
            self.case_btn.set_text("Quick request")
            self.case_btn.props("icon=bolt color=grey-8")

    def set_case(self, case_no: str) -> None:
        self.case_no, self.case_chosen = case_no, True
        save_ui_state(case={"no": case_no})
        self.update_case_button()

    def district_options(self, show_hidden: bool = False) -> dict[str, str]:
        """Environments for the case window: your own first, the example ones last; minus any you hid."""
        return {e.id: e.name for e in sorted(WS.environments, key=cases.is_template)
                if show_hidden or e.id not in self.hidden_envs}

    def set_env_hidden(self, env_id: str, hidden: bool) -> None:
        (self.hidden_envs.add if hidden else self.hidden_envs.discard)(env_id)
        save_ui_state(hidden_environments=sorted(self.hidden_envs))

    async def open_case_dialog(self) -> None:
        """Which case, and which district connection (environment)? Or a quick request with no case."""
        options = self.district_options()
        pick = {"case": self.case_no, "env": self.env_id if self.env_id in options else None}
        with self.dialog_host, ui.dialog().props("persistent") as d, ui.card().classes("w-[600px] max-w-full"):
            with ui.row().classes("w-full items-center no-wrap"):
                ui.label("Which case are you working on?").classes("text-lg font-medium")
                self.help_button("start")
                ui.space()
                ui.button("Skip: quick request", icon="bolt", on_click=lambda: d.submit("quick")) \
                    .props("outline no-caps color=primary").tooltip("No case #: nothing gets a case label")
            ui.markdown("**Working a case?** Type the case # and pick the district's connection, then "
                        "**Start case**.  \n"
                        "**Just a quick lookup?** Click **Skip: quick request**. You can start a case later "
                        "with the button at the top.").classes("text-sm text-grey-8")
            case_in = ui.input("Case #", value=pick["case"], on_change=lambda e: pick.update(case=e.value)) \
                .props("outlined dense autofocus").classes("w-full")
            env_sel = ui.select(options, value=pick["env"], with_input=True,
                                label="District · connection (e.g. Springfield USD · OneRoster)",
                                on_change=lambda e: pick.update(env=e.value)) \
                .props("outlined dense options-dense").classes("w-full")
            view = {"all": False}

            def refresh_list() -> None:
                env_sel.options = self.district_options(view["all"])
                if env_sel.value not in env_sel.options:
                    env_sel.value = None
                env_sel.update()
                hidden_row.refresh()

            def hide_picked() -> None:
                if not pick["env"]:
                    ui.notify("Pick the one to hide first", type="warning")
                    return
                self.set_env_hidden(pick["env"], True)
                ui.notify("Hidden from your case list. 'Show hidden' brings it back.", timeout=4000)
                refresh_list()

            @ui.refreshable
            def hidden_row() -> None:
                hidden = [e for e in WS.environments if e.id in self.hidden_envs]
                with ui.row().classes("w-full items-center gap-2"):
                    ui.label("Each district has its own address and keys for each system (Schoology, its SIS). "
                             "Kept only on this computer.").classes("text-xs text-grey-7 flex-grow")
                    ui.button("Hide this one", icon="visibility_off", on_click=hide_picked) \
                        .props("flat dense no-caps size=sm color=grey-8") \
                        .tooltip("Hide it from your case list (only on this computer). Nothing is deleted.")
                    if hidden:
                        ui.switch(f"Show hidden ({len(hidden)})", value=view["all"],
                                  on_change=lambda e: (view.update(all=e.value), refresh_list())) \
                            .props("dense size=sm").classes("text-xs")
                        if view["all"]:
                            for e in hidden:
                                ui.button(f"Unhide {e.name}", icon="visibility",
                                          on_click=lambda _, i=e.id: (self.set_env_hidden(i, False), refresh_list())) \
                                    .props("flat dense no-caps size=sm")

            hidden_row()

            async def add(same_connection: bool) -> None:
                source = WS.environment_by_id(pick["env"]) if same_connection else None
                if same_connection and source is None:
                    ui.notify("Pick the district connection first", type="warning")
                    return
                env = await self.new_district_dialog(source)
                if env is not None:
                    env_sel.options = self.district_options(view["all"])
                    env_sel.value = env.id
                    env_sel.update()

            with ui.row().classes("gap-2"):
                ui.button("Add a district connection", icon="add", on_click=lambda: add(False)) \
                    .props("flat dense no-caps").tooltip("A new district, or a new system (SIS) for a district")
                ui.button("Another set of keys", icon="key", on_click=lambda: add(True)) \
                    .props("flat dense no-caps").tooltip("Same district and system, different keys (e.g. admin keys)")

            def start() -> None:
                if not cases.clean_case(case_in.value):
                    ui.notify("Type the case #, or click Skip: quick request (top right)", type="warning")
                elif not pick["env"]:
                    ui.notify("Pick the district connection, or add it", type="warning")
                else:
                    d.submit("case")

            case_in.on("keydown.enter", start)
            with ui.row().classes("w-full items-center"):
                ui.space()
                if self.case_chosen:
                    ui.button("Cancel", on_click=lambda: d.submit(None)).props("flat no-caps")
                ui.button("Start case", icon="play_arrow", on_click=start).props("no-caps unelevated")
        choice = await d
        d.delete()
        if choice == "quick":
            self.set_case("")
        elif choice == "case":
            self.set_case(cases.clean_case(pick["case"]))
            self.env_select.set_value(pick["env"])

    async def new_district_dialog(self, source: Environment | None = None) -> Environment | None:
        """A district connection for one collection (OneRoster, eSchoolPLUS, PS SIS...): every {{variable}} that
        collection's requests use, so they're ready to send. Or another set of keys for an existing one.
        Keys are saved locked; anything left blank can be filled in later."""
        if not WS.collections:
            ui.notify("There are no collections yet.", type="warning")
            return None
        kinds = {c.id: c.name for c in WS.collections}
        guess = next((c.id for c in WS.collections if source and c.name == cases.system_of(source.name)), None)
        state = {"cid": guess or (self.current_cid if self.current_cid in kinds else next(iter(kinds))),
                 "values": {}}
        state["sign_in"] = cases.sign_in_of(source.auth) if source else             cases.default_sign_in(WS.collection_by_id(state["cid"]))
        with self.dialog_host, ui.dialog() as d, ui.card().classes("w-[640px] max-w-full max-h-[90vh]"):
            if source:
                ui.label("Another set of keys").classes("text-lg font-medium")
                ui.label(f"For {source.name}. Its values are copied; type the other keys.").classes("text-sm")
            else:
                with ui.row().classes("w-full items-center no-wrap"):
                    ui.label("Add a district connection").classes("text-lg font-medium")
                    self.help_button("connection")
            district = ui.input("District name (e.g. Springfield USD)",
                                value=cases.district_of(source.name) if source else "") \
                .props("outlined dense autofocus").classes("w-full")
            def pick_collection(cid: str) -> None:
                state.update(cid=cid, sign_in=cases.default_sign_in(WS.collection_by_id(cid)))
                sign_sel.value = state["sign_in"]
                fields.refresh()

            ui.select(kinds, value=state["cid"], label="Collection (system): OneRoster, eSchoolPLUS, PS SIS...",
                      on_change=lambda e: pick_collection(e.value)) \
                .props("outlined dense options-dense").classes("w-full")
            sign_sel = ui.select(cases.SIGN_IN, value=state["sign_in"], label="How it signs in",
                                 on_change=lambda e: (state.update(sign_in=e.value or ""), fields.refresh())) \
                .props("outlined dense options-dense").classes("w-full") \
                .tooltip("Use what the SIS connector shows: a token / auth URL means OAuth 2.0")
            keys = ui.input("Name for these keys (optional, e.g. Admin)", value="Admin" if source else "") \
                .props("outlined dense").classes("w-full")

            def field(key: str) -> None:
                have = next((v for v in source.variables if v.key == key), None) if source else None
                secret = (have.secret if have else False) or cases.is_secret(key)
                value = have.value if have and not secret and not is_unset(have.value) else ""
                state["values"][key] = value
                hint = (" (e.g. https://server/ims/oneroster/v1p1: the full address from the SIS)"
                        if "oneroster" in key.lower() else
                        " (e.g. https://district.example.com)") if cases.is_address(key) and not value else ""
                ui.input("{{" + key + "}}" + (" 🔒" if secret else hint), value=value, password=secret,
                         password_toggle_button=secret,
                         on_change=lambda e, k=key: state["values"].__setitem__(k, e.value or "")) \
                    .props("outlined dense").classes("w-full font-mono")

            @ui.refreshable
            def fields() -> None:
                c = WS.collection_by_id(state["cid"])
                state["values"] = {}
                if c is None:
                    return
                connection, other = cases.collection_fields(c, state["sign_in"])
                connection = cases.with_sign_in_fields(connection, state["sign_in"])
                other = [k for k in other if k not in connection]
                if not connection and not other:
                    ui.label("This collection's requests don't use any variables.").classes("text-sm text-grey-7")
                    return
                if connection:
                    ui.label("This district's address and keys").classes("text-sm font-medium mt-2")
                    for key in connection:
                        field(key)
                if other:
                    ui.label("Other values the requests use: fill them now, or leave blank and add them later") \
                        .classes("text-sm font-medium mt-2")
                    for key in other:
                        field(key)

            with ui.scroll_area().classes("w-full").style("max-height: 45vh"):
                fields()
            ui.label("Saved only on this computer. Values with 🔒 go in your Keychain / Credential Manager.") \
                .classes("text-xs text-grey-7")

            def save() -> None:
                address = [k for k in state["values"] if cases.is_address(k)]
                if not district.value.strip():
                    ui.notify("Type the district name", type="warning")
                elif address and not any(state["values"][k].strip() for k in address):
                    ui.notify("Type the district's own address: " + " or ".join(address), type="warning")
                elif not state.get("warned") and any(
                        "oneroster" in k.lower() and v.strip() and "/oneroster" not in v.lower()
                        for k, v in state["values"].items()):
                    state["warned"] = True  # second click saves anyway
                    ui.notify("The OneRoster address usually ends with the API path, e.g. "
                              "https://server/ims/oneroster/v1p1. Copy the full address from the district's SIS, "
                              "or click Save again to keep it.", type="warning", multi_line=True, timeout=10000)
                else:
                    d.submit(True)

            with ui.row().classes("w-full justify-end"):
                ui.button("Cancel", on_click=lambda: d.submit(False)).props("flat no-caps")
                ui.button("Save", icon="save", on_click=save).props("no-caps unelevated")
        ok = await d
        d.delete()
        if not ok:
            return None
        c = WS.collection_by_id(state["cid"])
        name = cases.env_name(district.value, cases.connection_label(c.name if c else "", keys.value or ""))
        if any(e.name.lower() == name.lower() for e in WS.environments):
            ui.notify(f"'{name}' already exists: pick it from the list", type="warning")
            return None
        env = cases.district_environment(district.value, cases.connection_label(c.name if c else "", keys.value or ""),
                                         state["values"], base=source)
        if state["sign_in"] or source is None:
            env.auth = cases.sign_in_auth(state["sign_in"])
        WS.save_environment(env)
        self.refresh_env_options()
        self.render_env_list.refresh()
        ui.notify(f"Added {env.name}", type="positive")
        return env

    # ============================================================== environments
    def refresh_env_options(self) -> None:
        self.env_select.options = {e.id: e.name for e in WS.environments}
        if self.env_id not in self.env_select.options:
            self.env_id = None
        self.env_select.value = self.env_id
        self.env_select.update()

    def on_env_change(self, e) -> None:
        if not self._ready:
            return
        self.env_id = e.value
        save_ui_state(environment=self.env_id)
        self.auth_editor.render()  # refresh the "uses ... auth" / "not used right now" notes
        self.update_var_warning()
        self.update_runner_check()

    # ======================================================================= tree
    def on_filter(self, e) -> None:
        self.filter = (e.value or "").strip().lower()
        self.render_tree.refresh()

    def _toggle_expanded(self, item_id: str, value: bool) -> None:
        (self.expanded.add if value else self.expanded.discard)(item_id)
        save_ui_state(expanded=sorted(self.expanded))

    def _matches(self, req: Request) -> bool:
        return not self.filter or self.filter in req.name.lower() or self.filter in req.url.lower()

    def _has_match(self, items) -> bool:
        return any(self._has_match(i.items) if isinstance(i, Folder) else self._matches(i) for i in items)

    @ui.refreshable_method
    def render_tree(self) -> None:
        if not WS.collections:
            ui.label("No collections yet. Create one or import a Postman collection.").classes("text-grey-7 text-sm p-2")
        for c in WS.collections:
            if self.filter and not self._has_match(c.items) and self.filter not in c.name.lower():
                continue
            exp = ui.expansion(value=c.id in self.expanded or bool(self.filter),
                               on_value_change=lambda e, cid=c.id: self._toggle_expanded(cid, e.value)) \
                .classes("w-full").props("dense")
            with exp.add_slot("header"):
                with ui.row().classes("w-full items-center no-wrap gap-1"):
                    ui.icon("inventory_2", color="primary", size="xs")
                    ui.label(c.name).classes("font-medium ellipsis")
                    ui.space()
                    with ui.button(icon="more_horiz").props("flat round dense size=sm").on("click.stop", lambda: None):
                        with ui.menu():
                            ui.menu_item("Add request", lambda c=c: self.add_request(c, c.items))
                            ui.menu_item("Add folder", lambda c=c: self.add_folder(c, c.items))
                            ui.menu_item("Variables, auth & description", lambda c=c: self.edit_collection(c))
                            ui.separator()
                            ui.menu_item("Rename", lambda c=c: self.rename_collection(c))
                            ui.menu_item("Duplicate", lambda c=c: self.duplicate_collection(c))
                            ui.menu_item("Export for Postman", lambda c=c: self.export_collection(c, True))
                            ui.menu_item("Export (this app's format)", lambda c=c: self.export_collection(c, False))
                            ui.separator()
                            ui.menu_item("Delete", lambda c=c: self.delete_collection(c)).classes("text-red-8")
            with exp:
                self.render_items(c, c.items)

    def render_items(self, c: Collection, items: list) -> None:
        for item in items:
            if isinstance(item, Folder):
                if self.filter and not self._has_match(item.items):
                    continue
                exp = ui.expansion(value=item.id in self.expanded or bool(self.filter),
                                   on_value_change=lambda e, fid=item.id: self._toggle_expanded(fid, e.value)) \
                    .classes("w-full pl-3").props("dense")
                with exp.add_slot("header"):
                    with ui.row().classes("w-full items-center no-wrap gap-1"):
                        ui.icon("folder", color="amber-8", size="xs")
                        ui.label(item.name).classes("ellipsis")
                        ui.space()
                        with ui.button(icon="more_horiz").props("flat round dense size=sm").on("click.stop", lambda: None):
                            with ui.menu():
                                ui.menu_item("Add request", lambda f=item: self.add_request(c, f.items))
                                ui.menu_item("Add folder", lambda f=item: self.add_folder(c, f.items))
                                ui.menu_item("Rename", lambda f=item: self.rename_item(c, f))
                                ui.menu_item("Delete", lambda f=item: self.delete_item(c, f)).classes("text-red-8")
                with exp:
                    self.render_items(c, item.items)
            else:
                if not self._matches(item):
                    continue
                active = item.id == self.current.id and c.id == self.current_cid
                with ui.item(on_click=lambda r=item: self.open_request(c, r)) \
                        .classes(f"req-item pl-6 {'active' if active else ''}").props("dense clickable"):
                    with ui.row().classes("w-full items-center no-wrap gap-2"):
                        method_label(item.method, "w-12 text-right")
                        ui.label(item.name).classes("ellipsis text-sm")
                    with ui.context_menu():
                        ui.menu_item("Open", lambda r=item: self.open_request(c, r))
                        ui.menu_item("Duplicate", lambda r=item: self.duplicate_request(c, r))
                        ui.menu_item("Rename", lambda r=item: self.rename_item(c, r))
                        ui.menu_item("Delete", lambda r=item: self.delete_item(c, r)).classes("text-red-8")

    # ---------------------------------------------------------- tree actions
    async def new_collection(self) -> None:
        name = await self.prompt("New collection", "Name")
        if name:
            c = Collection(name=name)
            WS.save_collection(c)
            self.expanded.add(c.id)
            self.render_tree.refresh()
            self.refresh_collection_options()

    async def add_request(self, c: Collection, target: list) -> None:
        name = await self.prompt("New request", "Request name", "New request")
        if name:
            req = Request(name=name)
            target.append(req)
            WS.save_collection(c)
            self.expanded.add(c.id)
            await self.open_request(c, req)

    async def add_folder(self, c: Collection, target: list) -> None:
        name = await self.prompt("New folder", "Folder name")
        if name:
            f = Folder(name=name)
            target.append(f)
            WS.save_collection(c)
            self.expanded.update({c.id, f.id})
            self.render_tree.refresh()

    async def rename_collection(self, c: Collection) -> None:
        name = await self.prompt("Rename collection", "Name", c.name)
        if name:
            c.name = name
            WS.save_collection(c)
            self.render_tree.refresh()
            self.refresh_collection_options()
            self.update_breadcrumb()

    async def duplicate_collection(self, c: Collection) -> None:
        twin = Collection.from_dict(copy.deepcopy(c.to_dict()))
        twin.id, twin.name = Collection().id, c.name + " (copy)"
        for _, r in twin.walk():
            r.id = Request().id
        WS.save_collection(twin)
        self.render_tree.refresh()
        self.refresh_collection_options()

    def export_collection(self, c: Collection, for_postman: bool) -> None:
        if for_postman:
            data, fname = postman.export_collection(c), f"{c.name}.postman_collection.json"
        else:
            data, fname = c.to_dict(), f"{c.name}.json"
        ui.download.content(json.dumps(data, indent=2).encode("utf-8"), fname)

    async def delete_collection(self, c: Collection) -> None:
        if await self.confirm("Delete collection?", f"Delete **{c.name}** and all its requests? "
                              f"(A backup is kept in `{WS.store.trash_path()}`.)", "Delete", "negative"):
            WS.delete_collection(c)
            if self.current_cid == c.id:
                self.current_cid = None
                self.update_breadcrumb()
            self.render_tree.refresh()
            self.refresh_collection_options()

    async def rename_item(self, c: Collection, item) -> None:
        name = await self.prompt("Rename", "Name", item.name)
        if name:
            item.name = name
            WS.save_collection(c)
            if item.id == self.current.id:
                self._loading = True
                self.current.name = name
                self.name_input.value = name
                self._loading = False
            self.render_tree.refresh()
            self.refresh_request_options()

    async def duplicate_request(self, c: Collection, r: Request) -> None:
        twin = r.clone(new_identity=True)
        twin.name = r.name + " (copy)"
        container = c.find_container(r.id)
        container.insert(container.index(r) + 1, twin)
        WS.save_collection(c)
        await self.open_request(c, twin)

    async def delete_item(self, c: Collection, item) -> None:
        what = "folder and everything in it" if isinstance(item, Folder) else "request"
        if await self.confirm("Delete?", f"Delete the {what} **{item.name}**?", "Delete", "negative"):
            c.remove_item(item.id)
            WS.save_collection(c)
            if item.id == self.current.id:
                self.dirty = True
                self.dirty_badge.set_visibility(True)
            self.render_tree.refresh()
            self.refresh_request_options()

    async def edit_collection(self, c: Collection) -> None:
        work = Collection.from_dict(copy.deepcopy(c.to_dict()))
        with self.dialog_host, ui.dialog() as d, ui.card().classes("w-[860px] max-w-full"):
            ui.label(f"Collection: {c.name}").classes("text-lg font-medium")
            with ui.tabs().props("align=left no-caps dense") as t:
                ui.tab("Variables")
                ui.tab("Auth")
                ui.tab("Description")
            with ui.tab_panels(t, value="Variables").classes("w-full"):
                with ui.tab_panel("Variables"):
                    ui.label("Defaults shared by every request in this collection. An environment variable with "
                             "the same name wins.").classes("text-sm text-grey-7")
                    KVEditor(work.variables, add_label="Add variable")
                with ui.tab_panel("Auth"):
                    ui.label("Requests set to 'Inherit' use this, unless the selected environment has an auth "
                             "override.").classes("text-sm text-grey-7")
                    AuthEditor(work.auth, allowed=[k for k in AUTH_TYPES if k != "inherit"],
                               token_requests=lambda: [r.name for _, r in work.walk()])
                with ui.tab_panel("Description"):
                    ui.textarea(value=work.description, on_change=lambda e: setattr(work, "description", e.value)) \
                        .props("outlined autogrow").classes("w-full")
            with ui.row().classes("w-full justify-end"):
                ui.button("Cancel", on_click=lambda: d.submit(False)).props("flat no-caps")

                async def save_collection() -> None:
                    if await self.keys_ok(work, "collection"):
                        d.submit(True)

                ui.button("Save", on_click=save_collection).props("no-caps")
        if await d:
            c.variables, c.auth, c.description = work.variables, work.auth, work.description
            WS.save_collection(c)
            ui.notify(f"Saved {c.name}", type="positive")
            self.update_var_warning()
            self.update_runner_check()
        d.delete()

    @staticmethod
    def _clean_note(swapped: list[str], by_hand: list[str]) -> str:
        note = ""
        if swapped:
            note += (f"\n{len(swapped)} key(s) in the file were swapped for {{{{variables}}}}. Put your own values "
                     "in your district connection.")
        if by_hand:
            note += "\nFix by hand, a key inside a body: " + "; ".join(by_hand)
        return note

    async def open_import(self) -> None:
        with self.dialog_host, ui.dialog() as d, ui.card().classes("w-[560px]"):
            ui.label("Import").classes("text-lg font-medium")
            ui.markdown("Drop in **Postman collections** (v2.1 export), **Postman environments**, or files "
                        "exported from this app. You can select several at once.")
            ui.upload(multiple=True, auto_upload=True, on_upload=self.handle_import) \
                .props('accept=".json" flat bordered').classes("w-full")
            with ui.row().classes("w-full justify-end"):
                ui.button("Done", on_click=d.close).props("no-caps")
        d.on("hide", d.delete)
        d.open()

    async def handle_import(self, e) -> None:
        try:
            data = json.loads((await e.file.read()).decode("utf-8-sig"))
        except Exception as exc:
            ui.notify(f"{e.file.name}: not a valid JSON file ({exc})", type="negative")
            return
        kind = postman.detect(data)
        if kind == "postman-collection":
            c, report = postman.import_collection(data)
            swapped, by_hand = key_guard.clean(c)  # keys never reach the shared files
            WS.save_collection(c)
            ui.notify(f"{c.name}: {report}" + self._clean_note(swapped, by_hand), type="positive",
                      multi_line=True, timeout=10000)
        elif kind == "restclient-collection":
            c = Collection.from_dict(data)
            if WS.collection_by_id(c.id):
                c.id = Collection().id
            swapped, by_hand = key_guard.clean(c)
            WS.save_collection(c)
            ui.notify(f"Imported collection {c.name}" + self._clean_note(swapped, by_hand), type="positive",
                      multi_line=True, timeout=10000)
        elif kind == "postman-environment":
            env = postman.import_environment(data)
            WS.save_environment(env)
            ui.notify(f"Imported environment {env.name}", type="positive")
        elif kind == "restclient-environment":
            env = Environment.from_dict(data)
            if WS.environment_by_id(env.id):
                env.id = Environment().id
            WS.save_environment(env)
            ui.notify(f"Imported environment {env.name}", type="positive")
        else:
            ui.notify(f"{e.file.name}: not a recognised collection or environment file", type="warning")
            return
        self.render_tree.refresh()
        self.refresh_env_options()
        self.refresh_collection_options()
        self.render_env_list.refresh()

    def say_cleaned(self) -> None:
        """Keys the app just took out of the shared request files (storage.Store._clean_shared_files)."""
        told = self.__dict__.setdefault("_cleaned_told", set())
        found = [x for x in WS.cleaned if x not in told]
        if not found:
            return
        told.update(found)

        def seen() -> None:  # stays on screen (and comes back after a page reload) until OK is clicked
            WS.cleaned = [x for x in WS.cleaned if x not in found]

        ui.notification(f"{len(found)} key(s) were typed into the shared request files. They were swapped for "
                        "{{variables}} so they can't go to GitHub: " + "; ".join(found[:6])
                        + ("..." if len(found) > 6 else "")
                        + ". Put your own values in your district connection, then commit and push as usual.",
                        type="warning", multi_line=True, timeout=None, close_button="OK", on_dismiss=seen)

    async def reload_all(self) -> None:
        if self.dirty and not await self.confirm("Reload?", "You have unsaved changes to the open request. "
                                                 "Reloading keeps them on screen but they are still unsaved."):
            return
        WS.reload()
        self.render_tree.refresh()
        self.refresh_env_options()
        self.refresh_collection_options()
        self.render_env_list.refresh()
        ui.notify("Reloaded collections and environments from disk")
        self.say_cleaned()

    # ============================================================ request panel
    def build_request_panel(self) -> None:
        with ui.row().classes("w-full items-center no-wrap gap-1"):
            self.breadcrumb = ui.label().classes("text-grey-7 text-sm whitespace-nowrap")
            self.name_input = ui.input(on_change=self.on_name_change) \
                .props("dense borderless input-class='text-lg font-medium'").classes("flex-grow")
            self.dirty_badge = ui.badge("unsaved", color="orange").props("outline")
            self.help_button("request")
            with ui.button("Recent", icon="history").props("flat no-caps"):
                ui.tooltip("Your last lookups, with the ids used. Kept on this computer only.")
                with ui.menu().props('max-width=720px anchor="bottom right" self="top right"') as self.recent_menu:
                    self.render_recent()
            ui.button("New", icon="add", on_click=self.new_request).props("flat no-caps")
            ui.button("Save", icon="save", on_click=self.save_current).props("no-caps unelevated")
            with ui.button(icon="more_vert").props("flat round"):
                with ui.menu():
                    ui.menu_item("Save as…", self.save_as)
                    ui.menu_item("Preview (what will be sent)", self.preview_current)
                    ui.menu_item("Copy as cURL (keys hidden)", lambda: self.copy_curl(False))
                    ui.menu_item("Copy as cURL with keys", lambda: self.copy_curl(True))
        # Ctrl+S / Ctrl+Enter: handled in the browser so the browser's own "Save page" dialog is suppressed
        ui.add_body_html("""<script>
            document.addEventListener('keydown', (e) => {
                if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') { e.preventDefault(); emitEvent('shortcut_save'); }
                if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') { e.preventDefault(); emitEvent('shortcut_send'); }
            });
        </script>""")
        ui.on("shortcut_save", self.save_current)
        ui.on("shortcut_send", self.send_current)

        with ui.row().classes("w-full items-center no-wrap gap-2"):
            self.method_select = ui.select(METHODS, value="GET", on_change=self.on_method_change) \
                .props("dense outlined options-dense").classes("w-32 font-bold")
            self.url_input = ui.input(placeholder="{{base_url}}/users/{{user_id}}", on_change=self.on_url_change) \
                .props("dense outlined").classes("flex-grow font-mono rc-vars")
            self.url_input.on("keydown.enter", self.send_current)
            self.url_input.on("blur", self.split_query_into_params)
            self.pages_switch = ui.switch("All pages", on_change=self.on_pages_change) \
                .tooltip("Follow OneRoster paging (limit/offset, Link: next) and merge every page")
            self.send_btn = ui.button("Send", icon="send", on_click=self.send_current) \
                .props("no-caps unelevated").classes("px-6 g-send")
        self.var_warning = ui.row().classes("w-full items-center gap-0 text-sm text-orange-9")
        self.key_warning = ui.row().classes("w-full items-center gap-2 text-sm text-negative no-wrap")

        with ui.tabs().props("align=left no-caps dense").classes("w-full") as rt:
            self.tabs_request = rt
            self.params_tab = ui.tab("Params")
            self.headers_tab = ui.tab("Headers")
            self.body_tab = ui.tab("Body")
            ui.tab("Auth")
            ui.tab("Notes")
        with ui.tab_panels(rt, value="Params").classes("w-full border rounded").props("animated=false"):
            with ui.tab_panel("Params").classes("p-3"):
                self.params_editor = KVEditor([], self.mark_dirty, add_label="Add query parameter")
            with ui.tab_panel("Headers").classes("p-3"):
                self.headers_editor = KVEditor([], self.mark_dirty, add_label="Add header")
            with ui.tab_panel("Body").classes("p-3"):
                self.body_mode = ui.toggle(BODY_MODES, value="none", on_change=self.on_body_mode) \
                    .props("no-caps dense unelevated toggle-color=primary")
                self.body_holder = ui.column().classes("w-full gap-0")
                self._make_body_editor("", self.current.id)
                self.body_tools = ui.row().classes("gap-1")
                with self.body_tools:
                    ui.button("Format JSON", icon="auto_fix_high", on_click=self.format_json) \
                        .props("flat dense no-caps")
                self.form_holder = ui.column().classes("w-full mt-2")
                with self.form_holder:
                    self.form_editor = KVEditor([], self.mark_dirty, add_label="Add field")
            with ui.tab_panel("Auth").classes("p-3"):
                self.auth_editor = AuthEditor(self.current.auth, self.mark_dirty, inherit_hint=self.inherit_hint,
                                              override_hint=self.override_hint,
                                              token_requests=lambda: [r.name for _, r in self.collection().walk()]
                                              if self.collection() else [])
            with ui.tab_panel("Notes").classes("p-3"):
                self.notes = ui.textarea(placeholder="What this request is for, gotchas, ticket links…",
                                         on_change=self.on_notes_change).props("outlined autogrow").classes("w-full")

        with ui.card().classes("w-full mt-3 g-response").props("flat bordered"):
            with ui.row().classes("w-full items-center gap-3"):
                ui.label("Response").classes("font-semibold")
                self.help_button("response")
                self.status_badge = ui.badge("").classes("text-sm px-2")
                self.status_badge.set_visibility(False)
                self.meta_label = ui.label("Send a request to see the response here.").classes("text-sm text-grey-7")
                ui.space()
                self.personal_btn = ui.button("Show personal data", icon="visibility",
                                              on_click=self.toggle_personal_data) \
                    .props("flat dense no-caps color=grey-8") \
                    .tooltip("Names, emails, birth dates, phones and addresses. Show / hide them on screen. "
                             "With the Settings switch on, copies and downloads include what is showing.")
                self.personal_btn.set_visibility(False)
                ui.button("Copy for ticket", icon="assignment", on_click=self.copy_for_ticket) \
                    .props("flat dense no-caps").tooltip("Request, environment, status, meaning and key fields, "
                                                         "with keys and secrets hidden")
                ui.button(icon="bug_report", on_click=self.copy_troubleshooting_log).props("flat round dense") \
                    .classes("g-copy-log").tooltip("Copy troubleshooting log: what was sent and what came back, "
                                                   "with server names, keys and ids removed. Safe to share.")
                ui.button(icon="content_copy", on_click=self.copy_response).props("flat round dense") \
                    .tooltip("Copy response body")
                ui.button(icon="download", on_click=self.download_response).props("flat round dense") \
                    .tooltip("Save response to a file")
            with ui.row().classes("items-center no-wrap gap-2 text-sm text-red-8") as self.personal_warn:
                ui.icon("warning", size="xs")
                ui.label("Personal data is showing. You are responsible for protecting it: share it only in "
                         "internal tickets, and delete copies when you're done (Settings > Personal data).")
            self.personal_warn.set_visibility(False)
            self.note_label = ui.label().classes("text-sm text-blue-8")
            with ui.row().classes("items-start no-wrap gap-2 text-sm text-orange-9") as self.tip_row:
                ui.icon("lightbulb", size="xs").classes("mt-[2px]")
                self.tip_label = ui.label()
                self.fix_btn = ui.button("Use this address", icon="check", on_click=self.use_found_address) \
                    .props("dense no-caps unelevated size=sm").classes("g-fix-address") \
                    .tooltip("Puts this address in your district connection and sends the request again")
            self.tip_row.set_visibility(False)
            with ui.tabs().props("align=left no-caps dense") as rtabs:
                ui.tab("Body", label="Body")
                self.resp_headers_tab = ui.tab("Headers", label="Headers")
                ui.tab("Sent", label="Request sent")
            with ui.tab_panels(rtabs, value="Body").classes("w-full").props("animated=false"):
                with ui.tab_panel("Body").classes("p-0"):
                    self.resp_body = ui.codemirror("", language="JSON", line_wrapping=True, theme=self.cm_theme()) \
                        .classes("w-full border rounded").style("height: 45vh")
                    self.resp_body.disable()
                with ui.tab_panel("Headers").classes("p-0"):
                    self.resp_headers = ui.table(rows=[], columns=[
                        {"name": "name", "label": "Header", "field": "name", "align": "left"},
                        {"name": "value", "label": "Value", "field": "value", "align": "left",
                         "style": "white-space: normal; word-break: break-all"}],
                        row_key="name").props("dense flat").classes("w-full")
                with ui.tab_panel("Sent").classes("p-0"):
                    self.sent_view = ui.codemirror("", line_wrapping=True, theme=self.cm_theme()).classes("w-full border rounded") \
                        .style("height: 30vh")
                    self.sent_view.disable()

    def override_hint(self) -> str:
        env = self.env()
        if env and env.auth.type in ("oauth1", "oauth2") and self.current.auth.type in ("oauth1", "oauth2"):
            return (f"Not used right now: the connection '{env.name}' signs in with {AUTH_TYPES[env.auth.type]}. "
                    "To use this tab instead, set Environments → How it signs in → Same as the collection.")
        return ""

    def inherit_hint(self) -> str:
        env = self.env()
        if env and env.auth.type != "inherit":
            return f"Uses the auth override from environment '{env.name}': {AUTH_TYPES[env.auth.type]}."
        c = self.collection()
        if c:
            return f"Uses the collection '{c.name}' auth: {AUTH_TYPES.get(c.auth.type, c.auth.type)}."
        return "Not in a collection, so no auth is added. Save the request into a collection or pick a type."

    # ---------------------------------------------------------- field handlers
    def on_name_change(self, e) -> None:
        self.current.name = e.value
        self.mark_dirty()

    def on_method_change(self, e) -> None:
        self.current.method = e.value
        self.mark_dirty()

    def on_url_change(self, e) -> None:
        self.current.url = e.value or ""
        self.mark_dirty()

    def split_query_into_params(self) -> None:
        """When the user leaves the URL box, move a pasted ?a=1&b=2 into the Params table."""
        base, sep, qs = self.current.url.partition("?")
        if not sep or not qs:
            return
        for part in qs.split("&"):
            k, _, v = part.partition("=")
            same = [p for p in self.current.params if p.key == k]
            if same:  # already in the table (e.g. limit): the pasted value replaces it, never a second copy
                same[0].value, same[0].enabled = v, True
                self.current.params = [p for p in self.current.params if p.key != k or p is same[0]]
            elif k:
                self.current.params.append(KV(k, v))
        self.url_input.value = base  # triggers on_url_change -> marks dirty
        self.params_editor.set_items(self.current.params)
        self.tabs_request.set_value("Params")
        ui.notify("Moved the query string into the Params tab", timeout=2000)

    def on_pages_change(self, e) -> None:
        self.current.fetch_all_pages = bool(e.value)
        self.mark_dirty()

    def on_body_mode(self, e) -> None:
        self.current.body_mode = e.value
        self.update_body_visibility()
        self.mark_dirty()

    def _make_body_editor(self, text: str, owner_id: str) -> None:
        """A fresh body editor for one request. The editor sends typing to the server as small edits, so edits
        still on their way from the previous request would otherwise land in this one's body. Each request
        gets its own editor; late edits go to the old (deleted) editor and are dropped."""
        self.body_holder.clear()
        with self.body_holder:
            self.body_editor = ui.codemirror(text, language="JSON", theme=self.cm_theme(), line_wrapping=True,
                                             on_change=lambda e, rid=owner_id: self.on_body_change(e, rid)) \
                .classes("w-full border rounded mt-2").style("height: 220px")
        self._body_owner = owner_id

    def on_body_change(self, e, owner_id: str | None = None) -> None:
        if self._loading or owner_id != self.current.id:
            return  # a late edit meant for another request
        self.current.body = e.value or ""
        self.mark_dirty()

    def on_notes_change(self, e) -> None:
        self.current.description = e.value
        self.mark_dirty()

    def update_body_visibility(self) -> None:
        mode = self.current.body_mode
        self.body_editor.set_visibility(mode in ("json", "text"))
        self.body_tools.set_visibility(mode == "json")
        self.form_holder.set_visibility(mode in ("urlencoded", "form"))
        self.body_editor.language = "JSON" if mode == "json" else None
        if mode in ("urlencoded", "form"):
            self.form_editor.set_items(self.current.form)

    def format_json(self) -> None:
        try:
            self.body_editor.value = json.dumps(json.loads(self.current.body), indent=2, ensure_ascii=False)
        except ValueError as exc:
            ui.notify(f"Body is not valid JSON: {exc}", type="warning")

    # ------------------------------------------------------- load / save
    def update_breadcrumb(self) -> None:
        c = self.collection()
        if not c:
            self.breadcrumb.text = "Scratch /"
            return
        label = c.request_label(self.current) if c.find_container(self.current.id) is not None else ""
        trail = label.split(" / ")[:-1] if label else ["(not saved yet)"]
        self.breadcrumb.text = " / ".join([c.name] + trail) + " /"

    def load_request(self, req: Request, cid: str | None) -> None:
        self._loading = True
        self.current, self.current_cid = req, cid
        self.name_input.value = req.name
        self.method_select.value = req.method
        self.url_input.value = req.url
        self.pages_switch.value = req.fetch_all_pages
        self.params_editor.set_items(req.params)
        self.headers_editor.set_items(req.headers)
        self.body_mode.value = req.body_mode
        if getattr(self, "_body_owner", None) == req.id:
            self.body_editor.value = req.body  # same request (e.g. just saved): keep the editor
        else:
            self._make_body_editor(req.body, req.id)
        self.form_editor.set_items(req.form)
        self.auth_editor.set_auth(req.auth)
        self.notes.value = req.description
        self.update_body_visibility()
        if req.id in self.responses:  # this request's own last response, or an empty panel
            rr, res, tip, self.last_meta = self.responses[req.id]
            if self.last_result is not res:
                self.show_result(rr, res, tip)
        else:
            self.clear_result()
        self._loading = False
        self.dirty = False
        self.dirty_badge.set_visibility(False)
        self.update_breadcrumb()
        self.update_var_warning()
        self.render_tree.refresh()

    async def open_request(self, c: Collection, r: Request) -> None:
        if self.dirty and r.id != self.current.id and not await self.confirm(
                "Discard changes?", f"**{self.current.name}** has unsaved changes. Open another request anyway?",
                "Discard changes", "negative"):
            return
        self.load_request(r.clone(), c.id)
        self.tabs.set_value("Request")

    async def new_request(self) -> None:
        if self.dirty and not await self.confirm("Discard changes?", "The open request has unsaved changes.",
                                                 "Discard changes", "negative"):
            return
        self.load_request(Request(name="New request"), self.current_cid)

    async def keys_ok(self, obj: Request | Collection, what: str = "request") -> bool:
        """Keys never go in requests or collections (they're shared on GitHub). Refuse, and offer to move them."""
        found = key_guard.issues(obj)
        if not found:
            return True
        env = self.env()
        movable = [i for i in found if not key_guard.blocked(i, env)]
        with self.dialog_host, ui.dialog().props("persistent") as d, ui.card().classes("w-[600px] max-w-full"):
            with ui.row().classes("items-center gap-2 no-wrap"):
                ui.icon("block", color="negative").classes("text-3xl")
                ui.label(f"Not saved: a key is typed into this {what}").classes("text-lg font-medium text-negative")
            ui.markdown(f"This {what} is shared with the whole team on GitHub, so keys, passwords and tokens "
                        "can't go in it. Use a `{{variable}}` here and keep the real key in your environment.")
            with ui.column().classes("gap-1 w-full"):
                for i in found:
                    why = key_guard.blocked(i, env)
                    with ui.row().classes("items-center gap-2 no-wrap"):
                        ui.icon("key", color="negative").classes("text-base")
                        ui.label(i.label).classes("font-mono text-sm")
                        if i.var:
                            ui.label(f"→ {{{{{i.var}}}}}").classes("font-mono text-sm text-grey-7")
                        if why:
                            ui.label(f"({why})").classes("text-xs text-orange-9")
            if movable:
                ui.label(f"'Move to my environment' puts the key(s) in '{env.name}' with the lock on, and the "
                         "{{variable}} in the request.").classes("text-xs text-grey-7")
            with ui.row().classes("w-full justify-end"):
                ui.button("Go back", on_click=lambda: d.submit(False)).props("flat no-caps")
                if movable:
                    ui.button("Move to my environment", icon="lock", on_click=lambda: d.submit(True))                         .props("no-caps unelevated color=primary")
        ok = await d
        d.delete()
        if not ok:
            return False
        self._move_keys(obj, env, movable)
        if obj is self.current:
            self.load_request(self.current, self.current_cid)  # show the {{variables}} now in the fields
            self.dirty = True
            self.dirty_badge.set_visibility(True)
        if key_guard.issues(obj):
            ui.notify("Some keys are still there. Fix them by hand, then save.", type="warning")
            return False
        return True

    async def save_current(self) -> None:
        if not await self.keys_ok(self.current):
            return
        c = self.collection()
        if c and c.find_container(self.current.id) is not None:
            c.replace_request(self.current.clone())
            WS.save_collection(c)
            self.dirty = False
            self.dirty_badge.set_visibility(False)
            self.render_tree.refresh()
            self.refresh_request_options()
            ui.notify("Saved", type="positive", timeout=1200)
        else:
            await self.save_as()

    async def save_as(self) -> None:
        if not await self.keys_ok(self.current):
            return
        if not WS.collections:
            ui.notify("Create a collection first (left panel, 'New collection').", type="warning")
            return
        choice = {"cid": self.current_cid if self.collection() else WS.collections[0].id, "fid": None,
                  "name": self.current.name}

        def folder_options(cid):
            c = WS.collection_by_id(cid)
            opts = {None: "(top level)"}
            if c:
                opts.update({f.id: " / ".join(trail) for trail, f in c.folders()})
            return opts

        with self.dialog_host, ui.dialog() as d, ui.card().classes("w-[480px]"):
            ui.label("Save request").classes("text-lg font-medium")
            ui.input("Name", value=choice["name"], on_change=lambda e: choice.update(name=e.value)) \
                .props("outlined dense").classes("w-full")

            def pick_collection(e):
                choice.update(cid=e.value, fid=None)
                folder_sel.options = folder_options(e.value)
                folder_sel.value = None
                folder_sel.update()

            ui.select({c.id: c.name for c in WS.collections}, value=choice["cid"], label="Collection",
                      on_change=pick_collection).props("outlined dense").classes("w-full")
            folder_sel = ui.select(folder_options(choice["cid"]), value=None, label="Folder",
                                   on_change=lambda e: choice.update(fid=e.value)).props("outlined dense").classes("w-full")
            with ui.row().classes("w-full justify-end"):
                ui.button("Cancel", on_click=lambda: d.submit(False)).props("flat no-caps")
                ui.button("Save", on_click=lambda: d.submit(True)).props("no-caps")
        ok = await d
        d.delete()
        if not ok:
            return
        c = WS.collection_by_id(choice["cid"])
        target = c.find_folder(choice["fid"]).items if choice["fid"] else c.items
        saved = self.current.clone(new_identity=c.find_request(self.current.id) is not None)
        saved.name = (choice["name"] or "").strip() or "New request"
        target.append(saved)
        WS.save_collection(c)
        self.expanded.add(c.id)
        if choice["fid"]:
            self.expanded.add(choice["fid"])
        self.load_request(saved.clone(), c.id)
        self.refresh_request_options()
        ui.notify(f"Saved to {c.name}", type="positive")

    # ------------------------------------------------------- variables
    def update_var_warning(self) -> None:
        missing = sorted(missing_variables(self.current, self.collection(), self.env()))
        key = tuple(missing), self.env_id
        if key != getattr(self, "_warned", None):  # rebuild only when it changes (this runs on every keystroke)
            self._warned = key
            self.var_warning.clear()
            if missing:
                with self.var_warning:
                    ui.label("⚠ Not set:").classes("mr-2")
                    for m in missing:
                        ui.label("{{%s}}" % m).classes("rc-chip rc-var-missing").props(f'data-rc-var="{m}"')
                    ui.label("Click one to set it." if self.env() or self.collection() else
                             "Pick an environment (top right) first.").classes("ml-1 text-grey-7")
        self.update_key_warning()
        self.push_var_info()

    def update_key_warning(self) -> None:
        """A red line while a key is typed into the request: Send works, Save won't."""
        labels = tuple(i.label for i in key_guard.issues(self.current))
        if labels == getattr(self, "_key_warned", None):
            return
        self._key_warned = labels
        self.key_warning.clear()
        if labels:
            with self.key_warning:
                ui.icon("key", color="negative")
                ui.label(f"A key is typed into this request ({', '.join(labels)}). Send works, Save won't: "
                         "keys go in your environment.").classes("font-medium")
                ui.button("Move to my environment", icon="lock", on_click=self.move_keys_now) \
                    .props("dense no-caps unelevated color=negative size=sm")

    async def move_keys_now(self) -> None:
        env = self.env()
        if env is None:
            ui.notify("Pick an environment at the top first, then click Move again.", type="warning")
            return
        found = key_guard.issues(self.current)
        if self._move_keys(self.current, env, found):
            self.load_request(self.current, self.current_cid)
            self.dirty = True
            self.dirty_badge.set_visibility(True)

    def _move_keys(self, obj, env: Environment, found: list) -> list[str]:
        names = key_guard.move_to_env(found, env)
        if not names:
            ui.notify("Nothing moved: " + "; ".join(f"{i.label}: {key_guard.blocked(i, env)}" for i in found),
                      type="warning", multi_line=True)
            return names
        WS.save_environment(env)
        if self.env_edit is not None and self.env_edit.id == env.id:  # keep the open editor in step
            for kv in (v for v in env.variables if v.key in names):
                self.env_edit.variables = [v for v in self.env_edit.variables if v.key != kv.key] + [copy.copy(kv)]
            self.edit_environment(self.env_edit)
        ui.notify(f"Moved to '{env.name}' (locked): " + ", ".join(f"{{{{{n}}}}}" for n in names), type="positive")
        return names

    def var_sources(self) -> dict[str, tuple[str, KV]]:
        """name -> (where it's set, the KV row). Environment beats collection, blank counts as not set."""
        out: dict[str, tuple[str, KV]] = {}
        c, env = self.collection(), self.env()
        if c:
            out.update({v.key: (f"Collection: {c.name}", v) for v in c.variables if v.enabled and v.key and not is_unset(v.value)})
        if env:
            out.update({v.key: (f"Environment: {env.name}", v) for v in env.variables
                        if v.enabled and v.key and not is_unset(v.value)})
        return out

    def push_var_info(self) -> None:
        """Tell the browser which variables are set (and their values, secrets masked) for highlighting."""
        if not self._ready:
            return
        data = {k: {"src": src, "value": "•••••• (secret)" if kv.secret else kv.value[:300]}
                for k, (src, kv) in self.var_sources().items()}
        payload = json.dumps(data)
        if payload != getattr(self, "_pushed_vars", None):
            self._pushed_vars = payload
            ui.run_javascript(f"window.rcSetVars && window.rcSetVars({payload})")

    def on_var_click(self, e) -> None:
        args = e.args[0] if isinstance(e.args, list) else e.args
        name = str(args.get("name", "")).strip()
        if not name:
            return
        x, y = int(args.get("x", 0)), int(args.get("y", 0))
        self.build_var_editor(name)
        self.var_pop.style(f"left: {x}px; top: {y + 4}px")
        self.var_pop.set_visibility(True)

    def close_var_editor(self) -> None:
        self.var_pop.set_visibility(False)

    def build_var_editor(self, name: str) -> None:
        c, env = self.collection(), self.env()
        source = self.var_sources().get(name)
        env_kv = next((v for v in env.variables if v.key == name), None) if env else None
        coll_kv = next((v for v in c.variables if v.key == name), None) if c else None
        self.var_menu_body.clear()
        with self.var_menu_body:
            with ui.row().classes("w-full items-center no-wrap gap-2"):
                ui.label("{{%s}}" % name).classes("font-mono font-semibold text-base")
                ui.space()
                if name.startswith("$"):
                    ui.badge("dynamic", color="purple").props("outline")
                elif source:
                    ui.badge(source[0], color="green").props("outline").classes("truncate max-w-[220px]")
                else:
                    ui.badge("not set", color="red").props("outline")
            if name.startswith("$"):
                ui.label("A new value is generated every time you send: $guid (random id), $timestamp, "
                         "$isoTimestamp, $randomInt.").classes("text-sm text-grey-8")
                return
            if not env and not c:
                ui.label("Pick an environment (top right), or save this request into a collection, "
                         "to give this variable a value.").classes("text-sm text-grey-8")
                return
            targets: dict[str, str] = {}
            if env:
                targets["env"] = f"Environment: {env.name}"
            if c:
                targets["coll"] = f"Collection: {c.name}"
            # Edit it where it's currently set; a brand-new variable goes into the environment if one is picked
            if source:
                default = "env" if source[0].startswith("Environment") else "coll"
            elif env and env_kv is not None:
                default = "env"
            elif c and coll_kv is not None:
                default = "coll"
            else:
                default = "env" if env else "coll"
            existing = (env_kv if default == "env" else coll_kv)
            secret = bool(existing.secret) if existing else any(h in name.lower() for h in SECRET_HINTS)
            value = ui.input("Value", value=existing.value if existing and not is_unset(existing.value) else "",
                             password=secret,
                             password_toggle_button=secret).props("dense outlined autofocus") \
                .classes("w-full font-mono")
            target = ui.toggle(targets, value=default).props("no-caps dense unelevated toggle-color=primary") \
                .classes("text-xs") if len(targets) > 1 else None

            def switch_target(e) -> None:  # show the value stored in the newly picked place
                kv = env_kv if e.value == "env" else coll_kv
                value.value = kv.value if kv and not is_unset(kv.value) else ""

            if target is not None:
                target.on_value_change(switch_target)
            ui.label("Environment = just this district/connection. Collection = default for everyone using "
                     "the collection.").classes("text-xs text-grey-7")

            def save() -> None:
                self.save_variable(name, value.value or "", target.value if target is not None else default, secret)

            value.on("keydown.enter", save)
            with ui.row().classes("w-full justify-end gap-1"):
                ui.button("Cancel", on_click=self.close_var_editor).props("flat dense no-caps")
                ui.button("Save", icon="save", on_click=save).props("dense no-caps unelevated")

    def save_variable(self, name: str, value: str, where: str, secret: bool) -> None:
        if where != "env" and key_guard.secret_variable(name) and team._real(value):
            ui.notify("Not saved: keys can't go in the collection, it's shared with the team on GitHub. "
                      "Pick 'Environment' and save again.", type="negative", multi_line=True, timeout=8000)
            return
        def upsert(rows: list[KV]) -> None:
            kv = next((v for v in rows if v.key == name), None)
            if kv is None:
                rows.append(KV(name, value, True, secret))
            else:
                kv.value, kv.enabled = value, True

        if where == "env" and self.env():
            env = self.env()
            upsert(env.variables)
            WS.save_environment(env)
            if self.env_edit is not None and self.env_edit.id == env.id:  # keep the open editor in step
                upsert(self.env_edit.variables)
                self.edit_environment(self.env_edit)
            label = f"environment '{env.name}'"
        elif self.collection():
            c = self.collection()
            upsert(c.variables)
            WS.save_collection(c)
            label = f"collection '{c.name}'"
        else:
            return
        self.close_var_editor()
        self.update_var_warning()
        self.update_runner_check()
        ui.notify(f"Saved {{{{{name}}}}} to {label}", type="positive", timeout=1500)

    # ------------------------------------------------------- sending
    async def send_current(self) -> None:
        if not self.current.url.strip():
            ui.notify("Enter a URL first", type="warning")
            return
        req = self.current.clone()
        c, env = self.collection(), self.env()
        if env is None and missing_variables(req, c, None):
            ui.notify("Not sent: no environment picked. Pick the district at the top (or click the case button "
                      "to start a case), then Send again.", type="negative", multi_line=True, timeout=8000)
            return
        if env and self.env_edit is not None and self.env_edit.id == env.id \
                and self.env_edit.to_dict() != env.to_dict():
            ui.notify(f"Environment '{env.name}' has unsaved changes on the Environments tab. Requests use the "
                      "saved values: click Save there first.", type="warning", multi_line=True, timeout=8000)
        self.send_btn.props("loading")
        try:
            rr, res = await run.io_bound(engine.execute, req, c, env, WS.settings)
        finally:
            self.send_btn.props(remove="loading")
        auth_type = effective_auth(req, c, env).type
        title = c.request_label(req) if c and c.find_container(req.id) is not None else req.name
        meta, tip = (title, env.name if env else "", auth_type), support.error_tip(res, auth_type)
        self.responses.pop(req.id, None)
        self.found_404.pop(req.id, None)
        self.responses[req.id] = (rr, res, tip, meta)
        while len(self.responses) > 30:  # keep memory in check: forget the oldest
            self.found_404.pop(next(iter(self.responses)), None)
            self.responses.pop(next(iter(self.responses)))
        if self.current.id == req.id:  # still on the same request (the user may have clicked away while waiting)
            self.last_meta = meta
            self.show_result(rr, res, tip)
        if res.status is not None:  # it reached the server: remember it under Recent (this computer only)
            try:
                again = self.rerun_entry if self.rerun_entry and                     self.rerun_entry.get("request", {}).get("id") == req.id else None
                support.record_lookup(req, c, env, res, previous=again, case=self.case_no)
                self.render_recent.refresh()
            except OSError as exc:
                log.warning("Could not save the recent lookup: %s", exc)
        if res.status == 404 and req.method.upper() == "GET":
            await self.explain_404(req, c, env, rr, res, meta)

    async def explain_404(self, req: Request, c, env, rr, res, meta) -> None:
        """A 404 on a OneRoster request: ask the server which it is (wrong address, wrong id, no such list)."""
        on_screen = lambda: self.current.id == req.id and self.last_result is res  # noqa: E731
        if on_screen() and self.tip_label.text:
            self.tip_label.text += " Checking why…"
        try:
            found = await run.io_bound(support.why_not_found, req, c, env, WS.settings, res)
        except Exception as exc:  # the check is a help, never a reason for Send to fail
            log.warning("Could not check why the request got a 404: %s", exc)
            found = None
        if found is None:
            if on_screen():
                self.tip_label.text = self.tip_label.text.removesuffix(" Checking why…")
            return
        tip = "404: " + redact.redact(found.tip, rr.auth.secret_values())
        if self.responses.get(req.id, (None, None))[1] is res:
            self.responses[req.id] = (rr, res, tip, meta)
            if found.address and found.variable and env is not None:
                self.found_404[req.id] = (found, env.id)
        if on_screen():
            self.tip_label.text = tip
            self.fix_btn.set_visibility(req.id in self.found_404)

    async def use_found_address(self) -> None:
        (found, env_id), env = self.found_404.get(self.current.id, (None, "")), self.env()
        if found is None:
            return
        if env is None or env.id != env_id:  # another district was picked since: never put it there
            ui.notify("That address was found for another district connection. Click Send again first.",
                      type="warning", multi_line=True)
            return
        self.save_variable(found.variable, found.address, "env", False)
        await self.send_current()

    def toggle_personal_data(self) -> None:
        self.show_personal = not self.show_personal
        if self.last_result and self.last_resolved:
            self._render_response_text(self.last_resolved, self.last_result)

    def _render_response_text(self, rr: engine.ResolvedRequest, res: engine.Result) -> None:
        """Body and Request sent views: secrets always hidden, personal fields hidden unless shown on purpose."""
        hide = not self.show_personal
        secrets = rr.auth.secret_values()
        if res.error:
            self.resp_body.language = None
            self.resp_body.value = redact.redact(res.error, secrets)
            raw = ""
        else:
            raw = res.pretty_body()
            body = redact.redact(privacy.mask_text(raw, hide), secrets)
            is_json = res.json() is not None
            self.resp_body.language = "JSON" if is_json else ("XML" if body.lstrip().startswith("<") else None)
            self.resp_body.value = body if len(body) < 5_000_000 else body[:5_000_000] + "\n… (truncated; download for full)"
        sent = [f"{res.method or rr.method} {res.url or rr.url}"] + [f"{k}: {v}" for k, v in res.request_headers.items()]
        if rr.body:
            sent += ["", privacy.mask_text(rr.body, hide)]
        self.sent_view.value = redact.redact("\n".join(sent), secrets)  # never show keys on screen
        has_personal = privacy.has_personal_data(raw) or privacy.has_personal_data(rr.body or "")
        self.personal_btn.set_visibility(has_personal)
        self.personal_warn.set_visibility(has_personal and self.show_personal)
        self.personal_btn.text = "Hide personal data" if self.show_personal else "Show personal data"
        self.personal_btn.props(f"icon={'visibility_off' if self.show_personal else 'visibility'}")

    def show_result(self, rr: engine.ResolvedRequest, res: engine.Result, tip: str = "") -> None:
        self.last_result, self.last_resolved = res, rr
        self.show_personal = WS.settings.show_personal_data  # every new response starts as the setting says
        self.tip_label.text = tip
        self.tip_row.set_visibility(bool(tip))
        self.fix_btn.set_visibility(bool(tip) and self.current.id in self.found_404)
        self.status_badge.set_visibility(True)
        if res.error:
            self.status_badge.text = "Error"
            self.status_badge.props("color=red")
            self.meta_label.text = f"{res.elapsed_ms} ms"
        else:
            color = "green" if res.status < 300 else "blue" if res.status < 400 else "orange" if res.status < 500 else "red"
            self.status_badge.text = f"{res.status} {res.reason}"
            self.status_badge.props(f"color={color}")
            self.meta_label.text = f"{res.elapsed_ms} ms · {engine.human_size(res.size)} · {res.method} {res.url}"
        self._render_response_text(rr, res)
        self.note_label.text = res.note
        self.resp_headers.rows = [{"name": k, "value": v} for k, v in res.headers.items()]
        self.resp_headers.update()
        self.resp_headers_tab.props(f'label="Headers ({len(res.headers)})"')

    def clear_result(self) -> None:
        """An empty response panel (a request that hasn't been sent yet)."""
        self.last_result = self.last_resolved = None
        self.last_meta = ("", "", "")
        self.show_personal = WS.settings.show_personal_data
        self.personal_warn.set_visibility(False)
        self.status_badge.set_visibility(False)
        self.meta_label.text = "Send a request to see the response here."
        self.personal_btn.set_visibility(False)
        self.note_label.text = ""
        self.tip_row.set_visibility(False)
        self.resp_body.value = ""
        self.sent_view.value = ""
        self.resp_headers.rows = []
        self.resp_headers.update()
        self.resp_headers_tab.props('label="Headers"')

    def preview_current(self) -> None:
        rr = engine.resolve(self.current, self.collection(), self.env())
        extra = ""
        if rr.unresolved():
            extra = "\n\n⚠ Not set: " + ", ".join("{{%s}}" % v for v in sorted(rr.unresolved()))
        self.show_text("Preview — nothing has been sent", redact.redact(rr.describe() + extra, rr.auth.secret_values()))

    def copy_curl(self, include_credentials: bool = False) -> None:
        rr = engine.resolve(self.current, self.collection(), self.env())
        try:
            curl = engine.to_curl(rr, WS.settings, include_credentials=include_credentials)
        except Exception as exc:
            ui.notify(f"Could not build cURL: {exc}", type="negative")
            return
        title = ("cURL WITH keys: only for your own use, never paste it into a ticket or chat"
                 if include_credentials else "cURL (keys and secrets hidden, safe to share)")
        self.show_text(title, curl, "Shell")

    def _copies_include_personal(self) -> bool:
        """Copies and downloads include personal data only when the setting is on and it is showing on screen."""
        return bool(WS.settings.show_personal_data and self.show_personal)

    def _shareable_body(self) -> str:
        res, rr = self.last_result, self.last_resolved
        if not res:
            return ""
        hide = not self._copies_include_personal()
        body = privacy.mask_text(res.pretty_body(), hide) if not res.error else res.error
        return redact.redact(body or "", rr.auth.secret_values() if rr else ())

    def _body_has_personal(self) -> bool:
        """The copy / download of the response body includes personal data."""
        res = self.last_result
        return bool(res and not res.error and self._copies_include_personal()
                    and privacy.has_personal_data(res.pretty_body()))

    def copy_response(self) -> None:
        if self.last_result:
            ui.clipboard.write(self._shareable_body())
            if self._body_has_personal():
                self.warn_personal_copy()
            else:
                ui.notify("Response copied (keys and tokens hidden)", timeout=1500)

    def copy_troubleshooting_log(self) -> None:
        if not self.last_result or not self.last_resolved:
            ui.notify("Send a request first", type="warning")
            return
        tip = self.tip_label.text if self.tip_row.visible else ""
        text = diagnose.troubleshooting_log(self.current, self.collection(), self.env(), self.last_resolved,
                                            self.last_result, WS.settings, tip)
        ui.clipboard.write(text)
        ui.notify("Troubleshooting log copied. Server names, keys and ids are removed.", timeout=4000)

    def copy_for_ticket(self) -> None:
        if not self.last_result or not self.last_resolved:
            ui.notify("Send a request first", type="warning")
            return
        title, env_name, auth_type = self.last_meta
        hide = not self._copies_include_personal()
        meaning = self.tip_label.text.removesuffix(" Checking why…") if self.tip_row.visible else ""
        text = support.ticket_text(title, env_name, self.last_resolved, self.last_result, auth_type, hide,
                                   case=self.case_no, meaning=meaning)
        ui.clipboard.write(text)
        if not hide and text != support.ticket_text(title, env_name, self.last_resolved, self.last_result,
                                                    auth_type, True, case=self.case_no, meaning=meaning):
            self.warn_personal_copy(ticket=True)
        else:
            ui.notify("Copied for a ticket: keys and secrets are hidden. Paste it into the ticket.", type="positive")

    def download_response(self) -> None:
        if not self.last_result:
            return
        is_json = self.last_result.json() is not None
        name = "".join(ch if ch.isalnum() or ch in "-_ " else "_" for ch in self.current.name).strip() or "response"
        filename = f"{name}.{'json' if is_json else 'txt'}"
        data = self._shareable_body().encode("utf-8")
        ui.download.content(data, filename)
        if self._body_has_personal():
            local_data.remember_download(filename, data)
            self.warn_personal_download(filename)

    def warn_personal_copy(self, ticket: bool = False) -> None:
        what = "The ticket summary" if ticket else "The response"
        with self.dialog_host, ui.dialog() as d, ui.card().classes("max-w-xl"):
            with ui.row().classes("items-center gap-2"):
                ui.icon("warning", color="red-8")
                ui.label("Copied WITH personal data").classes("text-lg font-medium")
            ui.markdown(f"{what} is on your clipboard **with names, emails or other personal data in it**. "
                        "You are responsible for protecting it:\n\n"
                        "- Paste it only into an **internal** ticket.\n"
                        "- It stays on your clipboard until you copy something else. Clear it when you're done.")
            with ui.row().classes("w-full justify-end"):
                def clear() -> None:
                    ui.clipboard.write("")
                    d.close()
                    ui.notify("Clipboard cleared", timeout=1200)

                ui.button("Clear clipboard", icon="backspace", on_click=clear).props("flat no-caps")
                ui.button("I understand", on_click=d.close).props("no-caps")
        d.open()

    def warn_personal_download(self, filename: str) -> None:
        folder = local_data.downloads_folder()
        with self.dialog_host, ui.dialog() as d, ui.card().classes("max-w-xl"):
            with ui.row().classes("items-center gap-2"):
                ui.icon("warning", color="red-8")
                ui.label("Downloaded WITH personal data").classes("text-lg font-medium")
            ui.markdown(f"**{filename}** has names, emails or other personal data in it, and it is **not "
                        f"encrypted**. Your browser saved it in your Downloads folder (`{folder}`) unless you "
                        "changed that.\n\nYou are responsible for protecting it: don't attach it to an external "
                        "ticket, and delete it when you're done. **Settings > See and delete personal data** "
                        "finds and deletes it for you.")
            with ui.row().classes("w-full justify-end"):
                ui.button("Open Downloads folder", icon="folder_open",
                          on_click=lambda: self.open_folder(folder)).props("flat no-caps")
                ui.button("I understand", on_click=d.close).props("no-caps")
        d.open()

    async def personal_data_dialog(self) -> None:
        """Where personal data is kept on this computer, with one button to delete all of it."""
        places = await run.io_bound(local_data.places, WS.settings)
        with self.dialog_host, ui.dialog() as d, ui.card().classes("w-[620px] max-w-full"):
            ui.label("Personal data on this computer").classes("text-lg font-medium")
            ui.label("Names, emails and other personal data from responses can be kept in these places. The app's "
                     "own files are encrypted; downloads are not.").classes("text-sm text-grey-7")
            for p in places:
                with ui.row().classes("w-full items-center no-wrap gap-2"):
                    ui.icon("description" if p.count else "check_circle",
                            color="orange-8" if p.count else "green-7", size="sm")
                    with ui.column().classes("gap-0 flex-1 min-w-0"):
                        ui.label(f"{p.label}: " + (f"{p.count} file{'s' if p.count != 1 else ''}" if p.count
                                                   else "nothing")).classes("text-sm")
                        ui.label(str(p.path)).classes("text-xs text-grey-7 break-all")
                    folder = p.path if p.path.is_dir() else p.path.parent
                    ui.button(icon="folder_open", on_click=lambda f=folder: self.open_folder(f)) \
                        .props("flat round dense").tooltip("Open the folder")
            ui.label("Downloads you moved, renamed or changed can't be found: delete those yourself. Clear your "
                     "clipboard too if you copied personal data.").classes("text-xs text-grey-7")
            with ui.row().classes("w-full justify-end"):
                ui.button("Clear clipboard", icon="backspace",
                          on_click=lambda: (ui.clipboard.write(""), ui.notify("Clipboard cleared", timeout=1200))) \
                    .props("flat no-caps")
                ui.button("Close", on_click=lambda: d.submit(False)).props("flat no-caps")
                ui.button("Delete all of it", icon="delete_forever", on_click=lambda: d.submit(True)) \
                    .props("no-caps color=negative").set_enabled(any(p.count for p in places))
        go = await d
        d.delete()
        if not go or not await self.confirm(
                "Delete personal data?",
                "This permanently deletes your recent lookups, saved Bulk Runner results, the personal data you "
                "typed into request bodies, and the downloads listed. **It can't be undone.**",
                "Delete", "negative"):
            return
        problems = await run.io_bound(local_data.delete_all, WS.settings)
        ui.clipboard.write("")
        WS.reload()  # bodies come back from the files, with the personal values blank
        self.render_tree.refresh()
        self.render_recent.refresh()
        c = self.collection()
        if c and not self.dirty and c.find_request(self.current.id) is not None:
            self.load_request(c.find_request(self.current.id).clone(), c.id)
        if problems:
            ui.notify("Some files couldn't be deleted (close them and try again): " + "; ".join(problems),
                      type="warning", multi_line=True, timeout=0, close_button=True)
        else:
            ui.notify("Personal data deleted from this computer", type="positive")

    # ------------------------------------------------------- recent lookups
    @ui.refreshable_method
    def render_recent(self) -> None:
        entries = support.load_recent()[:10]
        if not entries:
            with ui.column().classes("p-3 gap-1"):
                ui.label("No recent lookups yet.").classes("text-sm")
                ui.label("Every request you send is listed here with the ids it used, so you can run it again. "
                         "Kept only on this computer.").classes("text-xs text-grey-7 max-w-sm")
            return
        with ui.list().props("dense").classes("min-w-[420px]"):
            for entry in entries:
                status = str(entry.get("status", ""))
                with ui.item(on_click=lambda e=entry: self.rerun_recent(e)).props("clickable v-close-popup"):
                    with ui.item_section().props("side"):
                        method_label(entry.get("method", "GET"), "w-12 text-right")
                    with ui.item_section():
                        ui.item_label(support.recent_title(entry)).classes("text-sm")
                        ui.item_label(" · ".join(x for x in (entry.get("case") and f"Case {entry['case']}",
                                                             entry.get("environment") or "no environment",
                                                             support.age_text(entry.get("when", "")))
                                                 if x)).props("caption")
                    with ui.item_section().props("side"):
                        color = "green" if status.startswith(("2", "3")) else "red"
                        ui.badge(status, color=color).props("outline")
        ui.separator()
        with ui.row().classes("w-full items-center px-3 py-1"):
            ui.label("Saved on this computer only.").classes("text-xs text-grey-7 flex-grow")
            ui.button("Clear", icon="delete_sweep", on_click=self.clear_recent).props("flat dense no-caps size=sm")

    def clear_recent(self) -> None:
        support.clear_recent()
        self.render_recent.refresh()
        ui.notify("Recent lookups cleared")

    async def rerun_recent(self, entry: dict) -> None:
        self.recent_menu.close()
        if self.dirty and not await self.confirm("Discard changes?", "The open request has unsaved changes.",
                                                 "Discard changes", "negative"):
            return
        req = Request.from_dict(entry.get("request") or {})
        c = WS.collection_by_id(entry.get("collection_id"))
        original = c.find_request(entry.get("request_id", "")) if c else None
        if original is not None and original.auth.type not in ("inherit", "none"):
            req.auth = copy.deepcopy(original.auth)  # its own credentials were not stored with the lookup
        env = WS.environment_by_id(entry.get("environment_id"))
        if env is not None and env.id != self.env_id:
            self.env_select.set_value(env.id)
            ui.notify(f"Switched to environment '{env.name}'", timeout=2000)
        elif env is None and entry.get("environment"):
            ui.notify(f"Environment '{entry['environment']}' no longer exists: using the selected one.",
                      type="warning")
        self.load_request(req, c.id if c else None)
        self.rerun_entry = entry  # so the re-run keeps its name and ids under Recent
        self.tabs.set_value("Request")
        await self.send_current()

    # ============================================================ bulk runner
    def build_runner_panel(self) -> None:
        ui.markdown("Run one or more saved requests **once per row** of a CSV file. Each CSV column fills the "
                    "`{{variable}}` with the same name, e.g. a column `user_id` fills `{{user_id}}`.") \
            .classes("text-sm text-grey-8")
        self.help_button("bulk", label=True)
        with ui.row().classes("w-full gap-4 items-stretch"):
            with ui.card().classes("flex-1 min-w-[320px]").props("flat bordered"):
                ui.label("1. What to run").classes("font-semibold")
                self.run_collection = ui.select({}, label="Collection", on_change=self.on_run_collection) \
                    .props("outlined dense").classes("w-full")
                self.run_requests = ui.select({}, label="Request(s), run in this order for each row", multiple=True,
                                              on_change=lambda: self.update_runner_check()) \
                    .props("outlined dense use-chips").classes("w-full")
                ui.label("Uses the environment selected at the top of the page.").classes("text-xs text-grey-7")
            with ui.card().classes("flex-1 min-w-[320px]").props("flat bordered"):
                ui.label("2. Data file (CSV)").classes("font-semibold")
                self.run_upload = ui.upload(auto_upload=True, on_upload=self.on_csv_upload, max_files=1) \
                    .props('accept=".csv,.txt" flat bordered label="Choose or drop a CSV file"').classes("w-full")
                self.csv_info = ui.label("No file loaded.").classes("text-sm text-grey-7")
            with ui.card().classes("flex-1 min-w-[320px]").props("flat bordered"):
                ui.label("3. Options").classes("font-semibold")
                with ui.row().classes("w-full no-wrap gap-2"):
                    self.opt_expect = ui.input("Expected status", placeholder="blank = any success") \
                        .props("outlined dense").classes("flex-1").tooltip('e.g. 200, 2xx or "200, 201"')
                    self.opt_delay = ui.number("Delay between calls (ms)", value=250, min=0, step=50) \
                        .props("outlined dense").classes("flex-1")
                self.opt_extract = ui.input("Save from response (optional)", placeholder="id=id, name=name_display") \
                    .props("outlined dense").classes("w-full") \
                    .tooltip("name=path pairs. Values become columns in the results and {{variables}} for the "
                             "next request in the same row.")
                with ui.row().classes("gap-4"):
                    self.opt_stop = ui.switch("Stop on first failure")
                    self.opt_retry = ui.switch("Retry when rate-limited (429)", value=True)

        self.csv_check = ui.column().classes("w-full gap-1 mt-2")
        self.csv_preview = ui.table(rows=[], columns=[], row_key="_n").props("dense flat bordered") \
            .classes("w-full mt-1")
        self.csv_preview.set_visibility(False)

        with ui.row().classes("w-full items-center gap-2 mt-3"):
            ui.button("Preview first row", icon="visibility", on_click=self.preview_run).props("outline no-caps")
            self.run_btn = ui.button("Run", icon="play_arrow", on_click=self.start_run).props("no-caps unelevated")
            self.stop_btn = ui.button("Stop", icon="stop", on_click=self.stop_run).props("no-caps color=red outline")
            self.stop_btn.set_visibility(False)
            ui.space()
            self.only_failures = ui.switch("Show failures only", on_change=lambda: self._render_results(force=True))
            ui.button("Download results", icon="download", on_click=self.download_results).props("flat no-caps")
            ui.button("Saved runs", icon="history", on_click=self.saved_runs).props("flat no-caps") \
                .tooltip("Earlier runs are saved encrypted on this computer. Download one as a CSV here.")
        self.progress = ui.linear_progress(value=0, show_value=False).classes("mt-2")
        self.progress_label = ui.label("").classes("text-sm")
        self.results_table = ui.table(rows=[], columns=[
            {"name": "row", "label": "Row", "field": "row", "align": "left", "sortable": True},
            {"name": "request", "label": "Request", "field": "request", "align": "left"},
            {"name": "status", "label": "Status", "field": "status", "align": "left", "sortable": True},
            {"name": "result", "label": "Result", "field": "result", "align": "left", "sortable": True},
            {"name": "time", "label": "ms", "field": "time", "align": "right", "sortable": True},
            {"name": "inputs", "label": "Inputs", "field": "inputs", "align": "left"},
            {"name": "details", "label": "Details (click a row for the full response)", "field": "details",
             "align": "left", "style": "max-width: 480px; white-space: normal; word-break: break-word"},
        ], row_key="idx", pagination=50).props("dense flat bordered").classes("w-full")
        self.results_table.add_slot("body-cell-result", """
            <q-td :props="props"><q-badge :color="props.value === 'PASS' ? 'green' : 'red'" :label="props.value"/></q-td>
        """)
        self.results_table.on("rowClick", self.on_result_click)
        self.refresh_collection_options()

    def refresh_collection_options(self) -> None:
        for name in ("run_collection", "test_collection", "clean_collection"):
            sel = getattr(self, name, None)  # the tool panels are built after the Bulk Runner
            if sel is None:
                continue
            sel.options = {c.id: c.name for c in WS.collections}
            if sel.value not in sel.options:
                sel.value = None
            sel.update()
        if getattr(self, "test_folder", None) is not None:
            self.refresh_test_folders()
        self.refresh_request_options()

    def refresh_request_options(self) -> None:
        c = WS.collection_by_id(self.run_collection.value)
        opts = {r.id: f"{r.method}  {' / '.join(t + [r.name])}" for t, r in c.walk()} if c else {}
        self.run_requests.options = opts
        self.run_requests.value = [v for v in (self.run_requests.value or []) if v in opts]
        self.run_requests.update()
        self.update_runner_check()

    def on_run_collection(self, e) -> None:
        self.run_requests.value = []
        self.refresh_request_options()

    def selected_run_requests(self) -> list[Request]:
        c = WS.collection_by_id(self.run_collection.value)
        if not c:
            return []
        by_id = {r.id: r for _, r in c.walk()}
        return [by_id[i] for i in (self.run_requests.value or []) if i in by_id]

    async def on_csv_upload(self, e) -> None:
        data = await e.file.read()
        self.run_columns, self.run_rows = runner.read_csv_bytes(data)
        self.run_file = e.file.name
        self.run_upload.reset()
        self.csv_info.text = f"{self.run_file}: {len(self.run_rows)} row(s), columns: {', '.join(self.run_columns)}"
        preview = [{"_n": i, **row} for i, row in enumerate(self.run_rows[:5], start=1)]
        self.csv_preview.columns = [{"name": "_n", "label": "#", "field": "_n", "align": "left"}] + \
            [{"name": c, "label": c, "field": c, "align": "left"} for c in self.run_columns]
        self.csv_preview.rows = preview
        self.csv_preview.set_visibility(bool(preview))
        self.csv_preview.update()
        self.update_runner_check()

    def update_runner_check(self) -> None:
        if not hasattr(self, "csv_check"):
            return
        self.csv_check.clear()
        reqs = self.selected_run_requests()
        if not reqs:
            return
        c = WS.collection_by_id(self.run_collection.value)
        extract_names = {n for n, _ in runner.parse_extract(self.opt_extract.value or "")}
        sample = self.run_rows[0] if self.run_rows else {c_: "x" for c_ in self.run_columns}
        needed, missing = set(), set()
        for r in reqs:
            needed |= request_variables(r, c, self.env())
            missing |= missing_variables(r, c, self.env(), sample) - extract_names
        with self.csv_check:
            with ui.row().classes("items-center gap-1"):
                ui.label("Variables used:").classes("text-sm")
                for v in sorted(needed):
                    source = "CSV" if v in self.run_columns else "extracted" if v in extract_names else \
                        "missing" if v in missing else "environment/collection"
                    color = {"CSV": "green", "missing": "red", "extracted": "purple"}.get(source, "blue-grey")
                    ui.chip(v, color=color, text_color="white").props("dense square").tooltip(f"from {source}")
            if missing:
                ui.label("Red variables are not in the CSV, the environment or the collection; those requests "
                         "will fail.").classes("text-sm text-red-8")

    def _run_options(self) -> runner.RunOptions:
        return runner.RunOptions(delay_ms=int(self.opt_delay.value or 0), expected_status=self.opt_expect.value or "",
                                 extract=self.opt_extract.value or "", stop_on_error=self.opt_stop.value,
                                 retry_on_429=self.opt_retry.value)

    def preview_run(self) -> None:
        reqs = self.selected_run_requests()
        if not reqs or not self.run_rows:
            ui.notify("Pick request(s) and load a CSV first", type="warning")
            return
        c = WS.collection_by_id(self.run_collection.value)
        parts = [f"Row 1 of {len(self.run_rows)}: {self.run_rows[0]}", ""]
        for r in reqs:
            rr = engine.resolve(r, c, self.env(), self.run_rows[0])
            parts += [f"--- {r.name} ---", rr.describe(), ""]
        self.show_text("Preview — nothing has been sent", "\n".join(parts))

    async def start_run(self) -> None:
        reqs = self.selected_run_requests()
        c = WS.collection_by_id(self.run_collection.value)
        if not c or not reqs:
            ui.notify("Pick a collection and at least one request", type="warning")
            return
        if not self.run_rows:
            ui.notify("Load a CSV file first", type="warning")
            return
        env = self.env()
        writes = sorted({r.method for r in reqs} & WRITE_METHODS)
        total = len(self.run_rows) * len(reqs)
        if writes:
            ok = await self.confirm(
                "This run will change data",
                f"You are about to send up to **{total}** request(s), including **{', '.join(writes)}**, using "
                f"environment **{env.name if env else '(none)'}**.\n\nTip: use *Preview first row* and try a CSV "
                f"with 1–2 rows first.", "Run it", "negative")
            if not ok:
                return
        self.run_results = []
        self._shown_results = -1
        self._run_total = total
        self.run_cancel = threading.Event()
        self.running = True
        self.run_btn.disable()
        self.stop_btn.set_visibility(True)
        try:
            await run.io_bound(runner.run, c, reqs, env, self.run_rows, self._run_options(), WS.settings,
                               self.run_results.append, self.run_cancel)
        finally:
            self.running = False
            self.run_btn.enable()
            self.stop_btn.set_visibility(False)
        self._render_results(force=True)
        if self.run_results:
            path = runner.save_results(self.run_results, WS.settings, (f"case-{self.case_no}_" if self.case_no
                                                                      else "") + f"{c.name}_{reqs[0].name}")
            failed = sum(1 for r in self.run_results if not r.passed)
            stopped = " (stopped early)" if self.run_cancel.is_set() else ""
            ui.notify(f"Run finished{stopped}: {len(self.run_results) - failed} passed, {failed} failed. "
                      f"Saved {path.name}", type="positive" if not failed else "warning", timeout=8000)

    def stop_run(self) -> None:
        if self.run_cancel:
            self.run_cancel.set()
            ui.notify("Stopping after the current request…")

    def poll_runner(self) -> None:
        if self.running:
            self._render_results()
        if self.testing:
            self.render_tests()

    def _render_results(self, force: bool = False) -> None:
        n = len(self.run_results)
        if n == self._shown_results and not force:
            return
        self._shown_results = n
        total = getattr(self, "_run_total", n) or 1
        failed = sum(1 for r in self.run_results if not r.passed)
        self.progress.value = min(n / total, 1.0)
        state = "Running" if self.running else "Done"
        self.progress_label.text = f"{state}: {n} of up to {total} request(s) · {n - failed} passed · {failed} failed"
        rows = []
        for idx, r in enumerate(self.run_results):
            if self.only_failures.value and r.passed:
                continue
            rows.append({**r.as_table_row(), "idx": idx})
        self.results_table.rows = rows
        self.results_table.update()

    def on_result_click(self, e) -> None:
        try:
            row = e.args[1]
            step = self.run_results[row["idx"]]
        except (IndexError, KeyError, TypeError):
            return
        body = privacy.mask_text(step.response, True)
        extracted = {k: (privacy.HIDDEN if privacy.is_personal_field(k) else v) for k, v in step.extracted.items()}
        text = (f"Row {step.row} · {step.request}\n{step.method} {step.url}\nStatus: {step.status}  "
                f"Result: {'PASS' if step.passed else 'FAIL'}  ({step.elapsed_ms} ms)\n"
                f"{('Error: ' + step.error) if step.error else ''}\nInputs: {step.inputs}\n"
                f"Extracted: {extracted}\n\n{body}")
        self.show_text(f"Row {step.row} details", text)

    def download_results(self) -> None:
        if not self.run_results:
            ui.notify("No results yet", type="warning")
            return
        ui.download.content(runner.results_to_csv(self.run_results).encode("utf-8-sig"), "bulk_run_results.csv")

    def saved_runs(self) -> None:
        """Saved Bulk Runner results are encrypted (vault.py), so they are opened from here, not from the folder."""
        files = sorted(WS.settings.results_path.glob("*.csv"), reverse=True)[:50]

        def download(path: Path) -> None:
            try:
                text = runner.read_saved_results(path)
            except (OSError, vault.VaultError) as exc:
                ui.notify(f"Couldn't open {path.name}: {exc}", type="negative")
                return
            ui.download.content(text.encode("utf-8-sig"), path.name)

        def delete(path: Path, row) -> None:
            path.unlink(missing_ok=True)
            row.delete()

        with ui.dialog() as dialog, ui.card().classes("w-[560px] max-w-full"):
            ui.label("Saved runs").classes("text-lg font-semibold")
            ui.label("Kept encrypted on this computer. Personal fields are hidden in them.") \
                .classes("text-sm text-grey-7")
            if not files:
                ui.label("No saved runs yet.").classes("text-sm")
            with ui.column().classes("w-full gap-0 max-h-[60vh] overflow-auto"):
                for f in files:
                    with ui.row().classes("w-full items-center no-wrap gap-1") as row:
                        ui.label(f.stem).classes("text-sm flex-grow truncate")
                        ui.button(icon="download", on_click=lambda f=f: download(f)) \
                            .props("flat round dense").tooltip("Download as CSV")
                        ui.button(icon="delete", on_click=lambda f=f, row=row: delete(f, row)) \
                            .props("flat round dense color=grey").tooltip("Delete")
            with ui.row().classes("w-full justify-end"):
                ui.button("Close", on_click=dialog.close).props("flat no-caps")
        dialog.open()

    def open_folder(self, path: Path) -> None:
        try:
            if sys.platform == "win32":
                os.startfile(path)  # noqa: S606 - opens Explorer on the user's own machine
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(path)])  # noqa: S603,S607 - opens Finder
            else:
                subprocess.Popen(["xdg-open", str(path)])  # noqa: S603,S607
        except OSError as exc:
            ui.notify(f"{path} ({exc})")

    # ================================================================ database
    def build_db_panel(self) -> None:
        self.db_filter = ""
        self.db_items: list[dict] = []
        self.db_seen = 0
        self.db_was_running = DB_RUNNER.running
        with ui.row().classes("w-full gap-4 items-start no-wrap"):
            with ui.card().classes("flex-1 min-w-[420px]").props("flat bordered"):
                with ui.row().classes("w-full items-center no-wrap"):
                    ui.icon("storage", color="primary")
                    ui.label("Databases").classes("text-lg font-semibold")
                    ui.space()
                    ui.button(icon="refresh", on_click=self.load_db_items).props("flat round dense") \
                        .tooltip("Reload the list")
                    ui.button(icon="folder_open", on_click=self.open_db_folder).props("flat round dense") \
                        .tooltip("Open the connections folder")
                ui.input(placeholder="Filter databases…", on_change=self.on_db_filter) \
                    .props("dense outlined clearable").classes("w-full")
                with ui.scroll_area().classes("w-full").style("height: calc(100vh - 290px)"):
                    self.render_db_list()
            with ui.column().classes("w-[420px] gap-3"):
                with ui.card().classes("w-full").props("flat bordered"):
                    self.render_db_signin()
                    self.db_log = ui.log(max_lines=2000).classes("w-full h-56 text-xs")
                    self.db_log.push("\n".join(DB_RUNNER.lines) or "Output from the sign-in commands shows here.")
                    self.db_seen = DB_RUNNER.count
                with ui.card().classes("w-full").props("flat bordered"):
                    self.build_db_setup()
        self.load_db_items()
        ui.timer(0.5, self.poll_db)
        ui.timer(20, self.load_db_items)

    def db_configured(self) -> bool:
        return bool(WS.settings.db_connections_dir.strip())

    def load_db_items(self) -> None:
        self.db_items = launcher.list_connections(WS.settings.db_connections_dir) if self.db_configured() else []
        self.render_db_list.refresh()

    def on_db_filter(self, e) -> None:
        self.db_filter = (e.value or "").strip().lower()
        self.render_db_list.refresh()

    def open_db_folder(self) -> None:
        folder = Path(WS.settings.db_connections_dir).expanduser()
        if not self.db_configured() or not folder.is_dir():
            ui.notify("Set the connections folder under Setup first.", type="warning")
            return
        self.open_folder(folder)

    @ui.refreshable_method
    def render_db_list(self) -> None:
        s = WS.settings
        if not self.db_configured():
            ui.markdown(
                "Open a database in your database app (e.g. **Sequel Ace**) with one click.\n\n"
                "1. Under **Setup** (right), type the commands you normally run in Terminal to sign in, "
                "one per line, and the folder they run in.\n"
                "2. Set the **connections folder**: the folder where the sign-in puts one file per database.\n"
                "3. Click **Sign in**, then click a database here.\n\n"
                "These settings are saved only on this computer.").classes("text-sm")
            return
        folder = Path(s.db_connections_dir).expanduser()
        if not folder.is_dir():
            ui.label(f"Folder not found: {folder}").classes("text-orange-9 text-sm")
            ui.label("Sign in first (it may create the folder), or fix the path under Setup.") \
                .classes("text-xs text-grey-7")
            return
        items = self.db_items
        if not items:
            ui.label("No connection files yet. Click Sign in.").classes("text-grey-7 text-sm")
            return
        newest = max(i["modified"] for i in items)
        ui.label(f"{len(items)} databases · files updated {launcher.age_text(time.time() - newest)}") \
            .classes("text-xs text-grey-7")
        shown = [i for i in items if not self.db_filter
                 or self.db_filter in f"{i['group']} {i['name']}".lower()]
        with ui.list().props("dense separator").classes("w-full"):
            for item in shown[:500]:
                with ui.item(on_click=lambda i=item: self.open_db_item(i)).classes("req-item").props("clickable"):
                    with ui.item_section().props("avatar"):
                        ui.icon("dns", color="primary", size="xs")
                    with ui.item_section():
                        ui.item_label(item["name"])
                        if item["group"]:
                            ui.item_label(item["group"]).props("caption")
                    with ui.item_section().props("side"):
                        ui.icon("open_in_new", size="xs").tooltip(
                            f"Open in {s.db_open_with or 'its default app'}")
        if len(shown) > 500:
            ui.label(f"Showing 500 of {len(shown)}. Type in the filter to narrow it down.") \
                .classes("text-xs text-grey-7")
        elif not shown:
            ui.label("Nothing matches the filter.").classes("text-grey-7 text-sm")

    async def open_db_item(self, item: dict) -> None:
        ui.notify(f"Opening {item['name']}…", timeout=1500)
        try:
            # off the UI thread: on Windows, a file type with no app shows a "Pick an app" box that blocks the call
            await run.io_bound(launcher.open_path, item["path"],
                               WS.settings.db_open_with if sys.platform == "darwin" else "")
        except OSError as e:
            ui.notify(f"Couldn't open {item['file']}: {e}", type="negative", multi_line=True)

    @ui.refreshable_method
    def render_db_signin(self) -> None:
        s = WS.settings
        commands = launcher.parse_commands(s.db_signin_commands)
        with ui.row().classes("w-full items-center no-wrap"):
            ui.label("Sign in").classes("text-lg font-semibold")
            ui.space()
            if DB_RUNNER.running:
                ui.button("Stop", icon="stop", on_click=self.stop_db_signin) \
                    .props("flat dense no-caps color=negative")
            else:
                ui.button("Sign in", icon="login", on_click=self.start_db_signin) \
                    .props("dense no-caps color=primary").set_enabled(bool(commands))
        if not commands:
            ui.label("Add your sign-in commands under Setup.").classes("text-xs text-grey-7")
            return
        if s.db_use_terminal:
            ui.label("Runs in a Terminal window. Come back here when it's done and refresh the list.") \
                .classes("text-xs text-grey-7")
        icons = {"waiting": ("schedule", "grey"), "ok": ("check_circle", "green"), "failed": ("error", "negative"),
                 "stopped": ("stop_circle", "orange"), "skipped": ("remove_circle_outline", "grey")}
        steps = DB_RUNNER.steps if [x["command"] for x in DB_RUNNER.steps] == commands \
            else [{"command": c, "status": "waiting"} for c in commands]
        for n, step in enumerate(steps, 1):
            with ui.row().classes("w-full items-start no-wrap gap-2"):
                if step["status"] == "running":
                    ui.spinner(size="xs").classes("mt-1")
                else:
                    icon, color = icons.get(step["status"], icons["waiting"])
                    ui.icon(icon, color=color, size="xs").classes("mt-1")
                ui.label(f"{n}. {step['command']}").classes("text-xs font-mono break-all")
        if DB_RUNNER.running:
            ui.label("If a browser window opens, finish signing in there, then come back.") \
                .classes("text-xs text-grey-7")

    def start_db_signin(self) -> None:
        s = WS.settings
        commands = launcher.parse_commands(s.db_signin_commands)
        try:
            if s.db_use_terminal:
                launcher.open_in_terminal(commands, s.db_tool_folder)
                ui.notify("Opened a Terminal window", timeout=2000)
                return
            DB_RUNNER.start(commands, s.db_tool_folder)
        except (OSError, ValueError, RuntimeError) as e:
            ui.notify(str(e), type="negative", multi_line=True)
            return
        self.db_log.clear()
        self.db_seen = 0
        self.db_was_running = True
        self.render_db_signin.refresh()

    def stop_db_signin(self) -> None:
        DB_RUNNER.stop()
        ui.notify("Stopping…", timeout=1000)

    def poll_db(self) -> None:
        lines = DB_RUNNER.new_lines(self.db_seen)
        if lines:
            self.db_log.push("\n".join(lines))
            self.db_seen = DB_RUNNER.count
        if DB_RUNNER.running:
            self.db_was_running = True
            self.render_db_signin.refresh()
        elif self.db_was_running:
            self.db_was_running = False
            self.render_db_signin.refresh()
            self.load_db_items()
            if any(x["status"] == "failed" for x in DB_RUNNER.steps):
                ui.notify("Sign-in failed. See the output.", type="negative")
            elif DB_RUNNER.steps and all(x["status"] == "ok" for x in DB_RUNNER.steps):
                ui.notify("Signed in. Pick a database.", type="positive")

    def build_db_setup(self) -> None:
        s = WS.settings
        draft = {k: getattr(s, k) for k in ("db_tool_folder", "db_signin_commands", "db_connections_dir",
                                            "db_open_with", "db_use_terminal")}
        with ui.expansion("Setup", icon="settings", value=not self.db_configured()).classes("w-full") \
                .props("dense"):
            ui.label("Saved only on this computer, in your settings file.").classes("text-xs text-grey-7")
            ui.input("Folder the commands run in", value=draft["db_tool_folder"],
                     placeholder="e.g. ~/Downloads/your-access-tool",
                     on_change=lambda e: draft.update(db_tool_folder=e.value)) \
                .props("outlined dense").classes("w-full")
            ui.textarea("Sign-in commands (one per line, run in order)", value=draft["db_signin_commands"],
                        placeholder="e.g.\naws sso login --profile your-profile\nyour-access-command",
                        on_change=lambda e: draft.update(db_signin_commands=e.value)) \
                .props("outlined dense autogrow").classes("w-full font-mono")
            ui.input("Connections folder (one file per database)", value=draft["db_connections_dir"],
                     placeholder="e.g. ~/Documents/your-connections",
                     on_change=lambda e: draft.update(db_connections_dir=e.value)) \
                .props("outlined dense").classes("w-full")
            if sys.platform == "darwin":
                ui.input("Open with (Mac app name, blank = the file's default app)", value=draft["db_open_with"],
                         placeholder="Sequel Ace", on_change=lambda e: draft.update(db_open_with=e.value)) \
                    .props("outlined dense").classes("w-full")
            ui.switch("Run in a Terminal window instead (use this if a command asks you to type something)",
                      value=draft["db_use_terminal"], on_change=lambda e: draft.update(db_use_terminal=e.value)) \
                .classes("text-sm")
            with ui.row().classes("w-full justify-end"):
                ui.button("Save", icon="save", on_click=lambda: self.save_db_setup(draft)).props("no-caps dense")

    def save_db_setup(self, draft: dict) -> None:
        for key, value in draft.items():
            if isinstance(value, str) and key != "db_signin_commands":
                value = value.strip()
            setattr(WS.settings, key, value)
        save_settings(WS.settings)
        self.load_db_items()
        self.render_db_signin.refresh()
        ui.notify("Saved", type="positive", timeout=1000)

    # ============================================================ environments
    def build_env_panel(self) -> None:
        with ui.row().classes("w-full no-wrap gap-4 items-start"):
            with ui.card().classes("w-80 shrink-0 g-envs").props("flat bordered"):
                with ui.row().classes("w-full items-center no-wrap gap-1"):
                    ui.label("Environments").classes("font-semibold")
                    self.help_button("environments")
                    ui.space()
                    ui.button(icon="network_check", on_click=self.test_all_environments) \
                        .props("flat round dense").tooltip("Test all: check every environment's keys work")
                    ui.button(icon="add", on_click=self.new_environment).props("flat round dense") \
                        .tooltip("New environment")
                    ui.button(icon="upload_file", on_click=self.open_import).props("flat round dense") \
                        .tooltip("Import")
                ui.label("One per district / SIS connection. Holds base URLs, ids and credentials.") \
                    .classes("text-xs text-grey-7")
                self.render_env_list()
            self.env_editor = ui.column().classes("flex-grow")
            with self.env_editor:
                ui.label("Pick an environment on the left to edit it.").classes("text-grey-7")

    @ui.refreshable_method
    def render_env_list(self) -> None:
        with ui.list().props("dense separator").classes("w-full"):
            for env in WS.environments:
                active = self.env_edit is not None and self.env_edit.id == env.id
                with ui.item(on_click=lambda env=env: self.edit_environment(env)) \
                        .classes(f"req-item {'active' if active else ''}").props("clickable"):
                    with ui.item_section():
                        ui.item_label(env.name)
                        captions = (["in use"] if env.id == self.env_id else []) + \
                            ([f"auth: {env.auth.type}"] if env.auth.type != "inherit" else [])
                        if captions:
                            ui.item_label(" · ".join(captions)).props("caption")
                    health = self.env_health.get(env.id)
                    if health is not None:
                        with ui.item_section().props("side"):
                            ui.icon("check_circle" if health.ok else "error", size="xs",
                                    color="green" if health.ok else "red") \
                                .tooltip(health.summary + (f" - {health.tip}" if health.tip else ""))

    async def new_environment(self) -> None:
        name = await self.prompt("New environment", "Name (e.g. 'Springfield USD - PowerSchool OneRoster 1.1')")
        if name:
            env = Environment(name=name)
            WS.save_environment(env)
            self.refresh_env_options()
            self.render_env_list.refresh()
            self.edit_environment(env)

    def edit_environment(self, env: Environment) -> None:
        work = Environment.from_dict(copy.deepcopy(env.to_dict()), env.path)
        self.env_edit = work
        self.render_env_list.refresh()
        self.env_editor.clear()
        with self.env_editor:
            with ui.row().classes("w-full items-center gap-2"):
                ui.input("Name", value=work.name, on_change=lambda e: setattr(work, "name", e.value)) \
                    .props("outlined dense").classes("flex-grow text-lg")
                ui.button("Use this environment", icon="check",
                          on_click=lambda: (self.env_select.set_value(work.id))).props("outline no-caps")
                test_btn = ui.button("Test connection", icon="network_check").props("outline no-caps") \
                    .tooltip("Sends one harmless request (e.g. 'Who am I') with these keys")
                test_btn.on_click(lambda: self.test_environment(work, test_btn))
                ui.button("Save", icon="save", on_click=lambda: self.save_environment(work)).props("no-caps unelevated")
                with ui.button(icon="more_vert").props("flat round"):
                    with ui.menu():
                        ui.menu_item("Duplicate (e.g. for another district)", lambda: self.duplicate_environment(work))
                        ui.menu_item("Show in the case list" if work.id in self.hidden_envs else
                                     "Hide from the case list",
                                     lambda: (self.set_env_hidden(work.id, work.id not in self.hidden_envs),
                                              ui.notify("Updated your case list"), self.edit_environment(work)))
                        ui.menu_item("Export for Postman", lambda: ui.download.content(
                            json.dumps(postman.export_environment(work), indent=2).encode(),
                            f"{work.name}.postman_environment.json"))
                        ui.menu_item("Delete", lambda: self.delete_environment(work)).classes("text-red-8")
            self.env_test_area = ui.column().classes("w-full gap-0")
            self.render_env_test(work.id)
            ui.textarea("Notes", value=work.description, on_change=lambda e: setattr(work, "description", e.value)) \
                .props("outlined dense autogrow").classes("w-full")
            def set_sign_in(choice: str) -> None:
                work.auth = cases.sign_in_auth(choice or "")
                have = {v.key for v in work.variables}
                for f in cases.SIGN_IN_FIELDS.get(choice or "", []):
                    if f not in have:
                        work.variables.append(KV(f, "", True, cases.is_secret(f)))
                ui.notify("Sign-in changed. Fill in any blank values, then Save.", timeout=4000)
                self.edit_environment(work)

            ui.select(cases.SIGN_IN, value=cases.sign_in_of(work.auth), label="How it signs in",
                      on_change=lambda e: set_sign_in(e.value)) \
                .props("outlined dense options-dense").classes("w-full max-w-3xl mt-2") \
                .tooltip("Use what the SIS connector shows: a token / auth URL means OAuth 2.0")
            self.help_button("signin", label=True)
            ui.label("Variables").classes("font-semibold mt-2")
            ui.label("Use them anywhere as {{name}}. Click the lock to mark a value as secret.") \
                .classes("text-xs text-grey-7")
            KVEditor(work.variables, secrets=True, key_label="Variable", add_label="Add variable")
            ui.label("Sign-in details (advanced, rarely needed)").classes("font-semibold mt-4")
            ui.label("Use this when a district's SIS needs a different auth method than the collection default, "
                     "e.g. an older OneRoster 1.1 server that still signs with OAuth 1.0 HMAC-SHA256.") \
                .classes("text-xs text-grey-7")
            AuthEditor(work.auth, inherit_label="No override (use the collection's auth)",
                       inherit_hint=lambda: "Requests use their collection's auth.",
                       token_requests=lambda: [r.name for c in WS.collections for _, r in c.walk()
                                               if "token" in r.name.lower() or "auth" in r.name.lower()])

    def save_environment(self, work: Environment) -> None:
        original = WS.environment_by_id(work.id)
        if original:
            original.name, original.description = work.name, work.description
            original.variables, original.auth = copy.deepcopy(work.variables), copy.deepcopy(work.auth)
            WS.save_environment(original)
            work.path = original.path
        else:
            WS.save_environment(work)
        engine.clear_token_cache()
        self.refresh_env_options()
        self.render_env_list.refresh()
        self.auth_editor.render()  # its sign-in may have changed
        self.update_var_warning()
        self.update_runner_check()
        ui.notify(f"Saved {work.name}", type="positive")

    def render_env_test(self, env_id: str) -> None:
        self.env_test_area.clear()
        health = self.env_health.get(env_id)
        if health is None:
            return
        with self.env_test_area:
            with ui.row().classes("items-center no-wrap gap-2"):
                ui.icon("check_circle" if health.ok else "error", color="green" if health.ok else "red")
                ui.label(health.summary).classes("font-medium " + ("text-green-8" if health.ok else "text-red-8"))
                if health.request:
                    ui.label(f"using {health.request}").classes("text-xs text-grey-7")
            if health.tip:
                ui.label(health.tip).classes("text-sm text-orange-9")

    async def test_environment(self, work: Environment, button=None) -> None:
        if button is not None:
            button.props("loading")
        try:
            self.env_health[work.id] = await run.io_bound(support.health_check, WS.collections, work, WS.settings)
        finally:
            if button is not None:
                button.props(remove="loading")
        if self.env_edit is not None and self.env_edit.id == work.id:
            self.render_env_test(work.id)
        self.render_env_list.refresh()

    async def test_all_environments(self) -> None:
        if not WS.environments:
            return
        note = ui.notification("Testing environments...", spinner=True, timeout=None)
        ok = 0
        for env in list(WS.environments):
            note.message = f"Testing {env.name}..."
            result = await run.io_bound(support.health_check, WS.collections, env, WS.settings)
            self.env_health[env.id] = result
            ok += result.ok
            self.render_env_list.refresh()
        note.message, note.spinner, note.timeout = (f"{ok} of {len(WS.environments)} environments connected "
                                                    "(hover a red icon to see why)"), False, 6
        note.type = "positive" if ok == len(WS.environments) else "warning"
        if self.env_edit is not None:
            self.render_env_test(self.env_edit.id)

    async def duplicate_environment(self, work: Environment) -> None:
        name = await self.prompt("Duplicate environment", "New name", work.name + " (copy)")
        if name:
            twin = Environment.from_dict(copy.deepcopy(work.to_dict()))
            twin.id, twin.name = Environment().id, name
            WS.save_environment(twin)
            self.refresh_env_options()
            self.render_env_list.refresh()
            self.edit_environment(twin)

    async def delete_environment(self, work: Environment) -> None:
        original = WS.environment_by_id(work.id)
        if original and await self.confirm("Delete environment?", f"Delete **{original.name}**?", "Delete", "negative"):
            WS.delete_environment(original)
            self.env_edit = None
            self.refresh_env_options()
            self.render_env_list.refresh()
            self.env_editor.clear()

    # ============================================================== AI & help
    # ============================================================ assistant (local AI)
    EXAMPLE_QUESTIONS = [
        "Which collections and environments do I have?",
        "Look up Schoology user 12345 and summarise who they are.",
        "In OneRoster 1.1, find the user with identifier 100234 and list their classes.",
        "What do our documents say about students missing from a course after a sync?",
    ]

    def build_assistant_panel(self) -> None:
        self.assistant: Assistant | None = None
        self.chat_busy = False
        self.ai_info: dict = {"version": None, "models": [], "checked": False, "installed": False}
        self.ai_switching = ""  # "starting" / "stopping" while the Start/Stop button works
        self.pulling: dict = {}  # model -> (status, fraction)
        with ui.row().classes("w-full gap-4 items-start no-wrap"):
            with ui.card().classes("flex-1 min-w-[460px] p-0 gap-0").props("flat bordered"):
                with ui.row().classes("w-full items-center px-3 py-2 border-b no-wrap"):
                    ui.icon("forum", color="primary")
                    ui.label("Assistant").classes("font-semibold")
                    ui.label("runs on this computer, nothing leaves it").classes("text-xs text-grey-7")
                    ui.space()
                    ui.button("New chat", icon="add_comment", on_click=self.new_chat).props("flat dense no-caps")
                with ui.scroll_area().classes("w-full").style("height: calc(100vh - 300px)") as self.chat_scroll:
                    self.chat_log = ui.column().classes("w-full gap-3 p-3")
                    with ui.row().classes("items-center gap-2 px-4 pb-3") as self.chat_status:
                        ui.spinner("dots", size="md", color="primary")
                        self.chat_status_label = ui.label("").classes("text-sm text-grey-7")
                    self.chat_status.set_visibility(False)
                self.chat_attachment: tuple[str, str, str] | None = None  # (name, text, description)
                self.render_attachment()
                with ui.row().classes("w-full items-end no-wrap gap-2 p-3 border-t"):
                    ui.button(icon="attach_file", on_click=self.open_attach_dialog).props("flat round") \
                        .tooltip("Attach a query result (CSV, JSON or text) to ask about. It stays on this computer.")
                    self.chat_input = ui.textarea(
                        placeholder="Ask about a user, section, sync error, ...  (Enter sends, Shift+Enter = new line)") \
                        .props("outlined dense autogrow rows=1").classes("flex-grow")
                    self.chat_input.on("keydown.enter.exact.prevent", self.send_chat)
                    self.chat_send_btn = ui.button(icon="send", on_click=self.send_chat).props("round color=primary")
            with ui.column().classes("w-96 gap-3"):
                with ui.card().classes("w-full").props("flat bordered"):
                    self.render_ai_status()
                with ui.card().classes("w-full").props("flat bordered"):
                    with ui.row().classes("w-full items-center"):
                        ui.label("Knowledge base").classes("text-lg font-semibold")
                        ui.space()
                        ui.button(icon="folder_open", on_click=lambda: self.open_folder(WS.settings.knowledge_path)) \
                            .props("flat round dense").tooltip("Open the knowledge folder")
                    ui.label("Runbooks, KB articles, API docs, Jira exports. The assistant searches them for every "
                             "question.").classes("text-xs text-grey-7")
                    ui.upload(multiple=True, auto_upload=True, on_upload=self.handle_kb_upload,
                              label="Add documents (PDF, Word, text, Markdown, HTML)") \
                        .props(f'accept="{",".join(sorted(KB_TYPES))}" flat bordered').classes("w-full")
                    self.render_kb_docs()
        self.render_chat_welcome()
        ui.timer(0.2, self.refresh_ai_status, once=True)

    # ------------------------------------------------------------- status card
    async def refresh_ai_status(self) -> None:
        # pick up the model the "Install Local AI" script saved while the app was already open
        disk = load_settings()
        for attr in ("ollama_url", "ollama_chat_model", "ollama_embed_model"):
            setattr(WS.settings, attr, getattr(disk, attr))
        client = Ollama(WS.settings.ollama_url)
        version = await run.io_bound(client.version)
        models = []
        if version:
            try:
                models = await run.io_bound(client.models)
            except OllamaError:
                pass
        installed = bool(version) or await run.io_bound(ollama_service.is_installed)
        self.ai_info = {"version": version, "models": models, "checked": True, "installed": installed}
        self.render_ai_status.refresh()

    @ui.refreshable_method
    def render_ai_status(self) -> None:
        info = self.ai_info
        with ui.row().classes("w-full items-center"):
            ui.label("Local AI (Ollama)").classes("text-lg font-semibold")
            ui.space()
            ui.button(icon="refresh", on_click=self.refresh_ai_status).props("flat round dense").tooltip("Check again")
        if not info["checked"]:
            ui.label("Checking...").classes("text-sm text-grey-7")
            return
        if self.ai_switching:
            with ui.row().classes("items-center gap-2"):
                ui.spinner(size="sm")
                ui.label(f"{self.ai_switching.capitalize()} Ollama…").classes("text-sm")
            return
        local = self.ollama_is_local()
        if not info["version"] and info["installed"] and local:
            ui.label("Ollama is off.").classes("text-orange-9 text-sm font-medium")
            ui.button("Start Ollama", icon="play_arrow", on_click=self.start_ollama)                 .props("no-caps color=primary")
            ui.label("Starts the local AI. It uses a lot of memory while it's on; click Stop when you're done.")                 .classes("text-xs text-grey-7")
            return
        if not info["version"]:
            ui.label("Ollama isn't running on this computer.").classes("text-orange-9 text-sm font-medium")
            ui.markdown(
                "The assistant needs **Ollama**, a free app that runs AI models locally.\n\n"
                "1. Double-click **Install Local AI (optional)** in the app folder "
                "(`.bat` on Windows, `.command` on Mac), **or** download it from "
                f"[ollama.com/download]({OLLAMA_DOWNLOAD_URL}).\n"
                "2. Make sure Ollama is running (llama icon in the taskbar / menu bar), then click refresh above."
            ).classes("text-sm")
            return
        installed = info["models"]
        with ui.row().classes("w-full items-center no-wrap"):
            ui.label(f"Ollama {info['version']} is running").classes("text-green-8 text-sm flex-grow")
            if local:
                ui.button("Stop", icon="stop", on_click=self.stop_ollama)                     .props("flat dense no-caps color=negative").tooltip("Stop Ollama and free its memory")
        for attr, label, hint in (
                ("ollama_chat_model", "Chat model", "qwen2.5:3b: fast, for laptops without a graphics card "
                                                    "(e.g. Intel Macs). llama3.1:8b: for Apple-chip Macs or "
                                                    "PCs with an NVIDIA card."),
                ("ollama_embed_model", "Document search model", "Turns documents into searchable vectors "
                                                                "(nomic-embed-text, ~270 MB).")):
            current = getattr(WS.settings, attr)
            options = sorted(set(installed) | {current})
            ui.select(options, value=current, label=label, with_input=True, new_value_mode="add-unique",
                      on_change=lambda e, attr=attr: self.set_ai_model(attr, e.value)) \
                .props("outlined dense options-dense").classes("w-full").tooltip(hint)
            client = Ollama(WS.settings.ollama_url)
            if current in self.pulling:
                status, frac = self.pulling[current]
                ui.label(f"Downloading {current}: {status}").classes("text-xs text-grey-7")
                ui.linear_progress(value=frac or 0, show_value=False).props("instant-feedback")
            elif not client.has_model(current, installed):
                with ui.row().classes("w-full items-center no-wrap gap-2"):
                    ui.label(f"{current} isn't downloaded yet.").classes("text-xs text-orange-9 flex-grow")
                    ui.button("Download", icon="download", on_click=lambda m=current: self.pull_model(m)) \
                        .props("dense no-caps color=primary")
        kb = open_kb(WS.settings)
        if kb.needs_rebuild:
            ui.label(f"Documents were indexed with '{kb.index_model}'. Rebuild to use "
                     f"'{WS.settings.ollama_embed_model}'.").classes("text-xs text-orange-9")
        ui.label("Safety switches under Tools > AI setup & Help apply here too (read-only by default).") \
            .classes("text-xs text-grey-7")

    def ollama_is_local(self) -> bool:
        return any(h in WS.settings.ollama_url for h in ("localhost", "127.0.0.1", "[::1]"))

    async def _wait_for_ollama(self, running: bool, seconds: int) -> bool:
        client = Ollama(WS.settings.ollama_url)
        for _ in range(seconds * 2):
            if bool(await run.io_bound(client.version)) == running:
                return True
            await asyncio.sleep(0.5)
        return False

    async def start_ollama(self) -> None:
        self.ai_switching = "starting"
        self.render_ai_status.refresh()
        try:
            await run.io_bound(ollama_service.start)
            ok = await self._wait_for_ollama(True, 45)
            if not ok:
                ui.notify("Ollama didn't start. Try opening the Ollama app yourself.", type="warning")
        except OSError as e:
            ui.notify(f"Couldn't start Ollama: {e}", type="negative", multi_line=True)
        finally:
            self.ai_switching = ""
            await self.refresh_ai_status()

    async def stop_ollama(self) -> None:
        if self.chat_busy or self.pulling:
            ui.notify("Wait for the current answer or download to finish first.", type="warning")
            return
        self.ai_switching = "stopping"
        self.render_ai_status.refresh()
        try:
            await run.io_bound(ollama_service.stop)
            if not await self._wait_for_ollama(False, 15):
                ui.notify("Ollama is still running (it may be set to restart by itself).", type="warning")
        finally:
            self.ai_switching = ""
            await self.refresh_ai_status()

    def set_ai_model(self, attr: str, value) -> None:
        value = (value or "").strip()
        if not value or value == getattr(WS.settings, attr):
            return
        setattr(WS.settings, attr, value)
        save_settings(WS.settings)
        if self.assistant:
            self.assistant.tools_supported = True  # re-check with the new model
        self.render_ai_status.refresh()
        self.render_kb_docs.refresh()

    async def pull_model(self, name: str) -> None:
        if name in self.pulling:
            return
        self.pulling[name] = ("starting", 0.0)
        self.render_ai_status.refresh()

        def progress(status: str, frac: float | None) -> None:
            self.pulling[name] = (status, frac if frac is not None else self.pulling.get(name, ("", 0))[1])

        timer = ui.timer(0.7, self.render_ai_status.refresh)
        try:
            await run.io_bound(Ollama(WS.settings.ollama_url).pull, name, progress)
            ui.notify(f"{name} downloaded", type="positive")
        except OllamaError as e:
            ui.notify(str(e), type="negative", multi_line=True, timeout=10000)
        finally:
            timer.cancel()
            self.pulling.pop(name, None)
            await self.refresh_ai_status()

    # ----------------------------------------------------------- knowledge base
    @ui.refreshable_method
    def render_kb_docs(self) -> None:
        kb = open_kb(WS.settings)
        kb.reload_if_changed()
        docs = kb.documents()
        if not docs:
            ui.label("No documents yet.").classes("text-sm text-grey-7")
            return
        ui.label(f"{len(docs)} document(s), {len(kb.chunks)} searchable passages").classes("text-xs text-grey-7")
        with ui.column().classes("w-full gap-0"):
            for d in sorted(docs, key=lambda d: d["name"].lower()):
                with ui.row().classes("w-full items-center no-wrap gap-1"):
                    ui.icon("description", size="xs").classes("text-grey-7")
                    ui.label(d["name"]).classes("text-sm truncate flex-grow").tooltip(
                        f"{d['chunks']} passages, added {d['added'].replace('T', ' ')}")
                    ui.button(icon="close", on_click=lambda n=d["name"]: self.remove_kb_doc(n)) \
                        .props("flat round dense size=sm").tooltip("Remove")
        with ui.row().classes("w-full justify-end"):
            ui.button("Rebuild", icon="sync", on_click=self.rebuild_kb).props("flat dense no-caps") \
                .tooltip("Re-read every document (needed after changing the document search model)")

    async def handle_kb_upload(self, e) -> None:
        name = e.file.name
        data = await e.file.read()
        note = ui.notification(f"Reading {name}...", spinner=True, timeout=None)
        try:
            n = await run.io_bound(open_kb(WS.settings).add, name, data)
            note.message, note.type, note.spinner, note.timeout = f"Added {name} ({n} passages)", "positive", False, 3
        except (OllamaError, ValueError, OSError) as exc:
            note.dismiss()
            hint = "" if self.ai_info.get("version") else " Is Ollama running?"
            ui.notify(f"{name}: {exc}{hint}", type="negative", multi_line=True, timeout=12000)
        self.render_kb_docs.refresh()

    async def remove_kb_doc(self, name: str) -> None:
        if not await self.confirm("Remove document?", f"Remove **{name}** from the knowledge base?", "Remove",
                                  "negative"):
            return
        await run.io_bound(open_kb(WS.settings).remove, name)
        self.render_kb_docs.refresh()

    async def rebuild_kb(self) -> None:
        note = ui.notification("Rebuilding the knowledge base...", spinner=True, timeout=None)
        try:
            n = await run.io_bound(open_kb(WS.settings).rebuild)
            note.message, note.type, note.spinner, note.timeout = f"Rebuilt: {n} passages", "positive", False, 3
        except (OllamaError, ValueError, OSError) as exc:
            note.dismiss()
            ui.notify(str(exc), type="negative", multi_line=True, timeout=12000)
        self.render_kb_docs.refresh()
        self.render_ai_status.refresh()

    # -------------------------------------------------------------------- chat
    def render_chat_welcome(self) -> None:
        with self.chat_log:
            with ui.column().classes("w-full items-center gap-2 py-6") as self.chat_welcome:
                ui.icon("forum", size="xl", color="primary")
                ui.label("Ask in plain English. The assistant can search your documents and call the API "
                         "using your saved requests and the environment selected at the top.") \
                    .classes("text-sm text-grey-7 text-center max-w-xl")
                with ui.row().classes("justify-center gap-2 max-w-2xl"):
                    for q in self.EXAMPLE_QUESTIONS:
                        ui.chip(q, on_click=lambda q=q: self.chat_input.set_value(q)) \
                            .props("outline clickable color=primary").classes("text-xs")

    @ui.refreshable_method
    def render_attachment(self) -> None:
        if not self.chat_attachment:
            return
        name, _, note = self.chat_attachment
        with ui.row().classes("w-full items-center no-wrap gap-2 px-3 pt-2"):
            ui.chip(f"{name} · {note}", icon="table_view", removable=True, on_value_change=self.remove_attachment) \
                .props("outline color=primary dense").classes("text-xs")
            ui.label("Included with every question until you remove it.").classes("text-xs text-grey-7")

    def open_attach_dialog(self) -> None:
        if not self.ollama_is_local():
            ui.notify("The assistant's AI isn't on this computer, so attached data would leave it. "
                      "Attaching is turned off.", type="warning", multi_line=True)
            return
        with self.dialog_host, ui.dialog() as d, ui.card().classes("w-[520px] max-w-full"):
            ui.label("Attach data").classes("text-lg font-medium")
            ui.markdown("Export a query result from your database app (e.g. Sequel Ace: **File → Export → CSV**), "
                        "then choose it here. The file is read into memory only: it isn't saved anywhere and "
                        "never leaves this computer.").classes("text-sm")
            ui.upload(auto_upload=True, max_files=1, on_upload=lambda e: self.handle_attachment(e, d)) \
                .props(f'accept="{",".join(support.ATTACH_TYPES)}" flat bordered label="Choose a CSV, JSON or text file"') \
                .classes("w-full")
            with ui.row().classes("w-full justify-end"):
                ui.button("Cancel", on_click=d.close).props("flat no-caps")
        d.on("hide", d.delete)
        d.open()

    async def handle_attachment(self, e, dialog) -> None:
        name = e.file.name
        data = await e.file.read()
        try:
            text, note = await run.io_bound(support.summarize_attachment, name, data)
        except (ValueError, UnicodeError) as exc:
            ui.notify(f"Couldn't read {name}: {exc}", type="negative")
            return
        self.chat_attachment = (name, text, note)
        self.get_assistant().attachment = (name, text)
        dialog.close()
        self.render_attachment.refresh()
        ui.notify(f"Attached {name}. Ask your question about it.", type="positive")

    def remove_attachment(self, *_) -> None:
        self.chat_attachment = None
        if self.assistant:
            self.assistant.attachment = None
        self.render_attachment.refresh()

    def new_chat(self) -> None:
        if self.chat_busy:
            return
        self.remove_attachment()
        if self.assistant:
            self.assistant.reset()
        self.chat_log.clear()
        self.chat_welcome = None
        self.render_chat_welcome()

    def get_assistant(self) -> Assistant:
        if self.assistant is None:
            self.assistant = Assistant(WS.settings)
        elif self.assistant.settings is not WS.settings:  # Settings dialog replaced the settings object
            messages, attachment = self.assistant.messages, self.assistant.attachment
            self.assistant = Assistant(WS.settings)
            self.assistant.messages, self.assistant.attachment = messages, attachment
        env = self.env()
        self.assistant.environment = env.name if env else None
        return self.assistant

    def chat_scroll_bottom(self) -> None:
        ui.timer(0.05, lambda: self.chat_scroll.scroll_to(percent=1.0), once=True)

    def add_bot_message(self, text: str, sources: list[dict] | None = None, kind: str = "") -> None:
        with self.chat_log, ui.column().classes("w-full gap-1 items-start"):
            if kind == "error":
                with ui.row().classes("items-start no-wrap gap-2 rc-bot-msg py-2"):
                    ui.icon("error_outline", color="negative")
                    ui.label(text).classes("text-sm whitespace-pre-wrap")
                return
            if kind == "notice":
                ui.label(text).classes("text-xs text-orange-9")
                return
            with ui.element("div").classes("rc-bot-msg"):
                ui.markdown(text or "_(no answer)_")
            if sources:
                self.source_chips(sources)

    def source_chips(self, sources: list[dict]) -> None:
        with ui.row().classes("gap-1 items-center"):
            ui.label("Documents:").classes("text-xs text-grey-7")
            for i, s in enumerate(sources, 1):
                with ui.chip(f"[{i}] {s['source']}", icon="description").props("dense outline size=sm"):
                    ui.tooltip(s["text"][:600]).classes("text-xs max-w-md whitespace-pre-wrap")

    def add_tool_step(self, name: str, args: dict, result: str) -> None:
        brief = ", ".join(f"{k}={json.dumps(v, ensure_ascii=False) if isinstance(v, dict) else v}"
                          for k, v in args.items() if k not in ("environment",))
        status = ""
        try:
            data = json.loads(result)
            if isinstance(data, dict):
                if data.get("error"):
                    status = "error"
                elif data.get("status"):
                    status = str(data["status"])
            pretty = json.dumps(data, indent=2, ensure_ascii=False)
        except ValueError:
            pretty = result
        ok = status not in ("error",) and not status.startswith(("4", "5"))
        with self.chat_log:
            with ui.expansion(icon="build" if ok else "warning").props("dense").classes(
                    "w-full text-xs border rounded" + ("" if ok else " text-orange-9")) as exp:
                with exp.add_slot("header"), ui.row().classes("items-center no-wrap gap-2 w-full"):
                    ui.icon("build" if ok else "warning", size="xs")
                    ui.label(name).classes("font-mono font-medium")
                    ui.label(brief).classes("font-mono text-grey-7 truncate flex-grow")
                    if status:
                        ui.badge(status, color="positive" if ok else "negative").props("outline")
                ui.code(pretty[:6000] + ("\n..." if len(pretty) > 6000 else ""), language="json") \
                    .classes("w-full text-xs")

    async def send_chat(self) -> None:
        text = (self.chat_input.value or "").strip()
        if not text or self.chat_busy:
            return
        if not self.ai_info.get("version"):
            await self.refresh_ai_status()
            if not self.ai_info.get("version"):
                ui.notify("Ollama isn't running. See the Local AI box on the right.", type="warning")
                return
        if not Ollama(WS.settings.ollama_url).has_model(WS.settings.ollama_chat_model, self.ai_info["models"]):
            ui.notify(f"Download the chat model '{WS.settings.ollama_chat_model}' first (box on the right).",
                      type="warning")
            return
        self.chat_busy = True
        self.chat_send_btn.props("loading")
        self.chat_input.value = ""
        if self.chat_welcome is not None:
            self.chat_welcome.delete()
            self.chat_welcome = None
        with self.chat_log, ui.row().classes("w-full justify-end"):
            ui.label(text).classes("rc-user-msg text-sm")
        self.chat_status_label.text = "Searching documents..."
        self.chat_status.set_visibility(True)
        self.chat_scroll_bottom()
        a = self.get_assistant()
        try:
            sources = await run.io_bound(a.begin_turn, text)
            answer = "I stopped after too many tool calls. Try a more specific question."
            bubble = None
            for _ in range(MAX_TOOL_ROUNDS):
                self.chat_status_label.text = f"Thinking ({WS.settings.ollama_chat_model})..."
                bubble = StreamBubble(self)  # shows the answer as it is written
                try:
                    msg = await run.io_bound(a.think, bubble.push)
                except BaseException:
                    bubble.remove()
                    bubble = None
                    raise
                if msg.get("notice"):
                    self.add_bot_message(msg["notice"], kind="notice")
                if not msg.get("tool_calls"):
                    answer = msg["content"]
                    break
                bubble.remove()  # it was a tool call, not an answer
                bubble = None
                for call in msg["tool_calls"]:
                    self.chat_status_label.text = f"Calling {call.get('function', {}).get('name', 'tool')}..."
                    name, args, result = await run.io_bound(a.call_tool, call)
                    self.add_tool_step(name, args, result)
                    self.chat_scroll_bottom()
            if bubble is not None:
                bubble.finish(strip_thinking(answer), sources)
            else:
                self.add_bot_message(answer, sources)
        except OllamaError as e:
            self.add_bot_message(str(e), kind="error")
        except Exception as e:  # keep the chat usable whatever happens
            log.exception("assistant failed")
            self.add_bot_message(f"Something went wrong: {type(e).__name__}: {e}", kind="error")
        finally:
            self.chat_status.set_visibility(False)
            self.chat_send_btn.props(remove="loading")
            self.chat_busy = False
            self.chat_scroll_bottom()

    def build_ai_panel(self) -> None:
        py = copilot_setup.python_path()
        frozen = getattr(sys, "frozen", False)
        mac = sys.platform == "darwin"
        mcpo = f'uvx mcpo --port 8000 --api-key "CHANGE-ME" -- "{py}" -m restclient.mcp_server'

        with ui.row().classes("w-full gap-4 items-start"):
            with ui.card().classes("flex-1 min-w-[420px]").props("flat bordered"):
                ui.label("Connect an AI assistant").classes("text-lg font-semibold")
                ui.markdown(
                    "The app includes an **MCP server** so an AI chat can list your collections, preview and "
                    "send saved requests, and run bulk jobs, using the same environments and credentials as this "
                    "app. Credentials marked secret are never shown to the AI.")
                if frozen:
                    ui.label("Note: the AI connection needs the Python (source) install of this app, not the stand-alone build.") \
                        .classes("text-orange-9 text-sm")
                ui.label("GitHub Copilot in VS Code").classes("text-base font-semibold mt-2")
                with ui.row().classes("items-center gap-2"):
                    ui.button("Set up Copilot for me", icon="auto_fix_high", on_click=self.setup_copilot) \
                        .props("no-caps color=primary").set_enabled(not frozen)
                    ui.label("then quit and reopen VS Code").classes("text-sm text-grey-7")
                save_folder = ("press **⌘ Shift G**, type `~/.copilot` and press **Enter**" if mac else
                               "type `%USERPROFILE%\\.copilot` in the folder box at the top and press **Enter**")
                ui.markdown(
                    "**Or do it by hand:**\n\n"
                    "1. In VS Code: **File → New Text File**.\n"
                    "2. Copy the box below (copy icon, top right) and paste it in. Your paths are already filled in.\n"
                    f"3. Save it ({'**⌘S**' if mac else '**Ctrl+S**'}). In the Save box, {save_folder}, name the file "
                    f"`mcp-config.json` and click **Save**. Full path: `{copilot_setup.copilot_config_path()}`.\n"
                    "   - If that file already exists with other servers, add only the `\"schoology-api-client\"` "
                    "part inside `\"mcpServers\"` (or use the button above, which does that for you).\n"
                    "4. Quit and reopen VS Code.\n"
                    f"5. Open Copilot Chat ({'**⌃⌘I**' if mac else '**Ctrl+Alt+I**'}), change the mode at the bottom "
                    "from **Ask** to **Agent**, and ask *\"Which collections and environments do I have?\"*. "
                    "Click **Allow** when Copilot asks to use a tool.")
                ui.code(copilot_setup.copilot_config_text(), language="json").classes("w-full")
                with ui.expansion("Older VS Code (no 'Copilot global' file)", icon="history").classes("w-full") \
                        .props("dense"):
                    ui.markdown(
                        f"Press **{'⌘' if mac else 'Ctrl+'} Shift P**, type `>MCP: Open User Configuration` (start "
                        "with the `>`), press **Enter**, then replace everything in the `mcp.json` that opens with:")
                    ui.code(copilot_setup.vscode_config_text(), language="json").classes("w-full")
                ui.markdown("**Open WebUI / other chatbots via mcpo** (turns the MCP server into an OpenAPI "
                            "tool server). Run this, then add `http://localhost:8000` as a *Tool Server*:")
                ui.code(mcpo, language="bash").classes("w-full")
                ui.markdown("**Claude Desktop / Cursor / others**: use the same command and arguments as the "
                            "Copilot example.")
                ui.markdown("**No AI subscription?** Use the **Assistant** tab: it runs a free local model "
                            "(Ollama) on this computer, with the same tools plus your uploaded documents.")
            with ui.card().classes("w-96").props("flat bordered"):
                ui.label("AI safety switches").classes("text-lg font-semibold")
                ui.label("By default the AI can only read (GET) using saved requests.").classes("text-sm text-grey-7")
                ui.switch("Allow AI to change data (POST/PUT/PATCH/DELETE)",
                          value=WS.settings.mcp_allow_write_methods,
                          on_change=lambda e: self._set_setting("mcp_allow_write_methods", e.value))
                ui.switch("Allow AI to call URLs that aren't saved in a collection",
                          value=WS.settings.mcp_allow_adhoc_requests,
                          on_change=lambda e: self._set_setting("mcp_allow_adhoc_requests", e.value))
                ui.label("Changes apply to the AI's next tool call.").classes("text-xs text-grey-7")
                ui.separator().classes("my-2")
                ui.label("Quick help").classes("text-lg font-semibold")
                ui.markdown(
                    "- **Pick an environment** (top right) for the district/SIS you're working on.\n"
                    "- Click a request on the left, fill in ids (or set them in the environment), press **Send**.\n"
                    "- `{{name}}` is a variable. Orange warnings list ones that aren't set.\n"
                    "- **Ctrl+S** saves, **Ctrl+Enter** sends (**⌘S** / **⌘Enter** on a Mac).\n"
                    "- **All pages** pulls every page of a OneRoster list.\n"
                    "- **Bulk Runner**: pick requests, load a CSV, preview, run, download results.\n"
                    "- **Recent** (next to New) re-runs your last lookups. **Copy for ticket** (on the response) "
                    "copies a summary with keys hidden.\n"
                    "- **Test connection** on the Environments tab checks a district's keys.\n"
                    f"- Your files live in `{app_home()}`.")
                with ui.row():
                    ui.button("Open data folder", icon="folder_open",
                              on_click=lambda: self.open_folder(app_home())).props("flat no-caps")
                ui.label(f"Version {__version__}").classes("text-xs text-grey-6")

    def setup_copilot(self) -> None:
        try:
            path, backup = copilot_setup.install_copilot_config()
        except (OSError, ValueError) as e:
            ui.notify(f"Couldn't set up Copilot: {e}", type="negative", multi_line=True, timeout=15000)
            return
        note = f" (your old file was backed up to {backup.name})" if backup else ""
        ui.notify(f"Done: saved {path}{note}. Quit and reopen VS Code, then use Copilot Chat in Agent mode.",
                  type="positive", multi_line=True, timeout=12000)

    def _set_setting(self, name: str, value) -> None:
        setattr(WS.settings, name, value)
        save_settings(WS.settings)
        ui.notify("Saved", timeout=800)

    # ================================================================ settings
    async def open_settings(self) -> None:
        s = copy.deepcopy(WS.settings)
        with self.dialog_host, ui.dialog() as d, ui.card().classes("w-[640px] max-w-full"):
            ui.label("Settings").classes("text-lg font-medium")
            ui.label("Folders (leave blank for the default). Point Collections at a shared drive so the whole "
                     "team uses the same collections; keep Environments local because they hold credentials.") \
                .classes("text-sm text-grey-7")
            for attr, label in (("collections_dir", "Collections folder"), ("environments_dir", "Environments folder"),
                                ("results_dir", "Bulk run results folder")):
                default = {"collections_dir": WS.settings.collections_path, "environments_dir": WS.settings.environments_path,
                           "results_dir": WS.settings.results_path}[attr]
                ui.input(label, value=getattr(s, attr), placeholder=str(default),
                         on_change=lambda e, attr=attr: setattr(s, attr, e.value)).props("outlined dense").classes("w-full")
            with ui.row().classes("w-full no-wrap gap-2"):
                ui.number("Timeout (seconds)", value=s.timeout_seconds, min=1, max=600,
                          on_change=lambda e: setattr(s, "timeout_seconds", float(e.value or 30))) \
                    .props("outlined dense").classes("flex-1")
                ui.number("Port", value=s.port, min=1024, max=65535, precision=0,
                          on_change=lambda e: setattr(s, "port", int(e.value or 8765))) \
                    .props("outlined dense").classes("flex-1").tooltip("Takes effect after restart")
            ui.switch("Use system certificates - Windows store / macOS Keychain (needed on most company networks; restart to apply)",
                      value=s.use_system_certificates, on_change=lambda e: setattr(s, "use_system_certificates", e.value))
            ui.switch("Verify SSL certificates (only turn off for testing)", value=s.verify_ssl,
                      on_change=lambda e: setattr(s, "verify_ssl", e.value))
            keychain = ui.switch(f"Keep keys and secrets in the {secret_store.store_name()} (recommended)",
                                 value=s.use_keychain, on_change=lambda e: setattr(s, "use_keychain", e.value))
            if not secret_store.available():
                keychain.disable()
                ui.label("No password store is available on this computer, so secrets stay in the environment "
                         "files.").classes("text-xs text-grey-7")
            ui.separator()
            ui.label("Personal data").classes("text-base font-medium")
            ui.switch("Show personal data (names, emails, birth dates...) in responses, and include it in Copy for "
                      "ticket, Copy and Download", value=s.show_personal_data,
                      on_change=lambda e: setattr(s, "show_personal_data", e.value))
            with ui.row().classes("items-start no-wrap gap-2 text-xs text-red-8"):
                ui.icon("warning", size="xs").classes("mt-[1px]")
                ui.label("When this is on, personal data is exposed on your screen, on your clipboard and in "
                         "downloaded files. You are responsible for protecting it: share it only in internal "
                         "tickets and delete copies when you're done. Keys and secrets stay hidden either way, "
                         "and nothing personal is ever sent to the AI.")
            ui.button("See and delete personal data on this computer", icon="delete_sweep",
                      on_click=self.personal_data_dialog).props("flat dense no-caps")
            ui.separator()
            with ui.row().classes("w-full items-center gap-2"):
                ui.label(f"Version {__version__}").classes("text-sm")
                ui.button("Check for updates", icon="system_update",
                          on_click=lambda: self.check_updates(quiet=False)).props("flat dense no-caps")
            with ui.row().classes("w-full justify-end"):
                ui.button("Cancel", on_click=lambda: d.submit(False)).props("flat no-caps")
                ui.button("Save", on_click=lambda: d.submit(True)).props("no-caps")
        ok = await d
        d.delete()
        if ok and s.show_personal_data and not WS.settings.show_personal_data and not await self.confirm(
                "Show personal data?",
                "Responses will show names, emails and other personal data, and **Copy for ticket, Copy and "
                "Download will include it**. You are responsible for protecting it: share it only in internal "
                "tickets and delete copies when you're done.", "I understand, show it", "negative"):
            s.show_personal_data = False
        if ok:
            keychain_changed = s.use_keychain != WS.settings.use_keychain
            save_settings(s)
            WS.settings = s
            WS.reload()
            self.show_personal = s.show_personal_data
            if self.last_result and self.last_resolved:
                self._render_response_text(self.last_resolved, self.last_result)
            if keychain_changed:  # move every environment's secrets into (or out of) the password store
                for env in WS.environments:
                    WS.save_environment(env)
                where = secret_store.store_name() if s.use_keychain else "the environment files"
                ui.notify(f"Secrets are now kept in {where}", type="positive")
            self.render_tree.refresh()
            self.refresh_env_options()
            self.refresh_collection_options()
            self.render_env_list.refresh()
            ui.notify("Settings saved", type="positive")

    # ================================================================= updates
    # ================================================================== team (share collections via GitHub)
    async def refresh_team(self, fetch: bool = False) -> None:
        if not self.team_enabled or self.team_busy:
            return
        self.team_seen = WS.version
        try:
            st = await run.io_bound(team.status, fetch)
        except team.TeamError as exc:
            st = team.TeamStatus(message=str(exc))
        self.team_status = st
        mine, theirs = len(st.changes) + st.unsent, st.behind
        self.team_badge.set_text(str(mine + theirs))
        self.team_badge.set_visibility(bool(mine or theirs))
        self.team_badge.props(f"color={'orange' if theirs else 'primary'}")
        parts = []
        if mine:
            parts.append(f"{mine} change(s) of yours not shared yet")
        if theirs:
            parts.append(f"{theirs} change(s) from teammates to get")
        self.team_tip.set_text("; ".join(parts) or "Team: share request changes through GitHub")

    async def team_tick(self) -> None:
        if self.team_enabled and WS.version != self.team_seen:
            await self.refresh_team(fetch=False)

    async def open_team(self) -> None:
        await self.refresh_team(fetch=True)
        st = self.team_status or team.TeamStatus()
        icons = {"added": ("add_circle", "green-7"), "edited": ("edit", "primary"), "deleted": ("delete", "red-7")}
        with self.dialog_host, ui.dialog() as d, ui.card().classes("w-[640px] max-w-full"):
            with ui.row().classes("w-full items-center"):
                ui.label("Team collections").classes("text-lg font-medium")
                ui.space()
                ui.button(icon="close", on_click=d.close).props("flat round dense")
            ui.label("Requests are saved one file each in the project's collections folder on GitHub. "
                     "Share your changes so teammates get them, and get theirs here.").classes("text-sm text-grey-7")
            if st.message:
                ui.label(st.message).classes("text-sm text-orange-9")
            ui.separator()
            ui.label("From your team").classes("text-base font-medium")
            if st.incoming:
                ui.markdown("\n".join(f"- {line}" for line in st.incoming[:15])).classes("text-sm")
                ui.button("Get team changes", icon="download",
                          on_click=lambda: self.team_get(d)).props("no-caps unelevated")
            else:
                ui.label("You have everything your teammates shared.").classes("text-sm text-grey-7")
            ui.separator()
            ui.label("Your changes (not shared yet)").classes("text-base font-medium")
            if st.changes:
                with ui.column().classes("w-full gap-0"):
                    for ch in st.changes:
                        icon, color = icons.get(ch.kind, ("edit", "primary"))
                        with ui.row().classes("w-full items-center no-wrap gap-2"):
                            ui.icon(icon, color=color, size="xs")
                            ui.label(f"{ch.kind.capitalize()}: {ch.label}").classes("text-sm flex-grow")
                            ui.button(icon="undo", on_click=lambda ch=ch: self.team_undo(d, ch)) \
                                .props("flat round dense size=sm").tooltip("Undo this change")
            elif st.unsent:
                ui.label(f"{st.unsent} shared change(s) are saved on this computer but haven't reached GitHub "
                         "yet. Click Share to send them.").classes("text-sm")
            else:
                ui.label("Nothing to share. Edits you make to requests show up here.").classes("text-sm text-grey-7")
            if st.changes or st.unsent:
                msg = ui.input("What did you change? (teammates see this)",
                               value=team.suggest_message(st.changes) if st.changes else "") \
                    .props("dense outlined").classes("w-full")
                with ui.row().classes("w-full justify-end"):
                    ui.button("Share my changes", icon="cloud_upload",
                              on_click=lambda: self.team_share(d, msg.value)).props("no-caps unelevated")
        d.on("hide", d.delete)
        d.open()

    async def _team_run(self, fn, *args):
        """Run a git action in the background with a spinner. Returns (ok, result)."""
        self.team_busy = True
        note = ui.notification("Talking to GitHub...", spinner=True, timeout=None)
        try:
            return True, await run.io_bound(fn, *args)
        except team.TeamError as exc:
            return False, exc
        finally:
            note.dismiss()
            self.team_busy = False

    def _after_team_pull(self, files) -> None:
        WS.reload()
        self.render_tree.refresh()
        self.refresh_collection_options()
        app_files = [f for f in files if not f.startswith(team.PREFIX)]
        n = len(files) - len(app_files)
        ui.notify(f"Got {n} request change(s) from your team." if n else "Up to date.", type="positive")
        if app_files:
            self.update_btn.set_visibility(False)
            with self.dialog_host, ui.dialog() as d, ui.card():
                ui.label("The app itself was updated too").classes("text-lg font-medium")
                ui.label("Restart the app to use the new version.").classes("text-sm")
                with ui.row().classes("w-full justify-end"):
                    ui.button("Later", on_click=d.close).props("flat no-caps")
                    ui.button("Restart now", icon="restart_alt", on_click=self.restart_app) \
                        .props("no-caps unelevated")
            d.on("hide", d.delete)
            d.open()

    async def team_get(self, dialog, prefer: str = "") -> None:
        if self.dirty and not await self.confirm("Unsaved request", "The open request has unsaved changes. Save "
                                                 "them first if you want them shared.", "Continue"):
            return
        ok, result = await self._team_run(team.get_latest, prefer)
        if not ok and isinstance(result, team.Conflict):
            choice = await self.team_choose(result)
            if choice:
                await self.team_get(dialog, choice)
            return
        dialog.close()
        if not ok:
            ui.notify(str(result), type="negative", multi_line=True, timeout=15000)
        else:
            self._after_team_pull(result)
        await self.refresh_team()

    async def team_share(self, dialog, message: str, prefer: str = "") -> None:
        if self.dirty and not await self.confirm("Unsaved request", "The open request has unsaved changes, so "
                                                 "they won't be shared. Click Save first to include them.",
                                                 "Share without them"):
            return
        ok, result = await self._team_run(team.share, message, prefer)
        if not ok and isinstance(result, team.NeedIdentity):
            if await self.team_identity():
                await self.team_share(dialog, message, prefer)
            return
        if not ok and isinstance(result, team.Conflict):
            choice = await self.team_choose(result)
            if choice:
                await self.team_share(dialog, message, choice)
            return
        dialog.close()
        if not ok:
            ui.notify(str(result), type="negative", multi_line=True, timeout=20000)
        else:
            ui.notify(result, type="positive")
            WS.reload()  # teammates' changes may have come in while sharing
            self.render_tree.refresh()
            self.refresh_collection_options()
        await self.refresh_team()

    async def team_choose(self, conflict: "team.Conflict") -> str:
        names = "\n".join(f"- {team.label(f)}" for f in conflict.files)
        with self.dialog_host, ui.dialog() as d, ui.card().classes("max-w-xl"):
            ui.label("You and a teammate changed the same request").classes("text-lg font-medium")
            ui.markdown(f"{names}\n\nWhich version should everyone use?")
            with ui.row().classes("w-full justify-end gap-2"):
                ui.button("Cancel", on_click=lambda: d.submit("")).props("flat no-caps")
                ui.button("Keep my version", on_click=lambda: d.submit("mine")).props("no-caps outline")
                ui.button("Keep my teammate's", on_click=lambda: d.submit("theirs")).props("no-caps unelevated")
        result = await d
        d.delete()
        return result or ""

    async def team_identity(self) -> bool:
        with self.dialog_host, ui.dialog() as d, ui.card().classes("w-[460px] max-w-full"):
            ui.label("Who's sharing?").classes("text-lg font-medium")
            ui.label("Asked once. Your name is shown next to your changes on GitHub.").classes("text-sm")
            name = ui.input("Your name").props("dense outlined").classes("w-full")
            email = ui.input("Email (the one on your GitHub account)").props("dense outlined").classes("w-full")
            with ui.row().classes("w-full justify-end"):
                ui.button("Cancel", on_click=lambda: d.submit(False)).props("flat no-caps")
                ui.button("Save", on_click=lambda: d.submit(True)).props("no-caps unelevated")
        ok = await d
        d.delete()
        if not ok:
            return False
        try:
            await run.io_bound(team.set_identity, name.value or "", email.value or "")
        except team.TeamError as exc:
            ui.notify(str(exc), type="warning")
            return False
        return True

    async def team_undo(self, dialog, ch: "team.Change") -> None:
        if not await self.confirm("Undo this change?", f"**{ch.label}** goes back to the last shared version. "
                                  "Your change to it is thrown away.", "Undo", "negative"):
            return
        ok, result = await self._team_run(team.undo, ch.path)
        dialog.close()
        if not ok:
            ui.notify(str(result), type="negative")
            return
        WS.reload()
        self.render_tree.refresh()
        self.refresh_collection_options()
        ui.notify(f"Undid the change to {ch.label}")
        await self.open_team()

    async def check_updates(self, quiet: bool = False) -> None:
        if not quiet:
            note = ui.notification("Checking for updates...", spinner=True, timeout=None)
        try:
            status = await run.io_bound(updater.check)
        except updater.UpdateError as exc:
            status = updater.UpdateStatus(kind="none", message=str(exc))
        finally:
            if not quiet:
                note.dismiss()
        self.update_status = status
        save_ui_state(update_checked=time.time())
        self.update_btn.set_visibility(status.available)
        if not quiet:
            self.show_update_dialog(status)

    def show_update_dialog(self, status: updater.UpdateStatus | None) -> None:
        if status is None:
            return
        with self.dialog_host, ui.dialog() as d, ui.card().classes("w-[560px] max-w-full"):
            ui.label("Updates").classes("text-lg font-medium")
            body = ui.column().classes("w-full gap-2")
            with body:
                ui.label(status.message).classes("text-sm")
                if status.changes:
                    ui.label("What's new:").classes("text-sm font-medium")
                    ui.markdown("\n".join(f"- {c}" for c in status.changes)).classes("text-sm")
            with ui.row().classes("w-full justify-end gap-2") as buttons:
                ui.button("Close", on_click=d.close).props("flat no-caps")
                if status.available and status.kind == "git" and status.can_apply:
                    ui.button("Update now", icon="system_update",
                              on_click=lambda: self.apply_update(d, body, buttons)).props("no-caps unelevated")
                elif status.available and status.kind == "release":
                    ui.button("Download", icon="open_in_new",
                              on_click=lambda: ui.navigate.to(status.url, new_tab=True)).props("no-caps unelevated")
        d.on("hide", d.delete)
        d.open()

    async def apply_update(self, dialog, body, buttons) -> None:
        if self.running or self.chat_busy:
            ui.notify("Wait for the bulk run / assistant answer to finish first.", type="warning")
            return
        if self.dirty and not await self.confirm("Unsaved changes", "The open request has unsaved changes. Save "
                                                 "them first, or continue and lose them when the app restarts.",
                                                 "Continue", "negative"):
            return
        buttons.clear()
        body.clear()
        with body, ui.row().classes("items-center gap-2"):
            ui.spinner(size="sm")
            ui.label("Downloading the update...").classes("text-sm")
        try:
            message = await run.io_bound(updater.apply)
        except updater.UpdateError as exc:
            body.clear()
            with body:
                ui.label(str(exc)).classes("text-sm text-red-8")
            with buttons:
                ui.button("Close", on_click=dialog.close) \
                    .props("flat no-caps")
            return
        self.update_btn.set_visibility(False)
        body.clear()
        with body:
            ui.label(f"{message} Restart the app to use the new version.").classes("text-sm text-green-8")
        with buttons:
            ui.button("Restart now", icon="restart_alt", on_click=self.restart_app).props("no-caps unelevated")

    def restart_app(self) -> None:
        try:
            updater.spawn_restart(PORT)
        except OSError as exc:
            ui.notify(f"Couldn't restart: {exc}. Close the app and open it again.", type="negative")
            return
        ui.notify("Restarting... this page reloads by itself in a few seconds.", spinner=True, timeout=None)
        # reload once the new copy answers (it reports a different start time than this one)
        ui.run_javascript(f"""
            const old = {json.dumps(STARTED)};
            const t = setInterval(async () => {{
                try {{
                    const r = await fetch('/healthz', {{cache: 'no-store'}});
                    if (r.ok && (await r.json()).started !== old) {{ clearInterval(t); location.reload(); }}
                }} catch (e) {{}}
            }}, 1000);
        """)
        ui.timer(0.8, app.shutdown, once=True)

    async def quit_app(self) -> None:
        if self.dirty and not await self.confirm("Quit?", "The open request has unsaved changes.", "Quit anyway",
                                                 "negative"):
            return
        if self.running:
            ui.notify("A bulk run is in progress. Stop it first.", type="warning")
            return
        ui.notify("Closing… you can close this browser tab.")
        ui.run_javascript("setTimeout(() => window.close(), 500)")
        ui.timer(0.8, app.shutdown, once=True)


# ====================================================================== startup ======
ASSETS = resource_dir() / "restclient" / "assets"  # logo images (bundled into the stand-alone build too)
LOGO_URL = "/rc-assets"


def start(port: int, show: bool = True) -> None:
    global WS, PORT
    PORT = port
    WS = Workspace()
    team.turn_on_key_check()  # git takes real keys out of request files as they are committed
    app.add_static_files(LOGO_URL, ASSETS)

    @app.get("/healthz")
    def healthz():
        return {"app": "schoology-api-client", "version": __version__, "started": STARTED}

    @ui.page("/")
    def index():
        ClientPage()

    ui.run(host="127.0.0.1", port=port, title=APP_NAME, favicon=ASSETS / "logo-badge.png", reload=False, show=show,
           show_welcome_message=False, dark=False, reconnect_timeout=30)
