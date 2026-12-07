"""OAuth 2.0 token servers that refuse a request without a scope: the standard OneRoster scope is found for you."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

import pytest

from restclient import engine
from restclient.config import Settings
from restclient.models import Auth, Collection, Environment, KV, Request

GOOD = "https://purl.imsglobal.org/spec/or/v1p1/scope/roster-core.readonly"
ASKED: list[str] = []


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _reply(self, code, data):
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        form = parse_qs(self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode())
        scope = (form.get("scope") or [""])[0]
        ASKED.append(scope)
        if scope == GOOD:
            self._reply(200, {"access_token": "tok", "expires_in": 600})
        else:
            self._reply(400, {"error": "invalid_scope",
                              "error_description": "The scope parameter was not included in the request"})

    def do_GET(self):
        ok = self.headers.get("Authorization") == "Bearer tok"
        self._reply(200 if ok else 401, {"users": []})


@pytest.fixture()
def base():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    ASKED.clear()
    engine.clear_token_cache()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def _setup(base, scope_var=""):
    c = Collection(name="OneRoster 1.1", auth=Auth(type="oauth2", token_url="{{token_url}}",
                                                    client_id="{{client_id}}", client_secret="{{client_secret}}"),
                   items=[Request(name="Users", url="{{base}}/ims/oneroster/v1p1/users")])
    env = Environment(name="Springfield USD · OneRoster 1.1", variables=[
        KV("base", base), KV("token_url", base + "/token"), KV("client_id", "id"),
        KV("client_secret", "s", secret=True)] + ([KV("scope", scope_var)] if scope_var else []))
    return c, env


def test_scope_is_found_and_remembered(base):
    c, env = _setup(base)
    _, res = engine.execute(c.items[0], c, env, Settings())
    assert res.status == 200, res.error
    assert ASKED[0] == "" and ASKED[-1] == GOOD and all("v1p1" in s for s in ASKED[1:])  # version from the URL
    engine._token_cache.clear()  # token ran out: the scope that worked is used straight away
    ASKED.clear()
    engine.execute(c.items[0], c, env, Settings())
    assert ASKED == [GOOD]


def test_scope_from_the_district_connection(base):
    c, env = _setup(base, scope_var=GOOD)
    _, res = engine.execute(c.items[0], c, env, Settings())
    assert res.status == 200 and ASKED == [GOOD]


def test_clear_message_when_no_standard_scope_works(base):
    c, env = _setup(base, scope_var="")
    c.items[0].url = "{{base}}/other/api"
    global GOOD
    old, GOOD = GOOD, "custom-scope"
    try:
        _, res = engine.execute(c.items[0], c, env, Settings())
    finally:
        GOOD = old
    assert "add a variable named scope" in res.error


def test_404_tips_from_the_address():
    from restclient.support import not_found_tip
    assert "missing the API path" in not_found_tip("https://sis.example.test/orgs")
    assert "missing the API path" in not_found_tip("https://sis.example.test/schools/s1/classes")
    assert "address is wrong" in not_found_tip("https://sis.example.test/ims/oneroster/v1p1/orgs")
    assert "address is wrong" in not_found_tip("https://x.test/campus/api/ims/oneroster/rostering/v1p2/users")
    assert "doesn't offer this list" in not_found_tip("https://sis.example.test/ims/oneroster/v1p1/schools/s1/terms")
    assert "that id doesn't exist" in not_found_tip("https://sis.example.test/ims/oneroster/v1p1/users/u1")
    assert "missing the API path" not in not_found_tip("https://api.schoology.com/v1/users")


def test_token_failures_say_what_the_server_said():
    from restclient.support import token_tip
    t = token_tip('OAuth 2.0 token request failed: HTTP 401 {"error":"invalid_client","error_description":"bad"}')
    assert "HTTP 401" in t and "invalid_client" in t and "client ID or secret is wrong" in t
    assert "token URL is wrong" in token_tip("OAuth 2.0 token request failed: HTTP 404 Not Found")
    assert "turned off" in token_tip("OAuth 2.0 token request failed: HTTP 403 Forbidden")
    assert "couldn't reach" in token_tip("OAuth 2.0 token request to https://x.test/token failed: ConnectionError")
    assert "wants a scope" in token_tip('OAuth 2.0 token request failed: HTTP 400 {"error":"invalid_scope"}')
