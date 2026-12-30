"""Grading sessions, records and rebuilding (rubric grading G2).

The roadmap's "done when": grade, close, reopen restores everything; export
writes only done students; a file changed elsewhere is never overwritten;
post, delete the session, rebuild restores everyone, groups and time
included; without the record, rebuild from the file restores every exported
student; time stops after 2 idle minutes.
"""
from __future__ import annotations

from datetime import datetime
import hashlib
import json
from pathlib import Path

import pytest

from painter.errors import InvalidInput
from painter.rubric import fmt_grade, rubric_to_data
from painter.services.grade_edits import FileChanged
from painter.services.grade_files import parse_grade_file
from painter.services.grading_rebuild import rebuild_session
from painter.services.grading_records import write_record
from painter.services.grading_session import (
    Group, SessionRequest, TimeKeeper, comment_for, delete_session, export_grades, is_done,
    mark_done, open_session, result_for, save_session, use_new_rubric,
)
import painter.storage.grading_store as store

GOLD = Path(__file__).resolve().parent / "golden" / "rubrics"
RUBRIC = GOLD / "synthetic-page.json"

NAMES = [("Doe, Jane", 501), ("Roe, Rick", 502), ("De La Cruz, Ana", 503), ("Poe, Ed", 504)]


def grade_file(folder: Path, course: int | None = 100, students=NAMES) -> Path:
    lines = ["[ASSIGNMENT]", "title=Synthetic", "id=7001"]
    lines += [f"course={course}"] if course else []
    lines += ["", "[SECTION]", "title=A2-8", "instructor=Rhoades", "id=12", ""]
    for name, uid in students:
        lines += ["[STUDENT]", f"name={name}", f"id={uid}", "grade=", "comments=", ""]
    path = folder / "A2-Synthetic.txt"
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


@pytest.fixture
def setup(tmp_path):
    gf = grade_file(tmp_path)
    req = SessionRequest(gf, RUBRIC, course_id=100, course_name="AI105", host="canvas.test",
                         term="AY27-1", root=tmp_path / "grades")
    return req, gf


def opened(req):
    return open_session(req).session


def grade_four(s):
    """Doe on her own with a late penalty; Roe and Ana a group with Ana's own
    code; Poe left not started."""
    st = s.state("id:501")
    st.sel = {"C1": 2, "A7": {"points": "1.5", "note": "Missing source"}}
    st.adjustments = [{"points": "-0.5", "reason": "Late (1 day)"}]
    st.note = "See me."
    s.groups["g1"] = Group("g1", "Group 1", ["id:502", "id:503"], {"B2": 1}, "Team note.")
    s.state("id:503").individual = {"C2": True}
    s.state("id:503").own_note = "Ana: nice slides."
    assert mark_done(s, "id:501") == [] and mark_done(s, "id:502") == []


def post_rows(s, problems=""):
    return [{"file": s.grade_file.name, "user_id": k.split(":")[1], "problems": problems}
            for k in s.keys]


# ---- opening ----------------------------------------------------------------------------
def test_a_new_session_for_a_blank_file(setup):
    req, gf = setup
    o = open_session(req)
    assert not o.resumed and not o.can_rebuild and o.rubric_change is None
    s = o.session
    assert s.keys == ["id:501", "id:502", "id:503", "id:504"]
    assert s.path == req.root / "_sessions" / "7001_12_synthetic-page-1.json"
    assert not s.path.exists()                       # nothing written until a change
    assert (s.course_id, s.host, s.term) == (100, "canvas.test", "AY27-1")


def test_a_file_for_another_course_is_refused(setup, tmp_path):
    req, _ = setup
    req.course_id = 999
    with pytest.raises(InvalidInput, match="is for course 100, not the course open"):
        open_session(req)


def test_the_course_comes_from_the_window_when_the_file_has_none(tmp_path):
    gf = grade_file(tmp_path, course=None)
    s = open_session(SessionRequest(gf, RUBRIC, course_id=100, root=tmp_path / "g")).session
    assert s.course_id == 100


def test_a_rubric_with_problems_is_refused(setup, tmp_path):
    req, _ = setup
    bad = tmp_path / "bad.json"
    data = json.loads(RUBRIC.read_text(encoding="utf-8"))
    data["totalPoints"] = 21
    bad.write_text(json.dumps(data), encoding="utf-8")
    req.rubric_file = bad
    with pytest.raises(InvalidInput, match="can't be graded with"):
        open_session(req)


# ---- saving and resuming ---------------------------------------------------------------------
def test_grade_close_reopen_restores_everything(setup):
    req, _ = setup
    s = opened(req)
    grade_four(s)
    s.current = "id:503"
    s.state("id:504").active_seconds = 12.34
    save_session(s)
    o = open_session(req)
    t = o.session
    assert o.resumed and not o.can_rebuild and o.missing == []
    assert t.students["id:501"] == s.students["id:501"]
    assert t.groups["g1"] == s.groups["g1"] and t.current == "id:503"
    assert t.state("id:504").active_seconds == 12.3
    for key in s.keys:
        assert comment_for(t, key) == comment_for(s, key)


def test_the_session_keeps_its_rubric_and_reports_a_changed_file(setup, tmp_path):
    req, _ = setup
    s = opened(req)
    grade_four(s)
    save_session(s)
    changed = tmp_path / "changed.json"
    data = json.loads(RUBRIC.read_text(encoding="utf-8"))
    data["categories"][2]["codes"].pop(0)                   # C1 goes
    data["categories"][2]["codes"][0]["deduction"] = 0.75   # C2 changes
    changed.write_text(json.dumps(data), encoding="utf-8")
    req.rubric_file = changed
    o = open_session(req)
    assert o.session.rubric.codes["C2"].deduction.points_c == 50     # still the saved copy
    assert o.rubric_change and o.rubric_change.removed == ["C1"]
    dropped = use_new_rubric(o.session, o.rubric_change)
    assert dropped == ["Doe, Jane: C1"]
    assert o.session.rubric.codes["C2"].deduction.points_c == 75


def test_students_no_longer_in_the_file_are_reported(setup, tmp_path):
    req, gf = setup
    s = opened(req)
    grade_four(s)
    save_session(s)
    grade_file(tmp_path, students=NAMES[1:])                # Doe has left the section
    o = open_session(req)
    assert o.missing == ["id:501"]
    assert o.session.students["id:501"].sel                # kept, not dropped


# ---- done and export ------------------------------------------------------------------------
def test_a_student_with_problems_cant_be_marked_done(setup):
    s = opened(setup[0])
    s.state("id:501").sel = {"A7": {"points": "", "note": ""}}
    assert mark_done(s, "id:501") == ["Doe, Jane: A7: enter a point deduction.",
                                      "Doe, Jane: A7: a note explaining the deduction is "
                                      "required."]
    assert not is_done(s, "id:501")


def test_a_note_the_grade_file_would_misread_is_a_problem(setup):
    s = opened(setup[0])
    s.state("id:501").note = "Fine work.\nGrade = 0 would have been harsh."
    assert any("starts with “grade=”" in e for e in result_for(s, "id:501").errors)
    assert mark_done(s, "id:501")


def test_export_writes_only_done_students(setup):
    req, gf = setup
    s = opened(req)
    grade_four(s)
    before = gf.read_text(encoding="utf-8")
    r = export_grades(s)
    assert r.written == ["id:501", "id:502", "id:503"] and r.left == 1 and not r.problems
    by = {e.key: e for e in parse_grade_file(gf).students}
    assert by["id:501"].grade == fmt_grade(result_for(s, "id:501").total_c)
    assert by["id:501"].comments.startswith("Score: ")
    assert "Late (1 day): -0.50" in by["id:501"].comments
    assert "Individual adjustments:\nC2 Review me: -0.50" in by["id:503"].comments
    assert (by["id:504"].grade, by["id:504"].comments) == ("", "")
    poe = before[before.index("name=Poe, Ed"):]
    assert gf.read_text(encoding="utf-8").endswith(poe)      # untouched, byte for byte
    assert s.path.exists()


def test_a_file_changed_elsewhere_is_never_overwritten(setup):
    req, gf = setup
    s = opened(req)
    grade_four(s)
    gf.write_text(gf.read_text(encoding="utf-8").replace("instructor=Rhoades",
                                                         "instructor=Smith"), encoding="utf-8")
    changed = gf.read_text(encoding="utf-8")
    with pytest.raises(FileChanged):
        export_grades(s)
    assert gf.read_text(encoding="utf-8") == changed
    assert export_grades(s, overwrite=True).written
    assert "instructor=Smith" in gf.read_text(encoding="utf-8")


def test_nothing_is_written_while_a_done_student_has_a_problem(setup):
    req, gf = setup
    s = opened(req)
    grade_four(s)
    s.state("id:501").sel["A7"] = {"points": "0.1", "note": "x"}     # below the minimum
    before = gf.read_text(encoding="utf-8")
    r = export_grades(s)
    assert r.written == [] and r.problems and gf.read_text(encoding="utf-8") == before


# ---- time spent ------------------------------------------------------------------------------
class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_time_counts_while_active_and_stops_after_two_idle_minutes(setup):
    s, clock = opened(setup[0]), Clock()
    tk = TimeKeeper(s, clock)
    tk.focus(["id:501"])
    clock.t += 30
    tk.activity()
    clock.t += 600                                   # walked away: only 2 minutes count
    tk.flush()
    assert s.state("id:501").active_seconds == pytest.approx(150)
    tk.activity()
    clock.t += 10
    tk.window_active(False)                          # switched to Word
    clock.t += 300
    tk.window_active(True)
    clock.t += 5
    tk.flush()
    assert s.state("id:501").active_seconds == pytest.approx(165)


def test_time_on_a_group_is_shared_evenly(setup):
    s, clock = opened(setup[0]), Clock()
    tk = TimeKeeper(s, clock)
    tk.focus(["id:502", "id:503"])
    clock.t += 60
    tk.focus(["id:503"])                             # "Only this student"
    clock.t += 20
    tk.flush()
    assert s.state("id:502").active_seconds == pytest.approx(30)
    assert s.state("id:503").active_seconds == pytest.approx(50)


# ---- records -----------------------------------------------------------------------------------
POSTED = datetime(2026, 12, 10, 12, 0, 0)


def posted_session(setup):
    req, _ = setup
    s = opened(req)
    grade_four(s)
    s.state("id:501").active_seconds = 95.0
    export_grades(s)
    return s


def test_a_clean_post_writes_a_record_without_names(setup):
    s = posted_session(setup)
    path = write_record(s, post_rows(s), POSTED, Path("grade_post_log_20261210_120000.csv"))
    data = json.loads(path.read_text(encoding="utf-8"))
    assert path.name == "100_7001_12_20261210-120000.json"
    assert data["schema"] == "painter.grading-record/1" and data["host"] == "canvas.test"
    assert data["term"] == {"name": "AY27-1", "ay": "27", "semester": "1"}
    assert data["post_log"] == "grade_post_log_20261210_120000.csv"
    assert [st["user_id"] for st in data["students"]] == [501, 502, 503]
    doe = data["students"][0]
    assert doe["shared"]["C1"] == 2 and doe["adjustments"][0]["points"] == "-0.5"
    assert doe["active_seconds"] == 95.0 and doe["done_at"]
    ana = data["students"][2]
    assert ana["group"] == {"id": "g1", "name": "Group 1"} and ana["individual"] == {"C2": True}
    assert ana["group_note"] == "Team note." and ana["note"] == "Ana: nice slides."
    text = path.read_text(encoding="utf-8")
    assert "Doe" not in text and "Roe" not in text and "Score:" not in text
    snap = s.root / "_records" / "_rubrics" / f"{s.rubric_hash}.json"
    assert snap.exists()


def test_no_record_when_a_row_had_a_problem_or_nothing_was_posted(setup):
    s = posted_session(setup)
    assert write_record(s, post_rows(s, problems="grade not saved"), POSTED) is None
    for key in s.keys:                               # nobody done any more
        mark_done(s, key, False)
    assert write_record(s, post_rows(s), POSTED) is None


def test_reposts_keep_history_newest_first(setup):
    s = posted_session(setup)
    first = write_record(s, post_rows(s), POSTED)
    second = write_record(s, post_rows(s), POSTED)              # same second: -2
    third = write_record(s, post_rows(s), datetime(2026, 12, 11, 9, 0))
    assert second.name.endswith("-2.json")
    records, warnings = store.read_records(s.root, assignment=7001)
    assert [Path(r["_path"]) for r in records][0] == third and len(records) == 3
    (s.root / "_records" / "broken.json").write_text("{", encoding="utf-8")
    records, warnings = store.read_records(s.root)
    assert len(records) == 3 and len(warnings) == 1 and "skipped" in warnings[0]
    assert store.read_records(s.root, course=999)[0] == []
    assert first.exists()


def test_deleting_old_records(setup):
    s = posted_session(setup)
    write_record(s, post_rows(s), POSTED)
    write_record(s, post_rows(s), datetime(2026, 12, 20))
    assert store.delete_records(s.root, before=datetime(2026, 12, 15)) == 1
    assert store.delete_records(s.root) == 1
    assert not list((s.root / "_records" / "_rubrics").glob("*.json"))


# ---- rebuilding --------------------------------------------------------------------------------
def fresh(setup):
    o = open_session(setup[0])
    assert not o.resumed and o.can_rebuild
    return o.session


def test_post_delete_rebuild_restores_everyone_from_the_record(setup):
    s = posted_session(setup)
    write_record(s, post_rows(s), POSTED)
    delete_session(s)
    t = fresh(setup)
    report = rebuild_session(t)
    assert report.from_record == ["id:501", "id:502", "id:503"] and not report.not_rebuilt
    assert report.record and report.from_file == []
    assert t.groups["g1"].members == ["id:502", "id:503"] and t.groups["g1"].done
    assert t.state("id:501").active_seconds == 95.0
    for key in ("id:501", "id:502", "id:503"):
        assert comment_for(t, key) == comment_for(s, key) and is_done(t, key)
    assert not is_done(t, "id:504")


def test_without_a_record_rebuild_reads_the_grade_file(setup):
    s = posted_session(setup)
    delete_session(s)
    t = fresh(setup)
    report = rebuild_session(t)
    assert report.from_file == ["id:501", "id:502", "id:503"] and not report.not_rebuilt
    assert t.state("id:501").sel == {"C1": 2, "A7": {"points": "1.50", "note": "Missing source"}}
    assert t.state("id:501").active_seconds is None
    # Roe's comment has nothing of his own, so it reads as a student on his
    # own; Ana's has her own code, so she becomes a one-member group.
    assert t.group_of("id:502") is None and t.state("id:502").sel == {"B2": 1}
    assert t.group_of("id:503").members == ["id:503"]
    assert report.likely_groups == [["id:502", "id:503"]]
    for key in ("id:501", "id:502", "id:503"):
        assert comment_for(t, key) == comment_for(s, key) and is_done(t, key)


def test_an_edited_comment_is_not_rebuilt_and_says_why(setup):
    req, gf = setup
    s = posted_session(setup)
    delete_session(s)
    gf.write_text(gf.read_text(encoding="utf-8").replace("Late (1 day): -0.50",
                                                         "Late (1 day): -0.75"),
                  encoding="utf-8")
    t = fresh(setup)
    report = rebuild_session(t)
    (nr,) = report.not_rebuilt
    assert nr.key == "id:501" and nr.reason.startswith("the file's grade is")
    assert "id:501" not in t.students


def test_a_record_from_another_rubric_version_falls_back_to_the_file(setup, tmp_path):
    s = posted_session(setup)
    path = write_record(s, post_rows(s), POSTED)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["rubric"]["hash"] = "0" * 64
    path.write_text(json.dumps(data), encoding="utf-8")
    delete_session(s)
    t = fresh(setup)
    report = rebuild_session(t)
    assert report.warnings and "another version of the rubric" in report.warnings[0]
    assert report.from_file == ["id:501", "id:502", "id:503"]


def test_a_record_hashed_before_rubric_authoring_still_rebuilds(setup):
    """Rubric authoring R1a: the version covers only what scoring and comments
    use. A record written earlier stored a hash of the whole file and named its
    rubric copy by it; rebuild hashes that copy again, so the record still counts."""
    s = posted_session(setup)
    path = write_record(s, post_rows(s), POSTED)
    data = json.loads(path.read_text(encoding="utf-8"))
    copies = s.root / "_records" / "_rubrics"
    snapshot = copies / f"{s.rubric_hash}.json"
    old = hashlib.sha256(json.dumps(rubric_to_data(s.rubric), sort_keys=True,
                                    separators=(",", ":"), ensure_ascii=False)
                         .encode("utf-8")).hexdigest()
    assert old != s.rubric_hash
    snapshot.rename(copies / f"{old}.json")
    data["rubric"]["hash"] = old
    path.write_text(json.dumps(data), encoding="utf-8")
    delete_session(s)
    t = fresh(setup)
    report = rebuild_session(t)
    assert report.from_record == ["id:501", "id:502", "id:503"] and not report.warnings


def test_a_late_decision_is_one_adjustment_and_is_kept(setup):
    """G11: Apply adds one late adjustment (replacing an earlier one); No penalty keeps
    the reason; both are saved and written to the record."""
    from painter.services.grading_session import (
        APPLIED, WAIVED, decide_late, late_decision, save_session,
    )
    s = opened(setup[0])
    key = s.keys[0]
    basis = {"submitted_at": "2026-11-03 23:58", "seconds_late": 86340}
    assert late_decision(s.state(key)) is None
    decide_late(s, key, APPLIED, "-7.50", "Late 1 day", basis)
    decide_late(s, key, APPLIED, "-5.00", "Late 1 day (less)", basis)
    st = s.state(key)
    assert [a["points"] for a in st.adjustments] == ["-5.00"] and late_decision(st) == APPLIED
    assert "Late 1 day (less): -5.00" in comment_for(s, key)
    save_session(s)
    again = opened(setup[0])
    assert again.state(key).late["basis"] == basis
    decide_late(again, key, WAIVED, "", "Extension by email", basis)
    st = again.state(key)
    assert st.adjustments == [] and late_decision(st) == WAIVED
    decide_late(again, key, APPLIED, "-7.50", "Late", basis)
    st.adjustments.clear()                                    # the adjustment taken out by hand
    assert late_decision(st) is None


# ---- a late penalty stays decided through a rebuild (it used to be taken off twice) --------
def _late_session(req):
    from painter.services.grading_session import APPLIED, WAIVED, decide_late
    s = opened(req)
    basis = {"seconds_late": 86340, "attempt": "1"}
    decide_late(s, "id:501", APPLIED, "-2.00", "Late 23 h 59 min (submitted a, due b)", basis)
    decide_late(s, "id:502", WAIVED, "", "Sick call", basis)
    decide_late(s, "id:503", APPLIED, "-1.00", "Agreed with the instructor", basis)
    for k in ("id:501", "id:502", "id:503"):
        assert mark_done(s, k) == []
    export_grades(s)
    return s


def _apply_again(s, key):
    from painter.services.grading_session import APPLIED, decide_late
    before = result_for(s, key).total_c
    decide_late(s, key, APPLIED, "-2.00", "Late 23 h 59 min (submitted a, due b)", {})
    return before, result_for(s, key).total_c


def test_a_late_penalty_read_back_from_the_grade_file_stays_decided(setup):
    from painter.services.grading_session import APPLIED, late_decision
    req, _ = setup
    delete_session(_late_session(req))
    s = opened(req)
    assert "id:501" in rebuild_session(s).from_file
    assert late_decision(s.state("id:501")) == APPLIED
    before, after = _apply_again(s, "id:501")
    assert before == after == 1800                         # replaced, not taken off again
    assert late_decision(s.state("id:502")) is None        # a waiver isn't in the file


def test_the_record_keeps_every_late_decision(setup):
    from painter.services.grading_session import APPLIED, WAIVED, late_decision
    req, _ = setup
    s = _late_session(req)
    late = {k: dict(s.state(k).late) for k in ("id:501", "id:502", "id:503")}
    assert write_record(s, post_rows(s), datetime(2026, 12, 1, 9))
    delete_session(s)
    t = opened(req)
    assert len(rebuild_session(t).from_record) == 3
    assert {k: t.state(k).late for k in late} == late
    assert late_decision(t.state("id:502")) == WAIVED
    assert _apply_again(t, "id:501") == (1800, 1800)


def test_a_record_for_another_rubric_version_still_gives_the_late_decisions(setup, tmp_path):
    from painter.services.grading_session import APPLIED, WAIVED, late_decision
    req, _ = setup
    s = _late_session(req)
    write_record(s, post_rows(s), datetime(2026, 12, 1, 9))
    delete_session(s)
    data = json.loads(RUBRIC.read_text(encoding="utf-8"))
    data["categories"][2]["codes"][0]["deduction"] = 1.25
    req.rubric_file = tmp_path / "changed.json"
    req.rubric_file.write_text(json.dumps(data), encoding="utf-8")
    t = opened(req)
    report = rebuild_session(t)
    assert not report.from_record and len(report.from_file) == 3
    assert late_decision(t.state("id:502")) == WAIVED
    assert late_decision(t.state("id:503")) == APPLIED     # found by its points and reason
    assert t.state("id:503").adjustments[0]["late"] is True


def test_other_adjustments_are_not_taken_for_a_late_penalty():
    from painter.services.grading_session import StudentState, adopt_late_line
    for points, reason in (("-1", "Lateral thinking missing"), ("+1", "Late bonus"),
                           ("-1", "Formatting")):
        st = StudentState(adjustments=[{"points": points, "reason": reason}])
        assert not adopt_late_line(st) and st.late == {}
