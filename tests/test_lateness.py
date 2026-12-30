"""Grading G11: the late policy, lateness facts, and decisions kept with the student."""
from __future__ import annotations

from datetime import datetime

from painter.rubric.late import LatePolicy, lateness_text, suggest_late
from painter.services.lateness import (
    LateFacts, facts_from_submissions, find_manifest, lateness_for,
)
from painter.storage.tabular import write_csv

DAY, HOUR = 86400, 3600


def test_percent_per_day_rounds_up_and_caps():
    p = LatePolicy("percent", 10, "day", 50)
    s = suggest_late(HOUR, p, 7500)                       # 1 h late: a whole day
    assert (s.units, s.points_c, s.points) == (1, 750, "-7.50")
    assert "1 day late × 10% of 75 per day = −7.50" == s.text
    assert suggest_late(3 * DAY + 1, p, 7500).points_c == 3000          # 4 days: 40%
    capped = suggest_late(9 * DAY, p, 7500)
    assert capped.points_c == 3750 and "the most it takes, 50%" in capped.text


def test_points_hours_exact_grace_and_zero():
    p = LatePolicy("points", 0.5, "hour", None, round_up=False)
    assert suggest_late(90 * 60, p, 5000).points_c == 75               # 1.5 h x 0.5
    graced = LatePolicy("percent", 10, "day", 50, grace_minutes=15)
    assert suggest_late(15 * 60, graced, 7500) is None                 # within the grace
    assert suggest_late(16 * 60, graced, 7500).points_c == 750
    zero = LatePolicy("percent", 10, "day", 50, zero_after_days=5)
    z = suggest_late(5 * DAY + 60, zero, 7500)
    assert z.zero and z.points_c == 7500 and "a zero" in z.text
    assert suggest_late(DAY, LatePolicy(), 7500) is None               # no policy
    assert suggest_late(0, p, 5000) is None and suggest_late(None, p, 5000) is None
    assert suggest_late(400 * HOUR, LatePolicy("points", 10, "day", None), 2000).points_c == 2000


def test_policy_reads_back_and_describes_itself():
    p = LatePolicy("percent", 10, "day", 50, 15, True, 5)
    assert LatePolicy.from_data(p.to_data()) == p
    assert LatePolicy.from_data({"kind": "bogus", "amount": "x"}) == LatePolicy(amount=10.0)
    assert p.describe() == "10% per day late, at most 50%, 15 min grace, zero after 5 days"
    assert lateness_text(DAY + 2 * HOUR + 300) == "1 day 2 h 5 min"


def manifest(folder, rows):
    cols = ["path", "assignment_id", "user_id", "due_at", "due_source", "submitted_at",
            "attempt", "late", "late_by", "late_policy_status", "seconds_late", "timezone"]
    write_csv(folder / "manifest.csv", cols, rows)


def test_facts_from_the_manifest_latest_attempt_old_and_new_rows(tmp_path):
    manifest(tmp_path, [
        {"path": "a", "assignment_id": 7001, "user_id": 502, "submitted_at": "2026-11-02 20:00",
         "attempt": 1, "late": "False", "seconds_late": 0, "timezone": "America/New_York"},
        {"path": "b", "assignment_id": 7001, "user_id": 502, "submitted_at": "2026-11-03 23:58",
         "due_at": "2026-11-02 23:59", "due_source": "section override", "attempt": 2,
         "late": "True", "late_by": "23h 59m", "seconds_late": 86340,
         "timezone": "America/New_York"},
        {"path": "c", "assignment_id": 7001, "user_id": 503, "attempt": 1, "late": "True",
         "late_by": "2d 1h", "late_policy_status": "excused"},        # an old row: no seconds
        {"path": "d", "assignment_id": 9999, "user_id": 502, "attempt": 5, "late": "True"},
    ])
    sub = tmp_path / "DATE_7001"
    sub.mkdir()
    assert find_manifest(sub) == tmp_path / "manifest.csv"         # a chosen assignment folder
    facts = lateness_for(sub, 7001)
    rick, ana = facts[502], facts[503]
    assert (rick.attempt, rick.seconds_late, rick.due_source) == ("2", 86340, "section override")
    assert rick.late and rick.zone == "America/New_York" and rick.as_of.startswith("download of")
    assert ana.seconds_late == (2 * 24 + 1) * 3600 and ana.excused and not ana.late
    assert lateness_for(sub, 1234) == {} and lateness_for(None, 7001) == {}


def test_facts_from_canvas_use_its_own_due_date():
    now = datetime(2026, 12, 14, 8, 0)
    facts = facts_from_submissions([
        {"user_id": 502, "submitted_at": "2026-11-04T04:58:00Z",
         "cached_due_date": "2026-11-03T04:59:00Z", "seconds_late": 86340, "attempt": 3},
        {"user_id": 503, "missing": True, "seconds_late": 0},
    ], now)
    assert facts[502].source == "canvas" and facts[502].attempt == "3" and facts[502].late
    assert facts[502].submitted_at and facts[502].due_at
    assert facts[503].status == "missing" and not facts[503].late
    assert LateFacts(1, seconds_late=60, status="extended").late is False


def test_the_default_policy_is_10_percent_of_the_total_per_day_uncapped():
    from painter.rubric.late import default_policy
    p = default_policy()
    assert p.describe() == "10% per day late"
    assert suggest_late(DAY, p, 7500).points == "-7.50"
    assert suggest_late(DAY + 60, p, 7500).points == "-15.00"        # part of a day: a day
    assert suggest_late(12 * DAY, p, 7500).points == "-75.00"        # never past the total
