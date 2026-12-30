"""What was sent against what Canvas holds, for every way of grading, and the
log when a post is cut off."""
import csv
from datetime import datetime

import pytest
import requests

from conftest import BASE
from golden.scenarios import GRADES
from painter.canvas.client import Canvas
from painter.services.grade_check import UNCHECKED, grade_problem, late_note, outcome
from painter.services.grading import plan_grades, post_grade_plans, replan_failed


def sub(grade, score, **kw):
    return {"entered_grade": grade, "grade": grade, "entered_score": score, "score": score, **kw}


@pytest.mark.parametrize("gtype, points, sent, there", [
    ("points", 10, "9", sub("9", 9.0)),
    ("points", 10, "85%", sub("8.5", 8.5)),
    ("points", 7, "33.33%", sub("2.33", 2.33)),              # Canvas rounded
    ("percent", 20, "85%", sub("85%", 17.0)),
    ("percent", 20, "17", sub("85%", 17.0)),                 # a plain number is points
    ("letter_grade", 100, "b+", sub("B+", 89.0)),
    ("letter_grade", 100, "88", sub("B+", 88.0)),
    ("gpa_scale", 4, "3.0", sub("3.0", 3.4)),                # the name of a grade
    ("pass_fail", 5, "pass", sub("complete", 5.0)),
    ("pass_fail", 5, "incomplete", sub("incomplete", 0.0)),
    ("pass_fail", 0, "complete", sub("complete", 0.0)),
    ("percent", 0, "85%", sub("85%", 0.0)),
    ("points", 10, "9", {"entered_grade": "9", "entered_score": 9.0,     # late policy after
                         "grade": "7", "score": 7.0, "points_deducted": 2.0}),
])
def test_a_grade_canvas_saved_is_verified(gtype, points, sent, there):
    assert grade_problem(sent, there, gtype, points) == ""


@pytest.mark.parametrize("gtype, points, sent, stale", [
    ("points", 10, "9", sub("8", 8.0)),
    ("points", 10, "85%", sub("7", 7.0)),
    ("percent", 20, "85%", sub("70%", 14.0)),
    ("letter_grade", 100, "A", sub("B", 86.0)),
    ("gpa_scale", 4, "4.0", sub("3.0", 3.0)),
    ("pass_fail", 5, "pass", sub("incomplete", 0.0)),
    ("pass_fail", 5, "fail", sub("complete", 5.0)),
])
def test_an_old_grade_still_there_is_wrong(gtype, points, sent, stale):
    problem = grade_problem(sent, stale, gtype, points)
    assert "expected" in problem and outcome([problem]) == "wrong"


def test_what_cant_be_told_is_not_called_wrong_or_right():
    p = grade_problem("85%", sub("0", 0.0), "points", 0)
    assert p.startswith(UNCHECKED) and outcome([p]) == UNCHECKED
    assert outcome([p, "comment not found"]) == "wrong" and outcome([]) == "verified"
    assert grade_problem("9", {"score": None}, "points", 10) == "no grade recorded"


def test_a_late_deduction_is_a_note():
    assert late_note({"entered_score": 9.0, "score": 7.5}) == \
        "Canvas took off 1.5 points for lateness"
    assert late_note({"points_deducted": 1}) == "Canvas took off 1 point for lateness"
    assert late_note(sub("9", 9.0)) == "" and late_note(None) == ""


# ---- a post that's cut off -----------------------------------------------------------
@pytest.fixture
def two(fake_canvas, tmp_path):
    paths = []
    for name in ("one.txt", "two.txt"):
        paths.append(tmp_path / name)
        paths[-1].write_text(GRADES, encoding="utf-8")
    c = Canvas(BASE, "t")
    return c, plan_grades(c, paths), tmp_path


def log_rows(folder):
    (f,) = folder.glob("grade_post_log_*.csv")
    with open(f, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def drop(*a, **k):
    raise requests.ConnectionError("dropped")


def test_the_first_file_is_in_the_log_when_the_second_is_cut_off(two, monkeypatch):
    c, plans, folder = two
    real, sent = c.bulk_update_grades, []

    def send(*a):
        sent.append(a)
        if len(sent) == 2:
            monkeypatch.setattr(c, "submissions_with_comments", drop)
            drop()
        return real(*a)
    monkeypatch.setattr(c, "bulk_update_grades", send)
    res = post_grade_plans(c, plans, folder, datetime(2026, 1, 1))
    rows = log_rows(folder)
    assert {(r["file"], r["result"]) for r in rows if r["grade_sent"] or r["comment_sent"]} == {
        ("one.txt", "verified"), ("two.txt", UNCHECKED)}
    assert res.log_path and res.failed == sum(r["result"] == UNCHECKED for r in rows)


def test_a_lost_answer_is_read_back_all_the_same(two, monkeypatch):
    c, plans, folder = two
    real, n = c.bulk_update_grades, []

    def send(*a):
        real(*a)
        n.append(1)
        if len(n) == 1:
            drop()                                   # Canvas has them; the answer was lost
        return {"id": 1, "workflow_state": "completed"}
    monkeypatch.setattr(c, "bulk_update_grades", send)
    res = post_grade_plans(c, plans, folder, datetime(2026, 1, 1))
    assert res.failed == 0
    assert {r["job_state"] for r in res.rows if r["file"] == "one.txt"} == {"connection lost"}


def test_files_after_a_cut_off_are_not_sent_and_can_be_posted_later(two, monkeypatch):
    c, plans, folder = two
    with monkeypatch.context() as m:
        m.setattr(c, "submissions_with_comments", drop)
        res = post_grade_plans(c, plans, folder, datetime(2026, 1, 1))
    assert {r["job_state"] for r in res.rows} == {"couldn't be read back", "not sent"}
    again = replan_failed(c, plans, res)
    assert [p.source.path.name for p in again.plans] == ["one.txt", "two.txt"]
    # the first did land: its comments aren't sent a second time
    assert not any("text_comment" in it.fields for it in again.plans[0].items)


def test_the_log_names_a_file_before_it_is_sent(two, monkeypatch):
    c, plans, folder = two

    def crash(*a):
        assert {r["job_state"] for r in log_rows(folder)} == {"sending"}
        raise MemoryError
    monkeypatch.setattr(c, "bulk_update_grades", crash)
    with pytest.raises(MemoryError):
        post_grade_plans(c, plans, folder, datetime(2026, 1, 1))
    assert any("stopped before reading" in r["problems"] for r in log_rows(folder))


@pytest.mark.parametrize("state", ["canceled", "cancelled", "failed"])
def test_a_job_canvas_gave_up_is_not_waited_for(fake_canvas, monkeypatch, state):
    c = Canvas(BASE, "t")
    monkeypatch.setattr(c, "get_json", drop)
    assert c.wait_for_progress({"id": 1, "workflow_state": state})["workflow_state"] == state
