"""Quiz drafts in the window: library, editor, cards, checks, saving (phase 9)."""
import json

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QTextDocument  # noqa: E402

from test_quiz_documents import CHOICE, ESSAY, OLD_FILL, NUMERIC  # noqa: E402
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


def make_draft(lib, items=(CHOICE, ESSAY, NUMERIC, OLD_FILL), title="Hamlet Act 3"):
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
def test_duplicate_asks_for_the_title_first(window, library, lib):
    from PySide6.QtWidgets import QPushButton
    make_draft(lib)
    library.refresh()
    row, d = library.rows[0]
    dup = next(b for b in row.findChildren(QPushButton) if b.text() == "Duplicate…")
    asked = []
    library.ask = type("A", (), {"copy_title": staticmethod(
        lambda parent, title: asked.append(title))})
    dup.click()                                       # cancelled: nothing made
    assert asked == ["Hamlet Act 3"] and len(library.rows) == 1
    library.ask = type("A", (), {"copy_title": staticmethod(lambda parent, title: " ")})
    dup.click()
    assert len(library.rows) == 1 and "needs a title" in library.banner.title.text()
    library.ask = type("A", (), {"copy_title": staticmethod(
        lambda parent, title: "Hamlet Act 3, retake")})
    dup.click()
    assert [x.title for _, x in library.rows] == ["Hamlet Act 3", "Hamlet Act 3, retake"]
    copied = load_quiz(lib / "hamlet-act-3-retake")
    assert copied["items"] == load_quiz(d.folder)["items"]
    assert "Made “Hamlet Act 3, retake”" in library.banner.title.text()
    assert window.current is library                  # the list shows it; nothing opened


def test_delete_is_red_and_asks_twice(window, library, lib):
    from PySide6.QtWidgets import QPushButton
    make_draft(lib)
    gone = make_draft(lib, [CHOICE], "Week 2")
    library.refresh()
    row = library.rows[1][0]
    btn = next(b for b in row.findChildren(QPushButton) if b.text() == "Delete…")
    assert btn.property("role") == "danger"
    asked = []

    def answers(first, final):
        library.ask = type("A", (), {
            "delete_first": staticmethod(lambda p, t, c: asked.append(("1", t)) or first),
            "delete_final": staticmethod(lambda p, t: asked.append(("2", t)) or final)})
    answers(False, True)
    btn.click()
    assert asked == [("1", "Week 2")] and gone.exists()       # stopped at step 1
    answers(True, False)
    btn.click()
    assert asked[-2:] == [("1", "Week 2"), ("2", "Week 2")] and gone.exists()   # at step 2
    answers(True, True)
    btn.click()
    assert not gone.exists() and [d.title for _, d in library.rows] == ["Hamlet Act 3"]
    assert "Deleted “Week 2”" in library.banner.title.text()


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
    assert editor.doc["items"][0]["type"] == "fill-blank"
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


def test_fill_in_the_blank_rows_follow_the_question_text(editor):
    editor.ask.pick_type = staticmethod(lambda parent, at, last: ("rich-fill-blank", 1))
    editor.add()
    item = editor.doc["items"][0]
    body = item["body"]
    form = editor.form
    blanks = form.inputs["blanks"]
    assert item["type"] == "rich-fill-blank" and blanks.rows == []
    assert any("no blanks yet" in p.message for p in editor.problems)
    form.inputs["stem_html"].rich.setPlainText("Hamlet is the prince of [[Denmark]].")
    assert [b["kind"] for b in body["blanks"]] == ["open"]
    assert body["blanks"][0]["answers"] == ["Denmark"]
    # the same blank as a dropdown
    blanks._kind(body["blanks"][0], "dropdown")
    assert body["blanks"][0]["choices"][0]["text"] == "Denmark"
    assert any("choice is empty" in p.message for p in editor.problems)
    blanks._add_choice(body["blanks"][0])
    body["blanks"][0]["choices"][1]["text"] = "Norway"
    body["blanks"][0]["choices"][2]["text"] = "Sweden"
    # a second blank, from the word bank
    form.inputs["stem_html"].rich.setPlainText("[[Hamlet]] is the prince of [[Denmark]].")
    assert [b["kind"] for b in body["blanks"]] == ["open", "dropdown"]
    assert len(body["blanks"][1]["choices"]) == 3                  # Denmark kept its row
    blanks._kind(body["blanks"][0], "wordbank")
    assert [w["text"] for w in body["word_bank"]] == ["Hamlet"]
    assert any("giveaway" in p.message for p in editor.problems if not p.blocking)
    blanks._add_word()
    body["word_bank"][1]["text"] = "Laertes"
    blanks._changed()
    assert not [p for p in editor.problems if p.blocking and p.item == item["id"]]
    editor.answers.setChecked(True)
    text = editor.preview.toPlainText()
    assert "Denmark ▾" in text and "also: Norway, Sweden" in text
    assert "Word bank:" in text and "Laertes" in text
    assert editor.save()
    saved = load_quiz(editor.path)["items"][0]["body"]
    assert saved["word_bank"][1]["text"] == "Laertes"
    assert saved["blanks"][1]["choices"][2]["text"] == "Sweden"


def test_choices_can_stay_in_place_while_shuffled(editor):
    form = select(editor, 1)                       # CHOICE: shuffled, B stays in place
    choices = form.inputs["choices"]
    assert choices.widgets[1]["keep"].isChecked()
    assert choices.widgets[0]["keep"].isVisibleTo(form)
    choices._move(1, 0)                                      # the lock follows B
    assert editor.doc["items"][0]["body"]["locked"] == [0]
    choices.widgets[1]["keep"].click()
    assert editor.doc["items"][0]["body"]["locked"] == [0, 1]
    assert any("nothing is shuffled" in p.message for p in editor.problems)
    form.inputs["shuffle"].box.click()                       # shuffling off: hidden
    assert not choices.widgets[0]["keep"].isVisibleTo(form)


def test_settings_set_in_canvas_by_hand(editor):
    editor.select("settings")
    form = editor.form
    h = editor.doc["settings"].setdefault("set_in_canvas", {})
    for key in ("detect_multiple_sessions", "allow_clear_choice", "disable_document_uploads"):
        form.inputs[key].box.click()
        assert h[key] is True
    assert not form.holders["feedback"].isVisibleTo(form)
    form.inputs["feedback_on"].box.click()
    assert h["results_feedback_html"] == "" and form.holders["feedback"].isVisibleTo(form)
    form.inputs["feedback"].rich.setPlainText("Well done.")
    assert h["results_feedback_html"] == "<p>Well done.</p>"
    form.inputs["font_on"].box.click()
    assert form.holders["font"].isVisibleTo(form)
    form.inputs["font"].edit.setText("Arial ")
    form.inputs["font"].edit.textEdited.emit("Arial ")
    form.inputs["font_size"].spin.setValue(14)
    assert h["default_font"] == {"family": "Arial", "size_pt": 14}
    note = [p for p in editor.problems if "Settings tab" in p.message]
    assert note and not note[0].blocking and "Editor default font" in note[0].message
    form.inputs["font_on"].box.click()
    assert h["default_font"] is None and not form.holders["font"].isVisibleTo(form)


def test_settings_dates_ip_ranges_and_result_options(editor):
    editor.select("settings")
    form = editor.form
    assert form.inputs["grading"].combo.findData("not_graded") == -1
    due = form.inputs["dates.due_at"]
    due.on.click()
    assert editor.doc["dates"]["due_at"].endswith("Z")
    form.inputs["ips"].edit.setText("10.0.0.0/8, 12.1.2.3")
    form.inputs["ips"].edit.textEdited.emit("10.0.0.0/8, 12.1.2.3")
    assert editor.doc["settings"]["ip_filter"] == [["10.0.0.0", "10.255.255.255"],
                                                   ["12.1.2.3", "12.1.2.3"]]
    r = editor.doc["settings"].setdefault("results", {})
    q = "results.display_item_response_qualifier"
    assert not form.holders["results.display_items"].isVisibleTo(form.holders[
        "results.result_view_restricted"].parent())
    form.inputs["results.result_view_restricted"].box.click()
    form.inputs["results.display_item_response"].box.click()
    assert r["display_item_response"] is True
    form.inputs[q].combo.setCurrentIndex(2)
    form.inputs[q].combo.activated.emit(2)
    assert r["display_item_response_qualifier"] == "after_last_attempt"
    form.inputs["results.show_item_responses_at"].on.click()
    assert r["show_item_responses_at"].endswith("Z")


def _add_card(editor, slug):
    editor.ask.pick_type = staticmethod(lambda parent, at, last, s=slug: (s, 1))
    editor.add()
    item = editor.doc["items"][0]
    editor.form.inputs["stem_html"].rich.setPlainText("Question text")
    return item, editor.form


def _mine(editor, item):
    return [p.message for p in editor.problems if p.blocking and p.item == item["id"]]


def test_every_type_can_be_added_and_previewed(editor):
    from painter.quiz import types
    for slug in types.PICKER:
        item, form = _add_card(editor, slug)
        assert item["type"] == slug and form.inputs
        editor.answers.setChecked(True)
        assert editor.preview.toPlainText()


def test_matching_ordering_and_categorization_cards(editor):
    item, form = _add_card(editor, "matching")
    pairs = form.inputs["pairs"]
    for n, (q, a) in enumerate((("Hamlet", "Denmark"), ("Ophelia", "drowns"),
                                ("Yorick", "skull"))):
        pairs.rows[n]["question_html"], pairs.rows[n]["answer"] = f"<p>{q}</p>", a
    form.inputs["distractors"].edit.setPlainText("Norway\nParis")
    assert item["body"]["distractors"] == ["Norway", "Paris"]
    pairs._move(0, 1)
    assert item["body"]["pairs"][1]["answer"] == "Denmark"
    form.inputs["stem_html"].rich.setPlainText("Match them")
    assert _mine(editor, item) == []

    item, form = _add_card(editor, "ordering")
    for n, row in enumerate(form.inputs["items"].rows):
        row["html"] = f"<p>Act {n + 1}</p>"
    form.inputs["include_labels"].box.click()
    assert any("label for the top" in m for m in _mine(editor, item))

    item, form = _add_card(editor, "categorization")
    cats = form.inputs["categories"]
    cats.rows[0].update(text="Fish", members=[{"id": "a", "text": "Trout"}])
    cats.rows[1].update(text="Birds", members=[{"id": "b", "text": "Robin"}])
    form.inputs["distractors"].edit.setPlainText("Granite")
    assert [d["text"] for d in item["body"]["distractors"]] == ["Granite"]
    assert _mine(editor, item) == []


def test_formula_card_generates_solutions(editor):
    item, form = _add_card(editor, "formula")
    form.inputs["formula"].edit.setText("2 * x + 1")
    form.inputs["formula"].edit.textEdited.emit("2 * x + 1")
    sols = form.inputs["solutions"]
    assert any("generate the solutions" in m for m in _mine(editor, item))
    sols.generate()
    assert len(item["body"]["solutions"]) == 10 and _mine(editor, item) == []
    form.inputs["answer_count"].spin.setValue(4)
    assert "out of date" in sols.status.text()
    assert any("generate them again" in m for m in _mine(editor, item))
    form.inputs["formula"].edit.setText("2 * x +")
    form.inputs["formula"].edit.textEdited.emit("2 * x +")
    sols.generate()
    assert "Can't generate" in sols.status.text()


def test_hot_spot_card_copies_the_image_and_draws_a_region(editor, tmp_path):
    from PySide6.QtGui import QImage
    img = tmp_path / "castle.png"
    q = QImage(200, 100, QImage.Format_RGB32)
    q.fill(0xFFFFFF)
    q.save(str(img))
    item, form = _add_card(editor, "hot-spot")
    spot = form.inputs["region"]
    assert any("choose an image" in m for m in _mine(editor, item))
    spot.use_image(img)
    assert item["body"]["image_file"] == "media/castle.png"
    assert (editor.path / "media" / "castle.png").exists() or \
        (editor.path.parent / "media" / "castle.png").exists()
    spot._click(0.6, 0.7)
    spot._click(0.2, 0.1)
    assert item["body"]["points"] == [{"x": 0.2, "y": 0.1}, {"x": 0.6, "y": 0.7}]
    assert _mine(editor, item) == []
    spot._shape("oval")
    spot._click(0.5, 0.5)
    spot._click(0.6, 0.75)
    assert item["body"]["points"] == [{"x": 0.5, "y": 0.5}, {"x": 0.2, "y": 0.5}]
    spot._shape("polygon")
    for x, y in ((0.1, 0.1), (0.9, 0.1), (0.5, 0.9)):
        spot._click(x, y)
    assert len(item["body"]["points"]) == 3 and _mine(editor, item) == []
    assert "region" not in item["body"]


def test_points_plan_bar_and_split(editor):
    from PySide6.QtWidgets import QComboBox, QSpinBox
    editor.select("settings")
    sec = editor.form.points
    assert editor.points_bar.property("kind") == "none"
    sec.target_on.box.click()
    sec.target.spin.setValue(20)
    assert editor.doc["gradebook"]["target_points"] == 20
    assert editor.points_bar.property("kind") == "under" and "to go" in editor.points_text.text()
    sec._add_category()
    assert editor.doc["point_plan"]["categories"] == [{"name": "Part A", "points": None}]
    for n in (1, 2, 3):                                     # choice, essay, numeric
        combo = next(c for c in sec.findChildren(QComboBox)
                     if c.accessibleName().startswith(f"Q{n}")
                     and c.accessibleName().endswith("category") and not c.isHidden())
        combo.setCurrentIndex(1)
        combo.activated.emit(1)
    items = editor.doc["items"]
    assert [it.get("category") for it in items[:3]] == ["Part A"] * 3
    sec.split.box.click()
    budget = next(w for w in sec.findChildren(QSpinBox)
                  if w.accessibleName() == "Category 1 points" and not w.isHidden())
    budget.setValue(16)
    assert [it["points"] for it in items[:3]] == [6, 5, 5]
    rest = items[3]["points"]                               # the kept-as-is card
    state = "ok" if 16 + rest == 20 else "under"
    assert editor.points_bar.property("kind") == state
    assert f"<b>{16 + rest:g} / 20</b>" in editor.points_text.text()
    assert not sec.spins[items[0]["id"]][0].isEnabled()
    assert sec.spins[items[3]["id"]][0].isEnabled() is False      # kept as is
    # on the card: locked; taking a question out of the category re-splits the rest
    select(editor, 2)
    assert not editor.form.inputs["points"].isEnabled()
    assert editor.form.points_note.isVisibleTo(editor.form)
    editor.form.inputs["category"].edit.setText("")
    editor.form.inputs["category"].edit.textEdited.emit("")
    assert [it["points"] for it in items[:3]] == [8, 5, 8]
    assert editor.form.inputs["points"].isEnabled()
    editor.form.inputs["points"].spin.setValue(9)
    assert items[1]["points"] == 9
    assert editor.points_bar.property("kind") == ("over" if 25 + rest > 20 else "ok")


def test_images_in_question_text(editor, tmp_path, painter_qapp):
    from PySide6.QtGui import QImage
    from painter.gui.quiz_fields import RichField
    from painter.gui.rich_text import is_simple_html
    img = tmp_path / "yorick.png"
    q = QImage(900, 300, QImage.Format_RGB32)
    q.fill(0x808080)
    q.save(str(img))
    form = select(editor, 1)
    stem = form.inputs["stem_html"]
    stem.ask_image = staticmethod(lambda parent, start: (img, "A skull"))
    stem.rich.setPlainText("Whose skull?")
    stem.rich.moveCursor(stem.rich.textCursor().MoveOperation.End)
    stem.insert_image()
    html = editor.doc["items"][0]["stem_html"]
    assert html == '<p>Whose skull?<img src="media/yorick.png" alt="A skull" width="600"></p>'
    assert is_simple_html(html) and stem.rich.isVisibleTo(form)   # still rich text
    assert (editor.path.parent if editor.path.name == "quiz.json" else editor.path) \
        .joinpath("media", "yorick.png").exists()
    assert not [p for p in editor.problems if p.blocking and "image" in p.message]
    assert any("will be uploaded" in p.message for p in editor.problems)
    # a choice can hold an image too
    choice = form.inputs["choices"].widgets[1]["text"]
    choice.ask_image = staticmethod(lambda parent, start: (img, ""))
    choice.insert_image()
    assert '<img src="media/yorick.png" alt=""' in editor.doc["items"][0]["body"]["choices"][1][
        "html"]
    assert any("has no alt text" in p.message for p in editor.problems)
    # outside a draft (no folder) the button explains instead
    loose = RichField("Loose")
    loose.insert_image()
    assert "saved in the library" in loose.note.text()


# ---- colour, access windows, Tab, titles and the mouse wheel (15 Dec) ------------------
def _focus(window, qtbot, widget):
    window.show()
    window.activateWindow()
    qtbot.waitExposed(window)
    widget.setFocus(Qt.OtherFocusReason)
    qtbot.waitUntil(widget.hasFocus, timeout=2000)


def test_text_colour_and_highlight_are_saved_as_canvas_spans(editor):
    from PySide6.QtGui import QTextCursor
    field = select(editor, 1).inputs["stem_html"]
    field.set_value("<p>Read the passage</p>")
    cur = field.rich.textCursor()
    cur.setPosition(0)
    cur.setPosition(4, QTextCursor.KeepAnchor)
    field.rich.setTextCursor(cur)
    colours = [a.text() for a in field.colour_btn.menu().actions() if a.text()]
    assert colours[:2] == ["Red", "Orange"] and "Other colour…" in colours
    next(a for a in field.colour_btn.menu().actions() if a.text() == "Blue").trigger()
    field.highlight_btn.menu().actions()[0].trigger()                  # yellow
    html = editor.doc["items"][0]["stem_html"]
    assert html == ('<p><span style="color: #1565c0; background-color: #fff176">Read</span>'
                    ' the passage</p>')
    next(a for a in field.colour_btn.menu().actions() if a.text() == "No colour").trigger()
    assert editor.doc["items"][0]["stem_html"] == (
        '<p><span style="background-color: #fff176">Read</span> the passage</p>')
    field.ask_colour = staticmethod(lambda parent, start: "#123456")
    next(a for a in field.highlight_btn.menu().actions()
         if a.text() == "Other colour…").trigger()
    assert 'background-color: #123456' in editor.doc["items"][0]["stem_html"]


def test_canvas_coloured_text_opens_as_rich_text(editor):
    from painter.gui.rich_text import is_simple_html
    html = '<p>A <span style="color: #e03e2d;">red</span> word</p>'
    assert is_simple_html(html)
    assert not is_simple_html('<p><span style="font-size: 18pt">big</span></p>')
    field = select(editor, 1).inputs["stem_html"]
    field.set_value(html)
    assert field.rich.isVisibleTo(field) and not field.source.isVisibleTo(field)


def test_date_and_time_are_separate_inputs(editor):
    from PySide6.QtCore import QDate, QDateTime, QTime
    editor.select("settings")
    due = editor.form.inputs["dates.due_at"]
    assert due.date.displayFormat() == "ddd d MMM yyyy" and due.time.displayFormat() == "HH:mm"
    due.on.click()
    due.date.setDate(QDate(2026, 12, 4))
    due.time.setTime(QTime(14, 30))
    want = QDateTime(QDate(2026, 12, 4), QTime(14, 30)).toUTC().toString("yyyy-MM-ddTHH:mm:ssZ")
    assert editor.doc["dates"]["due_at"] == want
    due.on.click()
    assert editor.doc["dates"]["due_at"] is None and not due.time.isEnabled()


def test_access_windows_can_be_added_edited_and_removed(editor):
    editor.select("settings")
    field = editor.form.inputs["windows"]
    assert "windows" not in editor.doc and not field.cards
    field.add_btn.click()
    field.add_btn.click()
    first, second = field.cards
    assert [w["name"] for w in editor.doc["windows"]] == ["Window 2", "Window 3"]
    first.sections.setText("A3-8, a3-8,  A4-8 ")
    first.sections.textEdited.emit(first.sections.text())
    first.dates["unlock_at"].on.click()
    w = editor.doc["windows"][0]
    assert w["sections"] == ["A3-8", "A4-8"] and w["unlock_at"].endswith("Z")
    assert any(p.where == "windows" and "'Window 3' names no sections" in p.message
               for p in editor.problems)
    assert "For everyone not in an access window" in editor.form.dates_help.text()
    second.remove_btn.click()
    assert [w["name"] for w in editor.doc["windows"]] == ["Window 2"]
    editor.form.inputs["windows"].cards[0].remove_btn.click()
    assert "windows" not in editor.doc
    editor.undo()
    assert [w["name"] for w in editor.doc["windows"]] == ["Window 2"]
    assert editor.form.inputs["windows"].cards[0].sections.text() == "A3-8, A4-8"


def test_tab_moves_between_fields_not_through_the_toolbar(window, editor, qtbot):
    from PySide6.QtWidgets import QApplication
    form = select(editor, 1)
    order = [form.inputs["title"].edit, form.inputs["stem_html"].rich,
             form.inputs["points"].spin]
    _focus(window, qtbot, order[0])
    for nxt in order[1:]:
        qtbot.keyClick(QApplication.focusWidget(), Qt.Key_Tab)
        assert nxt.isAncestorOf(QApplication.focusWidget()) or \
            QApplication.focusWidget() is nxt, QApplication.focusWidget()
    instructions = (editor.select("settings"), editor.form)[1].inputs["instructions"]
    instructions._toggle_source()                               # the HTML view too
    _focus(window, qtbot, instructions.source)
    qtbot.keyClick(instructions.source, Qt.Key_Tab)
    assert QApplication.focusWidget() is not instructions.source
    assert instructions.source.toPlainText() == "" and "\t" not in editor.doc[
        "instructions_html"]


def test_each_question_has_its_title_at_the_top(editor):
    form = select(editor, 2)
    title = form.inputs["title"]
    assert form.lay.indexOf(title) < form.lay.indexOf(form.inputs["stem_html"])
    title.edit.setText("Hamlet's soliloquy")
    title.edit.textEdited.emit("Hamlet's soliloquy")
    assert editor.doc["items"][1]["title"] == "Hamlet's soliloquy"
    assert editor.cards.item(1).text().startswith("Q2 \"Hamlet's soliloquy\"")


def test_the_wheel_scrolls_the_page_until_a_box_is_focused(window, editor, qtbot):
    from PySide6.QtCore import QPoint, QPointF
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication

    def wheel(w):
        ev = QWheelEvent(QPointF(5, 5), QPointF(w.mapToGlobal(QPoint(5, 5))), QPoint(0, 0),
                         QPoint(0, -120), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase,
                         False)
        QApplication.sendEvent(w, ev)

    form = select(editor, 1)
    spin = form.inputs["points"].spin
    window.show()
    qtbot.waitExposed(window)
    before = spin.value()
    assert spin.focusPolicy() == Qt.StrongFocus
    wheel(spin)
    assert spin.value() == before and not spin.hasFocus()
    _focus(window, qtbot, spin)
    wheel(spin)
    assert spin.value() != before                               # focused: it takes the wheel
    editor.select("settings")
    combo = editor.form.inputs["grading"].combo
    wheel(combo)
    assert combo.currentIndex() == 0 and editor.doc["gradebook"]["grading_type"] == "points"


def test_the_wheel_scrolls_the_page_over_text_and_over_unfocused_boxes(window, editor, qtbot):
    """The guard must not swallow the page's own scrolling (a scroll area hands
    wheel events to its scroll bar, which never has the focus)."""
    from PySide6.QtCore import QPoint, QPointF
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication, QScrollArea

    def wheel(w):
        ev = QWheelEvent(QPointF(5, 5), QPointF(w.mapToGlobal(QPoint(5, 5))), QPoint(0, 0),
                         QPoint(0, -120), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase,
                         False)
        QApplication.sendEvent(w, ev)

    window.resize(1366, 700)
    window.show()
    qtbot.waitExposed(window)
    editor.select("settings")
    page = next(a for a in window.findChildren(QScrollArea) if a.widget() is not None and
                a.widget().isAncestorOf(editor.form))
    bar = page.verticalScrollBar()
    qtbot.waitUntil(lambda: bar.maximum() > 0, timeout=2000)
    bar.setValue(0)
    wheel(page.viewport())
    assert bar.value() > 0                                     # over the page itself
    moved = bar.value()
    combo = editor.form.inputs["grading"].combo
    wheel(combo)
    assert bar.value() > moved and combo.currentIndex() == 0   # over a box: the page moves


def test_questions_are_grouped_by_category_once_any_has_one(editor, qtbot):
    from painter.gui.views.quiz_editor import GROUP_ROLE, LIST_MIN_HEIGHT

    def shown():
        return [("# " + r.text().split("  ·")[0]) if r.data(Qt.UserRole) is None
                else r.text().split(" ")[0]
                for r in (editor.cards.item(n) for n in range(editor.cards.count()))]

    assert editor.cards.minimumHeight() == LIST_MIN_HEIGHT
    assert shown() == ["Q1", "Q2", "Q3", "Q4"]                # no categories: plain list
    ids = [it["id"] for it in editor.doc["items"]]
    for n, name in ((2, "Excel"), (0, "Excel"), (1, "Maps")):
        editor.select(ids[n])
        field = editor.form.inputs["category"]
        field.edit.setText(name)
        field.edit.textEdited.emit(name)
    assert shown() == ["# Excel", "Q1", "Q3", "# Maps", "Q2", "# No category", "Q4"]
    head = editor.cards.item(0)
    assert head.data(GROUP_ROLE) == "Excel" and not head.flags() & Qt.ItemIsSelectable
    assert "2 questions" in head.text()
    assert editor.cards.currentItem().data(Qt.UserRole) == ids[1]   # still the chosen card

    # dragging Q4 (no category) up under "Excel" moves it in the quiz, but its
    # category stays as it was, so it goes back under "No category"
    row = editor.cards.takeItem(6)
    editor.cards.insertItem(2, row)
    editor._dragged()
    assert [it["id"] for it in editor.doc["items"]] == [ids[0], ids[3], ids[2], ids[1]]
    assert editor.doc["items"][1].get("category") is None
    qtbot.waitUntil(lambda: shown() == ["# Excel", "Q1", "Q3", "# Maps", "Q4",
                                        "# No category", "Q2"], timeout=2000)
    editor.undo()                                              # the drag is one undo step
    assert [it["id"] for it in editor.doc["items"]] == ids
