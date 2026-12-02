"""Collection Cleaner: find ids and server addresses typed straight into request URLs and swap in {{variables}}.

  {{base_url}}/building/12345678/sections  ->  {{base_url}}/building/{{school_id}}/sections

The variable name it suggests, best first:
  1. a variable in the chosen environment that already holds that value;
  2. the name the same collection uses after the same word (other requests have schools/{{school_id}});
  3. the word before the id, made singular: buildings/123 -> {{building_id}}.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .models import Collection, Environment, Request

_ID = re.compile(r"^(\d{3,}|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})$")
_VAR_SEG = re.compile(r"^\{\{([\w.\-$]+)\}\}$")
_ID_KEY = re.compile(r"(^|_)(id|ids|uid|uids|nid|nids)$|sourcedid$|^\w+id$", re.I)
# a word that names the same thing as another word (Schoology calls schools "buildings" too)
_SAME = {"building": "schools", "buildings": "schools", "school": "schools", "user": "users", "section": "sections",
         "course": "courses", "class": "classes", "group": "groups"}


@dataclass
class Fix:
    collection_id: str
    request_id: str
    label: str  # Folder / Request name
    kind: str  # "path" | "param" | "host"
    what: str  # plain words: "id in the URL", "id in param school_uids", "server address"
    value: str  # what is there now
    var: str  # the variable to use instead
    index: int = -1  # path: the segment position; param: the position in request.params
    key: str = ""  # param: its name

    @property
    def before(self) -> str:
        return self.value

    @property
    def after(self) -> str:
        return "{{%s}}" % self.var


def is_id(text: str) -> bool:
    return bool(_ID.match(text or ""))


def _singular(word: str) -> str:
    w = word.lower().replace("-", "_")
    if w.endswith("ies"):
        return w[:-3] + "y"
    if w.endswith(("sses", "ches", "shes")):
        return w[:-2]
    if w.endswith("s") and not w.endswith("ss"):
        return w[:-1]
    return w


def _split(url: str) -> tuple[list[str], str]:
    path, sep, query = url.partition("?")
    return path.split("/"), sep + query


def learned_names(collections: list[Collection]) -> tuple[dict[str, str], dict[str, str]]:
    """What the collections already call things: word before a {{var}} in a URL, and param name -> {{var}}."""
    words: dict[str, dict[str, int]] = {}
    params: dict[str, dict[str, int]] = {}
    for c in collections:
        for _, r in c.walk():
            segs, _ = _split(r.url)
            for prev, seg in zip(segs, segs[1:]):
                m = _VAR_SEG.match(seg)
                if m and prev and "{{" not in prev:
                    words.setdefault(prev.lower(), {}).setdefault(m.group(1), 0)
                    words[prev.lower()][m.group(1)] += 1
            for kv in r.params:
                m = _VAR_SEG.match(kv.value.strip())
                if m:
                    params.setdefault(kv.key.lower(), {}).setdefault(m.group(1), 0)
                    params[kv.key.lower()][m.group(1)] += 1

    def best(d):
        return {k: max(v, key=v.get) for k, v in d.items()}

    return best(words), best(params)


def _agreed(collections: list[Collection]) -> tuple[dict[str, str], dict[str, str]]:
    """Names other collections use, only where they all agree (schools/ is {{school_id}} in Schoology but
    {{school_sourcedId}} in OneRoster: then neither is suggested)."""
    out: tuple[dict[str, str], dict[str, str]] = ({}, {})
    clash: tuple[set, set] = (set(), set())
    for c in collections:
        for i, names in enumerate(learned_names([c])):
            for k, v in names.items():
                if out[i].setdefault(k, v) != v:
                    clash[i].add(k)
    return tuple({k: v for k, v in out[i].items() if k not in clash[i]} for i in range(2))


def _env_names(env: Environment | None) -> dict[str, str]:
    """value -> variable name, for the environment's plain (not secret) values."""
    out: dict[str, str] = {}
    for kv in (env.variables if env else []):
        if kv.enabled and kv.key and kv.value.strip() and not kv.secret:
            out.setdefault(kv.value.strip(), kv.key)
    return out


def suggest(word: str, value: str, env_names: dict[str, str], words: dict[str, str]) -> str:
    if value in env_names:
        return env_names[value]
    w = (word or "").lower()
    if w in words:
        return words[w]
    if _SAME.get(w) in words:
        return words[_SAME[w]]
    if not w or is_id(w) or "{{" in w or re.match(r"^v\d+(p\d+)?$", w):  # no word, or an API version
        return "id"
    return re.sub(r"\W+", "_", _singular(w)).strip("_") + "_id"


def _request_fixes(c: Collection, label: str, r: Request, env_names, words, params) -> list[Fix]:
    out: list[Fix] = []
    segs, _ = _split(r.url)
    first = 3 if r.url.lower().startswith(("http://", "https://")) else 1  # not the server address itself
    for i, seg in enumerate(segs):
        if i >= first and is_id(seg):
            out.append(Fix(c.id, r.id, label, "path", "id in the URL", seg,
                           suggest(segs[i - 1] if i else "", seg, env_names, words), index=i))
    for i, kv in enumerate(r.params):
        v = kv.value.strip()
        if v and "{{" not in v and _ID_KEY.search(kv.key) and all(is_id(p.strip()) for p in v.split(",")):
            var = env_names.get(v) or params.get(kv.key.lower()) or re.sub(r"s$", "", kv.key.lower())
            out.append(Fix(c.id, r.id, label, "param", f"id in param {kv.key}", v, var, index=i, key=kv.key))
    if r.url.lower().startswith(("http://", "https://")):
        hosts = sorted((v for v in env_names if v.lower().startswith(("http://", "https://"))
                        and r.url.startswith(v.rstrip("/"))), key=len, reverse=True)
        if hosts:
            v = hosts[0].rstrip("/")
            out.append(Fix(c.id, r.id, label, "host", "server address", v, env_names[hosts[0]]))
    return out


def requests_in(c: Collection, folder_id: str | None = None) -> list[tuple[str, Request]]:
    """(Folder / Name, request) for every request in the collection, or in one folder of it."""
    from .models import Folder

    def walk(items, trail):
        for it in items:
            if isinstance(it, Folder):
                yield from walk(it.items, trail + [it.name])
            else:
                yield " / ".join(trail + [it.name]), it

    if folder_id:
        for trail, f in c.folders():
            if f.id == folder_id:
                return list(walk(f.items, trail))  # trail ends with the folder's own name
        return []
    return list(walk(c.items, []))


def find_fixes(c: Collection, env: Environment | None = None,
               others: list[Collection] | None = None) -> list[Fix]:
    """Hard-coded ids (and, with an environment, server addresses) in the collection's requests."""
    words, params = _agreed([o for o in (others or []) if o.id != c.id])
    own_words, own_params = learned_names([c])  # the collection's own names come first
    words, params = {**words, **own_words}, {**params, **own_params}
    env_names = _env_names(env)
    out: list[Fix] = []
    for trail, r in c.walk():
        out += _request_fixes(c, " / ".join(trail + [r.name]), r, env_names, words, params)
    return out


def clean_var(name: str) -> str:
    """A safe variable name from what was typed ("{{ school id }}" -> "school_id")."""
    return re.sub(r"[^\w.\-]+", "_", (name or "").strip().strip("{} ")).strip("_")


def apply_fixes(c: Collection, fixes: list[Fix]) -> list[str]:
    """Make the changes in the collection (not saved yet). Returns the ids of the requests that changed."""
    changed: list[str] = []
    order = {"path": 0, "param": 1, "host": 2}  # the address last: it changes where the path segments are
    for f in sorted(fixes, key=lambda f: order[f.kind]):
        r = c.find_request(f.request_id)
        var = clean_var(f.var)
        if r is None or not var:
            continue
        if f.kind == "path":
            path, sep, query = r.url.partition("?")
            segs = path.split("/")
            if 0 <= f.index < len(segs) and segs[f.index] == f.value:
                segs[f.index] = "{{%s}}" % var
                r.url = "/".join(segs) + sep + query
            else:
                continue
        elif f.kind == "param":
            if 0 <= f.index < len(r.params) and r.params[f.index].value.strip() == f.value:
                r.params[f.index].value = "{{%s}}" % var
                r.url = _set_query(r.url, f.key, f.value, "{{%s}}" % var)
            else:
                continue
        elif f.kind == "host":
            if not r.url.startswith(f.value):
                continue
            r.url = "{{%s}}" % var + r.url[len(f.value):]
        if r.id not in changed:
            changed.append(r.id)
    return changed


def _set_query(url: str, key: str, old: str, new: str) -> str:
    """Keep a query string typed into the URL in step with the Params tab."""
    path, sep, query = url.partition("?")
    if not sep:
        return url
    parts = [f"{key}={new}" if p == f"{key}={old}" else p for p in query.split("&")]
    return path + "?" + "&".join(parts)
