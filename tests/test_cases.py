"""Cases: case #s, district names, and new districts made from a template (keys never copied)."""

from restclient import cases, engine, support
from restclient.models import Auth, Environment, KV


def _template() -> Environment:
    return Environment(name="Springfield USD · Main", variables=[
        KV("oneroster_base_url", "https://sis.example.test/ims/oneroster/v1p1"),
        KV("client_id", "abc"), KV("client_secret", "real-secret", secret=True),
        KV("user_sourcedId", "12345"), KV("school_sourcedId", "PASTE-SCHOOL-ID")],
        auth=Auth(type="oauth2", client_id="{{client_id}}", client_secret="typed-in"))


def test_case_numbers_and_names():
    assert cases.clean_case("  #01234567 ") == "01234567"
    assert cases.env_name(" Springfield USD ", "Admin") == "Springfield USD · Admin"
    assert cases.env_name("Springfield USD") == "Springfield USD"
    assert cases.district_of("Springfield USD · Admin") == "Springfield USD"
    assert cases.label_of("Springfield USD · Admin") == "Admin" and cases.label_of("Plain") == ""


def test_connection_fields_skip_lookup_ids():
    assert cases.connection_fields(_template()) == ["oneroster_base_url", "client_id", "client_secret"]


def test_new_district_copies_setup_not_values():
    env = cases.new_environment(_template(), "Shelbyville", "Main",
                                {"oneroster_base_url": "https://shelby.test", "client_secret": "s2"})
    values = {v.key: v.value for v in env.variables}
    assert env.name == "Shelbyville · Main" and env.id != _template().id
    assert values == {"oneroster_base_url": "https://shelby.test", "client_id": "", "client_secret": "s2",
                      "user_sourcedId": "", "school_sourcedId": "PASTE-SCHOOL-ID"}
    assert env.auth.client_secret == "" and env.auth.client_id == "{{client_id}}"


def test_another_set_of_keys_keeps_the_address_but_not_the_secret():
    env = cases.new_environment(_template(), "Springfield USD", "Admin", {"client_id": "admin-id"},
                                keep_values=True)
    values = {v.key: v.value for v in env.variables}
    assert env.name == "Springfield USD · Admin"
    assert values["oneroster_base_url"].startswith("https://sis.") and values["client_id"] == "admin-id"
    assert values["client_secret"] == "" and values["user_sourcedId"] == "12345"


def test_ticket_text_starts_with_the_case():
    rr = engine.ResolvedRequest(method="GET", url="https://x.test/users/1", headers={}, params={}, body=None,
                                auth=Auth(type="none"))
    res = engine.Result(status=200, reason="OK", elapsed_ms=5, text="{}", method="GET", url="https://x.test")
    text = support.ticket_text("Get user", "Springfield USD · Main", rr, res, case="01234567")
    assert text.splitlines()[0] == "Case: 01234567"
