"""Settings › Models: connections, models, their PII approval, and Test."""
from __future__ import annotations

import pytest
import requests

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QLabel, QLineEdit  # noqa: E402

from fake_model_service import FakeService  # noqa: E402
from painter.gui.widgets import Pill  # noqa: E402
from painter.llm.connections import SAVED_KEY, Connection, Model  # noqa: E402
from painter.services import model_connections as mc  # noqa: E402

KEY = "made-up-key-0123456789"
REAL_REQUEST = requests.Session.request      # before the fake Canvas takes its place


@pytest.fixture
def service():
    s = FakeService()
    yield s
    s.close()


@pytest.fixture
def prefs(window, monkeypatch):
    fake_canvas = requests.Session.request

    def request(self, method, url, **kw):
        real = url.startswith("http://localhost:")
        return (REAL_REQUEST if real else fake_canvas)(self, method, url, **kw)
    monkeypatch.setattr(requests.Session, "request", request)
    p = window.views["connect"].model_prefs
    p.confirm = lambda title, text: True
    window.show()
    return p


def kept(p):
    return mc.connections(p.session.settings)


def add(p, address, models=(), **kw) -> Connection:
    c = mc.put(p.session.settings, Connection("c1", "Work", address, "openai-chat",
                                              models=models, **kw))
    p.load()
    return c


def words(p) -> str:
    return " | ".join(w.text() for w in p.findChildren(QLabel) if w.isVisibleTo(p))


def pills(p) -> list[str]:
    return [w.text() for w in p.findChildren(Pill) if w.isVisibleTo(p)]


def on_disk(p) -> str:
    return p.session.settings_path.read_text(encoding="utf-8")


# ---- a connection --------------------------------------------------------------------
def test_adding_a_connection_with_a_key(prefs, window):
    assert "No connections yet" in words(prefs)
    prefs.add_btn.click()
    d = prefs.dialog
    assert not d.key_row.isVisibleTo(d) and not d.plain.isVisibleTo(d)
    d.name.setText("Department server")
    d.address.setText("https://models.test/v1/chat/completions")
    d.sign_in.setCurrentIndex(d.sign_in.findData(SAVED_KEY))
    assert d.key_row.isVisibleTo(d) and d.key.echoMode() == QLineEdit.Password
    d.key.setText(KEY)
    d.header.setCurrentIndex(d.header.findData("x-api-key"))
    d.accept()
    assert prefs.dialog is None
    c, = kept(prefs)
    assert (c.name, c.address, c.sign_in, c.key_header) == \
        ("Department server", "https://models.test/v1", SAVED_KEY, "x-api-key")
    assert window.store.model_key(c.id, "https://models.test") == KEY
    assert KEY not in on_disk(prefs) and "Department server" in on_disk(prefs)
    assert "Key saved, ends in 6789" in words(prefs) and KEY not in words(prefs)


@pytest.mark.parametrize("fill, says", [
    ({}, "name"), ({"name": "A"}, "service's address"),
    ({"name": "A", "address": "http://10.0.0.5/v1"}, "isn't encrypted"),
    ({"name": "A", "address": "https://a.test", "key": ""}, "key is empty"),
    ({"name": "A", "address": "https://a.test", "headers": "X-Api-Key: abc"}, "holds a key"),
])
def test_a_connection_that_cant_be_saved_says_why_and_keeps_nothing(prefs, window, fill, says):
    prefs.add_btn.click()
    d = prefs.dialog
    d.name.setText(fill.get("name", ""))
    d.address.setText(fill.get("address", ""))
    if "key" in fill:
        d.sign_in.setCurrentIndex(d.sign_in.findData(SAVED_KEY))
    d.headers.setPlainText(fill.get("headers", ""))
    d.accept()
    assert prefs.dialog is d and says in d.banner.text.text()
    assert kept(prefs) == [] and not getattr(window.store, "model_keys", {})
    d.reject()


def test_plain_http_is_asked_about_only_off_this_computer(prefs):
    prefs.add_btn.click()
    d = prefs.dialog
    for address, asked in (("http://localhost:11434/v1", False), ("http://[::1]:80/v1", False),
                           ("https://a.test", False), ("http://10.0.0.5:8000/v1", True),
                           ("http://gpu/v1", True)):
        d.address.setText(address)
        assert d.plain.isVisibleTo(d) == asked, address
    d.name.setText("Lab")
    d.plain.setChecked(True)
    d.accept()
    assert kept(prefs)[0].plain_ok is True


def test_a_saved_key_is_never_shown_and_stays_when_left_alone(prefs, window):
    c = add(prefs, "https://models.test/v1", sign_in=SAVED_KEY)
    window.store.save_model_key(c.id, c.origin, KEY)
    prefs.edit_connection(c)
    d = prefs.dialog
    assert d.key.text() == "" and "ends in 6789" in d.key.placeholderText()
    d.name.setText("New name")
    d.accept()
    assert kept(prefs)[0].name == "New name"
    assert window.store.model_key(c.id, c.origin) == KEY


def test_changing_the_address_asks_for_the_key_and_the_approval_again(prefs, window):
    c = add(prefs, "https://models.test/v1", sign_in=SAVED_KEY,
            models=(Model("m", pii=True, pii_at="https://models.test"),))
    window.store.save_model_key(c.id, c.origin, KEY)
    prefs.load()
    assert pills(prefs) == ["✓ Approved for PII"]
    prefs.edit_connection(c)
    d = prefs.dialog
    d.address.setText("https://other.test/v1")
    assert "won't be used" in d.key_note.text() and d.key.placeholderText() == ""
    d.accept()
    assert prefs.dialog is d and "key is empty" in d.banner.text.text()
    d.key.setText("another-key-abcdefgh")
    d.accept()
    assert "Not answered for this address" in pills(prefs)[0]
    assert window.store.model_key(c.id, "https://models.test") is None


def test_turning_the_key_off_forgets_it(prefs, window):
    c = add(prefs, "https://models.test/v1", sign_in=SAVED_KEY)
    window.store.save_model_key(c.id, c.origin, KEY)
    prefs.edit_connection(c)
    d = prefs.dialog
    d.sign_in.setCurrentIndex(d.sign_in.findData(mc.NO_KEY))
    d.accept()
    assert window.store.model_keys == {} and "No key needed" in words(prefs)


def test_removing_a_connection_asks_and_forgets_its_key(prefs, window):
    c = add(prefs, "https://models.test/v1", sign_in=SAVED_KEY)
    window.store.save_model_key(c.id, c.origin, KEY)
    asked = []
    prefs.confirm = lambda title, text: bool(asked.append(text)) or len(asked) > 1
    prefs.buttons["remove", c.id, ""].click()
    assert len(kept(prefs)) == 1                          # said no
    prefs.buttons["remove", c.id, ""].click()
    assert kept(prefs) == [] and window.store.model_keys == {}


# ---- a model ------------------------------------------------------------------------------
def test_a_model_needs_an_answer_about_pii(prefs):
    c = add(prefs, "https://models.test/v1")
    prefs.buttons["add", c.id, ""].click()
    d = prefs.dialog
    assert not d.yes.isChecked() and not d.no.isChecked()
    d.name.setEditText("large-1")
    d.window_edit.setText("128k")
    d.accept()
    assert prefs.dialog is d and "approved for PII" in d.banner.text.text()
    d.no.setChecked(True)
    d.accept()
    m, = kept(prefs)[0].models
    assert (m.name, m.pii, m.pii_at, m.window) == ("large-1", False, "https://models.test", 128000)
    assert "context window 128,000 tokens" in words(prefs)
    assert "Not approved for PII" in pills(prefs)[0]


def test_another_models_name_clears_the_approval(prefs):
    c = add(prefs, "https://models.test/v1",
            models=(Model("a", "Mine", True, "https://models.test"), Model("b")))
    prefs.edit_model(c, c.models[0])
    d = prefs.dialog
    assert d.yes.isChecked()
    d.name.setEditText("a-2")
    assert not d.yes.isChecked() and not d.no.isChecked()
    d.no.setChecked(True)
    d.accept()
    first, second = kept(prefs)[0].models
    assert (first.name, first.title, first.pii) == ("a-2", "Mine", False) and second.name == "b"


def test_the_same_model_twice_is_refused(prefs):
    c = add(prefs, "https://models.test/v1", models=(Model("a"),))
    prefs.add_model(c)
    prefs.dialog.name.setEditText("a")
    prefs.dialog.no.setChecked(True)
    prefs.dialog.accept()
    assert "already" in prefs.dialog.banner.text.text()
    prefs.dialog.reject()


def test_choosing_from_the_services_list_fills_in_the_window(prefs, service, qtbot):
    c = add(prefs, service.address)
    prefs.add_model(c)
    d = prefs.dialog
    with qtbot.waitSignal(d.lookup.finished, timeout=5000):
        d.list_btn.click()
    assert [d.name.itemText(i) for i in range(d.name.count())] == ["asleep", "Big", "small"]
    d.name.hidePopup()
    d.name.setCurrentIndex(2)
    assert d.window_edit.text() == "32,000"
    d.reject()


def test_a_service_without_a_list_can_still_be_used(prefs, service, qtbot):
    service.how = "no_service"
    c = add(prefs, service.address)
    prefs.add_model(c)
    d = prefs.dialog
    with qtbot.waitSignal(d.lookup.failed, timeout=5000):
        d.list_btn.click()
    assert "type the model's name" in d.banner.text.text() and d.list_btn.isEnabled()
    d.reject()


# ---- Test ------------------------------------------------------------------------------------
def test_test_says_what_came_back(prefs, service, qtbot, window):
    c = add(prefs, service.address, sign_in=SAVED_KEY, models=(Model("small", "Small one"),))
    window.store.save_model_key(c.id, c.origin, KEY)
    with qtbot.waitSignal(prefs.runner.finished, timeout=5000):
        prefs.buttons["test", c.id, "small"].click()
        assert not prefs.add_btn.isEnabled() and prefs.stop_btn.isVisibleTo(prefs)
    assert prefs.banner.title.text() == "Small one works"
    assert "40 tokens sent and 9 received" in prefs.banner.text.text()
    assert prefs.add_btn.isEnabled() and not prefs.stop_btn.isVisibleTo(prefs)
    assert service.got[0]["headers"]["Authorization"] == f"Bearer {KEY}"


def test_test_says_what_went_wrong(prefs, service, qtbot):
    service.how = "no_model"
    c = add(prefs, service.address, models=(Model("small"),))
    with qtbot.waitSignal(prefs.runner.failed, timeout=5000):
        prefs.buttons["test", c.id, "small"].click()
    assert "doesn't have this model" in prefs.banner.title.text()
    assert "It said: model 'nope' not found" in prefs.banner.text.text()


def test_a_missing_key_is_said_without_sending_anything(prefs, service):
    c = add(prefs, service.address, sign_in=SAVED_KEY, models=(Model("small"),))
    assert "No key saved for this address" in " ".join(pills(prefs))
    prefs.buttons["test", c.id, "small"].click()
    assert "No key is saved" in prefs.banner.title.text() and service.got == []


def test_a_slow_test_can_be_stopped(prefs, service, qtbot):
    service.how = "silent"
    c = add(prefs, service.address, models=(Model("small"),))
    with qtbot.waitSignal(prefs.runner.cancelled, timeout=5000):
        prefs.buttons["test", c.id, "small"].click()
        qtbot.waitUntil(lambda: len(service.got) == 1, timeout=3000)
        prefs.stop_btn.click()
    assert prefs.banner.title.text() == "Test stopped" and prefs.add_btn.isEnabled()


def test_a_services_words_are_never_read_as_formatting(prefs, service, qtbot):
    nasty = '<img src="http://evil.test/x.png"><b>hi</b>'
    service._shout = lambda h: service._json(h, 400, service.format.error(nasty))
    service.how = "shout"
    c = add(prefs, service.address, models=(Model("<i>m</i>", "<u>shown</u>"),))
    with qtbot.waitSignal(prefs.runner.failed, timeout=5000):
        prefs.buttons["test", c.id, "<i>m</i>"].click()
    assert nasty in prefs.banner.text.text()
    assert prefs.banner.text.textFormat() == prefs.banner.title.textFormat() == Qt.PlainText
    rich = [w.text() for w in prefs.findChildren(QLabel)
            if w.textFormat() != Qt.PlainText and w.isVisibleTo(prefs)]
    assert not [t for t in rich if "<i>" in t or "<u>" in t or "<img" in t]
