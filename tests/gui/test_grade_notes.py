"""Grading G10 in the window: saved notes for instructor codes and adjustment
reasons, shared by every section graded with the same rubric."""
from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from tests.gui.test_grade_screen import rubrics, setup, start  # noqa: E402,F401
from painter.services.saved_notes import ADJUSTMENTS  # noqa: E402


def second_section(folder: Path) -> Path:
    """The same assignment, section B1, other students."""
    lines = ["[ASSIGNMENT]", "title=DATE Scenario", "id=7001", "course=100", "",
             "[SECTION]", "title=B1-8", "instructor=Smith", "id=13", "",
             "[STUDENT]", "name=Kim, Jo", "id=601", "grade=", "comments=", ""]
    path = folder / "B1-DATE-Scenario.txt"
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def choose_code(g, code):
    g.toggle(code, True)
    assert g.rows[code].fields.isVisibleTo(g)


def test_a_note_saved_in_one_section_is_offered_in_another(window, setup):
    v, gf = setup
    g = start(window, setup)
    choose_code(g, "A7")
    row = g.rows["A7"]
    row.p_edit.setText("1.5")
    row.n_edit.setText("Chart has no title")
    menu = g.code_notes_menu("A7")
    save = next(a for a in menu.actions() if a.text() == "☆ Save this note")
    assert save.isEnabled()
    save.trigger()
    bank_file = g.bank.path
    assert bank_file.parent.name == "_notes" and bank_file.parent.parent == Path(
        window.session.settings.rubric_library)
    assert row.completer.model().stringList() == ["Chart has no title"]
    # Section B1 of the same assignment, same rubric: offered there.
    window.go("grade_setup")
    v.pick_file(second_section(gf.parent))
    v.pick_rubric(Path(g.s.rubric_file))
    v.start()
    g2 = window.views["grade_session"]
    assert g2.s.section_id != 12
    choose_code(g2, "A7")
    texts = [a.text() for a in g2.code_notes_menu("A7").actions()]
    assert texts[0] == "Chart has no title   (1.5)"
    g2.code_notes_menu("A7").actions()[0].trigger()          # picking fills it in
    st = g2.s.state(g2.key).sel["A7"]
    assert st["note"] == "Chart has no title" and st["points"] == "1.5"
    assert g2.bank.notes_for("A7")[0].uses == 1


def test_a_note_naming_a_student_asks_first(window, setup):
    g = start(window, setup)
    asked = []
    g.ask = lambda *a: asked.append(a[2]) or False             # Cancel
    assert g.save_note("A7", "Rick forgot the title") is False
    assert "Rick" in asked[0] and g.bank.notes_for("A7") == []
    g.ask = lambda *a: True                                   # Save anyway
    assert g.save_note("A7", "Rick forgot the title") is True
    assert g.bank.notes_for("A7")[0].text == "Rick forgot the title"


def test_adjustment_reasons_are_saved_and_offered(window, setup):
    g = start(window, setup)
    g.adjust._add()
    filled = []
    menu = g.reason_menu("Formatting", "-0.5", lambda p, t: filled.append((p, t)))
    next(a for a in menu.actions() if a.text() == "☆ Save this note").trigger()
    menu = g.reason_menu("", "", lambda p, t: filled.append((p, t)))
    menu.actions()[0].trigger()
    assert filled == [("-0.5", "Formatting")]
    assert g.bank.notes_for(ADJUSTMENTS)[0].uses == 1


def test_manage_edits_and_deletes(window, setup):
    g = start(window, setup)
    g.save_note("B4", "Short", "1")
    seen = []

    def run(dlg):
        dlg.text.setText("Too short")
        dlg.points.setText("1.25")
        dlg.update_note()
        seen.append(dlg.list.item(0).text())
        dlg.delete_note()
        seen.append(dlg.list.count())
    g.run_dialog = run
    g.manage_notes("B4", "B4 Other beta")
    assert seen == ["Too short   (1.25)   · used 0×", 0]
    assert g.rows["B4"].completer.model().stringList() == []
