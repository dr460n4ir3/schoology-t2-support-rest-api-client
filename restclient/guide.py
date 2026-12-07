"""The in-app Guide (the ? buttons). Its text lives in docs/APP_GUIDE.md; this file reads it.

Reading the code to learn what the app does? Start with docs/APP_GUIDE.md: each topic there describes one part
of the app in the words a support agent sees, names the tab it lives on, and the control that starts it.

One document, three uses:
  - the Guide window (the ? button, top right)
  - the small ? buttons beside each area, which open the Guide at that topic
  - "Show me where", which opens the tab and boxes the control in red (the topic's spot: a g-... class in ui.py)

tests/test_guide.py checks every tab and spot named in the document exists in the app.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .config import resource_dir

GUIDE_FILE = "docs/APP_GUIDE.md"


@dataclass
class Topic:
    id: str
    title: str
    icon: str = "help_outline"
    summary: str = ""  # "What it's for": one line
    where: str = ""  # "Where": where it is on the screen, in words
    steps: list[str] = field(default_factory=list)  # numbered steps
    table: list[tuple[str, str]] = field(default_factory=list)  # (thing, what it means / what to do)
    table_head: tuple[str, str] = ("What", "What it means")
    tips: list[str] = field(default_factory=list)  # "Good to know"
    tab: str = ""  # the tab "Show me where" opens (Request, Bulk Runner, Environments or a tool)
    spot: str = ""  # css class of the control "Show me where" boxes in red
    see: list[str] = field(default_factory=list)  # ids of related topics

    def text(self) -> str:
        """Everything in the topic as one string (for search)."""
        rows = [f"{a} {b}" for a, b in self.table]
        return " ".join([self.title, self.summary, self.where, *self.steps, *rows, *self.tips]).lower()


_META = re.compile(r"<!--(.*?)-->")


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split(" | ")]


def parse(text: str) -> list[Topic]:
    """Topics from the guide document: one per '## ' section."""
    topics = []
    for section in re.split(r"^## ", text, flags=re.M)[1:]:
        lines = section.splitlines()
        t = Topic(id="", title=lines[0].strip())
        rows, in_tips = [], False
        for line in lines[1:]:
            s = line.strip()
            m = _META.fullmatch(s)
            if m:
                for part in m.group(1).split("|"):
                    key, _, value = part.partition(":")
                    key, value = key.strip(), value.strip()
                    if key == "see":
                        t.see = [v.strip() for v in value.split(",") if v.strip()]
                    elif key in ("id", "icon", "tab", "spot"):
                        setattr(t, key, value)
            elif s.startswith("**What it's for:**"):
                t.summary = s.removeprefix("**What it's for:**").strip()
            elif s.startswith("**Where:**"):
                t.where = s.removeprefix("**Where:**").strip()
            elif s == "**Good to know**":
                in_tips = True
            elif re.match(r"\d+\. ", s):
                t.steps.append(s.split(". ", 1)[1])
            elif s.startswith("|") and not re.fullmatch(r"[|\s:-]+", s):
                rows.append(_cells(s))
            elif s.startswith("- ") and in_tips:
                t.tips.append(s[2:])
        if rows:
            t.table_head = (rows[0] + ["", ""])[:2]
            t.table = [tuple((r + ["", ""])[:2]) for r in rows[1:]]
        t.id = t.id or re.sub(r"[^a-z0-9]+", "-", t.title.lower()).strip("-")
        topics.append(t)
    return topics


def _load() -> list[Topic]:
    path = Path(resource_dir()) / GUIDE_FILE
    try:
        topics = parse(path.read_text(encoding="utf-8"))
    except OSError:
        topics = []
    return topics or [Topic(id="start", title="Guide", summary=f"The guide file is missing: {GUIDE_FILE}.",
                            where="Ask the person who looks after the app.")]


TOPICS: list[Topic] = _load()
_BY_ID = {t.id: t for t in TOPICS}


def topic(topic_id: str) -> Topic:
    return _BY_ID.get(topic_id, TOPICS[0])


def find(words: str) -> list[Topic]:
    """Topics containing every word typed (all of them when nothing is typed)."""
    wanted = (words or "").lower().split()
    return [t for t in TOPICS if all(w in t.text() for w in wanted)]


def markdown(t: Topic) -> str:
    """One topic's steps, table and tips as Markdown, as the Guide window shows them."""
    out = []
    if t.steps:
        out += [f"{i}. {s}" for i, s in enumerate(t.steps, 1)] + [""]
    if t.table:
        out += [f"| {t.table_head[0]} | {t.table_head[1]} |", "| --- | --- |"]
        out += [f"| {a} | {b} |" for a, b in t.table] + [""]
    if t.tips:
        out += ["**Good to know**", ""] + [f"- {tip}" for tip in t.tips]
    return "\n".join(out)
