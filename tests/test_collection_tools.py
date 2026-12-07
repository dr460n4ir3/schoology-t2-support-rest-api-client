import os
from pathlib import Path

from restclient import cleaner, tester, updater
from restclient import collection_files as cf
from restclient.config import Settings
from restclient.engine import ResolvedRequest, Result
from restclient.models import KV, Auth, Collection, Environment, Folder, Request

REPO = Path(__file__).resolve().parents[1]


def test_repo_collections_have_no_errors():
    """Every collection in the repo loads, and none has a key, secret or personal data saved in it."""
    errors = [f for f in tester.check_folder(REPO / "collections") if f.level == "error"]
    assert errors == [], "\n".join(f"{f.collection} / {f.where}: {f.message}" for f in errors)


def _collection() -> Collection:
    return Collection(id="c", name="Test", items=[
        Request(id="known", name="Known", url="{{base_url}}/schools/{{school_id}}"),
        Folder(id="f", name="Buildings", items=[
            Request(id="b", name="Bldg", url="{{base_url}}/building/12345678/sections"),
        ]),
        Request(id="u", name="Usr", url="https://api.example.com/v1/users/98765",
                params=[KV("school_uids", "4444"), KV("start", "0")]),
        Request(id="g", name="Guid", url="{{base}}/widgets/0f8fad5b-d9cb-469f-a165-70867728950e"),
        Request(id="v", name="Version", url="{{base}}/v1/123/ok"),
    ])


def test_cleaner_finds_and_fixes_hardcoded_ids():
    c = _collection()
    env = Environment(variables=[KV("base_url", "https://api.example.com/v1"), KV("user_id", "98765")])
    fixes = cleaner.find_fixes(c, env)
    found = {(f.request_id, f.kind, f.value): f.var for f in fixes}
    assert found[("b", "path", "12345678")] == "school_id"  # "building" means a school; the collection uses school_id
    assert found[("u", "path", "98765")] == "user_id"  # the environment already has this value
    assert found[("u", "param", "4444")] == "school_uid"
    assert found[("u", "host", "https://api.example.com/v1")] == "base_url"
    assert found[("g", "path", "0f8fad5b-d9cb-469f-a165-70867728950e")] == "widget_id"
    assert found[("v", "path", "123")] == "id"
    assert not any(f.request_id == "known" for f in fixes)

    changed = cleaner.apply_fixes(c, fixes)
    assert set(changed) == {"b", "u", "g", "v"}
    assert c.find_request("b").url == "{{base_url}}/building/{{school_id}}/sections"
    u = c.find_request("u")
    assert u.url == "{{base_url}}/users/{{user_id}}"
    assert [(p.key, p.value) for p in u.params] == [("school_uids", "{{school_uid}}"), ("start", "0")]
    assert cleaner.find_fixes(c, env) == []


def test_cleaner_changes_saved_files(tmp_path):
    c = _collection()
    cf.write_collection(c, tmp_path / "Test")
    c2, _ = cf.read_collection(tmp_path / "Test")
    fix = next(f for f in cleaner.find_fixes(c2) if f.request_id == "b")
    fix.var = "{{ school nid }}"  # typed with braces and a space
    cleaner.apply_fixes(c2, [fix])
    cf.write_collection(c2, tmp_path / "Test")
    c3, _ = cf.read_collection(tmp_path / "Test")
    assert c3.find_request("b").url == "{{base_url}}/building/{{school_nid}}/sections"


def test_requests_in_folder():
    c = _collection()
    assert [label for label, _ in cleaner.requests_in(c, "f")] == ["Buildings / Bldg"]
    assert len(cleaner.requests_in(c)) == 5


def test_check_collection_flags_problems():
    c = Collection(id="c", name="T", items=[
        Request(id="a", name="Empty", url=""),
        Request(id="b", name="Bad body", method="POST", url="{{x}}/y", body_mode="json", body='{"a": '),
        Request(id="c", name="Var body ok", method="POST", url="{{x}}/y", body_mode="json", body='{"a": {{n}}}'),
    ])
    msgs = {(f.where, f.level) for f in tester.check_collection(c)}
    assert ("Empty", "error") in msgs and ("Bad body", "warning") in msgs
    assert not any(w == "Var body ok" for w, _ in msgs)


def test_check_path_finds_saved_secret(tmp_path):
    folder = tmp_path / "Leaky"
    cf.write_collection(Collection(id="l", name="Leaky", items=[Request(id="r", name="R", url="{{u}}/x")]), folder)
    f = next(folder.rglob("R.json"))
    f.write_text(f.read_text(encoding="utf-8").replace('"auth": {', '"auth": {"token": "abc123realtoken", '),
                 encoding="utf-8")
    import json
    data = json.loads(f.read_text(encoding="utf-8"))
    data["auth"] = {"type": "bearer", "token": "abc123realtoken"}
    f.write_text(json.dumps(data), encoding="utf-8")
    assert any(x.level == "error" and "key" in x.message for x in tester.check_path(folder))


def test_skip_reasons():
    c = Collection(id="c", name="T", auth=Auth(type="bearer", token="{{tok}}"), items=[])
    env = Environment(variables=[KV("base", "https://x")])
    assert "change data" in tester.skip_reason(Request(method="POST", url="{{base}}/a"), c, env)
    assert "change data" in tester.skip_reason(Request(url="{{base}}/a", description="Changes data! x"), c, env)
    assert "sign-in needs {{tok}}" in tester.skip_reason(Request(url="{{base}}/a"), c, env)
    env.variables.append(KV("tok", "t"))
    assert "needs {{user_id}}" in tester.skip_reason(Request(url="{{base}}/u/{{user_id}}"), c, env)
    assert tester.skip_reason(Request(url="{{base}}/a"), c, env) == ""


def test_judge():
    assert tester.judge(200, None)[0] == tester.PASS
    assert tester.judge(401, None)[0] == tester.FAIL
    assert tester.judge(404, None)[0] == tester.WARN
    assert tester.judge(None, "OAuth 2.0 token request failed: HTTP 400")[1].startswith("Sign-in failed")


def test_run_tests_stops_after_three_refused_sign_ins(monkeypatch):
    sent = []

    def fake_execute(r, c, env, settings, session=None, all_pages=None):
        sent.append(r.name)
        res = Result(method="GET", url=r.url)
        res.status = 401
        return ResolvedRequest(method="GET", url=r.url, auth=Auth(type="none")), res

    monkeypatch.setattr(tester, "execute", fake_execute)
    c = Collection(id="c", name="T", items=[])
    reqs = [(f"R{i}", Request(name=f"R{i}", url="https://x/a")) for i in range(5)]
    reqs.insert(1, ("Write", Request(name="Write", method="DELETE", url="https://x/a")))
    out = tester.run_tests(c, reqs, None, Settings(), delay_ms=0)
    assert sent == ["R0", "R1", "R2"]
    assert [r.outcome for r in out] == ["fail", "skip", "fail", "fail", "skip", "skip"]


def test_last_updated_reads_pulls_only(tmp_path):
    logs = tmp_path / ".git" / "logs"
    logs.mkdir(parents=True)
    (logs / "HEAD").write_text(
        "0 1 A <a@b> 1700000000 -0500\tclone: from https://example.com/x.git\n"
        "1 2 A <a@b> 1700000100 -0500\tpull: Fast-forward\n"
        "2 3 A <a@b> 1700000200 -0500\tcommit: my change\n", encoding="utf-8")
    assert updater.last_updated(tmp_path) == 1700000100
    assert updater.last_updated(tmp_path / "nope") is None
    code = tmp_path / "restclient" / "ui.py"  # the app's code edited later, in this copy
    code.parent.mkdir()
    code.write_text("x", encoding="utf-8")
    os.utime(code, (1700000500, 1700000500))
    assert updater.last_updated(tmp_path) == 1700000500


def test_cleaner_borrows_names_only_when_collections_agree():
    a = Collection(id="a", name="A", items=[Request(id="1", url="{{s}}/schools/{{school_id}}/users/{{user_id}}")])
    b = Collection(id="b", name="B", items=[Request(id="2", url="{{o}}/schools/{{school_sourcedId}}/users/{{user_id}}")])
    new = Collection(id="n", name="N", items=[Request(id="3", url="{{x}}/schools/123/users/456")])
    found = {f.value: f.var for f in cleaner.find_fixes(new, None, [a, b, new])}
    assert found == {"123": "school_id", "456": "user_id"}  # schools/ clashes: falls back to the plain name
