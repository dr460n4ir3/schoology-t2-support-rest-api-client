"""The address that goes out: one slash where a variable meets the path, and each query value once."""
from restclient import engine
from restclient.config import Settings
from restclient.models import KV, Environment, Request


def test_address_variable_ending_in_a_slash_does_not_double_it():
    r = Request(name="orgs", method="GET", url="{{domain}}/ims/oneroster/rostering/v1p2/orgs")
    for value in ("https://d.example.com/", "https://d.example.com", " https://d.example.com/ "):
        env = Environment(name="d", variables=[KV("domain", value)])
        assert engine.resolve(r, None, env).url == "https://d.example.com/ims/oneroster/rostering/v1p2/orgs"
    plain = Request(name="x", method="GET", url="https://d.example.com/a//b")
    assert engine.resolve(plain, None, None).url == "https://d.example.com/a//b"


def test_a_query_in_the_address_is_never_sent_twice():
    r = Request(name="orgs", method="GET", url="https://d.example.com/ims/oneroster/v1p1/orgs?limit=200&offset=0",
                params=[KV("limit", "100"), KV("offset", "0"), KV("sort", "name")])
    sent = engine.prepare(engine.resolve(r, None, None), Settings(), engine.new_session()).url
    assert sent == "https://d.example.com/ims/oneroster/v1p1/orgs?limit=200&offset=0&sort=name"
