"""A 404 on a OneRoster request: the app asks the same server which it is (wrong address, wrong id, or a list the
SIS doesn't have) instead of listing all three."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

import pytest

from restclient import engine, support
from restclient.config import Settings
from restclient.models import KV, Auth, Collection, Environment, Folder, Request

API = "/ims/oneroster/v1p1"
SCHOOLS, CLASSES = {"sch-1"}, {"cls-1"}
SEEN: list[str] = []


class Handler(BaseHTTPRequestHandler):
    """A OneRoster 1.1 server at /ims/oneroster/v1p1 that has no /schools/{id}/terms, like many SISes."""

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
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self._reply(200, {"access_token": "tok", "expires_in": 600})

    def do_GET(self):
        path = urlparse(self.path).path
        SEEN.append(path)
        if self.headers.get("Authorization") != "Bearer tok":
            return self._reply(401, {"error": "no"})
        if not path.startswith(API + "/"):
            return self._reply(404, {"error": "nothing here"})
        parts = path[len(API) + 1:].split("/")
        known = {"schools": SCHOOLS, "classes": CLASSES}
        if "" in parts:  # e.g. a doubled slash
            return self._reply(404, {"error": "nothing here"})
        if parts in (["orgs"], ["schools"], ["classes"], ["terms"]):
            return self._reply(200, {parts[0]: []})
        if len(parts) >= 2 and parts[0] in known and parts[1] not in known[parts[0]]:
            return self._reply(404, {"error": "unknown id"})
        if len(parts) == 2 or parts[2:] == ["classes"]:
            return self._reply(200, {"ok": True})
        return self._reply(404, {"error": "no such list"})


@pytest.fixture
def server():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    engine.clear_token_cache()
    SEEN.clear()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()
    engine.clear_token_cache()


def _setup(host: str, base: str, school: str = "sch-1", name: str = "OneRoster 1.1"):
    reqs = {n: Request(name=n, url=u) for n, u in {
        "All orgs": "{{oneroster_base_url}}/orgs",
        "All schools": "{{oneroster_base_url}}/schools",
        "Get school": "{{oneroster_base_url}}/schools/{{school_sourcedId}}",
        "Classes for school": "{{oneroster_base_url}}/schools/{{school_sourcedId}}/classes",
        "Terms for school": "{{oneroster_base_url}}/schools/{{school_sourcedId}}/terms",
        "All demographics": "{{oneroster_base_url}}/demographics",
    }.items()}
    c = Collection(name=name, items=[Folder(name="All", items=list(reqs.values()))],
                   auth=Auth(type="oauth2", token_url="{{token_url}}", client_id="{{client_id}}",
                             client_secret="{{client_secret}}"))
    env = Environment(name="District", variables=[
        KV("oneroster_base_url", host + base), KV("token_url", host + "/oauth/token"), KV("client_id", "id"),
        KV("client_secret", "s3cret-value", True, True), KV("school_sourcedId", school)])
    return reqs, c, env


def _why(reqs, c, env, name):
    rr, res = engine.execute(reqs[name], c, env, Settings())
    return res, support.why_not_found(reqs[name], c, env, Settings(), res)


def test_an_id_that_is_not_in_the_district_is_named(server):
    reqs, c, env = _setup(server, API, school="12345")
    for name in ("Get school", "Classes for school", "Terms for school"):
        res, found = _why(reqs, c, env, name)
        assert res.status == 404
        assert 'no school with the id "12345"' in found.tip and "{{school_sourcedId}}" in found.tip
        assert '"All schools"' in found.tip and not found.address


def test_a_list_the_sis_does_not_have_is_said_plainly(server):
    reqs, c, env = _setup(server, API)
    res, found = _why(reqs, c, env, "Terms for school")
    assert res.status == 404
    assert "id all work" in found.tip and "(/schools/{id}/terms)" in found.tip and '"All terms"' in found.tip
    res, found = _why(reqs, c, env, "All demographics")
    assert "address and sign-in work" in found.tip and "(/demographics)" in found.tip and not found.address


@pytest.mark.parametrize("base", ["", "/", "/ims/oneroster", "/ims/oneroster/v1.1",
                                  "/ims/oneroster/rostering/v1p2", "/wrong/ims/oneroster/v1p1"])
def test_a_wrong_address_is_found_and_the_right_one_offered(server, base):
    reqs, c, env = _setup(server, base)
    for name in ("All schools", "All orgs", "Classes for school"):  # with an id, the address alone can't tell
        res, found = _why(reqs, c, env, name)
        assert res.status == 404
        assert found.address == server + API and found.variable == "oneroster_base_url"
        assert "{{oneroster_base_url}} doesn't lead to the OneRoster API" in found.tip and found.address in found.tip


def test_the_newer_address_is_tried_first_for_a_1_2_collection(server):
    reqs, c, env = _setup(server, "", name="OneRoster 1.2")
    SEEN.clear()
    _, found = _why(reqs, c, env, "All schools")
    asked = [p for p in SEEN if p.endswith("/orgs") and "/ims/" in p]
    assert asked[0] == "/ims/oneroster/rostering/v1p2/orgs" and found.address == server + API


def test_nothing_answers_says_so_and_stops_after_a_few_tries(server):
    reqs, c, env = _setup(server, "/api/v9")
    Handler.do_GET, real = (lambda self: (SEEN.append(self.path), self._reply(404, {}))[1]), Handler.do_GET
    try:
        res, found = _why(reqs, c, env, "All schools")
    finally:
        Handler.do_GET = real
    assert res.status == 404 and not found.address
    assert "usual addresses on this server don't" in found.tip and "turned on" in found.tip
    assert len(SEEN) <= 9  # the request itself, /orgs, and at most 6 guesses


def test_only_small_harmless_questions_are_asked(server):
    reqs, c, env = _setup(server, "/ims/oneroster", school="12345")
    reqs["Classes for school"].params = [KV("limit", "100"), KV("filter", "status='active'")]
    _why(reqs, c, env, "Classes for school")
    assert all(p.startswith(("/ims/oneroster", "/")) for p in SEEN)
    posts = Request(name="Add", method="POST", url="{{oneroster_base_url}}/schools")
    rr, res = engine.execute(posts, c, env, Settings())
    assert support.why_not_found(posts, c, env, Settings(), res) is None  # never for a request that changes data


def test_it_stays_out_of_the_way_when_it_is_not_a_oneroster_404(server):
    reqs, c, env = _setup(server, API)
    rr, res = engine.execute(reqs["All schools"], c, env, Settings())
    assert res.status == 200 and support.why_not_found(reqs["All schools"], c, env, Settings(), res) is None
    other = Request(name="Who am I", url=server + "/v1/app-user-info")
    rr, res = engine.execute(other, c, env, Settings())
    assert res.status == 404 and support.why_not_found(other, c, env, Settings(), res) is None
    env.variables[1].value = server + "/nothing"  # sign-in itself fails: the usual tip covers it
    engine.clear_token_cache()
    Handler.do_POST, real = (lambda self: self._reply(404, {})), Handler.do_POST
    try:
        rr, res = engine.execute(reqs["Get school"], c, env, Settings())
    finally:
        Handler.do_POST = real
    assert res.status is None and support.why_not_found(reqs["Get school"], c, env, Settings(), res) is None


def test_the_address_is_only_offered_as_a_fix_when_one_variable_holds_it(server):
    reqs, c, env = _setup(server, "")
    env.variables.insert(0, KV("domain", server))
    typed = Request(name="Typed", url="{{domain}}/api/schools")
    rr, res = engine.execute(typed, c, env, Settings())
    found = support.why_not_found(typed, c, env, Settings(), res)
    assert found.address == server + API and found.variable == "" and found.tip.startswith("The address doesn't")


def test_test_connection_says_which_address_answers(server):
    reqs, c, env = _setup(server, "/ims/oneroster")
    result = support.health_check([c], env, Settings())
    assert not result.ok and "404" in result.summary
    assert server + API in result.tip and "s3cret-value" not in result.tip


def test_the_reason_goes_into_the_ticket_text(server):
    reqs, c, env = _setup(server, API, school="12345")
    rr, res = engine.execute(reqs["Get school"], c, env, Settings())
    found = support.why_not_found(reqs["Get school"], c, env, Settings(), res)
    text = support.ticket_text("Get school", "District", rr, res, "oauth2", meaning="404: " + found.tip)
    assert 'Meaning: 404: The address and sign-in work, but this district\'s SIS has no school' in text
    assert "s3cret-value" not in text and "tok" not in text.replace("token", "")


def test_address_variable_ending_in_a_slash_does_not_double_it():
    from restclient import engine
    from restclient.models import KV, Environment, Request
    r = Request(name="orgs", method="GET", url="{{domain}}/ims/oneroster/rostering/v1p2/orgs")
    for value in ("https://d.example.com/", "https://d.example.com", " https://d.example.com/ "):
        env = Environment(name="d", variables=[KV("domain", value)])
        assert engine.resolve(r, None, env).url == "https://d.example.com/ims/oneroster/rostering/v1p2/orgs"
    plain = Request(name="x", method="GET", url="https://d.example.com/a//b")
    assert engine.resolve(plain, None, None).url == "https://d.example.com/a//b"


def test_a_query_in_the_address_is_never_sent_twice():
    from restclient import engine
    from restclient.config import Settings
    from restclient.models import KV, Request
    r = Request(name="orgs", method="GET", url="https://d.example.com/ims/oneroster/v1p1/orgs?limit=200&offset=0",
                params=[KV("limit", "100"), KV("offset", "0"), KV("sort", "name")])
    sent = engine.prepare(engine.resolve(r, None, None), Settings(), engine.new_session()).url
    assert sent == "https://d.example.com/ims/oneroster/v1p1/orgs?limit=200&offset=0&sort=name"
