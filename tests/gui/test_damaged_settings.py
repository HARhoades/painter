"""A settings file that can't be read is never written over until the user decides."""
from __future__ import annotations

import json

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

BAD = '{"base_url": "https://canvas.test", "quiz_libr'


@pytest.fixture
def damaged(painter_qapp, courses, tmp_path, qtbot):
    from painter.gui.app import MainWindow
    from painter.gui.session import Session
    from conftest import MemoryStore
    (tmp_path / "settings.json").write_text(BAD, encoding="utf-8")
    win = MainWindow(Session(tmp_path / "settings.json", env={}, store=MemoryStore()))
    qtbot.addWidget(win)
    return win, tmp_path / "settings.json"


def act(win, text):
    dict(win.messages.current.actions)[text]()


def test_nothing_is_written_until_the_user_chooses(damaged):
    win, f = damaged
    assert win.notice.title.text() == "Painter couldn't read your settings"
    win.toggle_sidebar()                                  # a change that saves
    win.session.save()
    win.close_notice()                                    # can't be closed
    assert f.read_text(encoding="utf-8") == BAD and "settings" in win.messages


def test_replacing_keeps_the_damaged_file(damaged):
    win, f = damaged
    win.toggle_sidebar()
    act(win, "Replace with defaults")
    assert json.loads(f.read_text(encoding="utf-8"))["sidebar_collapsed"] is True
    kept = next(f.parent.glob("settings.damaged-*.json"))
    assert kept.read_text(encoding="utf-8") == BAD and kept.name in win.notice.text.text()


def test_try_again_uses_a_file_that_was_put_right(damaged):
    win, f = damaged
    act(win, "Try again")
    assert "still can't be read" in win.notice.text.text()
    f.write_text('{"base_url": "https://canvas.test", "quiz_library": "Q"}', encoding="utf-8")
    act(win, "Try again")
    assert win.session.settings.quiz_library == "Q"
    assert win.views["connect"].url.text() == "https://canvas.test"
    win.session.save()
    assert json.loads(f.read_text(encoding="utf-8"))["quiz_library"] == "Q"
