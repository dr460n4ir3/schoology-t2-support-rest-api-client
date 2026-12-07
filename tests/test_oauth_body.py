"""OAuth 2.0 token servers that only take the key and secret in the form body: the app finds that by itself."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

import pytest

from restclient import engine
from restclient.config import Settings
from restclient.models import Auth, Request

POSTS: list[str] = []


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
        in_body = form.get("client_id") == ["id"] and form.get("client_secret") == ["right"]
        POSTS.append("body" if "client_id" in form else "header")
        if in_body:
            self._reply(200, {"access_token": "tok", "expires_in": 600})
        else:
            self._reply(401, {"error": "invalid_client"})

    def do_GET(self):
        ok = self.headers.get("Authorization") == "Bearer tok"
        self._reply(200 if ok else 401, {"orgs": []} if ok else {"error": "no"})


@pytest.fixture()
def server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    engine.clear_token_cache()
    POSTS.clear()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()
    engine.clear_token_cache()


def _send(base, secret):
    req = Request(name="Orgs", url=f"{base}/ims/oneroster/v1p1/orgs",
                  auth=Auth(type="oauth2", token_url=f"{base}/token", client_id="id", client_secret=secret))
    return engine.execute(req, None, None, Settings())[1]


def test_key_and_secret_move_to_the_body_when_the_header_is_refused(server):
    assert _send(server, "right").status == 200
    assert POSTS == ["header", "body"]
    engine._token_cache.clear()  # next token: straight to the body
    assert _send(server, "right").status == 200
    assert POSTS == ["header", "body", "body"]


def test_a_wrong_secret_still_says_what_the_server_said(server):
    result = _send(server, "wrong")
    assert result.status is None and "invalid_client" in result.error


def test_a_wrong_secret_is_tried_in_the_body_only_once(server):
    for _ in range(3):
        assert "invalid_client" in _send(server, "wrong").error
    assert POSTS == ["header", "body", "header", "header"]  # 3 Sends: one extra attempt in all, not three
