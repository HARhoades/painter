"""Try it in the rubric editor: a pretend student graded with the rubric as it is being
edited, by the Grade screen's own rules, and the test cases kept with the rubric."""
from __future__ import annotations

import json
import time

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import QCoreApplication  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QPushButton, QWidget  # noqa: E402

from painter.rubric import edit as ops  # noqa: E402
from painter.storage.rubriclib import RubricLibrary, read_doc  # noqa: E402
from test_rubric_editor import GOLD, dashboard, folder, library, open_editor  # noqa: E402,F401


@pytest.fixture
def ed(window, library, folder, qtbot):  # noqa: F811
    window.show()
    window.resize(1366, 900)
    path = RubricLibrary(folder).create(
        read_doc(GOLD / "authoring" / "every-feature.painter.json"))
    e = open_editor(window, library, path, confirm=True)
    e.show_side("try")
    qtbot.waitUntil(lambda: bool(e.tryit.codes.rows))
    return e


def type_codes(t, text):
    t.quick.setText(text)
    t.quick.returnPressed.emit()


def simple(ed, n=2):
    """Fixed codes that don't exclude or cover one another."""
    return [c.code for cat in ed.check.rubric.categories for c in cat.codes
            if c.deduction.kind == "fixed" and not c.covers and not c.zeroes_category
            and not any(c.code in g for g in cat.exclusive)
            and not any(c.code in lim.codes for lim in cat.limits)][:n]


def press(widget, name):
    QCoreApplication.processEvents()                   # what was just added is shown
    next(b for b in widget.findChildren(QPushButton) if name in (b.accessibleName(), b.text())
         and b.isVisibleTo(widget)).click()


def case_rows(t):
    return [t.cases.itemAt(i).widget() for i in range(t.cases.count())]


# ---- the pretend student --------------------------------------------------------------
def test_ticking_typing_and_clearing(ed):
    t, (a, b) = ed.tryit, simple(ed)
    full = t.score.total.text()
    t.codes.rows[a].check.click()
    type_codes(t, f"{b} ZZ9")
    assert set(t.sel) == {a, b} and "Not a code in this rubric: ZZ9" in t.said.text.text()
    assert t.score.total.text() != full
    assert a in t.score.comment.toPlainText() and b in t.score.comment.toPlainText()
    assert ed.tabs["try"].text() == "Try it · " + " ".join(t.score.total.text().split())
    t.score.copy_comment()
    assert QGuiApplication.clipboard().text() == t.score.comment.toPlainText()
    t.clear_btn.click()
    assert t.sel == {} and t.score.total.text() == full


def test_it_shows_what_the_grade_screen_would(ed, tmp_path):
    from painter.services.grading_actions import Editor
    from painter.services.grading_session import comment_for, result_for
    from painter.services.rubric_tryit import STUDENT, scratch_session
    t = ed.tryit
    codes = " ".join(t.codes.rows)
    type_codes(t, codes)
    s = scratch_session(ed.check.rubric)
    Editor(s, STUDENT).quick_entry(codes)
    assert t.sel == s.state(STUDENT).sel
    res = result_for(s, STUDENT)
    assert t.score.comment.toPlainText() == comment_for(s, STUDENT, res)
    assert t.score.errors.isVisibleTo(t) is bool(res.errors)


def test_an_edit_shows_at_once_and_a_deleted_code_comes_off(ed, qtbot):
    t, (a, b) = ed.tryit, simple(ed)
    type_codes(t, f"{a} {b}")
    before = t.score.total.text()
    ed.run(ops.set_field, ("code", a), "deduction", {"kind": "fixed", "points": 0.25})
    qtbot.waitUntil(lambda: t.score.total.text() != before)
    assert "0.25" in t.codes.rows[a].points.text()
    ed.run(ops.delete_code, a, selected=("rubric",))
    qtbot.waitUntil(lambda: a not in t.codes.rows)
    assert set(t.sel) == {b} and f"{a} is no longer a code" in t.said.text.text()


def test_the_tab_shows_the_score_while_editing(ed, qtbot):
    t, (a, _) = ed.tryit, simple(ed)
    type_codes(t, a)
    ed.show_side("edit")
    text = ed.tabs["try"].text()
    ed.run(ops.set_field, ("code", a), "deduction", {"kind": "fixed", "points": 0.25})
    qtbot.waitUntil(lambda: ed.tabs["try"].text() != text)
    ed.show_side("try")
    assert "0.25" in t.codes.rows[a].points.text()           # caught up when shown


def test_a_rubric_with_errors_cant_be_tried_but_keeps_what_was_ticked(ed, qtbot):
    t, (a, _) = ed.tryit, simple(ed)
    type_codes(t, a)
    total = ed.doc["total_points"]
    ed.run(ops.set_field, ("rubric",), "total_points", total + 5)
    qtbot.waitUntil(lambda: t.blocked.isVisibleTo(t))
    assert ed.tabs["try"].text() == "Try it" and not t.student.isEnabled()
    ed.undo()
    qtbot.waitUntil(lambda: not t.blocked.isVisibleTo(t))
    assert set(t.sel) == {a} and t.student.isEnabled()


def test_adjustments_are_tried_too(ed):
    t = ed.tryit
    t.adjust._add()
    t.adjustments[0].update(points="-1.5", reason="Late")
    t.adjust.changed.emit()
    assert "Late: -1.50" in t.score.comment.toPlainText()


# ---- test cases -----------------------------------------------------------------------
def test_save_load_accept_and_delete_a_case(ed, qtbot):
    t, (a, b) = ed.tryit, simple(ed)
    had = len(ed.doc.get("tests", []))
    type_codes(t, f"{a} {b}")
    t.ask_name = lambda *x: "Two missing"
    press(t, "Save as case…")
    qtbot.waitUntil(lambda: len(case_rows(t)) == had + 1)
    case = ed.doc["tests"][-1]
    assert case["name"] == "Two missing" and set(case["sel"]) == {a, b} and ed.dirty
    assert case_rows(t)[-1].property("state") == "passed"

    ed.run(ops.set_field, ("code", a), "deduction", {"kind": "fixed", "points": 0.25})
    qtbot.waitUntil(lambda: case_rows(t)[-1].property("state") == "changed")
    assert "score differently now" in t.cases_note.text()
    t.clear()
    press(t, "Load Two missing")
    assert set(t.sel) == {a, b}
    press(t, "Accept Two missing")
    qtbot.waitUntil(lambda: case_rows(t)[-1].property("state") == "passed")

    ed.run(ops.delete_code, a, selected=("rubric",))
    qtbot.waitUntil(lambda: case_rows(t)[-1].property("state") == "broken")
    assert set(ed.doc["tests"][-1]["sel"]) == {a, b}          # never changed silently
    press(t, "Delete Two missing")
    qtbot.waitUntil(lambda: len(case_rows(t)) == had)
    ed.undo()
    assert ed.doc["tests"][-1]["name"] == "Two missing"


def test_a_name_in_use_asks_before_replacing(ed, qtbot):
    t, (a, b) = ed.tryit, simple(ed)
    t.ask_name = lambda *x: "Same"
    type_codes(t, a)
    t._save_case()
    type_codes(t, b)
    ed.ask.answers["confirm"] = False
    t._save_case()
    assert set(ed.doc["tests"][-1]["sel"]) == {a}
    ed.ask.answers["confirm"] = True
    t._save_case()
    same = [c for c in ed.doc["tests"] if c["name"] == "Same"]
    assert len(same) == 1 and set(same[0]["sel"]) == {a, b}


def test_saving_says_which_cases_moved_and_leads_to_them(ed, qtbot):
    t, (a, _) = ed.tryit, simple(ed)
    t.ask_name = lambda *x: "One missing"
    type_codes(t, a)
    t._save_case()
    ed.show_side("edit")
    ed.run(ops.set_field, ("code", a), "deduction", {"kind": "fixed", "points": 0.25})
    assert ed.save()
    assert "test case(s) changed" in ed.banner.title.text()
    press(ed.banner, "Review in Try it")
    assert ed.trying
    saved = json.loads(ed.path.read_text(encoding="utf-8"))
    assert saved["tests"][-1]["name"] == "One missing"


def test_another_rubric_starts_a_fresh_student(ed, window, library, folder):  # noqa: F811
    type_codes(ed.tryit, simple(ed)[0])
    ed.doc = None
    open_editor(window, library, dashboard(folder))
    assert ed.tryit.sel == {} and not ed.trying


# ---- room and speed -------------------------------------------------------------------
@pytest.mark.parametrize("size", [(1366, 768), (1100, 700)])
def test_it_fits_and_takes_at_most_half_the_row(window, library, folder, qtbot, size):  # noqa: F811
    window.show()
    window.resize(*size)
    e = open_editor(window, library, dashboard(folder))
    e.show_side("try")
    qtbot.waitUntil(lambda: bool(e.tryit.codes.rows))
    type_codes(e.tryit, " ".join(e.tryit.codes.rows))
    qtbot.wait(50)
    left, right = e.split.sizes()
    assert e.split.width() // 3 < right <= e.split.width() // 2 + 1 and left >= right - 20
    page = e.findChild(QWidget, "page")
    assert page.minimumSizeHint().width() <= page.parentWidget().width()
    assert e.tryit.minimumSizeHint().width() <= e.try_scroll.viewport().width()
    e.show_side("edit")
    qtbot.wait(50)
    assert e.split.sizes()[1] <= max(320, e.split.width() // 3 + 1)


def test_typing_stays_quick_on_the_largest_rubric(window, library, folder, qtbot):  # noqa: F811
    window.show()
    path = RubricLibrary(folder).create(read_doc(GOLD / "ai105-strategic-proposal.json"))
    e = open_editor(window, library, path)
    qtbot.wait(300)
    start = time.perf_counter()
    e.tryit.refresh()                                     # what an edit costs from the Edit tab
    assert time.perf_counter() - start < 0.25
