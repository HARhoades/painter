"""Connections to model services, and their models, as settings.json keeps them.

A connection is an address, how to sign in, and one or more models. The key is
never here: it is in the credential store (credentials.py), and is only given out
for the address it was saved for.

A model's approval for PII is kept with the address it was given for, too. If the
address changes, in the window or by hand in the file, neither the key nor the
approval carries over to wherever it now points. No I/O.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
import ipaddress
import re
from urllib.parse import urlsplit
import uuid

from painter.errors import InvalidInput

NO_KEY, SAVED_KEY, ENV_KEY = "none", "saved", "env"
SIGN_INS = (NO_KEY, SAVED_KEY, ENV_KEY)
BEARER = "Authorization"
ENV_PREFIX = "PAINTER_KEY_"            # so a changed settings file can't send another secret
DEFAULT_WAIT = 300                     # seconds without a word before giving up
WAITS = (10, 3600)

_HEADER = re.compile(r"^[A-Za-z0-9!#$%&'*+.^_`|~-]+$")
_SECRET_HEADER = re.compile(r"(?i)auth|key|token|secret|cookie|password")
_ENDPOINTS = ("/chat/completions", "/models")


def new_id() -> str:
    return uuid.uuid4().hex[:12]


# ---- addresses -------------------------------------------------------------------
def is_this_computer(host: str) -> bool:
    if (host or "").lower().rstrip(".") == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def is_exposed(address: str) -> bool:
    """Unencrypted, and to another computer: others on the way could read it."""
    try:
        u = urlsplit((address or "").strip())
        return u.scheme == "http" and bool(u.hostname) and not is_this_computer(u.hostname)
    except ValueError:
        return False


def check_address(text: str, plain_ok: bool = False) -> str:
    """The address, tidied. InvalidInput says what's wrong with it. Unencrypted http
    is for this computer, or for another one when the user has agreed (plain_ok)."""
    text = (text or "").strip()
    if text and "://" not in text:
        raise InvalidInput("Start the address with https://, or http:// for a model on this "
                           "computer.")
    try:
        u = urlsplit(text)
        host, _ = u.hostname, u.port
    except ValueError:
        raise InvalidInput("That address can't be read.") from None
    if u.scheme not in ("http", "https") or not host or re.search(r"\s", text):
        raise InvalidInput("Give the service's address, such as https://models.example.edu/v1 "
                           "or http://localhost:11434/v1.")
    if u.username is not None or u.password is not None:
        raise InvalidInput("Leave the name and password out of the address; the key has a "
                           "field of its own.")
    if u.query or u.fragment:
        raise InvalidInput("Leave out everything from the ? or # on.")
    if is_exposed(text) and not plain_ok:
        raise InvalidInput("This address isn't encrypted (http). Use https, or tick the box "
                           "that allows it.")
    path = u.path.rstrip("/")
    for end in _ENDPOINTS:             # a whole endpoint was pasted
        path = path[:-len(end)] if path.endswith(end) else path
    return f"{origin(text)}{path}"


def origin(address: str) -> str:
    """Scheme, host and port: what a key and an approval belong to."""
    try:
        u = urlsplit((address or "").strip())
        port = u.port or {"http": 80, "https": 443}.get(u.scheme, 0)
    except ValueError:
        return ""
    if not u.hostname:
        return ""
    host = f"[{u.hostname}]" if ":" in u.hostname else u.hostname
    usual = port == {"http": 80, "https": 443}.get(u.scheme)
    return f"{u.scheme}://{host}" + ("" if usual else f":{port}")


# ---- headers ---------------------------------------------------------------------
def parse_headers(text: str) -> dict[str, str]:
    """Extra headers typed as "Name: value", one per line."""
    out = {}
    for line in (text or "").splitlines():
        if line.strip():
            name, colon, value = line.partition(":")
            if not colon:
                raise InvalidInput(f"Write each extra header as Name: value ({line.strip()!r}).")
            out[name.strip()] = value.strip()
    check_headers(out)
    return out


def check_headers(headers: dict[str, str]) -> None:
    for name, value in headers.items():
        if not _HEADER.match(name) or not value.isascii() or not value.isprintable():
            raise InvalidInput(f"{name!r} can't be sent as a header.")
        if _SECRET_HEADER.search(name):
            raise InvalidInput(f"{name} looks like it holds a key. Extra headers are kept in "
                               "a plain file; use the key field, and say which header it goes "
                               "in.")


def check_key(key: str) -> str:
    key = (key or "").strip()
    if not key:
        raise InvalidInput("The key is empty.")
    if not key.isascii() or not key.isprintable() or " " in key:
        raise InvalidInput("The key has spaces or characters a key can't have. Copy it again.")
    return key


# ---- what's kept -------------------------------------------------------------------
@dataclass(frozen=True)
class Model:
    name: str                          # the service's own name for it
    title: str = ""                    # how Painter shows it; "" -> the name
    pii: bool | None = None            # approved for PII; None: not answered
    pii_at: str = ""                   # the origin that answer was given for
    images: bool = False               # can read pictures
    pdfs: bool = False                 # can read PDF files as they are
    window: int | None = None          # context window, in tokens; None: not known
    longest_reply: int | None = None   # in tokens
    extra: dict = field(default_factory=dict, compare=False)

    @property
    def shown(self) -> str:
        return self.title or self.name


@dataclass(frozen=True)
class Connection:
    id: str
    name: str
    address: str
    format: str                        # an adapter's name (adapters/)
    sign_in: str = NO_KEY
    key_header: str = BEARER
    key_env: str = ""                  # ENV_KEY: the variable that holds the key
    plain_ok: bool = False             # the user agreed to http on their network
    wait: int = DEFAULT_WAIT
    headers: dict = field(default_factory=dict)
    models: tuple[Model, ...] = ()
    extra: dict = field(default_factory=dict, compare=False)

    @property
    def origin(self) -> str:
        return origin(self.address)

    def approved(self, model: Model) -> bool:
        """Whether the user approved this model for PII at this address."""
        return model.pii is True and model.pii_at == self.origin

    def answered(self, model: Model) -> bool:
        """Whether the approval question has been answered for this address."""
        return model.pii is not None and model.pii_at == self.origin

    def model(self, name: str) -> Model | None:
        return next((m for m in self.models if m.name == name), None)

    def with_model(self, model: Model, instead_of: str = "") -> "Connection":
        """This connection with the model added, or put in another's place."""
        at = instead_of or model.name
        clash = self.model(model.name)
        if clash is not None and model.name != at:
            raise InvalidInput(f"{model.name} is already on this connection.")
        if self.model(at) is None:
            return replace(self, models=(*self.models, model))
        return replace(self, models=tuple(model if m.name == at else m for m in self.models))

    def without_model(self, name: str) -> "Connection":
        return replace(self, models=tuple(m for m in self.models if m.name != name))


def check_connection(c: Connection) -> Connection:
    """The connection, tidied; InvalidInput if it can't be used as it is."""
    if not c.name.strip():
        raise InvalidInput("Give the connection a name.")
    if c.sign_in not in SIGN_INS:
        raise InvalidInput("Choose how to sign in.")
    if c.sign_in != NO_KEY and not _HEADER.match(c.key_header or ""):
        raise InvalidInput("Give the name of the header the key goes in.")
    if c.sign_in == ENV_KEY and not re.fullmatch(ENV_PREFIX + r"[A-Za-z0-9_]+", c.key_env):
        raise InvalidInput(f"The variable's name has to start with {ENV_PREFIX}, such as "
                           f"{ENV_PREFIX}WORK.")
    if not WAITS[0] <= c.wait <= WAITS[1]:
        raise InvalidInput(f"The wait time is {WAITS[0]} to {WAITS[1]} seconds.")
    check_headers(c.headers)
    return replace(c, name=c.name.strip(), address=check_address(c.address, c.plain_ok))


# ---- to and from settings.json -----------------------------------------------------
_MODEL_KEYS = ("name", "title", "pii", "pii_at", "images", "pdfs", "window", "longest_reply")
_CONN_KEYS = ("id", "name", "address", "format", "sign_in", "key_header", "key_env",
              "plain_ok", "wait", "headers")


def to_data(c: Connection) -> dict:
    return {**c.extra, **{k: getattr(c, k) for k in _CONN_KEYS},
            "models": [{**m.extra, **{k: getattr(m, k) for k in _MODEL_KEYS}}
                       for m in c.models]}


def _text(value) -> str:
    return value if isinstance(value, str) else ""


def _count(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 \
        else None


def _model(d) -> Model | None:
    if not isinstance(d, dict) or not _text(d.get("name")):
        return None
    pii = d.get("pii")
    return Model(d["name"], _text(d.get("title")), pii if isinstance(pii, bool) else None,
                 _text(d.get("pii_at")), d.get("images") is True, d.get("pdfs") is True,
                 _count(d.get("window")), _count(d.get("longest_reply")),
                 {k: v for k, v in d.items() if k not in _MODEL_KEYS})


def from_data(d) -> Connection | None:
    """A connection from the settings file; None if it isn't one. A value of the
    wrong kind gets its default, and the safe one: no approval, no plain http."""
    if not isinstance(d, dict) or not _text(d.get("id")) or not _text(d.get("address")):
        return None
    headers = d.get("headers") if isinstance(d.get("headers"), dict) else {}
    wait = _count(d.get("wait"))
    return Connection(
        d["id"], _text(d.get("name")) or d["address"], d["address"], _text(d.get("format")),
        d.get("sign_in") if d.get("sign_in") in SIGN_INS else NO_KEY,
        _text(d.get("key_header")) or BEARER, _text(d.get("key_env")),
        d.get("plain_ok") is True,
        wait if wait and WAITS[0] <= wait <= WAITS[1] else DEFAULT_WAIT,
        {str(k): v for k, v in headers.items() if isinstance(v, str)},
        tuple(m for m in map(_model, d.get("models") or []) if m)
        if isinstance(d.get("models"), list) else (),
        {k: v for k, v in d.items() if k not in (*_CONN_KEYS, "models")})
