"""Cases: case #s, district connections made for a collection (every {{variable}} it uses), keys never copied."""

from restclient import cases, engine, support
from restclient.models import Auth, Collection, Environment, KV, Request


def _oneroster() -> Collection:
    """Like a team collection: the district's domain, keys and lookup ids all come from the environment."""
    return Collection(name="OneRoster", variables=[KV("limit", "100")],
                      auth=Auth(type="oauth2", token_url="{{domain}}/oauth/token", client_id="{{client_id}}",
                                client_secret="{{client_secret}}"),
                      items=[Request(url="{{domain}}/ims/oneroster/rostering/v1p2/terms/{{sourcedId_term}}"),
                             Request(url="{{domain}}/ims/oneroster/rostering/v1p2/users?limit={{limit}}"),
                             Request(url="{{domain}}/x?t={{$timestamp}}")])


def test_case_numbers_and_names():
    assert cases.clean_case("  #01234567 ") == "01234567"
    assert cases.env_name(" Springfield USD ", "Admin") == "Springfield USD · Admin"
    assert cases.env_name("Springfield USD") == "Springfield USD"
    assert cases.district_of("Springfield USD · Admin") == "Springfield USD"
    assert cases.label_of("Springfield USD · Admin") == "Admin" and cases.label_of("Plain") == ""


def test_collection_fields_are_every_variable_its_requests_need():
    connection, other = cases.collection_fields(_oneroster())
    assert connection == ["domain", "client_id", "client_secret"]  # address first
    assert other == ["sourcedId_term"]  # limit is set by the collection, $timestamp is built in


def test_district_connection_fills_the_collection_variables():
    env = cases.district_environment("Springfield USD", "OneRoster",
                                     {"domain": " https://springfield.example.test ", "client_id": "abc",
                                      "client_secret": "s3", "sourcedId_term": ""})
    have = {v.key: (v.value, v.secret) for v in env.variables}
    assert env.name == "Springfield USD · OneRoster"
    assert have == {"domain": ("https://springfield.example.test", False), "client_id": ("abc", False),
                    "client_secret": ("s3", True), "sourcedId_term": ("", False)}


def test_another_set_of_keys_keeps_values_but_never_secrets():
    base = Environment(name="Springfield USD · OneRoster", variables=[
        KV("domain", "https://springfield.example.test"), KV("client_secret", "s3", secret=True),
        KV("sourcedId_term", "T1")], auth=Auth(type="oauth2", client_secret="typed-in"))
    env = cases.district_environment("Springfield USD", "OneRoster (Admin)", {"client_secret": ""}, base=base)
    have = {v.key: v.value for v in env.variables}
    assert env.name == "Springfield USD · OneRoster (Admin)" and env.id != base.id
    assert have == {"domain": "https://springfield.example.test", "client_secret": "", "sourcedId_term": "T1"}
    assert env.auth.client_secret == "" and base.variables[1].value == "s3"


def test_examples_are_not_districts():
    assert cases.is_template(Environment(name="Infinite Campus - OneRoster 1.1 (example)"))
    assert cases.is_template(Environment(name="Schoology - Example District"))
    assert not cases.is_template(Environment(name="Springfield USD · OneRoster"))


def test_district_connection_names():
    label = cases.connection_label("OneRoster", "Admin")
    assert label == "OneRoster (Admin)" and cases.connection_label("OneRoster") == "OneRoster"
    name = cases.env_name("Springfield USD", label)
    assert cases.system_of(name) == "OneRoster" and cases.district_of(name) == "Springfield USD"
    assert cases.is_secret("client_secret") and not cases.is_secret("token_url") and cases.is_address("domain")


def test_ticket_text_starts_with_the_case():
    rr = engine.ResolvedRequest(method="GET", url="https://x.test/users/1", headers={}, params={}, body=None,
                                auth=Auth(type="none"))
    res = engine.Result(status=200, reason="OK", elapsed_ms=5, text="{}", method="GET", url="https://x.test")
    text = support.ticket_text("Get user", "Springfield USD · OneRoster", rr, res, case="01234567")
    assert text.splitlines()[0] == "Case: 01234567"
