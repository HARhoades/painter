"""Quiz drafts in the window: library, editor, cards, checks, saving (phase 9)."""
import json

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QTextDocument  # noqa: E402

from test_quiz_documents import CHOICE, ESSAY, MATCHING, NUMERIC  # noqa: E402
from painter.quiz.document import quiz_from_canvas  # noqa: E402
from painter.storage.quizlib import QuizLibrary, load_quiz  # noqa: E402


@pytest.fixture
def lib(tmp_path):
    root = tmp_path / "library"
    root.mkdir()
    return root


@pytest.fixture
def library(window, lib):
    """The Quiz drafts screen, with a library folder set; not connected to Canvas."""
    window.session.settings.quiz_library = str(lib)
    window._nav("quizzes_library")
    return window.views["quizzes_library"]


def make_draft(lib, items=(CHOICE, ESSAY, NUMERIC, MATCHING), title="Hamlet Act 3"):
    return QuizLibrary(lib).create(title, quiz_from_canvas({"title": title}, list(items)))


@pytest.fixture
def editor(window, library, lib):
    folder = make_draft(lib)
    library.open(folder)
    ed = window.views["quiz_editor"]
    assert window.current is ed
    # every question is answered by the test; closing at teardown discards
    ed.ask = type("A", (), {"unsaved": staticmethod(lambda parent, title: "discard")})
    return ed


def select(ed, n):
    ed.select(ed.doc["items"][n - 1]["id"])
    return ed.form


# ---- the library ------------------------------------------------------------------
def test_quiz_drafts_work_before_connecting(window, lib):
    window.session.settings.quiz_library = str(lib)
    assert window.session.canvas is None
    window._nav("quizzes_library")
    assert window.current is window.views["quizzes_library"]
    assert window.nav["quizzes"].isChecked()


def test_no_folder_yet_then_choose_one(window, lib):
    window._nav("quizzes_library")
    view = window.views["quizzes_library"]
    assert not view.new_card.isVisibleTo(view)
    view.ask = type("A", (), {"folder": staticmethod(lambda parent, start: str(lib))})
    view.choose_folder()
    assert window.session.settings.quiz_library == str(lib)
    assert json.loads((window.session.settings_path).read_text())["quiz_library"] == str(lib)
    assert view.new_card.isVisibleTo(view)


def test_missing_folder_is_reported_not_replaced(window, tmp_path):
    window.session.settings.quiz_library = str(tmp_path / "unplugged")
    window._nav("quizzes_library")
    view = window.views["quizzes_library"]
    texts = " ".join(w.text() for w in view.folder_card.findChildren(type(view.empty)))
    assert "isn't there" in texts and not view.new_card.isVisibleTo(view)
    assert window.session.settings.quiz_library == str(tmp_path / "unplugged")


def test_list_and_new_quiz(window, library, lib):
    make_draft(lib)
    broken = make_draft(lib, [CHOICE], "Week 2")
    doc = load_quiz(broken)
    doc["items"][0]["body"]["choices"][1]["correct"] = True
    (broken / "quiz.json").write_text(json.dumps(doc), encoding="utf-8")
    library.refresh()
    pills = [r.findChild(type(library.rows[0][0]).__mro__[0], "") for r, _ in library.rows]
    assert [d.title for _, d in library.rows] == ["Hamlet Act 3", "Week 2"]
    texts = [" ".join(w.text() for w in r.findChildren(type(library.empty)))
             for r, _ in library.rows]
    assert "Ready" in texts[0] and "1 to fix" in texts[1] and pills
    library.search.setText("week")
    assert [r.isVisibleTo(library) for r, _ in library.rows] == [False, True]
    library.new_title.setText("Week 3 check")
    library.make_new()
    assert window.current is window.views["quiz_editor"]
    assert load_quiz(lib / "week-3-check")["title"] == "Week 3 check"


def test_new_quiz_needs_a_title(window, library):
    library.make_new()
    assert "title" in library.banner.title.text() and window.current is library


def test_from_export(window, library, lib, tmp_path):
    export = tmp_path / "Old_new-quiz.json"
    export.write_text(json.dumps({"quiz": {"title": "Old quiz"}, "items": [CHOICE]}),
                      encoding="utf-8")
    library.ask = type("A", (), {"export_file": staticmethod(lambda p, s: str(export))})
    library.from_export()
    ed = window.views["quiz_editor"]
    assert window.current is ed and ed.doc["title"] == "Old quiz"


def test_settings_page_sets_the_folder(window, lib):
    window.go("connect")
    prefs = window.views["connect"].quiz_prefs
    prefs.folder.edit.setText(str(lib))
    assert window.session.settings.quiz_library == str(lib)


# ---- the editor -------------------------------------------------------------------
def test_opens_on_the_first_card_with_preview(editor):
    assert editor.cards.count() == 4 and editor.cards.currentRow() == 0
    assert "Who says it?" in editor.preview.toPlainText()
    assert editor.status.text() == "✓ Saved" and not editor.save_btn.isEnabled()
    assert "Nothing to fix" in editor.summary.text()


def test_editing_the_question_marks_unsaved_and_saves_clean_html(editor):
    form = select(editor, 1)
    form.inputs["stem_html"].rich.setPlainText("Who says “to be”?")
    assert editor.dirty and editor.status.text() == "● Unsaved changes"
    assert editor.doc["items"][0]["stem_html"] == "<p>Who says “to be”?</p>"
    assert editor.save()
    on_disk = load_quiz(editor.path)
    assert on_disk["items"][0]["stem_html"] == "<p>Who says “to be”?</p>"
    assert not editor.dirty and editor.status.text() == "✓ Saved"


def test_html_the_editor_cannot_show_is_kept_and_edited_as_source(editor):
    item = editor.doc["items"][0]
    item["stem_html"] = '<p>See <img src="https://x/y.png"> and <a href="u">this</a></p>'
    form = select(editor, 1)
    stem = form.inputs["stem_html"]
    assert stem.source.isVisibleTo(form) and not stem.rich.isVisibleTo(form)
    assert stem.value() == item["stem_html"]
    stem.source.setPlainText(item["stem_html"].replace("this", "that"))
    assert "that</a>" in editor.doc["items"][0]["stem_html"]


def test_unchanged_text_is_never_rewritten(editor):
    editor.doc["items"][0]["stem_html"] = "<p>Who  says <b>it</b>?</p>"   # not how Painter writes it
    editor.history.record(editor.doc)
    form = select(editor, 1)
    form.inputs["points"].spin.setValue(3)
    assert editor.doc["items"][0]["stem_html"] == "<p>Who  says <b>it</b>?</p>"


def test_choices(editor):
    form = select(editor, 1)
    choices = form.inputs["choices"]
    choices.widgets[1]["mark"].click()                   # B is correct now
    assert [c["correct"] for c in editor.doc["items"][0]["body"]["choices"]] == [False, True]
    choices._add()
    assert len(editor.doc["items"][0]["body"]["choices"]) == 3
    assert any("choice C is empty" in p.message for p in editor.problems)
    assert "✕ 1 to fix" in editor.cards.item(0).text()
    form.inputs["vary_points_by_answer"].box.click()
    assert choices.vary and choices.widgets[0]["points"].isVisibleTo(form)
    choices._remove(2)
    assert not [p for p in editor.problems if p.blocking and "empty" in p.message]


def test_numeric_answers(editor):
    form = select(editor, 3)
    answers = form.inputs["answers"]
    answers._kind(answers.rows[0], "range")
    assert editor.doc["items"][2]["body"]["answers"][0]["kind"] == "range"
    assert any("start is not a number" in p.message for p in editor.problems)


def test_read_only_card(editor):
    form = select(editor, 4)
    assert not form.inputs and "Kept as it came from Canvas" in \
        " ".join(b.title.text() for b in form.findChildren(type(editor.banner)))
    assert "Painter shows its text only" in editor.preview.toPlainText()


def test_add_a_question_at_a_position(editor):
    editor.ask.pick_type = staticmethod(lambda parent, at, last: ("true-false", 2))
    select(editor, 1)
    editor.add()
    items = editor.doc["items"]
    assert [i["type"] for i in items][:2] == ["choice", "true-false"]
    assert editor.selected == items[1]["id"] and editor.cards.currentRow() == 1
    assert any(p.item == items[1]["id"] and p.where == "stem_html" for p in editor.problems)
    editor.ask.pick_type = staticmethod(lambda parent, at, last: None)
    editor.add()
    assert len(editor.doc["items"]) == 5


def test_duplicate_move_delete_and_undo(editor):
    first = editor.doc["items"][0]["id"]
    select(editor, 1)
    editor.duplicate()
    assert len(editor.doc["items"]) == 5 and editor.cards.currentRow() == 1
    editor.move(-1)
    assert editor.doc["items"][0]["id"] == editor.selected != first
    editor.ask.delete = staticmethod(lambda parent, what: False)
    editor.delete()
    assert len(editor.doc["items"]) == 5
    editor.ask.delete = staticmethod(lambda parent, what: True)
    editor.delete()
    assert len(editor.doc["items"]) == 4 and editor.doc["items"][0]["id"] == first
    editor.undo()
    assert len(editor.doc["items"]) == 5
    editor.redo()
    assert len(editor.doc["items"]) == 4
    while editor.history.can_undo():
        editor.undo()
    assert not editor.dirty


def test_typing_in_one_field_is_one_undo_step(editor):
    form = select(editor, 1)
    title = form.inputs["title"]
    for text in ("A", "Ab", "Abc"):
        title.edit.setText(text)
        title.edit.textEdited.emit(text)
    editor.undo()
    assert editor.doc["items"][0]["title"] == "Q1"


def test_drag_reorder(editor):
    row = editor.cards.takeItem(3)
    editor.cards.insertItem(0, row)
    editor._dragged()
    assert editor.doc["items"][0]["type"] == "matching"
    assert editor.cards.item(0).text().startswith("Q1 'Pairs'")


def test_quiz_settings(editor):
    editor.select("settings")
    form = editor.form
    form.inputs["timed"].box.click()
    assert editor.doc["settings"]["time_limit_minutes"] == 30
    assert form.holders["minutes"].isVisibleTo(form)
    form.inputs["attempts"].combo.setCurrentIndex(2)
    form.inputs["attempts"].combo.activated.emit(2)
    assert editor.doc["settings"]["attempts"]["allowed"] is None
    form.inputs["title"].edit.setText("")
    form.inputs["title"].edit.textEdited.emit("")
    assert any(p.where == "title" for p in editor.problems)
    assert editor.h1.text() == "Untitled quiz"


def test_leaving_with_unsaved_changes(window, editor):
    select(editor, 1).inputs["points"].spin.setValue(7)
    editor.ask.unsaved = staticmethod(lambda parent, title: "cancel")
    editor.back()
    assert window.current is editor
    editor.ask.unsaved = staticmethod(lambda parent, title: "discard")
    editor.back()
    assert window.current is window.views["quizzes_library"]
    assert load_quiz(editor_path(window))["items"][0]["points"] == 2
    window.views["quizzes_library"].open(editor_path(window))
    assert editor.doc["items"][0]["points"] == 2               # opened afresh


def editor_path(window):
    return next(d.folder for _, d in window.views["quizzes_library"].rows)


def test_save_when_leaving(window, editor):
    select(editor, 1).inputs["points"].spin.setValue(7)
    editor.ask.unsaved = staticmethod(lambda parent, title: "save")
    editor.back()
    assert window.current is window.views["quizzes_library"]
    assert load_quiz(editor.path)["items"][0]["points"] == 7


def test_file_changed_elsewhere(editor):
    import os
    import time
    select(editor, 1).inputs["points"].spin.setValue(7)
    f = editor.path / "quiz.json"
    text = f.read_text(encoding="utf-8").replace('"Hamlet Act 3"', '"Edited elsewhere"')
    f.write_text(text, encoding="utf-8")
    os.utime(f, (time.time() + 5, time.time() + 5))
    editor.ask.changed_on_disk = staticmethod(lambda parent, name: "cancel")
    assert not editor.save() and editor.dirty
    editor.ask.changed_on_disk = staticmethod(lambda parent, name: "overwrite")
    assert editor.save() and load_quiz(editor.path)["items"][0]["points"] == 7
    f.write_text(text, encoding="utf-8")
    os.utime(f, (time.time() + 10, time.time() + 10))
    select(editor, 1).inputs["points"].spin.setValue(8)
    editor.ask.changed_on_disk = staticmethod(lambda parent, name: "reload")
    assert not editor.save()
    assert editor.doc["title"] == "Edited elsewhere" and not editor.dirty


def test_ctrl_s_saves(window, editor, qtbot):
    window.show()
    qtbot.waitExposed(window)
    window.activateWindow()
    qtbot.waitUntil(window.isActiveWindow, timeout=2000)
    select(editor, 1).inputs["points"].spin.setValue(4)
    editor.cards.setFocus()
    qtbot.keyClick(editor.cards, Qt.Key_S, Qt.ControlModifier)
    assert not editor.dirty and load_quiz(editor.path)["items"][0]["points"] == 4


# ---- clean HTML from the rich-text editor -------------------------------------------
@pytest.mark.parametrize("html", [
    "<p>Who says <strong>it</strong>?</p>",
    "<p>H<sub>2</sub>O and x<sup>2</sup></p><ul><li>a</li><li><em>b</em></li></ul><p>after</p>",
    "<p>a<br>b</p>", "<ol><li>one</li><li>two</li></ol>", "<p>&lt;tag&gt; &amp; <u>u</u></p>",
])
def test_rich_text_round_trip(painter_qapp, html):
    from painter.gui.rich_text import doc_to_html
    d = QTextDocument()
    d.setHtml(html)
    assert doc_to_html(d) == html


def test_simple_html():
    from painter.gui.rich_text import is_simple_html
    assert is_simple_html("<p>a<br/>b <strong>c</strong></p>")
    assert not is_simple_html('<p>x <img src="a.png"></p>')
    assert not is_simple_html('<p style="color:red">x</p>')
    assert not is_simple_html("<table><tr><td>1</td></tr></table>")


def test_history_merges_typing_in_one_field():
    from painter.gui.quiz_picker import History
    t = [0.0]
    h = History({"a": 0}, clock=lambda: t[0])
    for v in (1, 2, 3):
        t[0] += 0.5
        h.record({"a": v}, "q1:title")
    t[0] += 5
    h.record({"a": 4}, "q1:title")
    assert h.undo() == {"a": 3} and h.undo() == {"a": 0} and not h.can_undo()
    assert h.redo() == {"a": 3}
    h.record({"a": 9})
    assert not h.can_redo()
