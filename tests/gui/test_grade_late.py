"""Grading G11 in the window: late penalty suggestions, applied only when the
instructor confirms, with the submission and due times on screen."""
from __future__ import annotations

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from painter.services.grading_session import APPLIED, WAIVED, late_decision  # noqa: E402
from painter.services.lateness import LateFacts  # noqa: E402
from painter.storage.tabular import write_csv  # noqa: E402
from tests.gui.test_grade_screen import rubrics, setup, start  # noqa: E402,F401
from tests.gui.test_submissions_pane import downloads  # noqa: E402,F401

RICK, ANA = "id:502", "id:503"
COLS = ["path", "assignment_id", "user_id", "due_at", "due_source", "submitted_at", "attempt",
        "late", "late_by", "late_policy_status", "seconds_late", "timezone"]


def manifest(root, ana_late=0):
    write_csv(root / "manifest.csv", COLS, [
        {"path": "r", "assignment_id": 7001, "user_id": 502, "due_at": "2026-11-02 23:59",
         "due_source": "section override", "submitted_at": "2026-11-03 23:58", "attempt": 2,
         "late": "True", "late_by": "23h 59m", "seconds_late": 86340,
         "timezone": "America/New_York"},
        {"path": "a", "assignment_id": 7001, "user_id": 503, "due_at": "2026-11-02 23:59",
         "due_source": "everyone", "submitted_at": "2026-11-02 20:00", "attempt": 1,
         "late": str(bool(ana_late)), "seconds_late": ana_late, "timezone": "America/New_York"},
    ])


@pytest.fixture
def late(window, setup, downloads):
    manifest(downloads)
    window.session.settings.late_policies = {
        "100": {"who": "painter", "default": {"kind": "percent", "amount": 10, "unit": "day", "cap": 50}}}
    g = start(window, setup)
    g.go_to(RICK)
    return g


def test_a_late_student_s_card_shows_the_times_and_nothing_is_taken_off(late):
    g = late
    card = g.late_card
    assert card.isVisibleTo(g)
    assert card.values["Submitted"].plain.startswith("2026-11-03 23:58 (America/New_York)")
    assert "section override" in card.values["Due"].plain
    assert card.values["Late by"].plain.startswith("23 h 59 min")
    assert "→ -2.00" in card.values["Policy"].plain                  # 10% of 20, one day
    assert g.s.state(RICK).adjustments == [] and late_decision(g.s.state(RICK)) is None
    assert "late 1 day" not in g.list.item(0).text()                  # under a day: 23 h
    assert "late 23 h" in g.list.item(0).text()
    assert g.late_btn.isVisibleTo(g) and g.late_btn.text() == "Late (1)… 1 to decide"
    g.go_to(ANA)
    assert not card.isVisibleTo(g)                                    # on time: no card


def test_apply_puts_in_one_adjustment_with_the_times(late):
    g = late
    g.late_card.apply_btn.click()
    st = g.s.state(RICK)
    assert late_decision(st) == APPLIED and [a["points"] for a in st.adjustments] == ["-2.00"]
    assert st.adjustments[0]["reason"] == ("Late 23 h 59 min (submitted 2026-11-03 23:58, "
                                           "due 2026-11-02 23:59)")
    assert "Late 23 h 59 min" in g.comment.toPlainText() and ": -2.00" in g.comment.toPlainText()
    assert st.late["basis"]["seconds_late"] == 86340
    assert "penalty applied" in g.list.item(0).text() and g.late_btn.text() == "Late (1)…"


def test_mark_done_asks_first_and_no_penalty_needs_a_reason(late):
    g = late
    g.choose = lambda *a: None                                        # Cancel
    g.done_next()
    assert not g.s.state(RICK).done
    g.choose = lambda *a: "waive"
    g.get_text = lambda *a: "  "                                      # no reason: nothing
    g.done_next()
    assert not g.s.state(RICK).done and late_decision(g.s.state(RICK)) is None
    g.get_text = lambda *a: "Extension by email"
    g.done_next()
    st = g.s.state(RICK)
    assert st.done and late_decision(st) == WAIVED and st.adjustments == []
    assert st.late["reason"] == "Extension by email"


def test_a_different_amount(late):
    g = late
    answers = iter(["3.5", "Late, reduced"])
    g.get_text = lambda *a: next(answers)
    assert g.apply_other(RICK)
    assert [(a["points"], a["reason"]) for a in g.s.state(RICK).adjustments] == [
        ("-3.5", "Late, reduced")]


def test_the_review_table_decides_row_by_row(window, setup, downloads):
    manifest(downloads, ana_late=3 * 86400)
    window.session.settings.late_policies = {
        "100": {"who": "painter", "default": {"kind": "points", "amount": 1, "unit": "day", "cap": None}}}
    g = start(window, setup)
    seen = []

    def run(dlg):
        assert dlg.table.rowCount() == 2
        seen.append([dlg.table.item(r, 4).text() for r in range(2)])
        dlg.table.cellWidget(0, 6).click()                            # Rick: apply
        seen.append([dlg.table.item(r, 5).text() for r in range(2)])
    g.run_review = run
    g.review_late()
    assert seen == [["-1.00", "-3.00"], ["applied -1.00", "to decide"]]
    assert late_decision(g.s.state(ANA)) is None                      # no "apply to all"


def test_policy_for_this_assignment_only(late):
    g = late

    def run(dlg):
        dlg.kinds["points"].setChecked(True)
        dlg.amount.setValue(5)
        dlg.capped.setChecked(False)
        dlg.for_assignment.setChecked(True)
        return True
    g.run_policy_dialog = run
    g.edit_late_policy()
    lp = g.session.settings.late_policies["100"]
    assert lp["assignments"]["7001"]["kind"] == "points" and lp["default"]["kind"] == "percent"
    assert g.late_policy()[1] == "assignment" and g.suggestion(RICK).points == "-5.00"


def test_check_canvas_finds_a_resubmission_and_its_late_policy(late, qtbot, monkeypatch):
    g = late
    g.late_card.apply_btn.click()
    monkeypatch.setattr(g.session, "canvas", object())
    monkeypatch.setattr(g.session, "task_canvas", object)
    newer = LateFacts(502, "2026-11-05 10:00", "2026-11-02 23:59", "Canvas", 3 * 86400,
                      "late", "3", "EST", "canvas", "Canvas, 14 Dec")
    import painter.gui.views.grade_late as gl
    monkeypatch.setattr(gl, "fresh_from_canvas", lambda *a: ({502: newer}, True))
    g.refresh_late_card()                                 # connected now
    assert g.late_card.canvas_btn.isEnabled()
    g.check_canvas()
    qtbot.waitUntil(lambda: not g.late_runner.running, timeout=3000)
    note = g.late_card.note.text()
    assert "Submitted again since you decided" in note
    assert "Canvas's own late policy is on" in note
    assert g.facts_for(RICK).attempt == "3"


def test_a_group_s_penalty_goes_to_each_late_member(window, setup, downloads):
    from painter.services.grading_groups import create_group
    manifest(downloads, ana_late=2 * 86400)
    window.session.settings.late_policies = {
        "100": {"who": "painter", "default": {"kind": "points", "amount": 1, "unit": "day", "cap": None}}}
    g = start(window, setup)
    create_group(g.s, [RICK, ANA])
    g.go_to(RICK)
    g.set_scope("group")
    assert g.apply_late(RICK)
    assert [a["points"] for a in g.s.state(RICK).adjustments] == ["-1.00"]
    assert [a["points"] for a in g.s.state(ANA).adjustments] == ["-2.00"]   # her own lateness


def test_with_no_policy_set_apply_takes_10_percent_per_day_off_the_top(window, setup,
                                                                       downloads):
    from painter.services.grading_session import result_for
    manifest(downloads, ana_late=2 * 86400 + 60)               # into a third day
    g = start(window, setup)                                   # no late policy saved
    assert g.late_policy()[1] == "default"
    g.set_late_who("painter")
    g.go_to(RICK)
    card = g.late_card
    assert "10% per day late (default) → -2.00" in card.values["Policy"].plain   # of 20
    assert card.apply_btn.isVisibleTo(g) and card.apply_btn.text() == "Apply -2.00"
    before = result_for(g.s, RICK).total_c
    card.apply_btn.click()
    st = g.s.state(RICK)
    assert late_decision(st) == APPLIED and [a["points"] for a in st.adjustments] == ["-2.00"]
    assert result_for(g.s, RICK).total_c == max(0, before - 200)
    g.go_to(ANA)
    assert g.suggestion(ANA).points == "-6.00"                 # 3 days × 10% of 20
    g.late_card.apply_btn.click()
    assert [a["points"] for a in g.s.state(ANA).adjustments] == ["-6.00"]
    assert late_decision(g.s.state(RICK)) == APPLIED           # each their own


def test_a_penalty_already_in_the_adjustments_is_never_added_twice(late):
    """A session rebuilt by an earlier version, or a line typed in by hand."""
    g = late
    st = g.s.state(RICK)
    st.adjustments.append({"points": "-2", "reason": "Late (1 day)"})
    g.open_late()
    assert late_decision(st) == APPLIED and g.late_btn.text() == "Late (1)…"
    g.apply_late(RICK)
    assert [a["points"] for a in st.adjustments] == ["-2.00"]
    st.adjustments[:], st.late = [{"points": "-3", "reason": "late, 1 day"}], {}   # typed since
    g.apply_late(RICK)
    assert [a["points"] for a in st.adjustments] == ["-2.00"]


# ---- who takes off late points ---------------------------------------------------------
@pytest.fixture
def unasked(late):
    """The late student open, in a course whose question hasn't been answered."""
    late.session.settings.late_policies["100"].pop("who")
    late.late_question.ask(late)
    return late


def press(banner, text):
    from PySide6.QtWidgets import QPushButton
    next(b for b in banner.findChildren(QPushButton) if b.text() == text
         and not b.isHidden()).click()


def test_the_question_stays_until_it_is_answered(unasked, window):
    g = unasked
    assert g.late_question.title.text() == "Does Canvas take off late points in this course?"
    assert g.late_question.property("kind") == "attention"
    press(g.late_question, "No, I handle it in Painter")
    assert g.late_question.isHidden() and g.suggestion(RICK).points == "-2.00"
    from painter.config import load_settings
    saved = load_settings(window.session.settings_path).late_policies["100"]
    assert saved["who"] == "painter" and saved["default"]["kind"] == "percent"


def test_when_canvas_does_it_painter_suggests_nothing(unasked):
    g = unasked
    press(g.late_question, "Yes, Canvas does")
    assert g.suggestion(RICK) is None and not g.late_card.apply_btn.isVisibleTo(g)
    assert "Canvas takes off late points" in g.late_card.values["Policy"].plain
    assert g.late_btn.text() == "Late (1)…"
    g.choose = lambda *a: pytest.fail("asked about a penalty")
    g.done_next()
    assert g.s.state(RICK).done and g.s.state(RICK).adjustments == []


@pytest.mark.parametrize("answer, applied", [("painter", True), ("canvas", False), (None, False)])
def test_apply_asks_the_question_first(unasked, answer, applied):
    g = unasked
    asked = []
    g.choose = lambda _p, title, *a: asked.append(title) or answer
    g.late_card.apply_btn.click()
    assert asked == ["Who takes off late points?"]
    assert bool(g.s.state(RICK).adjustments) is applied and g.late_who() == (answer or "")


def test_a_penalty_already_applied_is_pointed_out_when_canvas_does_it(late):
    late.late_card.apply_btn.click()
    late.set_late_who("canvas")
    assert "lose them twice" in late.late_card.note.text().replace("would ", "")


@pytest.mark.parametrize("who, on, says", [("painter", True, "both would take points off"),
                                           ("canvas", False, "nobody would")])
def test_canvas_disagreeing_is_said_once(late, who, on, says):
    late.set_late_who(who)
    late._canvas_said(on)
    assert says in late.late_question.text.text()
    press(late.late_question, "Keep it as it is")
    assert late.late_question.isHidden()
    late.open_late()                                     # the next time the course is graded
    late._canvas_said(on)
    assert late.late_question.isHidden()
    late._canvas_said(not on)
    assert late.late_question.isHidden()


def test_canvas_s_own_setting_is_shown_beside_the_question(unasked):
    unasked._canvas_said(True)
    assert "its own late policy is on" in unasked.late_question.text.text()
    unasked._canvas_said(None)                           # no permission: nothing changes
    assert "its own late policy is on" in unasked.late_question.text.text()


def test_the_answer_can_be_changed_in_the_policy(late):
    def run(dlg):
        assert dlg.who() == "painter"
        dlg.whos["canvas"].setChecked(True)
        assert dlg.kinds["percent"].isChecked()          # a choice of its own
        return True
    late.run_policy_dialog = run
    late.edit_late_policy()
    assert late.late_who() == "canvas"
