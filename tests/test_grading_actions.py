"""Choosing codes as the Grade screen does (rubric grading G3), without Qt;
and keeping records after a post, as Post grades does."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from painter.services.grading_actions import GROUP, INDIVIDUAL, Editor, describe
from painter.services.grading_records import record_posts
from painter.services.grading_session import (
    Group, SessionRequest, export_grades, find_session, mark_done, open_session, save_session,
)

GOLD = Path(__file__).resolve().parent / "golden" / "rubrics"


def grade_file(folder: Path) -> Path:
    text = "\n".join(["[ASSIGNMENT]", "title=T", "id=7001", "course=100", "", "[SECTION]",
                      "title=A2-8", "instructor=Smith", "id=12", "",
                      "[STUDENT]", "name=Roe, Rick", "id=502", "grade=", "comments=", "",
                      "[STUDENT]", "name=Poe, Ed", "id=504", "grade=", "comments=", ""])
    path = folder / "A2-T.txt"
    path.write_text(text, encoding="utf-8")
    return path


def session(tmp_path, rubric="synthetic-page.json"):
    return open_session(SessionRequest(grade_file(tmp_path), GOLD / rubric,
                                       root=tmp_path / "g")).session


def texts(messages):
    return [(m.text, m.bad) for m in messages]


def test_ticking_one_of_an_exclusive_group_clears_the_others(tmp_path):
    s = session(tmp_path)
    ed = Editor(s, "id:502")
    ed.set_on("A3", True)
    assert texts(ed.set_on("A5", True)) == [("Cleared A3 (only one of A3, A4, A5 can apply)",
                                             False)]
    assert s.state("id:502").sel == {"A5": True}


def test_a_covered_code_cant_be_chosen(tmp_path):
    s = session(tmp_path)
    ed = Editor(s, "id:502")
    ed.set_on("A1", True)
    assert texts(ed.set_count("A2", 1)) == [("A2 is covered by A1", True)]
    assert "A2" not in s.state("id:502").sel


def test_per_occurrence_counts_stop_at_their_maximum(tmp_path):
    s = session(tmp_path)
    ed = Editor(s, "id:502")
    assert texts(ed.set_count("A2", 5)) == [("A2 is limited to 3", True)]
    assert s.state("id:502").sel["A2"] == 3
    ed.set_count("A2", 0)
    assert "A2" not in s.state("id:502").sel


def test_quick_entry(tmp_path):
    s = session(tmp_path)
    ed = Editor(s, "id:502")
    r = ed.quick_entry("C1 C1 c2, A7 a2p ZZ1 -C1")
    assert r.done == ["C1 x1", "C1 x2", "C2 on", "A7 on", "A2 x1", "C1 x1"]
    assert r.unknown == ["ZZ1"] and r.focus == "A7"
    assert s.state("id:502").sel["A7"] == {"points": "", "note": ""}
    r = ed.quick_entry("C1x3 C2")
    assert r.done == ["C1 x3", "C2 off"] and s.state("id:502").sel["C1"] == 3


def test_a_shared_limit_refuses_going_over(tmp_path):
    s = session(tmp_path, "ai105-digital-footprint.painter.json")
    ed = Editor(s, "id:502")
    ed.set_count("A1", 1)
    ed.set_count("A4", 2)
    msgs = ed.set_count("A4", 3)
    assert msgs[-1].bad and msgs[-1].text.startswith("A1, A4 share a limit of 3 (Three research")
    assert s.state("id:502").sel == {"A1": 1, "A4": 2}
    assert ed.set_on("A7", True) == msgs                 # A1 + A6 + A7 is fine at 2
    assert s.state("id:502").sel["A7"] is True


def test_group_scopes(tmp_path):
    s = session(tmp_path)
    s.groups["g"] = Group("g", "Team", ["id:502", "id:504"], {"C2": True, "C1": 1})
    whole, mine = Editor(s, "id:502", GROUP), Editor(s, "id:502", INDIVIDUAL)
    assert texts(mine.set_on("C2", True)) == [("C2 is already applied to the whole group", True)]
    mine.set_count("C1", 2)                               # adds to the group's count
    assert s.state("id:502").individual == {"C1": 2} and s.groups["g"].sel["C1"] == 1
    whole.set_on("A4", True)
    assert s.groups["g"].sel["A4"] is True
    assert texts(mine.set_on("A3", True))[-1] == (
        "A4 is applied to the whole group; only one of A3, A4, A5 can apply", True)


def test_instructor_default_and_description(tmp_path):
    s = session(tmp_path)
    assert describe(s, "A6") == "0.75 each, max 5, 2.50 total max"
    assert describe(s, "A7") == "Instructor-determined; note required"
    assert describe(s, "A1") == "Covers A2–A3"
    assert describe(s, "A4") == "Only one of A3, A4, A5"
    assert describe(s, "B3") == "Sets category to 0"


def test_records_after_a_post_find_the_session(tmp_path):
    s = session(tmp_path)
    Editor(s, "id:502").set_count("C1", 1)
    mark_done(s, "id:502")
    export_grades(s)
    save_session(s)
    assert find_session(s.root, s.grade_file).path == s.path
    plans = SimpleNamespace(plans=[SimpleNamespace(source=SimpleNamespace(path=s.grade_file))])
    result = SimpleNamespace(rows=[{"file": s.grade_file.name, "problems": ""}], log_path=None)
    (kept,) = record_posts(s.root, plans, result, datetime(2026, 12, 10, 12))
    assert kept.path.exists() and kept.session.path == s.path
    other = SimpleNamespace(plans=[SimpleNamespace(source=SimpleNamespace(
        path=tmp_path / "nowhere.txt"))])
    assert record_posts(s.root, other, result, datetime(2026, 12, 10, 12)) == []
