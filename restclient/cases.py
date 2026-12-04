"""Cases: each support case is worked in one district's environment, and what's done is tagged with the case #.

An environment is one district's connection (address and keys), kept only on this computer. A district can
have more than one set of keys: they are separate environments named "District · Label", e.g.
"Springfield USD · Main" and "Springfield USD · Admin".
"""

from __future__ import annotations

import copy
import re

from .models import Environment
from .variables import is_unset

SEP = " · "
_CONNECTION = re.compile(r"url|key|secret|client|token|consumer|password|tenant", re.I)


def clean_case(text: str) -> str:
    """'  #01234567 ' -> '01234567'."""
    return re.sub(r"\s+", " ", str(text or "")).strip().lstrip("#").strip()


def district_of(env_name: str) -> str:
    return env_name.split(SEP, 1)[0].strip()


def label_of(env_name: str) -> str:
    return env_name.split(SEP, 1)[1].strip() if SEP in env_name else ""


def env_name(district: str, label: str = "") -> str:
    district, label = district.strip(), label.strip()
    return f"{district}{SEP}{label}" if label else district


def connection_fields(env: Environment) -> list[str]:
    """The variables a new district needs filled in: address and keys (not the ids used for lookups)."""
    return [v.key for v in env.variables if v.key and (v.secret or _CONNECTION.search(v.key))]


def new_environment(template: Environment, district: str, label: str, values: dict[str, str],
                    keep_values: bool = False) -> Environment:
    """A new environment like the template, named "district · label", with the typed values.

    keep_values=True (another set of keys for the same district) keeps the template's other values;
    secrets are never copied."""
    env = Environment.from_dict(copy.deepcopy(template.to_dict()))
    env.id, env.path, env.name = Environment().id, None, env_name(district, label)
    for v in env.variables:
        if v.key in values:
            v.value = values[v.key].strip()
        elif v.secret or not keep_values:
            v.value = "" if v.secret or not is_unset(v.value) else v.value
    for f in ("password", "token", "consumer_secret", "token_secret", "client_secret", "key_value"):
        value = getattr(env.auth, f, "")
        if value and "{{" not in value:  # a key typed into the template's sign-in: never copy it
            setattr(env.auth, f, "")
    return env
