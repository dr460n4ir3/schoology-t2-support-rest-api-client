"""Bearer tokens fetched by sending another request first (what a Postman 'get token' script does)."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from restclient import engine, postman
from restclient.config import Settings
from restclient.models import Auth, Collection, Environment, Folder, KV, Request
from restclient.variables import request_variables

SEEN: list[tuple[str, str, str]] = []  # (path, Authorization header, body)
TOKEN_REPLY = {"access_token": "abc123", "expires_in": 600}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _reply(self, data):
        body = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        sent = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
        SEEN.append((self.path, self.headers.get("Authorization", ""), sent))
        self._reply(TOKEN_REPLY)

    def do_GET(self):
        SEEN.append((self.path, self.headers.get("Authorization", ""), ""))
        self._reply({"students": []})


@pytest.fixture()
def base():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    SEEN.clear()
    engine.clear_token_cache()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def _collection() -> Collection:
    login = Request(name="Get token", method="POST", url="{{base}}/token", body_mode="json",
                    body='{"user": "{{user}}", "password": "{{password}}"}')
    return Collection(name="SIS", auth=Auth(type="bearer", token="{{token}}", token_from="Get token"),
                      items=[Folder(name="Auth", items=[login]), Request(name="Students", url="{{base}}/students")])


def _env(base: str) -> Environment:
    return Environment(name="Springfield USD · SIS", variables=[
        KV("base", base), KV("user", "u"), KV("password", "p", secret=True)])


def test_token_is_fetched_cached_and_sent(base):
    c = _collection()
    for _ in range(2):
        _, res = engine.execute(c.items[1], c, _env(base), Settings())
        assert res.status == 200, res.error
    assert [p for p, _, _ in SEEN] == ["/token", "/students", "/students"]  # fetched once, then cached
    assert SEEN[-1][1] == "Bearer abc123"
    assert json.loads(SEEN[0][2]) == {"user": "u", "password": "p"}
    assert SEEN[0][1] == ""  # the token request doesn't send the token it gets


def test_token_field_path_and_clear_errors(base, monkeypatch):
    monkeypatch.setitem(globals(), "TOKEN_REPLY", {"data": {"jwt": "nested"}})
    c = _collection()
    engine.execute(c.items[1], c, _env(base), Settings())
    assert SEEN[-1][1] == "Bearer nested"  # found one level down without a Token field

    c.auth.token_from = "No such request"
    _, res = engine.execute(c.items[1], c, _env(base), Settings())
    assert "no request named 'No such request'" in res.error

    c.auth = Auth(type="bearer", token="")
    _, res = engine.execute(c.items[1], c, _env(base), Settings())
    assert "token is empty" in res.error


def test_not_set_warning_includes_the_token_requests_values():
    c = _collection()
    assert request_variables(c.items[1], c, None) == {"base", "user", "password"}  # not {{token}}


def test_postman_token_script_is_wired_on_import():
    data = {"info": {"name": "SIS"}, "auth": {"type": "bearer", "bearer": [{"key": "token", "value": "{{token}}"}]},
            "item": [{"name": "Get token", "request": {"method": "POST", "url": "{{base}}/token"},
                      "event": [{"listen": "test", "script": {"exec": [
                          "var jsonData = pm.response.json();",
                          "pm.environment.set(\"token\", jsonData.data[\"access_token\"]);"]}}]},
                     {"name": "Students", "request": {"method": "GET", "url": "{{base}}/students"}}]}
    c, report = postman.import_collection(data)
    assert (c.auth.token_from, c.auth.token_field) == ("Get token", "data.access_token")
    assert "fetched by sending 'Get token'" in str(report)
    assert Auth.from_dict(c.auth.to_dict()).token_from == "Get token"  # saved to the file
    assert "token_from" not in Auth(type="bearer", token="{{t}}").to_dict()  # files stay tidy
