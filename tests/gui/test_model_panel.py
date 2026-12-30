"""Model assistance beside the rubric editor: a change asked for in the panel is
accepted in part, undone, and leaves existing code numbers alone."""
from __future__ import annotations

import copy

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtWidgets import QCheckBox  # noqa: E402

import fake_model_service  # noqa: E402
from painter.gui.reply_cards import RubricCard  # noqa: E402
from painter.rubric.edit import EditResult  # noqa: E402
from painter.rubric.load import load_rubric, rubric_to_data  # noqa: E402
from painter.services import ai_chat as chat  # noqa: E402
from painter.storage.rubriclib import RubricLibrary, read_doc  # noqa: E402
from test_ai_replies import fenced  # noqa: E402
from test_ask_model import press, service, view, words  # noqa: E402,F401
from test_rubric_compare import cat, cats, code, doc, names  # noqa: E402
from test_rubric_drafting import cards  # noqa: E402
from test_rubric_editor import Answers  # noqa: E402

MINE = doc(cat("A", "Planning", 40, code("A1", "Plan missing", 15),
               code("A2", "Step missing from the plan", 2)),
           cat("B", "Code", 60, code("B1", "Program does not run", 20),
               code("B2", "Requirement not met", 5), code("B3", "Unclear names", 1)))


def suggested() -> dict:
    """Numbered again after leaving B1 out, one code reworded, one code new."""
    d = copy.deepcopy(MINE)
    d["categories"][0]["codes"][0]["name"] = "No plan at all"
    d["categories"][1]["codes"] = [code("B1", "Requirement not met", 8),
                                   code("B2", "Unclear names", 1), code("B3", "No comments", 3)]
    return d


@pytest.fixture
def ed(window, view, tmp_path):  # noqa: F811
    """The editor on a rubric, with the panel open and a model chosen."""
    folder = tmp_path / "Rubrics"
    folder.mkdir()
    window.session.settings.rubric_library = str(folder)
    window.resize(1366, 860)
    path = RubricLibrary(folder).create(MINE)
    window.go("rubrics_library")
    window.go("rubric_editor", path=path)
    e = window.views["rubric_editor"]
    e.ask = Answers(unsaved="discard")
    window.assist_btn.click()
    window.panel.pane.choose(chat.pick(window.session.settings, "c1", "no"))
    return e


@pytest.fixture
def ask(ed, window, qtbot, monkeypatch):
    def send(reply, text="Change it"):
        monkeypatch.setattr(fake_model_service, "WORDS",
                            [reply if isinstance(reply, str) else fenced(reply)])
        window.panel.pane.box.setPlainText(text)
        qtbot.mouseClick(window.panel.pane.send_btn, Qt.LeftButton)
        qtbot.waitUntil(lambda: window.panel.pane.job is None, timeout=8000)
    return send


def said(e, where) -> str:
    row = e.outline.items[where]
    return "" if row.says.isHidden() else row.says.text()


def marked(e) -> dict:
    return {w[-1]: said(e, w) for w in e.outline.items if said(e, w)}


def sent(service) -> str:  # noqa: F811
    return str(service.got[-1]["body"])


# ---- where it is --------------------------------------------------------------------------
def test_the_button_shows_only_where_the_panel_can_help(window, ed):
    assert window.assist_btn.isVisible() and window.panel.isVisible()
    window.go("rubrics_library")
    assert not window.assist_btn.isVisible() and not window.panel.isVisible()
    window.go("rubric_editor", path=RubricLibrary(ed.folder).rubrics()[0].path)
    assert window.panel.isVisible()                          # still open where it helps


def test_the_task_pane_folds_only_while_the_panel_needs_the_room(window, ed):
    assert window.folded and not window.session.settings.sidebar_collapsed
    window.toggle_sidebar()                                  # the user wants the names
    assert not window.folded and not window.session.settings.sidebar_collapsed
    window.assist_btn.click()
    assert not window.panel.isVisible() and not window.folded
    window.assist_btn.click()
    assert window.folded
    window.resize(1700, 860)
    assert not window.folded


def test_the_form_goes_under_the_outline_when_there_isnt_room(window, ed, qtbot):
    window.resize(1240, 860)
    qtbot.waitUntil(lambda: ed.stacked, timeout=2000)
    assert ed.split.width() <= ed.area.viewport().width()
    window.assist_btn.click()
    qtbot.waitUntil(lambda: not ed.stacked, timeout=2000)


def test_every_row_fits_with_its_buttons_beside_the_panel(ed, ask, qtbot):
    d = copy.deepcopy(MINE)
    b3 = d["categories"][1]["codes"].pop()
    d["categories"].append(cat("C", "Style", 10, {**b3, "code": "C1"}))
    ask(d)
    qtbot.wait(50)
    assert said(ed, ("code", "B3")) == "Moves to new"
    assert ed.outline.horizontalScrollBar().maximum() == 0


# ---- done when ------------------------------------------------------------------------------
def test_accept_some_undo_and_numbers_stay(window, ed, ask):
    ask(suggested())
    assert marked(ed) == {"A1": "Changed", "B1": "Removed", "B2": "Changed", "B4": "New"}
    assert "suggests 4 changes" in words(ed.suggested) and names(ed.doc) == names(MINE)
    assert not ed.dirty
    ed.outline.items[("code", "B4")].yes.click()
    ed.outline.items[("code", "A1")].no.click()
    assert names(ed.doc) == {**names(MINE), "B4": "No comments"}
    assert marked(ed) == {"B1": "Removed", "B2": "Changed"}
    press(ed.suggested, "Accept all")
    assert names(ed.doc) == {"A1": "Plan missing", "A2": "Step missing from the plan",
                             "B2": "Requirement not met", "B3": "Unclear names",
                             "B4": "No comments"}
    assert cats(ed.doc)["B"]["retired"] == ["B1"] and ed.doc["id"] == MINE["id"]
    ed.undo()
    assert "B1" in names(ed.doc) and marked(ed) == {"B1": "Removed", "B2": "Changed"}
    ed.undo()
    assert ed.doc == MINE and not ed.dirty and "B4" in marked(ed)
    ed.redo()
    assert "B4" in names(ed.doc)
    press(ed.suggested, "Discard")
    assert marked(ed) == {} and ed.suggested.isHidden() and names(ed.doc)["B1"]


def test_a_row_spells_its_changes_out_and_can_be_decided_there(ed, ask):
    ask(suggested())
    ed.select(("code", "B2"))
    assert "Points: -5.00 → -8.00" in words(ed.suggestion)
    ed.select(("code", "B4"))                                # not in the rubric yet
    assert "A new code: No comments" in words(ed.suggestion)
    assert not ed.del_btn.isEnabled() and not ed.dup_btn.isEnabled()
    ed.delete(), ed.duplicate_code(), ed.step(1)             # by keyboard: nothing happens
    assert ed.doc == MINE
    press(ed.suggestion, "Accept")
    assert ed.selected == ("code", "A1") and ed.suggestion is not None    # on to the next
    ed.select(("code", "B4"))                                # in the rubric now
    assert ed.del_btn.isEnabled() and ed.suggestion is None


def long_one() -> tuple[dict, dict]:
    """A rubric longer than the outline, and a version with four changes in each part."""
    mine = doc(*[cat(c, f"Part {c}", 20, *[code(f"{c}{i}", f"Problem {c}{'x' * i}", 1)
                                           for i in range(1, 11)]) for c in "ABCDE"])
    theirs = copy.deepcopy(mine)
    for z in theirs["categories"]:
        z["codes"][3]["deduction"]["points"] = 2
        z["codes"][7]["name"] += " reworded"
        z["codes"].append(code(z["id"] + "40", "Brand new " + z["id"], 3))
        del z["codes"][5]
    return mine, theirs


@pytest.fixture
def deciding(window, ed, ask, qtbot):
    """The editor with that version marked, and C4 (its first change in C) in view."""
    mine, theirs = long_one()
    ed.apply(EditResult(mine))
    ask(theirs)
    ed.outline.ensureWidgetVisible(ed.outline.items[("code", "C4")], 0, 60)
    qtbot.wait(20)
    return ed


def place(e, where, window) -> int:
    return e.outline.items[where].yes.mapTo(window, QPoint(0, 0)).y()


@pytest.mark.parametrize("which", ["yes", "no"])
def test_a_decision_goes_on_to_the_next_which_comes_under_the_mouse(window, deciding, qtbot,
                                                                    which):
    ed, seen, where = deciding, [], ("code", "C4")
    page = ed.area.verticalScrollBar().value()
    for _ in range(4):
        at = place(ed, where, window)
        qtbot.mouseClick(getattr(ed.outline.items[where], which), Qt.LeftButton)
        qtbot.wait(20)
        where = ed.selected
        seen.append(where[1])
        assert abs(place(ed, where, window) - at) <= 1
    assert seen == ["C6", "C8", "C11", "D4"] and ed.area.verticalScrollBar().value() == page
    assert ed.suggestion is not None                         # and it's spelled out beside


def test_after_the_last_one_come_those_above_and_then_it_stays(deciding, qtbot):
    ed, where, order = deciding, ("code", "E11"), []
    ed.outline.ensureWidgetVisible(ed.outline.items[where], 0, 0)
    while ed.review.left:
        at = ed.outline.verticalScrollBar().value()
        ed.outline.items[where].no.click()
        where = ed.selected
        order.append(where[-1])
    qtbot.wait(20)
    assert order[:2] == ["A4", "A6"] and len(order) == 20
    assert at > 0 and abs(ed.outline.verticalScrollBar().value() - at) < 60


def test_deciding_on_the_card_goes_on_there(deciding):
    ed = deciding
    ed.select(("code", "C4"))
    ed.suggestion.yes.click()
    assert ed.selected == ("code", "C6") and ed.focusWidget() is ed.suggestion.yes
    assert ed.outline.sees(("code", "C6"))


def test_undo_goes_back_to_the_suggestion_it_opens_again(deciding):
    ed = deciding
    ed.outline.items[("code", "C4")].yes.click()
    ed.outline.items[("code", "C6")].yes.click()
    ed.undo()
    assert ed.selected == ("code", "C6") and ed.outline.sees(("code", "C6"))


def test_typing_doesnt_scroll_the_outline(deciding, qtbot):
    ed = deciding                                            # Rubric settings is chosen
    at = ed.outline.verticalScrollBar().value()
    ed._edited("title", "Another title")
    qtbot.wait(20)
    assert at > 0 and ed.outline.verticalScrollBar().value() == at


def test_used_for_grading_codes_dont_move_and_it_says_why(ed, ask):
    ed.usage.choices = ["7001"]
    d = copy.deepcopy(MINE)
    b3 = d["categories"][1]["codes"].pop()
    d["categories"][0]["codes"].append({**b3, "code": "A3"})
    ask(d)
    row = ed.outline.items[("code", "B3")]
    assert said(ed, ("code", "B3")) == "Moves to A" and not row.yes.isEnabled()
    assert "in use" in row.toolTip() and "Nothing left to accept" in words(ed.suggested)


def test_what_you_change_while_it_answers_stays(ed, ask, window, service, qtbot,  # noqa: F811
                                                monkeypatch):
    monkeypatch.setattr(fake_model_service, "WORDS", [fenced(suggested())])
    service.plan = ["slow"] if hasattr(service, "_slow") else []
    window.panel.pane.box.setPlainText("Change it")
    window.panel.pane.send()
    ed.select(("code", "A2"))
    ed._edited("name", "My own words")
    service.go_on.set()
    qtbot.waitUntil(lambda: window.panel.pane.job is None, timeout=8000)
    assert "A2" not in marked(ed)
    ed.accept()
    assert names(ed.doc)["A2"] == "My own words"


def test_a_code_accepted_and_reworded_isnt_suggested_again_but_undone_it_is(ed, ask):
    ask(suggested())
    ed.accept(("code", "B4"))
    ed.select(("code", "B4"))
    ed._edited("name", "Explain each function")
    assert "New" not in marked(ed).values()
    ed.undo(), ed.undo()
    assert marked(ed)["B4"] == "New"


def test_the_same_rubric_back_says_so(ed, ask):
    ask(MINE)
    assert "has everything" in words(ed.suggested) and marked(ed) == {}


# ---- what the model gets ---------------------------------------------------------------------
def test_the_model_gets_the_rubric_as_it_is_when_sending(ed, ask, service):  # noqa: F811
    ask("Fine.")
    text = sent(service)
    assert "This rubric, as it stands.json" in text and "Plan missing" in text
    assert "The rubric to change is in the file" in text
    ed.select(("code", "A1"))
    ed._edited("name", "Typed just now")
    ask("Fine.")
    text = sent(service)
    assert "Typed just now" in text and "Plan missing" not in text
    ed.undo()
    ask("Fine.")
    text = sent(service)
    assert "Plan missing" in text and "Typed just now" not in text


def test_the_rubric_is_listed_once_and_can_be_left_out(ed, ask, window, service):  # noqa: F811
    ask("Fine.")
    ed.select(("code", "A1"))
    ed._edited("name", "Another name")
    window.panel.pane.catch_up()
    window.panel.fold.setChecked(True)
    ticks = [t for t in window.panel.side.findChildren(QCheckBox)
             if "This rubric" in t.text() and t.isVisible()]
    assert len(ticks) == 1
    ticks[0].setChecked(False)
    ask("Fine.")
    last = service.got[-1]["body"]["messages"][-1]["content"]
    assert "Another name" not in sent(service) and "The rubric to change" not in last


# ---- conversations ------------------------------------------------------------------------------
def test_a_conversation_is_kept_from_the_first_message_and_comes_back(ed, ask, window):
    store = window.session.chats
    assert store.list() == []                                # nothing written, nothing kept
    ask(suggested(), "Reword A1")
    first, = store.list()
    assert first.about == "rubric:p2" and not first.student_info
    window.panel.new_btn.click()
    assert window.panel.pane.conv.exchanges == [] and len(store.list()) == 1
    window.go("rubrics_library")
    window.go("rubric_editor", path=ed.path or RubricLibrary(ed.folder).rubrics()[0].path)
    window.panel.open_id(first.id)
    assert "Reword A1" in words(window.panel.pane)


def test_another_rubric_has_its_own_conversations(ed, ask, window):
    ask("Fine.", "About the first")
    other = RubricLibrary(ed.folder).create({**MINE, "id": "other", "title": "Other"})
    window.go("rubrics_library")
    window.go("rubric_editor", path=other)
    assert window.panel.pane.conv.about == "rubric:other"
    assert "About the first" not in words(window.panel.pane)


def test_full_window_carries_on_there_and_each_keeps_its_own(window, view, ed, ask):  # noqa: F811
    ask(suggested(), "From the panel")
    conv = window.panel.pane.conv
    window.panel.full_btn.click()
    assert window.current is view and view.pane.conv is conv and view.pane.isVisible()
    assert "From the panel" in words(view.pane) and not window.panel.isVisible()
    view.new()
    view.pane.box.setPlainText("A draft here")
    path = RubricLibrary(ed.folder).rubrics()[0].path
    window.go("rubric_editor", path=path)
    assert window.panel.pane.conv.id == conv.id
    window.go("ask_model")
    assert view.pane.box.toPlainText() == "A draft here" and view.pane.conv.id != conv.id
    assert view.title_box.text() == "" and window.session.chats.load(conv.id).title == \
        "From the panel"
    settings = window.session.settings
    assert settings.last_models["rubrics"]["any"] == ["c1", "no"] and \
        "ask" not in settings.last_models


def test_from_ask_a_model_the_changes_show_in_the_rubric(window, view, ed, ask):  # noqa: F811
    ask(suggested())
    window.panel.full_btn.click()
    card, = [c for c in view.pane.findChildren(RubricCard) if c.isVisible()]
    press(card, "Show the changes in the rubric")
    assert window.current is ed and window.panel.isVisible() and len(marked(ed)) == 4
    ed.back()
    assert window.current is view


def test_an_answer_coming_moves_with_the_conversation(window, view, ed, service, qtbot,  # noqa: F811
                                                      monkeypatch):
    service.plan = ["slow"]
    window.panel.pane.box.setPlainText("Go on")
    window.panel.pane.send()
    window.panel.full_btn.click()
    assert view.pane.busy_here and view.pane.stop_btn.isVisible()
    service.go_on.set()
    qtbot.waitUntil(lambda: view.pane.job is None, timeout=8000)
    assert view.pane.conv.exchanges[-1].answer.text


def test_the_card_says_which_version_is_shown(window, ed, ask):
    ask(suggested())
    newer = suggested()
    newer["title"] = "Better title"
    ask(newer)
    first, second = cards(window.panel)
    assert "✓ Showing in the outline" in [b.text() for b in second.findChildren(type(ed.save_btn))]
    press(first, "Show in the outline")
    assert "rubric" not in marked(ed) and ("rubric",) in ed.outline.items
    first, second = cards(window.panel)
    assert "Show in the outline" in [b.text() for b in second.findChildren(type(ed.save_btn))]
    press(ed.suggested, "Discard")
    assert "Showing" not in " ".join(
        b.text() for b in window.panel.pane.findChildren(type(ed.save_btn)) if b.isVisible())


def test_marking_it_as_student_information_blocks_an_unapproved_model(window, ed):
    window.panel.student_btn.click()
    pane = window.panel.pane
    assert pane.conv.student_info and pane.model[1].name == "yes"       # the approved one
    assert not pane.conv.exchanges and pane.why_not() in ("", "This is more than the model "
                                                          "can take in.")


def test_the_file_saved_afterwards_is_a_rubric_with_its_own_things(window, ed, ask):
    ask(suggested())
    ed.accept()
    assert ed.save()
    kept = read_doc(ed.path)
    assert kept["id"] == "p2" and load_rubric(kept).ok
    assert rubric_to_data(load_rubric(kept).rubric) == ed.doc
