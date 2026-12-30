"""A grading session that can't be saved: tried again, kept in a safety copy,
said on every screen, and never lost by leaving or closing."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtGui import QCloseEvent  # noqa: E402

from painter.gui.views import grade_saving  # noqa: E402
from painter.services.grade_files import parse_grade_file  # noqa: E402
from test_grade_screen import rubrics, setup, start  # noqa: E402,F401


@pytest.fixture
def disk(window, monkeypatch):
    """disk.error: what writing the session raises (None: works)."""
    class Disk:
        error, tries = None, 0
    real = grade_saving.save_session

    def save(s):
        Disk.tries += 1
        if Disk.error is not None:
            raise Disk.error
        return real(s)
    Disk.error, Disk.tries = None, 0
    monkeypatch.setattr(grade_saving, "save_session", save)
    monkeypatch.setattr(grade_saving, "RETRY_MS", (5, 5, 5, 5))
    monkeypatch.setattr(grade_saving, "LEAVE_WAIT_MS", 1)
    monkeypatch.setattr("painter.crash.app_data_dir", lambda *a: Path("/nonexistent"))
    # The window is closed before fixtures end: don't wait on a dialog.
    window.views["grade_session"].ask_unsaved = lambda *a: "leave"
    return Disk


@pytest.fixture
def grading(window, setup, disk):               # noqa: F811
    g = start(window, setup)
    g.quick.setText("C1")
    g.apply_quick()
    assert g.save_now()
    return g


def copies(window):
    folder = window.session.recovery_dir
    return sorted(folder.glob("*.json")) if folder.is_dir() else []


def grade_more(g):
    g.quick.setText("C2")
    g.apply_quick()


def test_in_use_for_a_moment_is_tried_again_without_a_word(window, grading, disk, qtbot):
    disk.error = PermissionError("in use")
    grade_more(grading)
    assert not grading.save_now()
    assert "grading-unsaved" not in window.messages and copies(window)
    disk.error = None
    qtbot.waitUntil(lambda: grading.unsaved is None)
    assert "C2" in json.loads(grading.s.path.read_text(encoding="utf-8")
                              )["students"]["id:502"]["sel"]
    assert not copies(window)


def test_still_in_use_after_the_waits_is_said_and_stays_said(window, grading, disk, qtbot):
    disk.error = PermissionError("in use")
    grading.save_now()
    qtbot.waitUntil(lambda: "grading-unsaved" in window.messages)
    assert disk.tries == 1 + 1 + len(grade_saving.RETRY_MS)
    assert window.notice.title.text() == "Your grading isn't saved"
    assert "Last saved at" in window.notice.text.text()
    window.close_notice()
    assert "grading-unsaved" in window.messages              # can't be waved away
    disk.error = None
    window.messages.current.actions[0][1]()                  # Save now
    assert "grading-unsaved" not in window.messages


def test_other_errors_are_said_at_once(window, grading, disk):
    disk.error = OSError(28, "No space left on device")
    grading.save_now()
    assert "No space left" in window.notice.text.text() and copies(window)


@pytest.mark.parametrize("closing", [False, True])
def test_leaving_asks_and_stay_keeps_everything(window, grading, disk, closing):
    disk.error = OSError("drive gone")
    asked = []
    grading.ask_unsaved = lambda _p, c, kept: asked.append((c, kept)) or "stay"
    if closing:
        ev = QCloseEvent()
        window.closeEvent(ev)
        assert not ev.isAccepted()
    else:
        window.go("grade_setup")
    assert window.current is grading and asked == [(closing, True)]
    disk.error = None
    grading.quick.setText("C2")
    grading.apply_quick()
    assert grading.save_now() and grading.s.state("id:502").sel == {"C1": 1, "C2": True}


def test_try_again_then_leave_without_saving(window, grading, disk):
    disk.error = OSError("drive gone")
    answers = ["retry", "leave"]
    grading.ask_unsaved = lambda *a: answers.pop(0)
    window.go("grade_setup")
    assert window.current is window.views["grade_setup"] and not answers
    assert "grading-unsaved" not in window.messages and copies(window)


def test_save_a_copy_elsewhere_lets_you_leave(window, grading, disk, tmp_path):
    disk.error = OSError("drive gone")
    out = tmp_path / "mine.json"
    grading.ask_unsaved = lambda *a: "copy"
    grading.pick_copy = lambda *a: str(out)
    window.go("grade_setup")
    assert window.current is window.views["grade_setup"]
    assert json.loads(out.read_text(encoding="utf-8"))["students"]["id:502"]["sel"] == {"C1": 1}


@pytest.mark.parametrize("use_copy", [True, False])
def test_the_newer_copy_is_offered_next_time(window, setup, grading, disk, monkeypatch,  # noqa: F811
                                             use_copy):
    monkeypatch.setattr("painter.services.grading_session.now_text",
                        lambda: "2099-01-01T10:00:00")
    disk.error = OSError("drive gone")
    grade_more(grading)
    grading.ask_unsaved = lambda *a: "leave"
    window.go("grade_setup")
    disk.error = None
    v = window.views["grade_setup"]
    titles = []
    v.ask = lambda _p, title, *a: titles.append(title) or use_copy
    v.start()
    assert titles == ["Newer grading was kept"]
    assert ("C2" in grading.s.state("id:502").sel) is use_copy
    grading.save_now()
    window.go("grade_setup")
    v.start()
    assert titles == ["Newer grading was kept"]              # not asked twice
    assert ("C2" in grading.s.state("id:502").sel) is use_copy


def test_a_new_session_never_saved_comes_back_from_its_copy(window, setup, disk):  # noqa: F811
    disk.error = OSError("drive gone")
    g = start(window, setup)
    g.quick.setText("C1")
    g.apply_quick()
    g.ask_unsaved = lambda *a: "leave"
    window.go("grade_setup")
    assert not g.s.path.exists()
    disk.error = None
    window.views["grade_setup"].start()
    assert g.s.state("id:502").sel == {"C1": 1} and g.s.path.exists()


@pytest.mark.parametrize("error, says", [
    (PermissionError("denied"), "open in another program"),
    (OSError("disk full"), "disk full")])
def test_an_export_that_fails_says_nothing_was_written(window, setup, grading, disk,  # noqa: F811
                                                       monkeypatch, error, says):
    def no(*a, **k):
        raise error
    grading.done_next()
    monkeypatch.setattr("painter.gui.views.grade_session.export_grades", no)
    grading.export()
    assert grading.banner.title.text().startswith("Nothing was written to")
    assert says in grading.banner.text.text()
    assert parse_grade_file(setup[1]).students[0].grade == ""
