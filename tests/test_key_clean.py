"""A collection with real keys typed into it (as in a raw Postman export) comes out with only {{variables}}."""

import json

from restclient import collection_files as cf
from restclient import key_guard, team, tester
from restclient.config import Settings
from restclient.models import KV, Auth, Collection, Folder, Request


def _collection_with_keys() -> Collection:
    token = Request(name="Get access token", method="POST", url="{{token_url}}",
                    form=[KV("grant_type", "client_credentials"), KV("client_id", "abc123"),
                          KV("client_secret", "s3cr3t-value-1234")])
    lines = Request(name="Get all line items", url="{{domain}}/ims/oneroster/v1p1/lineItems",
                    auth=Auth(type="oauth1", consumer_key="key-5678", consumer_secret="another-s3cr3t-9876"))
    template = Request(name="Template", url="{{domain}}/ims/oneroster/v1p1/orgs",
                       auth=Auth(type="bearer", token="eyJhbGciOiJIUzI1NiJ9.real.token"))
    return Collection(name="OneRoster", items=[Folder(name="SIS Connect", items=[token]),
                                               Folder(name="Infinite Campus", items=[lines, template])],
                      variables=[KV("Skyward-Integration-Token", "real-integration-token-42"),
                                 KV("domain", "https://district.example.com")])


def _secrets(folder):
    return [f"{p.name}: {b}" for p in folder.rglob("*.json")
            for b in team.secrets_in(json.loads(p.read_text(encoding="utf-8")))]


def test_clean_swaps_every_key_for_a_variable_and_keeps_no_value(tmp_path):
    folder = tmp_path / "collections" / "OneRoster"
    cf.write_collection(_collection_with_keys(), folder, strip_secrets=False)
    assert _secrets(folder)  # the same failure GitHub's check showed

    swapped, by_hand = key_guard.clean_folder(tmp_path / "collections")

    assert by_hand == []
    assert len(swapped) == 4
    assert _secrets(folder) == []
    assert not [f for f in tester.check_path(folder) if f.level == "error"]
    text = " ".join(p.read_text(encoding="utf-8") for p in folder.rglob("*.json"))
    for value in ("s3cr3t-value-1234", "another-s3cr3t-9876", "eyJhbGciOiJIUzI1NiJ9", "real-integration-token-42"):
        assert value not in text and not any(value in s for s in swapped)  # gone, and never shown
    assert "{{client_secret}}" in text and "{{consumer_secret}}" in text and "{{token}}" in text
    assert "https://district.example.com" in text  # not a key: left alone


def test_clean_command_says_what_to_do_next(tmp_path, capsys):
    folder = tmp_path / "OneRoster"
    cf.write_collection(_collection_with_keys(), folder, strip_secrets=False)
    assert key_guard.main(["--clean", str(folder)]) == 0
    out = capsys.readouterr().out
    assert "Swapped 4 key(s)" in out and "{{variables}}" in out and "ask the district for new ones" in out
    assert key_guard.main(["--clean", str(folder)]) == 0
    assert "No keys found" in capsys.readouterr().out


def test_clean_never_deletes_or_touches_a_file_it_cannot_load(tmp_path):
    folder = tmp_path / "OneRoster"
    cf.write_collection(_collection_with_keys(), folder, strip_secrets=False)
    broken = folder / "SIS Connect" / "Half saved.json"
    broken.write_text("{ not json", encoding="utf-8")
    lock = folder / "~lock.json"  # the app doesn't load these: saving the collection would delete it
    lock.write_text("{}", encoding="utf-8")
    names = sorted(p.name for p in folder.rglob("*.json"))

    swapped, by_hand = key_guard.clean_folder(folder)

    assert len(swapped) == 4 and len(by_hand) == 1 and "won't load" in by_hand[0]
    assert sorted(p.name for p in folder.rglob("*.json")) == names  # nothing deleted
    assert broken.read_text(encoding="utf-8") == "{ not json" and lock.read_text(encoding="utf-8") == "{}"
    assert key_guard.main(["--clean", str(folder)]) == 1  # still something to fix by hand


def test_clean_leaves_bodies_addresses_and_other_requests_exactly_as_they_were(tmp_path):
    folder = tmp_path / "OneRoster"
    c = _collection_with_keys()
    c.variables.append(KV("token_url", "https://district.example.com/oauth/token"))  # an address, not a key
    person = '{"givenName": "Jane", "email": "jane.doe@school.example"}'
    c.items[0].items[0].body_mode, c.items[0].items[0].body = "json", person  # in a request that has a key
    c.items[1].items.append(Request(name="Add user", method="POST", url="{{domain}}/users", body_mode="json",
                                    body=person))  # in a request that has none
    cf.write_collection(c, folder, strip_secrets=False)
    renamed = folder / "Infinite Campus" / "line items (old name).json"  # file name differs from the request's
    (folder / "Infinite Campus" / "Get all line items.json").rename(renamed)
    before = {p: p.read_text(encoding="utf-8") for p in folder.rglob("*.json")}

    swapped, by_hand = key_guard.clean_folder(folder)

    after = {p: p.read_text(encoding="utf-8") for p in folder.rglob("*.json")}
    assert by_hand == [] and len(swapped) == 4 and set(after) == set(before)
    assert after[folder / "Infinite Campus" / "Add user.json"] == before[folder / "Infinite Campus" / "Add user.json"]
    assert "jane.doe@school.example" in after[folder / "SIS Connect" / "Get access token.json"]
    assert "https://district.example.com/oauth/token" in after[folder / "_collection.json"]
    assert "{{consumer_secret}}" in after[renamed] and "another-s3cr3t-9876" not in after[renamed]
    assert _secrets(folder) == []


def test_clean_command_on_a_folder_that_is_not_there(tmp_path, capsys):
    assert key_guard.main(["--clean", str(tmp_path / "colections")]) == 1
    assert "There is no folder named" in capsys.readouterr().out


def test_clean_changes_only_the_files_that_had_a_key(tmp_path):
    folder = tmp_path / "OneRoster"
    c = _collection_with_keys()
    c.items[1].items.append(Request(name="All orgs", url="{{domain}}/ims/oneroster/v1p1/orgs"))
    cf.write_collection(c, folder, strip_secrets=False)
    before = {p: p.read_bytes() for p in folder.rglob("*.json")}

    key_guard.clean_folder(folder)

    after = {p: p.read_bytes() for p in folder.rglob("*.json")}
    assert set(after) == set(before)  # no file added or removed
    changed = sorted(p.name for p in before if before[p] != after[p])
    assert changed == ["Get access token.json", "Get all line items.json", "Template.json", "_collection.json"]


def test_opening_the_app_takes_keys_out_of_the_shared_folder(tmp_path, monkeypatch):
    from restclient.storage import Store
    folder = tmp_path / "collections"
    cf.write_collection(_collection_with_keys(), folder / "OneRoster", strip_secrets=False)
    settings = Settings(collections_dir=str(folder))

    plain = Store(settings)  # a folder that isn't shared through GitHub is left as it is
    plain.load_collections()
    assert plain.cleaned == [] and _secrets(folder)

    monkeypatch.setattr(Settings, "uses_team_collections", property(lambda self: True))
    store = Store(settings)
    loaded = store.load_collections()

    assert len(store.cleaned) == 4 and _secrets(folder) == []
    assert not any(v in " ".join(store.cleaned) for v in ("s3cr3t-value-1234", "another-s3cr3t-9876"))
    token = loaded[0].items[0].items[0]  # what the app shows is what the file says
    assert [f.value for f in token.form if f.key == "client_secret"] == ["{{client_secret}}"]
    assert key_guard.issues(token) == []
    again = Store(settings)
    again.load_collections()
    assert again.cleaned == []
