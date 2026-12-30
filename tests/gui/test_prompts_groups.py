"""Saved prompts, groups, and changing a message, in the window."""
from __future__ import annotations

import json

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QLabel  # noqa: E402

from conftest import connect_window  # noqa: E402
from painter.gui.chat_inputs import AssignmentPicker  # noqa: E402
from painter.llm import conversation as cv  # noqa: E402
from painter.services import ai_prompts as ap  # noqa: E402
from painter.storage import promptlib as lib  # noqa: E402
from painter.storage.promptlib import Prompt  # noqa: E402
from test_ask_model import (  # noqa: E402,F401
    done, listed, press, replies, say, service, use, view, words,
)

ESSAY = "<p>Write an <b>essay</b>.</p>"


@pytest.fixture
def prompts(window, tmp_path):
    f = tmp_path / "Prompts"
    f.mkdir()
    window.session.settings.prompt_folder = str(f)
    return f


@pytest.fixture
def online(window, view, fake_canvas, qtbot):  # noqa: F811
    connect_window(window, qtbot)
    window.session.choose_course(window.session.courses[0])
    fake_canvas.assignments[0]["description"] = ESSAY
    window.go("ask_model")
    return view


def pick(v, qtbot, row=0):
    d = v.pane.dialog
    assert isinstance(d, AssignmentPicker)
    qtbot.waitUntil(lambda: d.list.count() == 2 and not d.busy, timeout=5000)
    d.list.setCurrentRow(row)
    d.choose()
    qtbot.waitUntil(lambda: not d.isVisible(), timeout=5000)


def actions(menu) -> list[str]:
    return [a.text() for a in menu.actions() if a.text()]


# ---- prompts ------------------------------------------------------------------------------
def test_one_click_sets_up_the_whole_rubric_draft(online, service, qtbot):  # noqa: F811
    v = online
    use(v, "no")
    press(v.pane, "Draft a rubric")
    pick(v, qtbot)
    c = v.pane.conv
    assert c.category == "rubric" and [f.role for f in c.waiting] == ["format", "instructions"]
    text = v.pane.box.toPlainText()
    assert text.startswith("Draft a rubric for DATE Scenario in AI105, worth 10 points.")
    assert v.pane.job is None and service.got == [] and not v.pane.starts.isVisible()
    qtbot.mouseClick(v.pane.send_btn, Qt.LeftButton)
    done(v, qtbot)
    sent = service.got[-1]["body"]["messages"][0]["content"]
    assert "# Painter rubric format" in sent and "Write an essay." in sent and text[:40] in sent


def test_offline_the_gaps_are_shown_and_the_first_is_chosen(view):  # noqa: F811
    press(view.pane, "Draft a rubric")
    box = view.pane.box
    assert box.textCursor().selectedText() == "{assignment}"
    assert "Still to fill in: {assignment}, {course}, {points}" in words(view.pane)
    assert "works best with the assignment's instructions" in words(view.pane)


def test_an_assignment_without_instructions_still_gives_its_name(online, qtbot):
    press(online.pane, "Draft a rubric")
    pick(online, qtbot, 1)
    assert "has no instructions in Canvas" in words(online.pane)
    assert "{" not in online.pane.box.toPlainText()
    assert [f.role for f in online.pane.conv.waiting] == ["format"]


def test_a_second_prompt_doesnt_ask_for_the_assignment_again(online, prompts, qtbot):
    lib.save(prompts, Prompt("Gaps", "What is unclear in {assignment}?", "", ("instructions",)))
    press(online.pane, "Draft a rubric")
    pick(online, qtbot)
    online.pane.dialog = None
    online.pane.use_prompt(lib.saved(prompts)[0])
    assert online.pane.dialog is None
    assert online.pane.box.toPlainText() == "What is unclear in DATE Scenario?"


def test_what_you_typed_isnt_replaced_without_asking(view, prompts):  # noqa: F811
    view.pane.box.setPlainText("My words")
    view.pane.ask.yes = False
    view.pane.use_prompt(Prompt("P", "Other"))
    assert view.pane.box.toPlainText() == "My words"
    view.pane.ask.yes = True
    view.pane.use_prompt(Prompt("P", "Other"))
    assert view.pane.box.toPlainText() == "Other"


def test_saving_a_message_as_a_prompt_the_first_time_picks_the_folder(window, view,  # noqa: F811
                                                                      tmp_path):
    window.session.settings.rubric_library = str(tmp_path / "Rubrics")
    view.pane.set_category("rubric")
    view.pane.box.setPlainText("Check the tone for:")
    view.pane.save_prompt()
    d = view.pane.dialog
    assert d.folder.path() == str(tmp_path / "Prompts")
    d.save()
    assert "needs a name" in words(d)
    d.name.setText("Tone")
    d.text.moveCursor(d.text.textCursor().MoveOperation.End)
    press(d, "{course}")
    d.save()
    got, = lib.saved(tmp_path / "Prompts")
    assert (got.name, got.text, got.category) == ("Tone", "Check the tone for:{course}", "rubric")
    assert window.session.settings.prompt_folder == str(tmp_path / "Prompts")
    view.pane.save_prompt()
    d = view.pane.dialog
    assert d.folder is None
    d.name.setText("tone")
    d.save()
    assert "already" in words(d) and d.save_btn.text() == "Replace"
    d.name.setText("tone 2")
    assert d.save_btn.text() == "Save"
    d.name.setText("tone")
    d.save(), d.save()
    assert len(lib.saved(tmp_path / "Prompts")) == 1 and d.path is not None


def test_the_menu_lists_them_and_says_which_cant_be_used(view, prompts, monkeypatch):  # noqa: F811
    from painter.gui.chat_prompts import prompt_menu
    (prompts / "new.md").write_text("---\nformat: painter.prompt/9\n---\nx")
    menu = prompt_menu(view.pane, view.pane._prompts())
    assert actions(menu)[:2] == ["new (can't be used)", "Draft a rubric"]
    assert not menu.actions()[0].isEnabled() and "newer" in menu.actions()[0].toolTip()
    assert "Open the prompt folder" in actions(menu)
    view.session.settings.prompt_folder = str(prompts / "gone")
    view.pane._prompts(say=True)
    assert "can't be listed" in words(view.pane)


def test_a_prompt_added_to_the_folder_is_offered_when_you_come_back(window, view,  # noqa: F811
                                                                    prompts):
    lib.save(prompts, Prompt("Fresh one", "Hi"))
    window.go("rubrics_library")
    window.go("ask_model")
    press(view.pane, "Fresh one")
    assert view.pane.box.toPlainText() == "Hi"


# ---- groups --------------------------------------------------------------------------------
def talk(v, title, sent=100, group=None, pinned=False):
    c = cv.start(title=title, group=group or {}, pinned=pinned)
    x = cv.Exchange(cv.new_id(), cv.now(), "Hi")
    x.answers = [cv.Answer(cv.now(), shown="M", text="Yes",
                           usage=__import__("painter.llm.model", fromlist=["x"]).Usage(sent, 10))]
    c.exchanges = [x]
    v.session.chats.save(c)
    return c


def heads(v) -> list[str]:
    return [t.split("\n")[0] for i, t in enumerate(listed(v)) if not v.chats.item(i).isHidden()]


def test_groups_have_headings_with_their_tokens_and_fold(view):  # noqa: F811
    p2 = ap.new_group("Project 2", {})
    talk(view, "Draft", 1000, p2), talk(view, "Alone"), talk(view, "Kept", 200, p2, pinned=True)
    view.refresh()
    assert heads(view) == ["▾ Pinned", "Kept", "▾ Project 2  1,220", "Draft",
                           "▾ Not in a group", "Alone"]
    view._clicked(view.chats.item(2))
    assert heads(view) == ["▾ Pinned", "Kept", "▸ Project 2  1,220", "▾ Not in a group", "Alone"]
    view.search.setText("draft")
    assert heads(view) == ["▸ Project 2  1,220", "Draft"]    # a search finds folded ones
    view.search.setText("project")
    assert "Kept" in heads(view) and "Alone" not in heads(view)
    view.search.clear()
    view.pinned_btn.click()
    assert heads(view) == ["▾ Pinned", "Kept"]


def test_putting_the_open_one_in_a_group_and_taking_it_out(view, service, qtbot):  # noqa: F811
    use(view, "yes")
    assert not view.group_line.isVisible()
    say(view, qtbot, "Hello")
    line = view.group_line
    line.ask_name = lambda parent, title, name: "Mine"
    line.new()
    assert view.pane.conv.group == {"name": "Mine"} and "Group: Mine ▾" == line.btn.text()
    say(view, qtbot, "More")                                 # saving doesn't undo it
    assert view.session.chats.load(view.pane.conv.id).group == {"name": "Mine"}
    assert actions(line.choices()) == ["Mine", "New group…", "Take it out of the group"]
    line.chosen.emit({})
    assert view.pane.conv.group == {} and heads(view) == ["Hello"]


def test_an_assignments_group_is_suggested_and_then_shared(online, service, qtbot):  # noqa: F811
    v = online
    use(v, "no")
    press(v.pane, "Draft a rubric")
    pick(v, qtbot)
    assert v.group_line.join.text() == "Add to “DATE Scenario”"
    v.group_line.join.click()
    assert v.pane.conv.group["assignment_id"] == 7001 and not v.group_line.join.isVisible()
    v.group_line.ask_name = lambda parent, title, name: "Essay"
    v.rename_group("DATE Scenario")
    assert v.pane.conv.group["name"] == "Essay" and v.pane.conv.group["assignment_id"] == 7001
    v.new()
    press(v.pane, "Draft a rubric")
    pick(v, qtbot)
    assert v.group_line.join.text() == "Add to “Essay”"      # known by the assignment


def test_ungrouping_and_joining_by_renaming(view):  # noqa: F811
    a, b = ap.new_group("A", {}), ap.new_group("B", {})
    talk(view, "One", group=a), talk(view, "Two", group=b)
    view.refresh()
    view.group_line.ask_name = lambda parent, title, name: "B"
    view.rename_group("A")
    assert set(ap.groups(view.rows)) == {"B"}
    view.ungroup("B")
    assert sorted(heads(view)) == ["One", "Two"]


# ---- changing a message ----------------------------------------------------------------------
def test_a_message_is_changed_where_it_stands_and_the_old_version_can_be_read(  # noqa: F811
        view, service, qtbot):
    use(view, "yes")
    for text in ("First", "Second", "Third"):
        say(view, qtbot, text)
    x = view.pane.conv.exchanges[1]
    view.pane.cards[x.id].edit.click()
    card = view.pane.cards[x.id]
    assert card.editor.toPlainText() == "Second" and "The message after it stays" in words(card)
    card.editor.setPlainText("Second, better")
    press(card, "Send again")
    done(view, qtbot)
    sent = [t["content"] for t in service.got[-1]["body"]["messages"] if t["role"] == "user"]
    assert sent == ["First", "Second, better"]
    assert [x.text for x in view.pane.conv.exchanges] == ["First", "Second, better"]
    assert len(replies(view)) == 2 and view.pane.box.toPlainText() == ""
    press(view.pane, "1 earlier version")
    d = view.pane.dialog
    assert "Third" in d.text.toPlainText()
    d.back_btn.click()
    assert [x.text for x in view.pane.conv.exchanges] == ["First", "Second", "Third"]
    again = view.session.chats.load(view.pane.conv.id)
    assert again == view.pane.conv and len(again.versions) == 1
    say(view, qtbot, "Fourth")
    assert all(c.edit.isEnabled() for c in view.pane.cards.values())


def test_cancelling_changes_nothing_and_one_is_changed_at_a_time(view, service, qtbot):  # noqa: F811
    use(view, "yes")
    say(view, qtbot, "First"), say(view, qtbot, "Second")
    a, b = view.pane.conv.exchanges
    view.pane.cards[a.id].edit.click()
    view.pane.cards[b.id].edit.click()
    assert not hasattr(view.pane.cards[a.id], "editor")
    press(view.pane.cards[b.id], "Cancel")
    assert view.pane.conv.versions == [] and "Second" in words(view.pane)


def test_a_change_that_cant_be_sent_leaves_it_as_it_was(view, service, qtbot):  # noqa: F811
    use(view, "yes")
    say(view, qtbot, "First"), say(view, qtbot, "Second")
    before = json.dumps([x.text for x in view.pane.conv.exchanges])
    a = view.pane.conv.exchanges[0]
    view.pane.edit(a)
    view.pane.choose(None)
    view.pane.cards[a.id].editor.setPlainText("First, changed")
    view.pane.resend(a, "First, changed")
    c = view.pane.conv
    assert "Not sent" in words(view.pane) and c.versions == [] and c.replaced == []
    assert json.dumps([x.text for x in c.exchanges]) == before
    assert view.pane.cards[a.id].editor.toPlainText() == "First, changed"     # still there


def test_a_model_that_had_an_earlier_version_is_still_named(view, service, qtbot):  # noqa: F811
    use(view, "no")
    say(view, qtbot, "About a student")
    x, = view.pane.conv.exchanges
    use(view, "yes")
    view.pane.resend(x, "Nothing personal")
    done(view, qtbot)
    view.student_btn.click()
    assert "Other one already received" in words(view.pane)


def test_settings_have_the_prompt_folder(window, tmp_path):
    p = window.views["connect"].prompt_prefs
    window.session.settings.quiz_library = str(tmp_path / "Quizzes")
    p.load()
    assert not p.suggest.isHidden()
    p.suggest.click()
    assert window.session.settings.prompt_folder == str(tmp_path / "Prompts")
    assert (tmp_path / "Prompts").is_dir() and isinstance(p.where.title, QLabel)
