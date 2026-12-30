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
    assert side.width() == 244 and fold.isVisibleTo(window)
    assert window.nav["grading"].text() == "Grade student submissions"
    fold.click()
    qtbot.wait(50)                                       # laid out, as on screen
    assert side.minimumWidth() == side.maximumWidth() == 64
    for key, b in window.nav.items():
        assert b.text() == "" and not b.icon().isNull()
        assert b.width() == b.height() == 40 and b.isVisibleTo(window)
        assert b.toolTip() == b.accessibleName() == window.nav_text[key][0]
    assert not window.nav_head.isVisibleTo(window)
    assert fold.toolTip() == "Show the task names"
    window.nav["quizzes"].click()                     # the icons still change task
    assert window.current is window.views["quizzes_library"]
    assert window.nav["quizzes"].isChecked()
    assert load_settings(window.session.settings_path).sidebar_collapsed is True
    fold.click()
    assert side.minimumWidth() == 244 and window.nav["quizzes"].text() == "Quizzes"
    assert window.nav["quizzes"].isChecked() and not hasattr(window, "later_box")


def test_every_task_name_fits_the_open_pane(window, qtbot):
    window.show()
    for on in (False, True):                             # and while a task is running
        window.go("quizzes_library")
        window._busy(on)
        for b in window.nav.values():
            b.setChecked(True)                           # the chosen one is in bold
            assert b.sizeHint().width() <= b.width(), b.text()
    window._busy(False)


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


# ---- where the window opens ------------------------------------------------------------
def free_space():
    from PySide6.QtGui import QGuiApplication
    return QGuiApplication.primaryScreen().availableGeometry()


def test_a_first_launch_fits_the_screen_and_is_centred(window):
    window.session.settings.window_geometry = ""
    window.place_on_screen()
    free, g = free_space(), window.geometry()
    assert g.width() <= free.width() * 0.9 + 1 and g.height() <= free.height() * 0.9 + 1
    assert free.contains(g)
    assert abs(g.center().x() - free.center().x()) <= 1
    assert abs(g.center().y() - free.center().y()) <= 1


def test_the_window_reopens_where_it_was_closed(window, qtbot):
    from PySide6.QtCore import QRect
    from painter.gui.app import MainWindow
    free = free_space()
    window.setGeometry(QRect(free.x() + 20, free.y() + 40, 500, 450))
    window.show()
    window.close()                                        # remembers it
    assert window.session.settings.window_geometry
    again = MainWindow(window.session)
    qtbot.addWidget(again)
    again.place_on_screen()
    assert again.geometry().size().toTuple() == (500, 450)
    assert again.geometry().topLeft().toTuple() == (free.x() + 20, free.y() + 40)


def test_a_place_no_longer_on_any_screen_comes_back_onto_one(window, qtbot):
    from PySide6.QtCore import QRect
    from painter.gui.app import MainWindow
    window.setGeometry(QRect(9000, 9000, 500, 450))       # on a monitor since unplugged
    window._remember_geometry()
    again = MainWindow(window.session)
    qtbot.addWidget(again)
    again.place_on_screen()
    assert free_space().contains(again.geometry())        # whole, on the screen there is


def test_once_shown_it_is_pulled_fully_onto_the_screen(window, qtbot):
    from PySide6.QtCore import QRect
    free = free_space()
    window.setGeometry(QRect(free.right() - 200, free.bottom() - 100,
                             free.width() + 300, free.height() + 300))
    window.show()
    qtbot.wait(20)
    window.keep_on_screen()
    assert free.contains(window.frameGeometry())
