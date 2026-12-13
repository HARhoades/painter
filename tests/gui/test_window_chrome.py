"""The window around the screens: the task pane folding to a column of icons, and
Settings opening in a window of its own over the task in progress."""
from __future__ import annotations

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from conftest import connect_window  # noqa: E402
from painter.config import load_settings  # noqa: E402
from tests.gui.test_grade_screen import rubrics, setup, start  # noqa: E402,F401


def test_the_task_pane_folds_to_icons_and_opens_again(window, qtbot):
    connect_window(window, qtbot)
    window.resize(1200, 800)
    window.show()
    side, fold = window.side, window.fold_btn
    assert side.width() == 240 and fold.isVisibleTo(window)
    assert window.nav["grading"].text() == "Grade with a rubric"
    fold.click()
    qtbot.wait(50)                                       # laid out, as on screen
    assert side.minimumWidth() == side.maximumWidth() == 64
    for key, b in window.nav.items():
        assert b.text() == "" and not b.icon().isNull()
        assert b.width() == b.height() == 40 and b.isVisibleTo(window)
        assert b.toolTip() == b.accessibleName() == window.nav_text[key][0]
    assert not window.later_box.isVisibleTo(window) and not window.nav_head.isVisibleTo(window)
    assert fold.toolTip() == "Show the task names"
    window.nav["quizzes"].click()                     # the icons still change task
    assert window.current is window.views["quizzes_library"]
    assert window.nav["quizzes"].isChecked()
    assert load_settings(window.session.settings_path).sidebar_collapsed is True
    fold.click()
    assert side.minimumWidth() == 240 and window.nav["quizzes"].text() == "Quiz drafts"
    assert window.later_box.isVisibleTo(window) and window.nav["quizzes"].isChecked()


def test_a_folded_pane_shows_what_is_running_on_hover(window, qtbot):
    connect_window(window, qtbot)
    window.toggle_sidebar()
    window.go("quizzes_library")
    window._busy(True)
    assert window.nav["quizzes"].toolTip() == "Working on quizzes…"
    assert "Available after" in window.nav["download"].toolTip()
    assert window.nav["download"].text() == ""
    window._busy(False)
    assert window.nav["download"].toolTip() == "Download submissions"


def test_settings_opens_over_the_grade_screen_and_leaves_it_as_it_was(window, setup, qtbot):
    g = start(window, setup)
    g.quick.setText("C1")
    g.apply_quick()
    session, key = g.s, g.key
    window.settings_btn.click()
    dlg = window.settings_dialog
    assert dlg is not None and dlg.isVisible()
    connect = window.views["connect"]
    assert connect.parentWidget() is dlg and window.current is g
    assert window.stack.indexOf(connect) == -1
    assert g.timekeeper.active is False                      # the clock stops meanwhile
    connect.rubric_prefs.layout_buttons["stacked"].setChecked(True)
    dlg.close()
    assert window.settings_dialog is None and window.current is g
    assert window.stack.indexOf(connect) >= 0 and window.stack.currentWidget() is g
    assert g.s is session and g.key == key and "C1" in g.s.state(key).sel
    assert g.layout_now == "stacked" and g.timekeeper.active is True
    assert not window.settings_btn.isChecked()


def test_done_in_the_settings_window_closes_it(window, qtbot):
    connect_window(window, qtbot)
    window.go("quizzes_library")
    window.open_settings()
    connect = window.views["connect"]
    assert connect.go_btn.text() == "Done"
    connect.go_btn.click()
    assert window.settings_dialog is None and window.current is window.views["quizzes_library"]


def test_a_new_quiz_folder_in_settings_refreshes_the_library(window, qtbot, tmp_path):
    connect_window(window, qtbot)
    lib = window.views["quizzes_library"]
    window.go("quizzes_library")
    seen = []
    lib.refresh = lambda: seen.append(1)
    window.open_settings()
    window.session.settings.quiz_library = str(tmp_path)
    window.settings_dialog.close()
    assert seen == [1]


def test_before_connecting_settings_is_the_screen_itself(window):
    assert window.current is window.views["connect"]
    window.open_settings()
    assert window.settings_dialog is None and window.current is window.views["connect"]
