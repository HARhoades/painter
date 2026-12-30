"""Drafting a rubric with a model, from the Rubrics screen to grading with it."""
from __future__ import annotations

import json

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from painter.gui.chat_inputs import AssignmentPicker, RubricPicker  # noqa: E402
from painter.gui.reply_cards import FileCard, RubricCard  # noqa: E402
from painter.llm import conversation as cv  # noqa: E402
from painter.llm import model as m  # noqa: E402
from painter.storage.rubricfile import read_rubric_file  # noqa: E402
from conftest import connect_window  # noqa: E402
from test_ai_replies import fenced, halves, rubric  # noqa: E402
from test_ask_model import press, say, service, use, view, words  # noqa: E402,F401


@pytest.fixture
def folder(window, tmp_path):
    f = tmp_path / "Rubrics"
    f.mkdir()
    window.session.settings.rubric_library = str(f)
    return f


def answered(v, text, reply, category="rubric", stop=m.ENDED, **kw) -> cv.Exchange:
    """As if the model had answered this."""
    x = cv.next_exchange(v.pane.conv, text)
    x.id, x.category = cv.new_id(), category
    for k, value in kw.items():
        setattr(x, k, value)
    v.pane.conv.waiting = []
    x.answers = [cv.Answer(cv.now(), "c1", "yes", "Approved one", True, reply, stop)]
    v.pane.conv.exchanges.append(x)
    v.pane.keep()
    v.pane._show(x)
    v.pane.changed.emit()
    return x


def cards(v, kind=RubricCard):
    order = v.pane.conv.exchanges.index
    return sorted((c for c in v.pane.findChildren(kind) if c.isVisibleTo(v.pane)),
                  key=lambda c: order(c.x))


# ---- starting -------------------------------------------------------------------------
def test_draft_with_a_model_starts_a_conversation_with_the_format(window, view, folder,  # noqa: F811
                                                                  service, qtbot):  # noqa: F811
    window.go("rubrics_library")
    lib = window.views["rubrics_library"]
    lib.new_title.setText("Lab 4")
    lib.draft_btn.click()
    assert window.current is view and view.pane.conv.name == "Rubric: Lab 4"
    assert view.pane.category.currentText() == "Rubric" and not view.student_btn.isChecked()
    assert "Assignment instructions" in words(view.side) and "optional" in words(view.side)
    use(view, "no")                                          # a model with room for it
    say(view, qtbot, "Draft a rubric")
    text = service.got[-1]["body"]["messages"][0]["content"]
    assert "# Painter rubric format" in text and text.endswith("---\nDraft a rubric")
    assert "Category: Rubric\nFormat: painter.rubric/1" in text
    say(view, qtbot, "Shorter")
    assert str(service.got[-1]["body"]).count("Rules that are easy to miss") == 1


def test_general_sends_what_is_typed_and_nothing_else(view, service, qtbot):  # noqa: F811
    use(view, "yes")
    say(view, qtbot, "Hello")
    assert service.got[-1]["body"]["messages"] == [{"role": "user", "content": "Hello"}]


def test_instructions_come_from_canvas(window, view, fake_canvas, qtbot):  # noqa: F811
    connect_window(window, qtbot)
    window.session.choose_course(window.session.courses[0])
    fake_canvas.assignments[0]["description"] = \
        "<p>Write an <b>essay</b>. <a href='/courses/100/files/9'>Data</a></p>"
    window.go("ask_model", category="rubric", called="Draft")
    press(view.side, "From Canvas…")
    d = view.pane.dialog
    assert isinstance(d, AssignmentPicker)
    qtbot.waitUntil(lambda: d.list.count() == 2 and not d.busy, timeout=5000)
    d.search.setText("refl")
    assert [d.list.item(i).isHidden() for i in range(2)] == [True, False]
    d.list.setCurrentRow(1)
    d.choose()
    qtbot.waitUntil(lambda: not d.busy, timeout=5000)
    assert "no instructions in Canvas" in d.banner.title.text() and d.isVisible()
    d.search.clear()
    d.list.setCurrentRow(0)
    d.choose()
    qtbot.waitUntil(lambda: not d.isVisible(), timeout=5000)
    f = view.pane.conv.waiting[-1]
    assert f.role == "instructions" and "Write an essay." in f.text and "Points: 10" in f.text
    assert "aren't included" in words(view.pane) and not view.pane.conv.student_info
    assert "○ Assignment instructions" not in words(view.side)


def test_without_a_course_canvas_isnt_offered_but_a_file_is(view, tmp_path):  # noqa: F811
    view.pane.set_category("rubric")
    b = next(b for b in view.side.findChildren(type(view.new_btn)) if b.text() == "From Canvas…")
    assert not b.isEnabled() and "choose a course" in b.toolTip()
    (tmp_path / "task.txt").write_text("Write an essay.")
    view.pane.ask.paths = [str(tmp_path / "task.txt")]
    view.pane.add_input("instructions")
    assert view.pane.conv.waiting[-1].role == "instructions"


def test_an_older_rubric_comes_from_the_rubric_folder(view, folder):  # noqa: F811
    (folder / "old.json").write_text(json.dumps(rubric("Last term")))
    view.pane.set_category("rubric")
    press(view.side, "From your rubrics…")
    d = view.pane.dialog
    assert isinstance(d, RubricPicker) and "Last term" in d.list.item(0).text()
    d.list.setCurrentRow(0)
    d.choose()
    f = view.pane.conv.waiting[-1]
    assert (f.name, f.role) == ("old.json", "older") and "Last term" in f.text


# ---- the card ----------------------------------------------------------------------------
def test_a_good_rubric_opens_in_the_editor(window, view, folder):  # noqa: F811
    x = answered(view, "Draft", fenced(rubric()))
    card, = cards(view)
    assert "✓ Ready" in words(card) and "100 points · 1 category · 1 code" in words(card)
    assert '"categories"' not in words(view.pane)
    press(card, "Open in the rubric editor")
    ed = window.views["rubric_editor"]
    assert window.current is ed and ed.doc["title"] == "Project 2"
    saved, = folder.glob("*.json")
    assert read_rubric_file(saved).rubric.id == "project-2"
    ed.back()
    assert window.current is view and view.pane.conv.exchanges[-1].id == x.id
    card, = cards(view)
    assert "Saved to your rubrics as" in words(card)
    press(card, "Open in the rubric editor")                 # the same file, not another
    assert len(list(folder.glob("*.json"))) == 1
    again = view.session.chats.load(view.pane.conv.id)
    assert list(again.exchanges[-1].answers[0].saved.values()) == [str(saved)]


def test_a_ready_rubric_can_be_graded_with(window, view, folder):  # noqa: F811
    answered(view, "Draft", fenced(rubric()))
    press(cards(view)[0], "Grade with it")
    assert window.current is window.views["grade_setup"]
    assert window.views["grade_setup"].rubric_file == next(folder.glob("*.json"))


def test_a_rubric_with_problems_opens_but_isnt_graded_with(window, view, folder):  # noqa: F811
    answered(view, "Draft", fenced(rubric(points=90)))
    card, = cards(view)
    assert "✕ 1 problem" in words(card) and "90.00" in words(card)
    assert not [b for b in card.findChildren(type(view.new_btn)) if b.text() == "Grade with it"]
    view.pane.box.setPlainText("Also:")
    press(card, "Ask the model to fix this")
    typed = view.pane.box.toPlainText()
    assert typed.startswith("Also:\n\nPainter checked the rubric") and "90.00" in typed
    assert view.pane.job is None                             # written, not sent
    press(card, "Open in the rubric editor")
    assert window.views["rubric_editor"].doc["total_points"] == 90


def test_what_isnt_a_rubric_says_why_and_can_still_be_saved(view, tmp_path):  # noqa: F811
    answered(view, "Draft", '```json\n{"a": 1}\n```')
    card, = cards(view)
    assert "Not a rubric" in words(card) and "no list of categories" in words(card)
    view.pane.ask.save = str(tmp_path / "x.json")
    press(card, "Save as…")
    assert (tmp_path / "x.json").read_text() == '{"a": 1}'
    press(card, "Look")
    assert card.dialog.text.toPlainText() == '{"a": 1}'
    card.dialog.accept()


def test_a_models_words_on_a_card_are_never_formatting(view):  # noqa: F811
    answered(view, "Draft", fenced(rubric("<img src='file:///x'><b>T</b>")))
    assert "<b>T</b>" in words(cards(view)[0])


def test_without_a_rubric_folder_it_says_so(window, view):  # noqa: F811
    answered(view, "Draft", fenced(rubric()))
    press(cards(view)[0], "Save to rubrics")
    assert "wasn't saved" in words(view.pane) and window.current is view


def test_a_rubric_cut_off_is_offered_once_the_rest_is_there(view, folder):  # noqa: F811
    a, b = halves("```json\n")
    answered(view, "Draft", a, stop=m.CUT_OFF)
    card, = cards(view)
    assert "Not complete" in words(card)
    assert not [x for x in card.findChildren(type(view.new_btn))
                if x.text() in ("Save to rubrics", "Open in the rubric editor")]
    answered(view, "Continue", b, continues=True)
    press(cards(view)[-1], "Save to rubrics")
    assert read_rubric_file(next(folder.glob("*.json"))).ok


def test_an_answer_in_general_can_be_read_as_a_rubric_later(view):  # noqa: F811
    answered(view, "Hi", fenced(rubric()), category="")
    assert cards(view) == [] and len(cards(view, FileCard)) == 1
    press(view.pane, "Read it as a rubric")
    assert "✓ Ready" in words(cards(view)[0])
    press(view.pane, "Don't read it as a rubric")
    assert cards(view) == []


# ---- versions ------------------------------------------------------------------------------
def test_only_the_newest_version_goes_unless_unticked(view, service, qtbot):  # noqa: F811
    use(view, "no")
    answered(view, "Draft", fenced(rubric("First one")))
    answered(view, "Again", fenced(rubric("Second one")))
    assert "Version 2; earlier ones are left out" in words(view.side)
    assert len(cards(view)) == 2                             # both can still be used
    press(view.side, "See what will be sent")
    shown = view.side.dialog.text.toPlainText()
    view.side.dialog.accept()
    assert "First one" not in shown and "Second one" in shown
    say(view, qtbot, "Next")
    assert "First one" not in str(service.got[-1]["body"])
    view.pane.set_newest_only(False)
    say(view, qtbot, "Next")
    assert "First one" in str(service.got[-1]["body"])
