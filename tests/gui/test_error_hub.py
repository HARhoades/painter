"""Errors nobody handled reach the message bar, with a report on disk and no
secrets in it; and the message bar keeps the most important message in front."""
from __future__ import annotations

import sys
import threading

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtGui import QCloseEvent  # noqa: E402
from PySide6.QtWidgets import QMessageBox, QPushButton  # noqa: E402

from conftest import make_response  # noqa: E402
from painter.crash import redact  # noqa: E402
from painter.errors import CanvasUnavailable  # noqa: E402
from painter.gui import worker  # noqa: E402
from painter.gui.error_hub import ErrorHub  # noqa: E402
from painter.gui.message_bar import CHECK, ERROR, NEWS, UNSAVED, Message, MessageBar  # noqa: E402


@pytest.fixture
def logs(tmp_path, monkeypatch):
    monkeypatch.setattr("painter.crash.app_data_dir", lambda *a: tmp_path / "app")
    return tmp_path / "app" / "logs"


@pytest.fixture
def hub(window, logs):
    h = ErrorHub().install()
    h.win = window
    yield h
    h.uninstall()


def fail(text="bad thing"):
    raise ZeroDivisionError(text)


def shown(window):
    return window.notice.title.text() if window.messages.current else ""


# ---- where errors come from ---------------------------------------------------------
def test_an_error_in_a_button_is_shown_and_written_down(window, hub, qtbot, logs):
    b = QPushButton()
    qtbot.addWidget(b)
    b.clicked.connect(lambda: fail())
    b.click()
    qtbot.waitUntil(lambda: shown(window) == "Something in Painter went wrong")
    report = next(logs.glob("crash_*.txt")).read_text(encoding="utf-8")
    assert "ZeroDivisionError: bad thing" in report
    assert "ZeroDivisionError: bad thing" in (logs / "painter.log").read_text(encoding="utf-8")


def test_an_error_in_a_thread_is_shown(window, hub, qtbot):
    t = threading.Thread(target=fail)
    t.start()
    t.join()
    qtbot.waitUntil(lambda: shown(window) == "Something in Painter went wrong")


def test_the_same_error_again_is_counted_not_repeated(window, hub, qtbot, logs):
    for _ in range(3):
        try:
            fail()
        except ZeroDivisionError as exc:
            hub.report(exc)
    qtbot.waitUntil(lambda: "happened 3 times" in window.notice.text.text())
    assert len(window.messages.messages) == 1 and len(list(logs.glob("crash_*.txt"))) == 1


def test_a_task_failing_after_its_screen_was_left_is_shown(window, hub, qtbot):
    def down():
        raise CanvasUnavailable("503", response=make_response("https://canvas.test", 503))
    window.runner.start(down)                    # no screen is waiting for it
    qtbot.waitUntil(lambda: shown(window) == "Canvas can't be reached right now")


def test_a_failure_its_screen_showed_is_not_shown_twice(window, hub, qtbot):
    from painter.gui.problems import describe
    r = worker.TaskRunner(window)
    r.failed.connect(describe)
    with qtbot.waitSignal(r.failed):
        r.start(fail)
    qtbot.wait(30)
    assert not window.messages.messages


def test_an_error_inside_the_hub_does_not_loop(window, hub, qtbot, monkeypatch, logs):
    monkeypatch.setattr(window.messages, "post", lambda m: fail("inside the bar"))
    hub.report(ValueError("first"))
    qtbot.waitUntil(lambda: (logs / "painter.log").exists()
                    and "inside the bar" in (logs / "painter.log").read_text(encoding="utf-8"))
    assert not hub._handling


def test_before_the_window_exists_a_box_says_it(painter_qapp, qtbot, logs, monkeypatch):
    seen = []
    monkeypatch.setattr(QMessageBox, "critical", lambda *a: seen.append(a[2]))
    h = ErrorHub().install()
    try:
        h.report(ValueError("early"))
        qtbot.waitUntil(lambda: bool(seen))
    finally:
        h.uninstall()
    assert "Details were saved to" in seen[0]


def test_ctrl_c_is_left_alone_and_uninstall_puts_the_hooks_back(window, logs):
    before = sys.excepthook, threading.excepthook
    seen = []
    sys.excepthook = lambda *a: seen.append(a[0])
    try:
        mine = sys.excepthook
        h = ErrorHub().install()
        sys.excepthook(KeyboardInterrupt, KeyboardInterrupt(), None)
        h.uninstall()
        assert seen == [KeyboardInterrupt] and sys.excepthook is mine
        assert worker.on_unclaimed is None
    finally:
        sys.excepthook, threading.excepthook = before


@pytest.mark.parametrize("answer, closes", [(QMessageBox.No, False), (QMessageBox.Yes, True)])
def test_an_error_while_closing_asks_first(window, hub, qtbot, monkeypatch, answer, closes):
    monkeypatch.setattr(window.current, "unsaved_ok", lambda closing=False: fail())
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: answer)
    ev = QCloseEvent()
    window.closeEvent(ev)
    assert ev.isAccepted() is closes
    qtbot.waitUntil(lambda: shown(window) == "Something in Painter went wrong")


# ---- secrets ------------------------------------------------------------------------
@pytest.mark.parametrize("text, gone", [
    ("Authorization: Bearer 1234~abcDEF", "abcDEF"),
    ("https://c.test/files/1/download?verifier=S3cret&wrap=1", "S3cret"),
    ("https://s3/x?X-Amz-Signature=abc123&X-Amz-Expires=9", "abc123"),
    ("{'access_token': 'tok123'}", "tok123"),
    ("Canvas(base, 1234~" + "a" * 64 + ")", "a" * 64)])
def test_reports_carry_no_tokens_or_signed_links(text, gone):
    assert gone in text and gone not in redact(text)


def test_redacting_keeps_ordinary_text():
    text = "KeyError: 'points_possible' in assignment 7001 (student 502)"
    assert redact(text) == text


# ---- the bar ------------------------------------------------------------------------
@pytest.fixture
def bar(painter_qapp, qtbot):
    b = MessageBar()
    qtbot.addWidget(b)
    return b


def test_the_most_important_message_is_in_front(bar):
    bar.post(Message("n", "info", "news", priority=NEWS))
    bar.post(Message("e", "error", "error", priority=ERROR))
    bar.post(Message("c", "attention", "check", priority=CHECK))
    assert bar.banner.title.text() == "error" and bar.more.text() == "2 more"
    bar.post(Message("u", "error", "unsaved", priority=UNSAVED, closable=False))
    assert bar.banner.title.text() == "unsaved"
    bar.close_current()                                  # can't be closed
    assert bar.current.key == "u" and not bar.close_btn.isVisibleTo(bar)
    bar.clear("u")
    seen = []
    for _ in range(3):
        seen.append(bar.current.key)
        bar.show_next()
    assert seen == ["e", "c", "n"]
    for _ in range(3):
        bar.close_current()
    assert not bar.isVisibleTo(None) and bar.current is None


def test_a_message_is_updated_in_place_and_reports_being_closed(bar):
    closed = []
    bar.post(Message("a", "info", "one"))
    bar.post(Message("b", "info", "two"))
    bar.post(Message("a", "info", "one, later", on_close=lambda: closed.append("a")))
    assert bar.banner.title.text() == "one, later" and len(bar.messages) == 2
    bar.close_current()
    assert closed == ["a"] and bar.banner.title.text() == "two"
