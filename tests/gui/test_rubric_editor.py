"""Rubrics in the window (rubric authoring R2): the library, the editor, and the
ways in from Grade setup and the Grade screen."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QAbstractItemView, QScrollArea, QWidget  # noqa: E402

from conftest import connect_window  # noqa: E402
from test_grade_screen import write_grade_file  # noqa: E402
from painter.rubric import load_rubric  # noqa: E402
from painter.storage.rubriclib import RubricLibrary, read_doc  # noqa: E402

GOLD = Path(__file__).resolve().parents[1] / "golden" / "rubrics"


class Answers:
    """Stands in for a screen's dialogs; records what was asked."""

    def __init__(self, **answers):
        self.answers = answers
        self.asked = []

    def __getattr__(self, name):
        def answer(parent, *args):
            self.asked.append((name, args))
            value = self.answers.get(name)
            return value(*args) if callable(value) else value
        return answer


@pytest.fixture
def folder(tmp_path):
    f = tmp_path / "Rubrics"
    f.mkdir()
    return f


@pytest.fixture
def library(window, folder):
    window.session.settings.rubric_library = str(folder)
    window._nav("rubrics_library")
    return window.views["rubrics_library"]


def dashboard(folder) -> Path:
    return RubricLibrary(folder).create(read_doc(GOLD / "si105-usma-dashboard.json"))


def open_editor(window, library, path, **answers):
    library.open(path)
    ed = window.views["rubric_editor"]
    assert window.current is ed
    ed.ask = Answers(**{"unsaved": "discard", **answers})
    return ed


def type_into(qtbot, widget, text):
    widget.selectAll()
    qtbot.keyClicks(widget, text)


# ---- the library -----------------------------------------------------------------------------
def test_rubrics_is_a_task_that_works_offline(window, library):
    assert window.session.canvas is None and window.current is library
    assert window.nav["rubrics"].isChecked()
    names = [t[0] for t in __import__("painter.gui.app", fromlist=["TASKS"]).TASKS]
    assert names.index("rubrics") == names.index("gradefiles") + 1 == names.index("grading") - 1


def test_home_has_a_rubrics_button(window, qtbot, folder):
    window.session.settings.rubric_library = str(folder)
    connect_window(window, qtbot)
    home = window.views["home"]
    home.list.setCurrentRow(0)
    home.task_buttons["rubrics_library"].click()
    assert window.current is window.views["rubrics_library"]


def test_no_folder_yet_offers_one_beside_the_quiz_library(window, tmp_path):
    window.session.settings.quiz_library = str(tmp_path / "Quizzes")
    window._nav("rubrics_library")
    v = window.views["rubrics_library"]
    assert not v.new_card.isVisibleTo(v)
    use = [b for b in v.folder_card.findChildren(type(v.new_btn)) if b.text().startswith("Use ")]
    use[0].click()
    assert window.session.settings.rubric_library == str(tmp_path / "Rubrics")
    assert (tmp_path / "Rubrics").is_dir() and v.new_card.isVisibleTo(v)


def test_the_list_shows_status_use_and_files_that_aren_t_rubrics(window, library, folder):
    path = dashboard(folder)
    shutil.copy(GOLD / "synthetic-page.json", folder / "page.json")
    (folder / "junk.json").write_text("[]", encoding="utf-8")
    twin = read_doc(GOLD / "si105-usma-dashboard.json")
    twin["title"], twin["categories"][0]["cap"], twin["total_points"] = "Twin", 9, 49
    RubricLibrary(folder).create(twin)
    window.session.settings.rubric_choices = {"7001": str(path)}
    library.refresh()
    texts = {r.path.name: " ".join(p.text() for p in row.findChildren(type(library.empty))
                                   if p.objectName() == "pill") for row, r in library.rows}
    assert "Can't be read" in texts["junk.json"]
    assert "Browser grader file" in texts["page.json"]
    assert "In use" in texts[path.name] and "Same id as another rubric" in texts[path.name]
    library.search.setText("twin")
    assert sum(row.isVisibleTo(library) for row, _ in library.rows) == 1


def test_a_new_rubric_gets_a_suggested_id_and_opens_in_the_editor(window, library, qtbot):
    type_into(qtbot, library.new_title, "Lab 4")
    assert library.new_id.text() == "lab-4"
    library.new_start.setCurrentIndex(1)                        # instructor-scored
    library.make_new()
    ed = window.views["rubric_editor"]
    assert window.current is ed and ed.doc["title"] == "Lab 4"
    assert [c["scoring"] for c in ed.doc["categories"]] == ["capped", "off_the_top"]
    ed.ask = Answers(unsaved="discard")


def test_duplicate_rename_and_delete_from_the_list(window, library, folder):
    path = dashboard(folder)
    library.refresh()
    library.ask = Answers(text=lambda title, prompt, value: value, confirm=True)
    row = library.rows[0][1]
    library.duplicate(row)
    copy = json.loads((folder / "si-105-usma-dashboard-copy.json").read_text(encoding="utf-8"))
    assert copy["derived_from"]["id"] == "SI105-USMA-dashboard-50"
    library.ask = Answers(text=lambda title, prompt, value: "Dashboard AY27", confirm=True)
    library.rename(row)
    assert not path.exists() and (folder / "dashboard-ay27.json").exists()
    library.delete(library.rows[0][1], None)
    assert len(list((folder / "_deleted").glob("*.json"))) == 1 and len(library.rows) == 1


# ---- writing a rubric in the window ------------------------------------------------------------
def test_a_rubric_with_every_kind_of_rule_is_written_without_json(window, library, qtbot):
    """R2's test: subcategories (one sharing the cap), an exclusive group, a shared
    limit and covers, all through the forms; Grade setup then accepts it."""
    type_into(qtbot, library.new_title, "Lab 4")
    library.new_points.setValue(20)
    library.make_new()
    ed = window.views["rubric_editor"]
    ed.ask = Answers(unsaved="discard")
    ed.select(("category", "A"))
    type_into(qtbot, ed.form.inputs["name"], "Content")
    type_into(qtbot, ed.form.inputs["cap"], "20")
    ed.add_sub()
    type_into(qtbot, ed.form.inputs["name"], "Introduction")
    ed.form.shares.click()                                       # its own cap
    type_into(qtbot, ed.form.cap, "4")
    sub = ed.selected
    ed.add_sub()
    assert ed.form.shares.isChecked()                            # shares the category's cap
    for name, points in (("Intro partial", "1"), ("Intro missing", "2"), ("Typo", "0.5")):
        ed.select(sub)
        ed.add_code()
        type_into(qtbot, ed.form.inputs["name"], name)
        type_into(qtbot, ed.form.ded["points"], points)
    ed.select(("code", "A3"))
    ed.form.kind.setCurrentIndex(1)                              # per occurrence
    ed.form.kind.activated.emit(1)
    type_into(qtbot, ed.form.ded["max_count"], "4")
    ed.select(("category", "A"))
    ed.add_code()
    type_into(qtbot, ed.form.inputs["name"], "No introduction")
    type_into(qtbot, ed.form.ded["points"], "4")
    type_into(qtbot, ed.form.covers, "A1-A2")
    assert "Covers A1, A2" in ed.form.preview.text()
    ed.select(("category", "A"))
    rules = ed.form.rules
    rules.add_group()
    rules._add_code("g", 0, "A1")
    rules._add_code("g", 0, "A2")
    rules.add_limit()
    rules._add_code("l", 0, "A1")
    rules._add_code("l", 0, "A3")
    assert ed.save()
    doc = json.loads(ed.path.read_text(encoding="utf-8"))
    a = doc["categories"][0]
    assert a["exclusive"] == [["A1", "A2"]] and a["limits"] == [{"codes": ["A1", "A3"], "max": 1}]
    assert [s.get("cap") for s in a["subcategories"]] == [4, None]
    assert a["codes"][2]["deduction"] == {"kind": "per", "points": 0.5, "max_count": 4}
    assert a["codes"][3]["covers"] == ["A1-A2"]
    check = load_rubric(doc)
    assert check.ok, check.errors
    setup = window.views["grade_setup"]
    window._nav("grade_setup")
    texts = [setup.rubrics.item(i).text() for i in range(setup.rubrics.count())]
    assert any("Lab 4" in t and "ready" in t for t in texts)


def test_problems_show_under_their_field_and_in_the_strip(window, library, folder, qtbot):
    ed = open_editor(window, library, dashboard(folder))
    ed.select(("rubric",))
    type_into(qtbot, ed.form.inputs["total_points"], "51")
    assert "Can't grade with yet" in ed.state.text()
    assert ed.form.lines["total_points"].isVisibleTo(ed.form)
    ed.select(("code", "A1"))
    item = next(ed.problem_list.item(i) for i in range(ed.problem_list.count())
                if "Category caps total" in ed.problem_list.item(i).text())
    ed._problem_clicked(item)
    assert ed.selected == ("rubric",)


def test_reordering_by_keyboard_and_by_dragging(window, library, folder):
    ed = open_editor(window, library, dashboard(folder))
    codes = lambda: [c["code"] for c in ed.doc["categories"][0]["codes"]][:3]  # noqa: E731
    ed.select(("code", "A7"))
    ed.step(-1)
    assert codes() == ["A7", "A1", "A2"] and ed.selected == ("code", "A7")
    ed.step(1)
    assert codes() == ["A1", "A7", "A2"]
    request = ed.outline._drop(("code", "A2"), ("code", "A1"), QAbstractItemView.AboveItem)
    ed.moved(*request)
    assert codes() == ["A2", "A1", "A7"]
    why = ed.outline._drop(("code", "A2"), ("code", "B1"), QAbstractItemView.AboveItem)
    assert "Move to category" in why
    ed.select(("category", "B"))
    ed.step(-1)
    assert [c["id"] for c in ed.doc["categories"]][:2] == ["B", "A"]
    ed.undo()
    assert [c["id"] for c in ed.doc["categories"]][:2] == ["A", "B"]


def test_delete_retires_the_code_and_undo_brings_it_back(window, library, folder):
    ed = open_editor(window, library, dashboard(folder))
    ed.select(("code", "A14"))
    ed.delete()
    a = ed.doc["categories"][0]
    assert "A14" not in [c["code"] for c in a["codes"]] and a["retired"] == ["A14"]
    ed.add_code()
    assert ed.selected == ("code", "A15")                         # A14 is never used again
    ed.undo()
    ed.undo()
    assert "A14" in [c["code"] for c in ed.doc["categories"][0]["codes"]]
    assert "retired" not in ed.doc["categories"][0]


def test_a_rubric_in_use_locks_its_id_renumbering_and_moves(window, library, folder):
    path = dashboard(folder)
    window.session.settings.rubric_choices = {"7001": str(path)}
    ed = open_editor(window, library, path)
    assert ed.in_use.isVisibleTo(ed) and "chosen for 1 assignment" in ed.in_use.title.text()
    ed.select(("rubric",))
    assert ed.form.id_edit.isReadOnly() and not ed.form.renumber_btn.isEnabled()
    ed.select(("code", "A1"))
    assert not ed.move_btn.isEnabled()
    ed.move_to_category()
    assert ed.doc["categories"][0]["codes"][0]["code"] == "A1"
    ed.select(("category", "A"))
    assert not ed.del_btn.isEnabled()


def test_move_to_category_gives_a_new_code_and_keeps_the_old(window, library, folder):
    ed = open_editor(window, library, dashboard(folder), pick=lambda title, text, choices:
                     next(c for c in choices if c.startswith("B")))
    ed.select(("code", "A6"))
    ed.move_to_category()
    new = ed.selected[1]
    b = ed.doc["categories"][1]
    code = next(c for c in b["codes"] if c["code"] == new)
    assert new.startswith("B") and code["aliases"] == ["A6"]
    assert "A6" in ed.doc["categories"][0]["retired"]


def test_closing_gaps_asks_shows_the_plan_and_saves(window, library, folder):
    doc = read_doc(GOLD / "synthetic-page.json")
    path = RubricLibrary(folder).create(doc)
    ed = open_editor(window, library, path, confirm=True)
    ed.select(("code", "A1"))
    ed.delete()
    ed.renumber()
    assert ed.ask.asked[-1][0] == "confirm" and "A2 → A1" in ed.ask.asked[-1][1][1]
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["categories"][0]["codes"][0]["code"] == "A1" and not ed.dirty


def test_leaving_with_changes_asks_and_a_file_changed_elsewhere_asks_too(window, library,
                                                                          folder, qtbot):
    path = dashboard(folder)
    ed = open_editor(window, library, path, unsaved="cancel", changed_on_disk="overwrite")
    ed.select(("rubric",))
    type_into(qtbot, ed.form.inputs["title"], "Changed")
    window._nav("grade_setup")
    assert window.current is ed and ed.ask.asked[-1][0] == "unsaved"
    path.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    os.utime(path, (ed.mtime + 5, ed.mtime + 5))
    assert ed.save()
    assert ed.ask.asked[-1][0] == "changed_on_disk"
    assert json.loads(path.read_text(encoding="utf-8"))["title"] == "Changed"


def test_a_browser_grader_file_is_saved_beside_it_and_choices_can_follow(window, library,
                                                                        folder):
    original = folder / "page.json"
    shutil.copy(GOLD / "synthetic-page.json", original)
    window.session.settings.rubric_choices = {"7001": str(original)}
    ed = open_editor(window, library, original, confirm=True)
    assert "browser grader" in ed.banner.title.text() and ed.save_btn.isEnabled()
    assert ed.save()
    assert ed.path.name == "page.painter.json" and not original.exists()
    assert window.session.settings.rubric_choices == {"7001": str(ed.path)}


# ---- the ways in from grading ------------------------------------------------------------------
def test_edit_from_grade_setup_comes_back_with_both_picked(window, library, folder):
    path = dashboard(folder)
    gf = write_grade_file(window.session.grades_root)
    window._nav("grade_setup")
    setup = window.views["grade_setup"]
    setup.pick_file(gf)
    setup.pick_rubric(path)
    setup.edit_rubric()
    ed = window.views["rubric_editor"]
    assert window.current is ed
    ed.back()
    assert window.current is setup and setup.grade_file == gf and setup.rubric_file == path


def test_edit_rubric_from_the_grade_screen_offers_the_new_version(window, library, folder,
                                                                 qtbot):
    path = dashboard(folder)
    gf = write_grade_file(window.session.grades_root)
    window._nav("grade_setup")
    setup = window.views["grade_setup"]
    asked = []
    setup.ask = lambda parent, title, *a: asked.append(title) or True
    setup.tell = lambda *a: None
    setup.pick_file(gf)
    setup.pick_rubric(path)
    setup.start()
    g = window.views["grade_session"]
    assert window.current is g
    g.edit_rubric()
    ed = window.views["rubric_editor"]
    ed.ask = Answers(unsaved="discard")
    ed.select(("code", "A1"))
    type_into(qtbot, ed.form.ded["points"], "2.5")
    assert ed.save()
    ed.back()
    qtbot.waitUntil(lambda: window.current is g, timeout=3000)
    assert "The rubric file has changed" in asked


def test_the_first_start_offers_to_close_gaps_and_only_then(window, library, folder):
    doc = read_doc(GOLD / "synthetic-page.json")
    from painter.rubric import edit
    path = RubricLibrary(folder).create(edit.delete_code(doc, "A1").doc)
    gf = write_grade_file(window.session.grades_root)
    window._nav("grade_setup")
    setup = window.views["grade_setup"]
    asked = []
    setup.ask = lambda parent, title, *a: asked.append(title) or True
    setup.tell = lambda *a: None
    setup.pick_file(gf)
    setup.pick_rubric(path)
    setup.start()
    assert "Close the gaps in code numbers first?" in asked
    assert json.loads(path.read_text(encoding="utf-8"))["categories"][0]["codes"][0]["code"] == "A1"
    window.go("grade_setup")
    asked.clear()
    setup.pick_file(gf)
    setup.pick_rubric(path)
    setup.start()
    assert "Close the gaps in code numbers first?" not in asked


# ---- fitting the window -------------------------------------------------------------------------
@pytest.mark.parametrize("size", [(1100, 700), (1366, 768)])
def test_the_editor_fits_the_window(window, library, folder, qtbot, size):
    window.show()
    window.resize(*size)
    ed = open_editor(window, library, dashboard(folder))
    for where in (("rubric",), ("category", "A"), ("code", "A1")):
        ed.select(where)
        qtbot.wait(50)
        page = ed.findChild(QWidget, "page")
        assert page.minimumSizeHint().width() <= page.parentWidget().width(), (where, size)
        room = ed.form_scroll.viewport().width()
        assert ed.form_card.minimumSizeHint().width() <= room, (where, size)
        assert isinstance(ed.form_scroll, QScrollArea)


# ---- the outline, the form's share and the problem colours -----------------------------------
def test_the_suggested_id_starts_with_course_number_year_and_semester(window, library, qtbot):
    from types import SimpleNamespace
    window.session.course = SimpleNamespace(
        code="AI105-COMPUTING-FUNDAMENTALS-2027-1-MERG", name="AI105 Computing Fundamentals",
        term="2027-1")
    type_into(qtbot, library.new_title, "Lab 4: Pivot Tables")
    assert library.new_id.text() == "AI105-AY27-1-lab-4-pivot-tables"


def test_each_category_is_a_card_and_clicking_a_row_chooses_it(window, library, folder):
    ed = open_editor(window, library, dashboard(folder))
    cards = ed.outline.inner.findChildren(QWidget, "rubriccat")
    assert len(cards) == 1 + len(ed.doc["categories"])        # Rubric settings, then one each
    a_card = ed.outline.items[("category", "A")].parentWidget()
    assert ed.outline.items[("code", "A1")].parentWidget() is a_card
    assert a_card.findChildren(QWidget, "rubricdivider")
    ed.outline.choose(("code", "A7"))
    assert ed.selected == ("code", "A7") and type(ed.form).__name__ == "CodeForm"
    assert ed.outline.items[("code", "A7")].property("state") == "selected"
    for b in (ed.add_cat_btn, ed.add_sub_btn, ed.add_code_btn, ed.dup_btn, ed.move_btn,
              ed.del_btn):
        assert not b.icon().isNull() and b.fontMetrics().horizontalAdvance(b.text()) < b.width()


@pytest.mark.parametrize("size", [(1366, 768), (1920, 1080)])
def test_the_form_takes_at_most_a_third_of_the_row(window, library, folder, qtbot, size):
    window.show()
    window.resize(*size)
    ed = open_editor(window, library, dashboard(folder))
    qtbot.wait(50)
    left, form = ed.split.sizes()
    assert form <= ed.split.width() // 3 + 1 and left > form


def test_problems_are_red_yellow_or_green(window, library, folder, qtbot):
    ed = open_editor(window, library, dashboard(folder))
    kinds = lambda: [ed.problem_list.item(i).data(Qt.UserRole + 1)  # noqa: E731
                     for i in range(ed.problem_list.count())]
    assert kinds()[0] == "ok" and "warning" in kinds()       # ready, and two names repeat
    ed.select(("rubric",))
    type_into(qtbot, ed.form.inputs["total_points"], "51")
    assert kinds()[0] == "error"
    first = ed.problem_list.item(0)
    assert first.background().color().name().upper() == "#F5DFE6"      # raspberry tint
    assert ed.problem_list.item(kinds().index("warning")).background().color().name() \
        .upper() == "#FCEFCF"                                          # marigold tint
    ed._problem_clicked(ed.problem_list.item(kinds().index("ok"))) if "ok" in kinds() else None
    ed.ask = Answers(unsaved="discard")
