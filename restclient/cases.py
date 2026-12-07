"""Cases: each support case is worked in one district connection, and what's done is tagged with the case #.

An environment is one district's connection to one system (its own address and keys), kept only on this
computer. A district usually has several: "Springfield USD · Schoology API",
"Springfield USD · OneRoster", or a second set of keys such as "Springfield USD · OneRoster (Admin)".

A district connection is made for one collection (OneRoster, eSchoolPLUS, PS SIS...): it holds every
{{variable}} that collection's requests use, so they're ready to send. The bundled example environments are listed
last in the case window.
"""

from __future__ import annotations

import copy
import re

from .models import KV, Auth, Collection, Environment
from .variables import auth_strings, find_vars, is_unset, request_variables

SEP = " · "
_CONNECTION = re.compile(r"url|domain|host|secret|client|token|consumer|password|tenant|(^|_)(api_?)?key$", re.I)
_ADDRESS = re.compile(r"url|domain|host", re.I)
_SECRET = re.compile(r"secret|password|api_?key|token(?!_url|_type)", re.I)
_EXAMPLE = re.compile(r"\s*\(example\)\s*$|\s*-\s*example district\s*$", re.I)


def is_template(env: Environment) -> bool:
    """A bundled example ('... (example)', 'Schoology - Example District'): not a district."""
    return bool(_EXAMPLE.search(env.name))


def system_of(env_name: str) -> str:
    """'Springfield USD · OneRoster (Admin)' -> 'OneRoster' (the collection)."""
    return re.sub(r"\s*\([^)]*\)\s*$", "", label_of(env_name)).strip()


def connection_label(system: str, keys: str = "") -> str:
    """'OneRoster', 'Admin' -> 'OneRoster (Admin)'."""
    system, keys = system.strip(), keys.strip()
    return f"{system} ({keys})" if system and keys else system or keys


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


def is_address(key: str) -> bool:
    return bool(_ADDRESS.search(key))


def is_secret(key: str) -> bool:
    return bool(_SECRET.search(key))


def _used_by(c: Collection, sign_in: str = "") -> set[str]:
    """Variables a collection's requests use that the collection itself doesn't give a value.
    With a sign-in chosen for the connection, the collection's and requests' own OAuth isn't used, so the
    variables only that needs (e.g. {{consumer_secret}} left by a Postman import) are left out."""
    env = Environment(auth=sign_in_auth(sign_in)) if sign_in else None
    used = set().union(*(request_variables(r, c, env) for _, r in c.walk())) if c.items else set()
    for t in auth_strings(env.auth if env else c.auth):
        used |= find_vars(t)
    given = {v.key for v in c.variables if v.enabled and not is_unset(v.value)}
    return {v for v in used if not v.startswith("$")} - given


def collection_fields(c: Collection, sign_in: str = "") -> tuple[list[str], list[str]]:
    """Every {{variable}} the collection's requests use that the collection doesn't fill itself, in two groups:
    (address and keys, address first), (everything else, e.g. sourcedId_term).

    A district connection made for this collection fills them all, so its requests are ready to send:
    {{domain}}/ims/oneroster/rostering/v1p2/terms/{{sourcedId_term}} needs domain and sourcedId_term."""
    used = sorted(_used_by(c, sign_in), key=str.lower)
    connection = sorted((k for k in used if _CONNECTION.search(k) or is_secret(k)), key=lambda k: not is_address(k))
    return connection, [k for k in used if k not in connection]


# How a district connection signs in. Set here, never on a request's Auth tab.
SIGN_IN = {
    "": "Same as the collection (or each request's Auth tab, like before)",
    "oauth2": "OAuth 2.0: token (auth) URL + key + secret. OneRoster, PowerSchool, Infinite Campus, Blackbaud",
    "oauth1": "OAuth 1.0 for OneRoster: key + secret, no token URL. Older keys (e.g. legacy Blackbaud)",
}
SIGN_IN_FIELDS = {"oauth2": ["token_url", "client_id", "client_secret"], "oauth1": ["client_id", "client_secret"]}


def sign_in_auth(choice: str) -> Auth:
    """The connection's sign-in for a SIGN_IN choice, using its {{token_url}} / {{client_id}} / {{client_secret}}."""
    if choice == "oauth2":
        return Auth(type="oauth2", token_url="{{token_url}}", client_id="{{client_id}}",
                    client_secret="{{client_secret}}")
    if choice == "oauth1":
        return Auth(type="oauth1", consumer_key="{{client_id}}", consumer_secret="{{client_secret}}",
                    signature_method="HMAC-SHA256")
    return Auth(type="inherit")


def sign_in_of(auth: Auth) -> str:
    return auth.type if auth.type in ("oauth2", "oauth1") else ""


def default_sign_in(c: Collection | None) -> str:
    """OneRoster signs in with OAuth 2.0 nearly everywhere now, even when an old collection says OAuth 1.0."""
    if not c or c.auth.type == "oauth2":
        return ""
    if "oneroster" in c.name.lower() or any("/ims/oneroster/" in r.url.lower() for _, r in c.walk()):
        return "oauth2"
    return ""


def with_sign_in_fields(connection: list[str], choice: str) -> list[str]:
    """The address/key fields plus the ones the sign-in needs (token_url, client_id, client_secret)."""
    out = list(connection)
    for f in SIGN_IN_FIELDS.get(choice, []):
        if f not in out:
            out.append(f)
    return out


def district_environment(district: str, label: str, values: dict[str, str],
                         base: Environment | None = None) -> Environment:
    """A new district connection named "district · label" holding the given variables (blank = fill in later).

    base = the connection it is another set of keys for: its other values are kept, its secrets never."""
    env = Environment.from_dict(copy.deepcopy(base.to_dict())) if base else Environment()
    env.id, env.path, env.name = Environment().id, None, env_name(district, label)
    for v in env.variables:
        if v.secret:
            v.value = ""
    for f in ("password", "token", "consumer_secret", "token_secret", "client_secret", "key_value"):
        value = getattr(env.auth, f, "")
        if value and "{{" not in value:  # a key typed into the sign-in: never copy it
            setattr(env.auth, f, "")
    have = {v.key: v for v in env.variables}
    for key, value in values.items():
        if key in have:
            have[key].value = value.strip()
        else:
            env.variables.append(KV(key, value.strip(), True, is_secret(key)))
    return env
