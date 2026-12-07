"""Keys never go in requests or collections: the Save check, 'Move to my environment' and the git commit check."""

import json
import os
import subprocess
import sys
from pathlib import Path

from restclient import collection_files as cf
from restclient import key_guard, team
from restclient.models import Auth, Collection, Environment, KV, Request

ROOT = Path(__file__).resolve().parents[1]


def _keyed_request() -> Request:
    return Request(name="Get access token", method="POST", url="{{token_url}}", body_mode="form",
                   form=[KV("grant_type", "client_credentials"), KV("client_secret", "abc123")],
                   headers=[KV("Authorization", "Bearer xyz")],
                   auth=Auth(type="oauth1", consumer_key="{{consumer_key}}", consumer_secret="s3cret"))


def test_finds_the_same_keys_as_githubs_check():
    r = _keyed_request()
    labels = [i.label for i in key_guard.issues(r)]
    assert labels == ["Auth: consumer_secret", "Headers: Authorization", "Body (form): client_secret"]
    assert team.secrets_in(cf.request_to_file(r, strip_secrets=False))
    ok = Request(url="{{base_url}}/users", form=[KV("client_secret", "{{client_secret}}")],
                 auth=Auth(type="inherit", consumer_secret="leftover"))  # 'Inherit' isn't written to the file
    assert key_guard.issues(ok) == []


def test_move_to_env_swaps_in_variables():
    r = _keyed_request()
    env = Environment(name="District", variables=[KV("client_secret", "")])
    moved = key_guard.move_to_env(key_guard.issues(r), env)
    assert sorted(moved) == ["authorization", "client_secret", "consumer_secret"]
    assert r.auth.consumer_secret == "{{consumer_secret}}" and r.form[1].value == "{{client_secret}}"
    assert r.headers[0].value == "{{authorization}}"
    have = {v.key: (v.value, v.secret) for v in env.variables}
    assert have["client_secret"] == ("abc123", True) and have["consumer_secret"] == ("s3cret", True)
    assert key_guard.issues(r) == [] and team.secrets_in(cf.request_to_file(r, strip_secrets=False)) == []


def test_never_overwrites_a_different_key_or_moves_body_text():
    r = Request(body_mode="raw", body='{"password": "Hunter2!"}', form=[KV("client_secret", "abc123")])
    env = Environment(variables=[KV("client_secret", "other-district")])
    found = key_guard.issues(r)
    assert [key_guard.blocked(i, env) != "" for i in found] == [True, True]
    assert key_guard.move_to_env(found, env) == [] and r.form[0].value == "abc123"
    assert key_guard.blocked(found[0], None) == "pick an environment first"


def test_collection_variables_keep_their_name():
    c = Collection(variables=[KV("Skyward-Integration-Token", "tok"), KV("base_url", "https://x.test")])
    env = Environment()
    assert key_guard.move_to_env(key_guard.issues(c), env) == ["Skyward-Integration-Token"]
    assert c.variables[0].value == "" and env.variables[0].value == "tok" and env.variables[0].secret


def _git(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)


def test_a_commit_takes_the_keys_out_and_only_a_key_in_body_text_stops_it(tmp_path, monkeypatch):
    empty = tmp_path / "gitconfig"
    empty.write_text("")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    repo = tmp_path / "repo"
    repo.mkdir()
    _git("init", "-b", "main", cwd=repo)
    _git("config", "user.name", "me", cwd=repo)
    _git("config", "user.email", "me@example.test", cwd=repo)
    hooks = repo / ".githooks"
    hooks.mkdir()
    (hooks / "pre-commit").write_bytes((ROOT / ".githooks" / "pre-commit").read_bytes())
    os.chmod(hooks / "pre-commit", 0o755)
    # the hook runs the app's checker with this test's Python
    (hooks / "pre-commit").write_text(
        f'#!/bin/sh\nPYTHONPATH="{ROOT.as_posix()}" exec "{Path(sys.executable).as_posix()}" -m restclient.key_guard\n',
        encoding="utf-8", newline="\n")
    assert team.turn_on_key_check(repo)
    assert _git("config", "core.hooksPath", cwd=repo).stdout.strip() == ".githooks"

    req = repo / "collections" / "OneRoster" / "Get access token.json"
    req.parent.mkdir(parents=True)
    req.write_text(json.dumps(cf.request_to_file(_keyed_request(), strip_secrets=False)), encoding="utf-8")
    _git("add", ".", cwd=repo)
    done = _git("commit", "-m", "add", cwd=repo)
    assert done.returncode == 0  # committed, without the keys
    assert "swapped for {{variables}}" in done.stderr and "client_secret" in done.stderr
    sent = _git("show", "HEAD:collections/OneRoster/Get access token.json", cwd=repo).stdout
    for text in (sent, req.read_text(encoding="utf-8"), done.stderr + done.stdout):
        assert "abc123" not in text and "s3cret" not in text and "Bearer xyz" not in text
    assert "{{client_secret}}" in sent and "{{consumer_secret}}" in sent and "{{authorization}}" in sent
    assert team.secrets_in(json.loads(sent)) == []
    assert _git("status", "--porcelain", cwd=repo).stdout.strip() == ""  # the file on disk matches what was sent

    body = Request(name="Log in", method="POST", url="{{base_url}}/login", body_mode="raw",
                   body='{"password": "Hunter2!"}')  # inside body text: can't be swapped for you
    other = repo / "collections" / "OneRoster" / "Log in.json"
    other.write_text(json.dumps(cf.request_to_file(body, strip_secrets=False)), encoding="utf-8")
    _git("add", ".", cwd=repo)
    done = _git("commit", "-m", "add", cwd=repo)
    assert done.returncode != 0 and "NOT COMMITTED" in done.stderr and "Hunter2!" not in done.stderr
    assert "Log in" in done.stderr and "password" in done.stderr


def test_hook_script_is_shipped():
    text = (ROOT / ".githooks" / "pre-commit").read_text(encoding="utf-8")
    assert text.startswith("#!/bin/sh") and "restclient.key_guard" in text and "\r" not in text
