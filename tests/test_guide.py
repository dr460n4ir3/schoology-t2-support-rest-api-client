"""The in-app guide only points at things that exist in the app."""

import re
from pathlib import Path

from restclient import guide

UI = (Path(guide.__file__).parent / "ui.py").read_text(encoding="utf-8")


def test_every_topic_says_what_it_is_and_how():
    ids = [t.id for t in guide.TOPICS]
    assert len(ids) == len(set(ids))
    for t in guide.TOPICS:
        assert t.title and t.icon and t.summary and t.where, t.id
        assert t.steps or t.table, t.id  # something to do or something to read
        assert set(t.see) <= set(ids), t.id
        assert guide.markdown(t).strip(), t.id


def test_show_me_where_points_at_real_tabs_and_controls():
    tabs = set(re.findall(r'ui\.tab\("([^"]+)"', UI)) | {name for name, _, _ in _tools()}
    for t in guide.TOPICS:
        assert not t.tab or t.tab in tabs, (t.id, t.tab)
        assert not t.spot or re.search(rf'classes\("[^"]*\b{t.spot}\b', UI), (t.id, t.spot)


def test_every_help_button_opens_a_real_topic():
    used = set(re.findall(r'help_button\("([a-z_]+)"', UI))
    assert used and used <= {t.id for t in guide.TOPICS}


def test_search_finds_topics_by_any_word():
    assert [t.id for t in guide.find("")] == [t.id for t in guide.TOPICS]
    assert "signin" in [t.id for t in guide.find("token scope")]
    assert "errors" in [t.id for t in guide.find("401")]
    assert guide.find("zzzz-not-a-word") == []
    assert guide.topic("nope").id == "start"


def _tools():
    from restclient.ui import TOOLS
    return TOOLS
