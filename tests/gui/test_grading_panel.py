"""Model assistance beside the Grade screen: wording for a note that posts, keeps its
record and survives a rebuild; what each conversation gets; and only confirmed students
offered for deletion."""
from __future__ import annotations

import json
from dataclasses import replace
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QCheckBox  # noqa: E402

import fake_model_service  # noqa: E402
from conftest import connect_window  # noqa: E402
from painter.gui.chat_groups import Heading  # noqa: E402
from painter.gui.chat_sources import (  # noqa: E402
    ClassListPicker, DownloadPicker, FilesPicker, GradeFilePicker, course_menu,
)
from painter.gui.reply_cards import GradesCard  # noqa: E402
from painter.gui.views.ask_model import HEADING  # noqa: E402
from painter.services import ai_categories as cats  # noqa: E402
from painter.services import ai_chat as chat  # noqa: E402
from painter.services import ai_grading as ag  # noqa: E402
from painter.services import model_connections as mc  # noqa: E402
from painter.services.grade_files import parse_grade_file  # noqa: E402
from painter.services.grading_groups import create_group  # noqa: E402
from painter.services.grading_session import comment_for, is_done  # noqa: E402
from test_ask_model import press, service, view, words  # noqa: E402,F401
from test_grade_screen import rubrics, setup, start  # noqa: E402,F401

ROE, ANA = "id:502", "id:503"


@pytest.fixture
def g(window, view, setup):  # noqa: F811
    """Grading Roe, with the panel open and an approved model chosen."""
    window.resize(1366, 860)
    st = window.session.settings
    here = mc.connections(st)[0]
    mc.put(st, replace(here, models=tuple(replace(m, window=50_000) for m in here.models)))
    window._nav("grade_setup")
    out = start(window, setup)
    out.quick.setText("C1")
    out.apply_quick()
    out.note.setPlainText("edge cases missed")
    window.assist_btn.click()
    window.panel.pane.choose(chat.pick(window.session.settings, "c1", "yes"))
    return out


@pytest.fixture
def ask(g, window, qtbot, monkeypatch):
    def send(reply, text="Word it better"):
        monkeypatch.setattr(fake_model_service, "WORDS", [reply])
        window.panel.pane.choose(chat.pick(window.session.settings, "c1", "yes"))
        window.panel.pane.box.setPlainText(text)
        qtbot.mouseClick(window.panel.pane.send_btn, Qt.LeftButton)
        qtbot.waitUntil(lambda: window.panel.pane.job is None, timeout=8000)
    return send


def sent(service) -> str:  # noqa: F811
    return json.dumps(service.got[-1]["body"], ensure_ascii=False)


def press_tab(window, text):
    press(window.panel.tabs, text)


def edited(g, **words_) -> str:
    text = ag.done_text(g.s)
    for was, now in words_.items():
        text = text.replace(was.replace("_", " "), now)
    return f"Here it is:\n\n```text\n{text}```\n"


def both_done(g):
    g.done_next()
    g.quick.setText("C1")
    g.apply_quick()
    g.note.setPlainText("names unclear")
    g.done_next()
    assert all(is_done(g.s, k) for k in g.s.keys)


# ---- whose, and what it gets ------------------------------------------------------------
def test_it_opens_marked_on_this_student_and_makes_nothing_until_a_message(window, g, ask,
                                                                          service):  # noqa: F811
    p = window.panel
    assert p.pane.conv.student_info and "Contains student information" in p.student_btn.text()
    assert p.pane.conv.category == cats.NOTE and not window.session.chats.list()
    p.pane.catch_up()
    g.step(1)
    p.pane.catch_up()
    assert not window.session.chats.list()                 # opened, not spoken to
    g.step(-1)
    ask("Your tests miss edge cases.")
    kept, = window.session.chats.list()
    assert kept.name == "Roe, Rick" and kept.whose["students"] == [ROE]
    assert kept.group["name"] == "DATE Scenario"
    body = sent(service)
    assert "edge cases missed" in body and "C1" in body and "De La Cruz" not in body
    assert "given" not in body or "[STUDENT]" not in body


def test_the_conversation_changes_with_the_student_and_comes_back(window, g, ask):
    ask("One")
    mine = window.panel.pane.conv.id
    g.step(1)
    assert window.panel.pane.conv.id != mine and not window.panel.pane.conv.exchanges
    g.step(-1)
    assert window.panel.pane.conv.id == mine


def test_an_unapproved_model_cant_be_sent_a_students_grading(window, g):
    p = window.panel.pane
    p.choose(chat.pick(window.session.settings, "c1", "no"))
    p.box.setPlainText("Hi")
    assert not p.send_btn.isEnabled() and p.why.text()


def test_a_section_conversation_follows_who_is_open(window, g, ask, service):  # noqa: F811
    press_tab(window, "Section")
    pane = window.panel.pane
    assert pane.conv.category == cats.GENERAL
    ask("Fine")
    first = pane.conv.id
    g.step(1)
    assert pane.conv.id == first
    ask("Fine too", "And this one?")
    last = json.loads(sent(service))["messages"][-1]
    assert "De La Cruz, Ana" in json.dumps(last)
    assert [x.subject for x in pane.conv.exchanges] == [f"student:{ROE}", f"student:{ANA}"]
    assert window.session.chats.list()[0].name == "Section A2-8"


def test_another_student_turns_the_mark_on_again(window, g, ask):
    press_tab(window, "Section")
    ask("Fine")
    pane = window.panel.pane
    window.panel.student_btn.click()
    assert not pane.conv.student_info
    g.step(1)
    pane.catch_up()
    assert pane.conv.student_info and "another student" in window.panel.student_why.text()


def test_sharing_across_sections_is_remembered_for_the_assignment(window, g, ask):
    press_tab(window, "Section")
    ask("Fine")
    one = window.panel.pane.conv.id
    window.panel.option.click()
    assert window.session.settings.shared_chats == ["100:7001"]
    assert window.panel.pane.conv.id != one and window.panel.option.isChecked()
    ask("Fine")
    c = window.session.chats.load(window.panel.pane.conv.id)
    assert c.title == "All sections" and c.whose["sections"] == [12]
    window.panel.option.click()
    assert window.panel.pane.conv.id == one


def test_everyone_done_is_offered_and_then_kept_up_to_date(window, g, ask, service):  # noqa: F811
    press_tab(window, "Section")
    window.panel.fold.setChecked(True)
    assert "Everyone done" not in words(window.panel.side)
    g.done_next()
    assert "Everyone done so far (1)" in words(window.panel.side)
    ask("Fine")
    assert "[STUDENT]" not in sent(service)                # offered isn't sent
    window.panel.fold.setChecked(True)
    press(window.panel.side, "Add their grades and comments")
    g.quick.setText("C1")
    g.apply_quick()
    g.done_next()
    ask("Fine")
    last = json.loads(sent(service))["messages"][-1]
    assert json.dumps(last).count("[STUDENT]") == 2


# ---- the note --------------------------------------------------------------------------------
def test_wording_goes_beside_the_note_and_in_only_when_used(window, g, ask, qtbot):
    ask("Your tests miss **edge cases**.")
    card, = g.cards
    assert "edge cases missed" in words(card) and "Your tests miss edge cases." in words(card)
    qtbot.wait(50)
    assert not card.yes.visibleRegion().isEmpty()          # brought into sight, page and pane
    assert g.note.toPlainText() == "edge cases missed"
    press(card, "Use this wording")
    assert g.s.state(ROE).note == g.note.toPlainText() == "Your tests miss edge cases."
    assert not g.cards
    g.note.undo()                                          # as if it had been typed
    assert g.s.state(ROE).note == "edge cases missed"
    g.note.redo()
    press(g.wording, "Put mine back")
    assert g.s.state(ROE).note == g.note.toPlainText() == "edge cases missed"


def test_it_can_be_edited_or_left(window, g, ask):
    ask("Longer words.")
    press(g.cards[0], "Edit it")
    g.cards[0].editor.setPlainText("Shorter.")
    window.panel._catch_up()                               # nothing draws it again meanwhile
    press(g.cards[0], "Use this wording")
    assert g.s.state(ROE).note == "Shorter."
    ask("Other words.")
    press(g.cards[0], "Keep mine")
    assert g.s.state(ROE).note == "Shorter." and not g.cards
    press(window.panel.pane, "Put it beside the note")
    assert g.cards


def test_a_wording_that_was_cut_off_is_whole_after_continue(window, g, ask, monkeypatch, qtbot):
    ask("Your tests miss ")
    pane = window.panel.pane
    monkeypatch.setattr(fake_model_service, "WORDS", ["edge cases."])
    pane.go_on()
    qtbot.waitUntil(lambda: pane.job is None, timeout=8000)
    assert g.cards[0].wording() == "Your tests miss edge cases."


def test_a_general_answer_isnt_taken_for_a_note(window, g, ask):
    window.panel.pane.set_category(cats.GENERAL)
    ask("The rubric takes off five points.")
    assert not g.cards


def test_wording_for_someone_else_waits_for_them(window, g, ask, qtbot):
    press_tab(window, "Section")
    window.panel.pane.set_category(cats.NOTE)
    ask("For Roe.")
    x = window.panel.pane.conv.exchanges[-1]
    press(g.cards[0], "Keep mine")
    g.step(1)
    g.suggest_note(x, "For Roe.")
    assert not g.cards and "Roe, Rick" in g.banner.title.text()
    assert "New wording" in g.list.item(0).text()
    press(g.banner, "Go to it")
    assert g.key == ROE and "For Roe." in words(g.cards[0])


def test_a_group_has_the_group_comment_and_each_members_own(window, g, ask):
    create_group(g.s, [ROE, ANA])
    g.refresh_list()
    g.show_student()
    assert "This group" in words_of_tabs(window)
    ask("Well done, both.")
    assert "For the group comment" in words(g.cards[0])
    g.set_scope("individual")
    assert "For Roe, Rick only" in words(g.cards[0])
    press(g.cards[0], "Use this wording")
    assert g.s.state(ROE).own_note == "Well done, both."
    assert g.s.group_of(ROE).note == "edge cases missed" or g.s.group_of(ROE).note == ""


def words_of_tabs(window) -> str:
    from PySide6.QtWidgets import QPushButton
    return " ".join(b.text() for b in window.panel.tabs.findChildren(QPushButton))


# ---- a grade file ---------------------------------------------------------------------------
def test_a_returned_grade_file_is_gone_through_student_by_student(window, g, ask):
    both_done(g)
    grades = {k: comment_for(g.s, k).splitlines()[0] for k in g.s.keys}
    g.go_to(ROE)
    press_tab(window, "Section")
    window.panel.pane.set_category(cats.GRADES)
    ask(edited(g, edge_cases_missed="Your tests miss edge cases.",
               names_unclear="Some names are unclear."))
    assert window.panel.pane.findChildren(GradesCard)
    assert "New wording for 2 notes" in g.reworded.title.text() and g.key == ROE
    assert g.s.state(ROE).note == "edge cases missed"
    press(g.cards[0], "Use this wording")
    assert g.key == ANA and "Some names are unclear." in words(g.cards[0])     # straight on
    press(g.cards[0], "Keep mine")
    assert g.s.state(ROE).note == "Your tests miss edge cases."
    assert g.s.state(ANA).note == "names unclear"
    assert "Nothing left to decide" in g.reworded.title.text()
    assert {k: comment_for(g.s, k).splitlines()[0] for k in g.s.keys} == grades
    press(g.reworded, "Close")
    assert not g.reworded.isVisible()


def test_all_of_it_can_be_used_and_put_back(window, g, ask):
    both_done(g)
    g.compare(edited(g, edge_cases_missed="A", names_unclear="B").split("```")[1][5:])
    press(g.reworded, "Use all")
    assert (g.s.state(ROE).note, g.s.state(ANA).note) == ("A", "B")
    press(g.reworded, "Put all mine back")
    assert (g.s.state(ROE).note, g.s.state(ANA).note) == ("edge cases missed", "names unclear")


def test_a_changed_grade_is_shown_and_cant_be_used(window, g):
    both_done(g)
    text = ag.done_text(g.s)
    line = next(x for x in text.splitlines() if x.startswith("grade="))
    g.compare(text.replace(line, "grade=100", 1))
    card, = g.cards
    assert "It has a grade of 100" in words(card) and card.yes.isHidden()
    press(card, "OK")
    assert not g.cards


def test_from_ask_a_model_it_opens_the_grading_it_is_about(window, g, view, qtbot):  # noqa: F811
    both_done(g)
    g.save_now()
    text = ag.done_text(g.s).replace("names unclear", "Clearer names, please.")
    window.go("ask_model")
    view.pane._compare(text)
    qtbot.waitUntil(lambda: window.current is g, timeout=3000)
    assert g.key == ANA and "Clearer names, please." in words(g.cards[0])
    window.go("ask_model")
    view.pane._compare("[STUDENT]\nid=5\n")
    assert "can't tell which grading" in view.pane.banner.title.text()


# ---- room -------------------------------------------------------------------------------------
def test_the_drop_down_stands_in_for_the_list_only_when_needed(window, g, qtbot):
    qtbot.waitUntil(lambda: g.compact, timeout=2000)
    assert not g.list.isVisible() and not g.files.isVisible() and g.codes.isVisible()
    assert g.area.widget().minimumSizeHint().width() <= g.width()
    both_done(g)                                           # the summary has figures now
    for width in (1366, 1240):
        window.resize(width, 860)
        qtbot.wait(50)
        assert g.area.horizontalScrollBar().maximum() == 0 and g.summary_here is False
    g.strip.toggle_btn.click()                             # shown for now, not for good
    assert g.summary_here
    g.go_to(ROE)
    g.who_box.setCurrentIndex(1)
    g.who_box.activated.emit(1)
    assert g.key == ANA
    window.assist_btn.click()
    assert not g.compact and g.list.isVisible() and g.files.isVisible()
    window.assist_btn.click()
    window.resize(1920, 1000)
    qtbot.waitUntil(lambda: not g.compact, timeout=2000)
    assert g.list.isVisible()


# ---- from the course -------------------------------------------------------------------------
def test_grade_files_the_class_list_and_submissions_can_be_added(window, g, view, qtbot,  # noqa: F811
                                                                 tmp_path):
    window.assist_btn.click()
    connect_window(window, qtbot)
    window.views["home"].list.setCurrentRow(0)
    root = tmp_path / "subs"
    for who in ("Roe-Rick_502", "Poe-Ed_504"):
        d = root / "Lab-1_7001" / who
        d.mkdir(parents=True)
        (d / "report.txt").write_text(f"work of {who}")
    st, course = window.session.settings, window.session.course
    st.submission_roots[str(course.id)] = str(root)
    window.go("ask_model")
    view.new()
    pane = view.pane
    assert [a.isEnabled() for a in course_menu(pane).actions()] == [True] * 3
    d = GradeFilePicker(pane)
    d.list.setCurrentRow(0)
    d.choose()
    assert pane.conv.student_info and "[STUDENT]" in pane.conv.files[0].text
    d = ClassListPicker(pane)
    qtbot.waitUntil(lambda: d.list.count() > 1, timeout=5000)
    d.list.setCurrentRow(0)
    d.choose()
    assert pane.conv.files[-1].text.startswith("Student Full Name,Student Canvas ID")
    d = DownloadPicker(pane)
    d.list.setCurrentRow(0)
    d.choose()
    picker = pane.dialog
    assert isinstance(picker, FilesPicker) and not picker.yes.isEnabled()
    picker.search.setText("roe")
    picker.tick_shown()
    picker.choose()
    assert pane.conv.files[-1].name == "Roe, Rick - report.txt"
    assert pane.conv.files[-1].text == "work of Roe-Rick_502" and pane.conv.files[-1].student_info


def test_a_students_submission_is_offered_and_not_added(window, g, ask, tmp_path, service):  # noqa: F811
    d = tmp_path / "s" / "Lab_7001" / "Roe-Rick_502"
    d.mkdir(parents=True)
    (d / "report.txt").write_text("the essay itself")
    g.files.set_root(tmp_path / "s", 7001)
    g.show_student()
    window.panel.fold.setChecked(True)
    assert "What they submitted (1 file)" in words(window.panel.side)
    ask("Fine")
    assert "the essay itself" not in sent(service)
    window.panel.fold.setChecked(True)
    press(window.panel.side, "Add it")
    ask("Fine")
    assert "the essay itself" in sent(service)


# ---- the list in Ask a model ---------------------------------------------------------------------
def test_students_conversations_are_folded_together_in_the_assignments_group(window, g, ask,
                                                                             view):  # noqa: F811
    ask("One")
    g.step(1)
    ask("Two")
    press_tab(window, "Section")
    ask("Three")
    window.assist_btn.click()
    window.go("ask_model")

    def shown():
        return [view.chats.item(i).text().split("\n")[0].strip()
                for i in range(view.chats.count()) if not view.chats.item(i).isHidden()]
    assert "Section A2-8" in shown() and "Roe, Rick" not in shown()
    head = next(view.chats.item(i) for i in range(view.chats.count())
                if isinstance(view.chats.item(i).data(HEADING), Heading)
                and view.chats.item(i).data(HEADING).under)
    assert "Students (2)" in head.text()
    view._clicked(head)
    assert "Roe, Rick" in shown()
    head = next(view.chats.item(i) for i in range(view.chats.count())
                if view.chats.item(i).data(HEADING))
    view._clicked(head)
    assert "Roe, Rick" not in shown() and "Section A2-8" not in shown()


# ---- done when -----------------------------------------------------------------------------------
def test_accepted_wording_posts_and_only_confirmed_students_are_offered(window, g, ask, qtbot,
                                                                        setup):  # noqa: F811
    ask("Your tests miss edge cases.")
    press(g.cards[0], "Use this wording")
    g.done_next()
    ask("Good names.")
    press(g.cards[0], "Use this wording")
    g.quick.setText("C1")
    g.apply_quick()
    g.done_next()
    press_tab(window, "Section")
    ask("Fine")
    g.export()
    window.assist_btn.click()
    connect_window(window, qtbot)
    window.views["home"].list.setCurrentRow(0)
    window.go("grade_session")
    g.post()
    window.views["grades_pick"].check()
    with qtbot.waitSignal(window.runner.finished, timeout=5000):
        window.views["grades_preview"].check()
    review = window.views["grades_review"]
    review.confirm = lambda *a: True
    with qtbot.waitSignal(window.grade_jobs.done, timeout=5000):
        review.post()
    result = window.views["grades_result"]
    qtbot.waitUntil(lambda: result.job is not None and not result.job.pending, timeout=5000)
    result.show_job(result.job)
    assert "Your tests miss edge cases." in result.job.records[0].path.read_text(encoding="utf-8")
    assert "Your tests miss edge cases." in parse_grade_file(setup[1]).students[0].comments

    # one of them not confirmed: only the other is offered, and the section isn't ticked
    res, card = result.job.result, result.chats
    good = [dict(r) for r in res.rows]
    res.rows[0] = {**res.rows[0], "problems": "score is None"}
    result.show_result(res)
    texts = [(b.text(), b.isChecked()) for b in card.findChildren(QCheckBox)
             if b.isVisibleTo(card)]
    assert texts[0] == ("1 conversation about students whose grades are confirmed", True)
    assert "not everyone" in texts[1][0] and not texts[1][1]
    res.rows[:] = good
    result.show_result(res)
    assert "2 conversations" in card.boxes[0][0].text() and card.boxes[1][0].isChecked()
    press(card, "Add to the list")
    assert all(s.to_delete for s in window.session.chats.list())
    assert "3 conversations added" in words(card)
    press(card, "Open the deletion list")
    assert window.current is window.views["ask_model"]


def test_not_now_changes_nothing_and_isnt_asked_again(window, g, ask):
    ask("Fine")
    card = window.views["grades_result"].chats
    job = SimpleNamespace(number=1, plans=None, files=[str(g.s.grade_file)])
    res = SimpleNamespace(rows=[{"assignment_id": 7001, "user_id": 502, "grade_sent": "9",
                                 "problems": ""}])
    card.show_for(job, res)
    assert not card.isHidden()
    press_hidden(card, "Not now")
    assert card.isHidden() and not window.session.chats.list()[0].to_delete
    card.show_for(job, res)
    assert card.isHidden()


def press_hidden(w, text):
    from PySide6.QtWidgets import QPushButton
    next(b for b in w.findChildren(QPushButton) if b.text() == text).click()
