"""Looking again at grades that weren't confirmed: from a result, from a log, and
from the note a run left behind. Never sends anything."""
from datetime import datetime

import pytest
import requests

from conftest import BASE
from golden.scenarios import GRADES
from painter.canvas.client import Canvas
from painter.errors import InvalidInput
from painter.services.grade_check import UNCHECKED
from painter.services.grade_recheck import (
    begin_post, open_posts, read_post_log, recheck_log, recheck_post, settled,
)
from painter.services.grading import plan_grades, post_grade_plans, post_log_path

WHEN = datetime(2026, 12, 29, 14, 5)


def drop(*a, **k):
    raise requests.ConnectionError("dropped")


@pytest.fixture
def cut_off(fake_canvas, tmp_path, monkeypatch):
    """A post whose grades landed but couldn't be read back."""
    p = tmp_path / "A2.txt"
    p.write_text(GRADES, encoding="utf-8")
    c = Canvas(BASE, "t")
    plans = plan_grades(c, [p])
    with monkeypatch.context() as m:
        m.setattr(c, "submissions_with_comments", drop)
        res = post_grade_plans(c, plans, tmp_path, WHEN)
    assert res.failed and not settled(res)
    return c, plans, res


def test_checking_again_only_reads_and_settles_what_landed(cut_off, fake_canvas):
    c, _, res = cut_off
    posts = len(fake_canvas.posted_forms)
    again = recheck_post(c, res)
    assert again.failed == 0 and settled(again) and len(fake_canvas.posted_forms) == posts
    assert {r["result"] for r in read_post_log(res.log_path).rows} == {"verified"}


def test_from_the_log_alone_with_a_grade_that_did_not_land(cut_off, fake_canvas):
    c, _, res = cut_off
    fake_canvas.submissions[7001][502].update(entered_grade="3", grade="3", entered_score=3.0,
                                              score=3.0)
    again = recheck_log(c, res.log_path)
    (bad,) = [r for r in again.rows if r["problems"]]
    assert bad["user_id"] == 502 and bad["result"] == "wrong" and "expected 8.5" in bad["problems"]
    assert settled(again)                                   # wrong is known, not unknown


def test_a_file_that_was_never_sent_stays_so(cut_off, fake_canvas):
    c, _, res = cut_off
    fake_canvas.submissions[7001][502].update(entered_grade=None, grade=None,
                                              entered_score=None, score=None)
    for r in res.rows:
        r["job_state"], r["problems"] = "not sent", "not sent: Canvas isn't answering"
    again = recheck_post(c, res)
    assert [r["problems"] for r in again.rows if r["user_id"] == 502] == [
        "not sent: Canvas isn't answering"]


def test_other_files_are_not_taken_for_a_log(tmp_path):
    f = tmp_path / "x.csv"
    f.write_text("a,b\n1,2\n")
    with pytest.raises(InvalidInput):
        read_post_log(f)


def test_an_unconfirmed_post_is_found_next_time_until_it_is_settled(cut_off, tmp_path):
    c, plans, res = cut_off
    notes = tmp_path / "pending"
    marker = begin_post(notes, "canvas.test", plans, post_log_path(tmp_path, WHEN), WHEN)
    assert "Roe" not in marker.read_text() and "8.5" not in marker.read_text()
    (post,) = open_posts(notes, "canvas.test")
    assert post.names == ["DATE Scenario"] and post.when == "29 Dec, 14:05"
    assert post.unknown == sum(r["problems"].startswith(UNCHECKED) for r in res.rows)
    assert open_posts(notes, "other.test") == [] and marker.exists()
    recheck_log(c, post.log)
    assert open_posts(notes, "canvas.test") == [] and not marker.exists()


def test_a_note_whose_log_was_never_written_goes_away(cut_off, tmp_path):
    _, plans, _ = cut_off
    marker = begin_post(tmp_path / "p", "h", plans, tmp_path / "none.csv", WHEN)
    assert open_posts(tmp_path / "p", "h") == [] and not marker.exists()
