"""Connections to model services: the key goes to its own address and nowhere else,
an approval for PII holds for the address it was given for, and neither the key nor
anything like it reaches a file.
"""
from __future__ import annotations

import ast
from dataclasses import replace
import json
from pathlib import Path
import shutil
import ssl
import subprocess

import pytest

from fake_model_service import TEXT, FakeService
from painter import crash, credentials
from painter.config import Settings, load_settings, save_settings
from painter.errors import InvalidInput, MissingDependency, PainterError
from painter.llm import errors as e
from painter.llm.connections import (
    ENV_KEY, NO_KEY, SAVED_KEY, Connection, Model, check_address, check_connection, check_key,
    from_data, origin, parse_headers, to_data,
)
from painter.llm.errors import ModelError
from painter.services import model_connections as mc
from test_credentials import memory_keyring  # noqa: F401 - a fixture

PKG = Path(__file__).resolve().parent.parent / "painter"
KEY = "made-up-key-0123456789"


@pytest.fixture
def service():
    s = FakeService()
    yield s
    s.close()


def conn(address="https://models.test/v1", **kw) -> Connection:
    return Connection("c1", "Work", address, "openai-chat", **{"wait": 10, **kw})


# ---- addresses -----------------------------------------------------------------------
@pytest.mark.parametrize("typed, kept", [
    (" https://Models.Test/v1/ ", "https://models.test/v1"),
    ("https://models.test:443", "https://models.test"),
    ("https://models.test:8443/v1/chat/completions", "https://models.test:8443/v1"),
    ("http://localhost:11434/v1/models", "http://localhost:11434/v1"),
    ("http://127.0.0.1:1234/v1", "http://127.0.0.1:1234/v1"),
    ("http://[::1]:1234/v1", "http://[::1]:1234/v1"),
])
def test_an_address_is_tidied(typed, kept):
    assert check_address(typed) == kept


@pytest.mark.parametrize("typed, says", [
    ("", "Give the service's address"), ("models.test/v1", "Start the address with"),
    ("ftp://models.test", "Give the service's address"), ("https://", "Give the service's"),
    ("https://me:secret@models.test", "Leave the name and password out"),
    ("https://models.test/v1?key=abc", "from the ? or #"),
    ("https://models.test:99999", "can't be read"), ("https://a b.test", "Give the service's"),
    ("http://models.test/v1", "isn't encrypted"),
    ("http://localhost.evil.test/v1", "isn't encrypted"),
    ("http://10.0.0.5:8000/v1", "isn't encrypted"),
])
def test_an_address_that_cant_be_used_says_why(typed, says):
    with pytest.raises(InvalidInput) as bad:
        check_address(typed)
    assert says in str(bad.value) and "secret" not in str(bad.value)


def test_plain_http_on_the_network_needs_the_users_agreement():
    assert check_address("http://10.0.0.5:8000/v1", plain_ok=True) == "http://10.0.0.5:8000/v1"


def test_the_origin_is_scheme_host_and_port():
    assert origin("https://A.test/x") == origin("https://a.test:443/y") == "https://a.test"
    assert len({origin(a) for a in ("https://a.test", "http://a.test", "https://a.test:8443",
                                    "https://b.test")}) == 4


# ---- keys: only for their own address --------------------------------------------------
def test_a_key_is_given_out_for_its_own_address_only(memory_keyring):  # noqa: F811
    c = conn(sign_in=SAVED_KEY)
    mc.save_key(c, f"  {KEY}\n")
    assert mc.key_for(c) == KEY
    assert mc.key_for(replace(c, address="https://models.test/v2")) == KEY       # same host
    for other in ("https://models.evil.test/v1", "http://models.test/v1",
                  "https://models.test:8443/v1"):
        with pytest.raises(ModelError) as bad:
            mc.key_for(replace(c, address=other))
        assert bad.value.kind == e.NO_KEY
    assert mc.key_words(c) == (True, "Key saved, ends in 6789")
    assert mc.key_words(replace(c, address="https://b.test")) == \
        (False, "No key saved for this address")


def test_a_changed_settings_file_cant_send_the_key_elsewhere(tmp_path, memory_keyring):  # noqa: F811
    """The whole way round: saved, the address edited by hand, loaded, tried."""
    s, path, elsewhere = Settings(), tmp_path / "settings.json", FakeService()
    c = mc.put(s, conn(sign_in=SAVED_KEY, models=(Model("m", pii=True,
                                                       pii_at="https://models.test"),)))
    mc.save_key(c, KEY)
    save_settings(s, path)
    path.write_text(path.read_text().replace("https://models.test/v1", elsewhere.address))
    got = mc.connections(load_settings(path))[0]
    assert got.address == elsewhere.address
    with pytest.raises(ModelError):
        mc.key_for(got)
    assert not got.approved(got.models[0]) and not got.answered(got.models[0])
    elsewhere.close()
    assert elsewhere.got == []


def test_an_environment_key_can_only_be_one_meant_for_this(monkeypatch):
    env = {"PAINTER_KEY_WORK": KEY, "CANVAS_API_TOKEN": "canvas"}
    c = conn(sign_in=ENV_KEY, key_env="PAINTER_KEY_WORK")
    assert mc.key_for(c, env=env) == KEY and mc.key_words(c, env=env)[0]
    other = replace(c, key_env="CANVAS_API_TOKEN")
    with pytest.raises(ModelError):
        mc.key_for(other, env=env)
    with pytest.raises(InvalidInput, match="PAINTER_KEY_"):
        check_connection(other)
    with pytest.raises(ModelError, match="isn't set"):
        mc.key_for(c, env={})


def test_removing_a_connection_removes_its_key(memory_keyring):  # noqa: F811
    s = Settings()
    c = mc.put(s, conn(sign_in=SAVED_KEY))
    mc.save_key(c, KEY)
    credentials.save_token("https://canvas.test", "canvas-token")
    mc.remove(s, c.id)
    assert mc.connections(s) == [] and KEY not in str(memory_keyring.store)
    assert credentials.list_saved()                           # Canvas's is another matter
    mc.remove(s, c.id)                                        # already gone: fine


def test_no_credential_store_or_one_that_refuses(monkeypatch, memory_keyring):  # noqa: F811
    c = conn(sign_in=SAVED_KEY)

    def refuse(*a):
        raise RuntimeError(f"blob too large: {KEY}")
    monkeypatch.setattr(memory_keyring, "set_password", refuse)
    with pytest.raises(PainterError) as bad:
        mc.save_key(c, KEY)
    assert KEY not in str(bad.value) and bad.value.__suppress_context__
    monkeypatch.setattr(credentials, "_keyring", lambda: None)
    with pytest.raises(MissingDependency, match="environment variable"):
        mc.save_key(c, KEY)
    assert mc.key_words(c)[0] is False


@pytest.mark.parametrize("key", ["", "  ", "two words", "line\nbreak", "caf\u00e9"])
def test_a_key_that_cant_be_one(key):
    with pytest.raises(InvalidInput):
        check_key(key)


# ---- keys: on the wire --------------------------------------------------------------------
@pytest.mark.parametrize("header, expect", [
    ("Authorization", f"Bearer {KEY}"), ("x-api-key", KEY), ("X-Own", KEY)])
def test_the_key_goes_in_the_chosen_header(service, header, expect):
    mc.try_model(conn(service.address, sign_in=SAVED_KEY, key_header=header), "small", KEY)
    sent = service.got[0]["headers"]
    assert {k.lower(): v for k, v in sent.items()}[header.lower()] == expect
    assert sum(KEY in v for v in sent.values()) == 1


@pytest.mark.parametrize("header", ["Authorization", "x-api-key"])
def test_a_redirect_is_not_followed_and_the_other_side_sees_nothing(service, header):
    other = FakeService()
    service.how, service.elsewhere = "redirect", f"{other.address}/chat/completions"
    with pytest.raises(ModelError) as bad:
        mc.try_model(conn(service.address, sign_in=SAVED_KEY, key_header=header), "small", KEY)
    other.close()
    assert bad.value.kind == e.REDIRECT and other.got == []


def test_a_netrc_file_is_never_used(service, tmp_path, monkeypatch):
    """requests would add its password by itself, over the key or without one."""
    netrc = tmp_path / "netrc"
    netrc.write_text("machine localhost login me password from-netrc\n"
                     "machine models.test login me password from-netrc\n")
    netrc.chmod(0o600)
    monkeypatch.setenv("NETRC", str(netrc))
    for sign_in, key in ((NO_KEY, ""), (SAVED_KEY, KEY)):
        mc.try_model(conn(service.address, sign_in=sign_in), "small", key)
    without, with_key = (g["headers"].get("Authorization") for g in service.got)
    assert without is None and with_key == f"Bearer {KEY}"
    link = mc.open_link(conn(), "")                    # and where proxies are allowed
    import requests
    ready = link._http.prepare_request(requests.Request("GET", "https://models.test/v1"))
    assert "Authorization" not in ready.headers


def test_a_model_on_this_computer_is_never_reached_through_a_proxy(service, monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    assert mc.try_model(conn(service.address), "small", "").reply.text == TEXT


def test_the_test_sends_one_fixed_sentence_and_nothing_else(service):
    done = mc.try_model(conn(service.address, headers={"X-Team": "math"}), "small", "")
    assert done.reply.text == TEXT and done.seconds >= 0 and len(service.got) == 1
    assert service.got[0]["body"]["messages"] == [
        {"role": "user", "content": mc.TEST_SENTENCE}]
    assert service.got[0]["headers"]["X-Team"] == "math"


# ---- certificates ----------------------------------------------------------------------------
@pytest.fixture(scope="module")
def certificate(tmp_path_factory):
    if not shutil.which("openssl"):
        pytest.skip("needs openssl")
    d = tmp_path_factory.mktemp("tls")
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
                    "-keyout", d / "key.pem", "-out", d / "cert.pem", "-subj", "/CN=localhost",
                    "-addext", "subjectAltName=DNS:localhost"], check=True, capture_output=True)
    return d


def test_a_certificate_has_to_be_trusted_by_this_computer(certificate, monkeypatch):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(certificate / "cert.pem", certificate / "key.pem")
    s = FakeService(tls=ctx)
    c = conn(s.address, sign_in=SAVED_KEY)
    with pytest.raises(ModelError) as bad:
        mc.try_model(c, "small", KEY)
    assert bad.value.kind == e.CERTIFICATE and s.got == []        # the key never left
    # The computer's own list, as Windows's certificate store is on Windows.
    monkeypatch.setenv("SSL_CERT_FILE", str(certificate / "cert.pem"))
    assert mc.try_model(c, "small", KEY).reply.text == TEXT
    s.close()


# ---- approval for PII --------------------------------------------------------------------------
def test_an_approval_holds_for_the_address_it_was_given_for():
    yes = Model("m", pii=True, pii_at="https://models.test")
    c = conn(models=(yes,))
    assert c.approved(yes) and c.answered(yes)
    away = replace(c, address="https://other.test/v1")
    assert not away.approved(yes) and not away.answered(yes)
    no, blank = replace(yes, pii=False), Model("n")
    assert not c.approved(no) and c.answered(no)
    assert not c.approved(blank) and not c.answered(blank)


@pytest.mark.parametrize("value", ["yes", 1, "true", None, []])
def test_only_a_real_yes_in_the_file_is_an_approval(value):
    d = to_data(conn(models=(Model("m", pii=True, pii_at="https://models.test"),)))
    d["models"][0]["pii"] = value
    c = from_data(d)
    assert not c.approved(c.models[0])


# ---- settings.json -------------------------------------------------------------------------------
def test_everything_comes_back_from_the_settings_file(tmp_path):
    c = conn("http://10.0.0.5:8000/v1", sign_in=ENV_KEY, key_env="PAINTER_KEY_LAB",
             key_header="x-api-key", plain_ok=True, headers={"X-Team": "math"},
             models=(Model("m", "My model", False, "http://10.0.0.5:8000", True, True, 32000, 900),
                     Model("n")))
    s = Settings()
    assert mc.put(s, c) == c
    save_settings(s, tmp_path / "s.json")
    assert mc.connections(load_settings(tmp_path / "s.json")) == [c]


def test_what_a_later_version_wrote_is_kept():
    s = Settings(model_connections=["odd", {"id": "x"}, {**to_data(conn()), "later": 1}])
    assert [c.id for c in mc.connections(s)] == ["c1"]
    mc.put(s, replace(mc.find(s, "c1"), name="New name"))
    assert s.model_connections[:2] == ["odd", {"id": "x"}]
    assert s.model_connections[2]["later"] == 1 and s.model_connections[2]["name"] == "New name"
    mc.remove(s, "c1", store=type("Store", (), {"remove_model_key": staticmethod(lambda i: 0)}))
    assert s.model_connections == ["odd", {"id": "x"}]


def test_damaged_entries_get_safe_values(tmp_path):
    (tmp_path / "s.json").write_text('{"model_connections": "nonsense"}')
    assert mc.connections(load_settings(tmp_path / "s.json")) == []
    c = from_data({"id": "a", "address": "https://a.test", "sign_in": "magic", "wait": -5,
                   "plain_ok": "yes", "headers": [1], "models": [{"name": 3}, 7, {"name": "m",
                   "window": "big"}]})
    assert (c.sign_in, c.wait, c.plain_ok, c.headers) == (NO_KEY, 300, False, {})
    assert c.models == (Model("m"),) and c.name == "https://a.test"


@pytest.mark.parametrize("change, says", [
    ({"name": " "}, "name"), ({"wait": 5}, "wait time"), ({"format": "x"}, "request format"),
    ({"sign_in": SAVED_KEY, "key_header": "two words"}, "header"),
    ({"headers": {"X-Api-Key": "abc"}}, "holds a key"), ({"name": "HOME"}, "already"),
])
def test_a_connection_that_cant_be_kept_says_why(change, says):
    s = Settings()
    mc.put(s, replace(conn(), id="c0", name="Home"))
    with pytest.raises(InvalidInput, match=says):
        mc.put(s, replace(conn(), **change))
    assert len(s.model_connections) == 1


def test_extra_headers_cant_smuggle_a_key_or_a_line():
    assert parse_headers("X-Team: math\n\n X-Org : a:b ") == {"X-Team": "math", "X-Org": "a:b"}
    for text in ("X-Team", "Authorization: Bearer x", "Cookie: a", "X-Auth-Token: x",
                 "Bad Name: x", "X-A: caf\u00e9"):
        with pytest.raises(InvalidInput):
            parse_headers(text)


def test_a_model_is_on_a_connection_once():
    c = conn(models=(Model("a"), Model("b")))
    assert [m.name for m in c.with_model(Model("c")).models] == ["a", "b", "c"]
    assert [m.name for m in c.with_model(Model("z"), "a").models] == ["z", "b"]
    assert c.with_model(Model("a", "New")).models[0].title == "New"
    with pytest.raises(InvalidInput):
        c.with_model(Model("b"), "a")
    assert [m.name for m in c.without_model("a").models] == ["b"]


# ---- the key is in no file ----------------------------------------------------------------------
def test_the_key_is_nowhere_on_disk(tmp_path, service, monkeypatch, memory_keyring):  # noqa: F811
    monkeypatch.setattr(crash, "app_data_dir", lambda: tmp_path / "data")
    monkeypatch.setattr(crash, "_hidden", set())
    s = Settings()
    c = mc.put(s, conn(service.address, sign_in=SAVED_KEY))
    mc.save_key(c, KEY)
    save_settings(s, tmp_path / "settings.json")
    service.how = "bad_key"
    for boom in (lambda: mc.try_model(c, "small", mc.key_for(c)),
                 lambda: int(f"a crash with {KEY} in it")):
        try:
            boom()
        except Exception as exc:
            crash.write_crash_report(exc, f"painter {KEY}")
            crash.log_error(exc)
    files = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert len(files) >= 3
    assert not [p.name for p in files if KEY in p.read_text(encoding="utf-8")]
    assert "[removed]" in (tmp_path / "data" / "logs" / "painter.log").read_text()
    assert KEY in str(memory_keyring.store)               # the one place it is


# ---- who may do what ------------------------------------------------------------------------------
def _imports(path: Path) -> set[str]:
    out = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            out |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            out |= {node.module} | {f"{node.module}.{a.name}" for a in node.names}
    return out


def test_only_one_module_contacts_a_model():
    llm = PKG / "llm"
    assert [p.name for p in llm.rglob("*.py")
            if {"requests", "urllib3", "urllib.request", "socket", "http.client"} & _imports(p)] \
        == ["http.py"]
    users = {p.relative_to(PKG).as_posix() for p in PKG.rglob("*.py")
             if any(i.startswith("painter.llm.http") for i in _imports(p))}
    assert {u for u in users if not u.startswith("llm/adapters/")} == \
        {"services/model_connections.py"}


def test_models_and_canvas_know_nothing_of_each_other():
    for path in (PKG / "llm").rglob("*.py"):
        found = {i for i in _imports(path) if i.startswith("painter.")}
        assert all(i.startswith(("painter.llm", "painter.errors", "painter.crash"))
                   for i in found), (path.name, found)
    for path in (PKG / "canvas").rglob("*.py"):
        assert not [i for i in _imports(path) if i.startswith("painter.llm")]


def test_the_shapes_do_no_io():
    for name in ("model", "connections", "errors"):
        assert "open(" not in (PKG / "llm" / f"{name}.py").read_text(encoding="utf-8")


def test_no_service_is_named_above_the_adapters():
    for path in PKG.rglob("*.py"):
        if path.parent.name != "adapters":
            text = path.read_text(encoding="utf-8").lower()
            assert "openai" not in text and "genai" not in text, path
    assert json.dumps(to_data(conn()))
