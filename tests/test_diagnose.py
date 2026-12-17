"""The troubleshooting log: says what went wrong, and holds nothing that names the district."""
from restclient import cases, diagnose, engine
from restclient.config import Settings
from restclient.models import KV, Collection, Environment, Request

HOST, SECRET, CLIENT = "sis.bigdistrict.k12.tx.us", "s3cr3t-Value-9981", "client-abc-123456"


def _log(domain, url="{{domain}}/ims/oneroster/rostering/v1p2/orgs", status=404, sent=None, params=(), **more):
    c = Collection(name="Mine")
    req = Request(name="orgs", method="GET", url=url, params=list(params))
    env = Environment(name="Big District", auth=cases.sign_in_auth("oauth2"), variables=[
        KV("domain", domain), KV("token_url", f"https://{HOST}/oauth/access_token"), KV("client_id", CLIENT),
        KV("client_secret", SECRET, True, True), *more.get("variables", [])])
    rr = engine.resolve(req, c, env)
    res = engine.Result(method="GET", url=sent or rr.url, status=status, reason="Not Found",
                        headers={"Content-Type": "text/html", "Server": "Microsoft-IIS/10.0", "Set-Cookie": "sid=1"},
                        request_headers={"Authorization": "Bearer abc…", "Accept": "application/json"},
                        text=f"<html><title>The resource cannot be found.</title>No resource at https://{HOST}/tenant-77/x "
                             f"for student Maria Lopez {SECRET}</html>",
                        hops=more.get("hops", []))
    return diagnose.troubleshooting_log(req, c, env, rr, res, Settings(), "404: Nothing at this address.")


def test_nothing_about_the_district_is_in_it():
    text = _log(f"https://{HOST}/tenant-77", hops=[(302, f"https://{HOST}/a"), (404, f"https://{HOST}/tenant-77/b")])
    for private in (HOST, "bigdistrict", "tenant-77", SECRET, CLIENT, "Big District", "sid=1"):
        assert private not in text
    assert "GET {{domain}}/ims/oneroster/rostering/v1p2/orgs" in text
    assert "GET https://<host>/<9 chars>/ims/oneroster/rostering/v1p2/orgs" in text
    assert "{{domain}}: from the district connection = https://<host>/<9 chars>" in text
    assert "Type: oauth2 (set on the district connection" in text and "Token URL: https://<host>/oauth/access_token" in text
    assert "404 Not Found" in text and "Server: Microsoft-IIS/10.0" in text and "Redirects followed" in text
    assert "302 https://<host>/<1 chars>" in text
    assert "an HTML page, not JSON. Its title/headings: The resource cannot be found." in text and "Maria" not in text


def test_it_points_at_what_is_odd():
    text = _log(f"https://{HOST}/ims/oneroster/rostering/v1p2/")
    assert "ends with /" in text and "/ims/oneroster is in the address twice" in text
    assert "does not start with https://" in _log(HOST)
    assert "has a space inside it" in _log(f"https://{HOST} /x")
    text = _log(SECRET, variables=[KV("sourcedId", "")], url="{{domain}}/ims/oneroster/v1p1/schools/{{sourcedId}}")
    assert "SAME VALUE AS A SECRET" in text and "{{sourcedId}}: blank (in the district connection)" in text
    text = _log(f"https://{HOST}", params=[KV("limit", "100"), KV("limit", "200"), KV("filter", "familyName='Lopez'")])
    assert "the same param is on twice: limit" in text and "Lopez" not in text and "limit = 200" in text


def test_shape_keeps_only_standard_words():
    assert diagnose.shape("https://x.example.org:8443/campus/api/oneroster/v1p2/myApp/ims/oneroster/users/u-991?limit=5&filter=a%3Db") \
        == "https://<host>:<port>/campus/api/oneroster/v1p2/<5 chars>/ims/oneroster/users/<5 chars>?limit=5&filter=<5 chars>"
    assert "not a full address" in diagnose.shape("x.example.org/ims")
