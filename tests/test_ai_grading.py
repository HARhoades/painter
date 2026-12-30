"""Grading with a model beside you, without the window: whose conversation it is, what
the model gets, and wording that goes into the session and nowhere else."""
from __future__ import annotations

from datetime import datetime

import pytest

from painter.errors import InvalidInput
from painter.llm import conversation as cv
from painter.llm import model as m
from painter.services import ai_categories as cats
from painter.services import ai_grading as ag
from painter.services import ai_replies as rep
from painter.services.grade_files import parse_grade_file
from painter.services.grading_actions import Editor
from painter.services.grading_groups import create_group, remove_member
from painter.services.grading_rebuild import rebuild_session
from painter.services.grading_records import write_record
from painter.services.grading_session import (
    comment_for, delete_session, export_grades, mark_done, save_session,
)
from painter.storage.chats import ChatStore
from test_grading_session import grade_file, opened, setup  # noqa: F401

DOE, ROE, ANA, POE = "id:501", "id:502", "id:503", "id:504"


@pytest.fixture
def s(setup):  # noqa: F811
    """Doe alone; Roe and Ana a group, Ana with a note of her own; Poe not started."""
    out = opened(setup[0])
    Editor(out, DOE).quick_entry("C1")
    out.state(DOE).note = "edge cases missed"
    Editor(out, DOE).quick_entry("A7")
    Editor(out, DOE).set_instructor("A7", "1.5", "bad source")
    g = create_group(out, [ROE, ANA]).group
    Editor(out, ROE).quick_entry("C1")
    g.note, out.state(ANA).own_note = "good team", "watch names"
    for k in (DOE, ROE):
        assert mark_done(out, k) == []
    return out


def returned(s, **changes) -> str:
    """What a model gives back: everyone's block, with some words replaced."""
    text = ag.done_text(s)
    for was, now in changes.items():
        text = text.replace(was.replace("_", " "), now)
    return text


# ---- whose ----------------------------------------------------------------------------------
def test_a_group_has_one_conversation_and_a_changed_group_another(s):
    assert ag.about_student(s, ROE) == ag.about_student(s, ANA) != ag.about_student(s, DOE)
    before = ag.about_student(s, ROE)
    assert ag.whose(s, ANA)["students"] == [ROE, ANA]
    create_group(s, [ROE, POE])
    assert ag.about_student(s, ROE) != before
    remove_member(s, POE)
    assert ag.about_student(s, ROE) == before and ag.about_student(s, POE).endswith(POE)


def test_a_section_and_the_whole_assignment(s):
    assert ag.about_section(s, False) == "grading:100:7001:section:12"
    assert ag.about_section(s, True) == "grading:100:7001:all"


def test_what_the_model_gets_is_about_that_student_only(s):
    text = ag.student_text(s, DOE)
    assert "Doe, Jane" in text and "edge cases missed" in text and "A7 Other alpha" in text
    assert not any(x in text for x in ("Roe", "Ana", "Poe", "good team"))
    both = ag.student_text(s, ANA)
    assert "good team" in both and "watch names" in both and "Doe" not in both


def test_everyone_done_is_a_grade_file_of_those_done(s, tmp_path):
    path = tmp_path / "x.txt"
    path.write_text(ag.done_text(s), encoding="utf-8")
    gf = parse_grade_file(path)
    assert [e.key for e in gf.students] == [DOE, ROE, ANA]
    assert gf.students[0].comments == comment_for(s, DOE)


# ---- a note ---------------------------------------------------------------------------------
@pytest.mark.parametrize("answer, note", [
    ("Your tests miss **edge cases**.", "Your tests miss edge cases."),
    ("\u201cWell done.\u201d", "Well done."),
    ('He said "yes" and "no"', 'He said "yes" and "no"'),
    ("Here it is:\n\n```\nLine one\nLine two\n```\nShorter?", "Line one\nLine two"),
    ("# Note\n\n\n\nText", "Note\n\nText"),
    ("snake_case and __init__.py stay", "snake_case and __init__.py stay"),
    ("  ", ""),
])
def test_the_note_in_an_answer(answer, note):
    assert ag.note_from(answer) == note


def test_the_category_asks_for_the_words_alone_and_has_no_file():
    c = cv.start(category=cats.NOTE)
    assert cats.header(c).startswith("Category: Grading note\nIf the answer has")
    cats.choose(c, cats.NOTE)
    assert c.waiting == [] and cats.missing(c) == []


# ---- a grade file ---------------------------------------------------------------------------
def test_new_wording_is_found_for_a_student_a_group_and_a_code(s):
    got = ag.compare_grades(s, returned(s, edge_cases_missed="Your tests miss edge cases.",
                                        bad_source="Cite the source",
                                        good_team="You worked well together."))
    doe, group = got.rows
    assert (doe.was, doe.now) == ("edge cases missed", "Your tests miss edge cases.")
    assert doe.codes == {"A7": ("bad source", "Cite the source")} and doe.differs == []
    assert (group.target, group.now) == (ag.GROUP_NOTE, "You worked well together.")
    before = ag.take_in(s, got.rows)
    assert s.state(DOE).note == doe.now and "A7 Other alpha: Cite the source: -1.50" in \
        comment_for(s, DOE)
    assert s.group_of(ROE).note == group.now and s.state(ANA).own_note == "watch names"
    ag.undo(s, before)
    assert ag.compare_grades(s, ag.done_text(s)).rows == [] and s.state(DOE).note == \
        "edge cases missed"


def test_codes_points_and_grades_are_shown_but_never_applied(s):
    text = ag.done_text(s)
    grade = next(x for x in text.splitlines() if x.startswith("grade="))
    text = text.replace(grade, "grade=100", 1).replace(": -1.50", ": -0.50")
    doe = ag.compare_grades(s, text).rows[0]
    assert "It has a grade of 100" in doe.differs[0] and not doe.can
    assert any("-0.50" in x for x in doe.differs) and any("left out" in x for x in doe.differs)
    was = comment_for(s, DOE)
    assert ag.take_in(s, [doe]) == [] and comment_for(s, DOE) == was


def test_an_answer_without_the_score_lines_gives_only_the_note(s):
    r = ag.compare_grades(s, "[STUDENT]\nname=Doe, Jane\nid=501\ncomments=Kinder words\n").rows[0]
    assert r.can and r.now == "Kinder words" and "yours stay" in r.differs[0]


def test_a_members_own_note_and_both_at_once(s):
    r, = ag.compare_grades(s, returned(s, watch_names="Clearer names")).rows
    assert (r.key, r.target, r.now) == (ANA, ag.OWN_NOTE, "Clearer names") and r.can
    text = returned(s, watch_names="Clearer names", good_team="Great team")
    group, ana = sorted(ag.compare_grades(s, text).rows, key=lambda r: r.key == ANA)
    assert group.can and not ana.can and "can't tell where one ends" in ana.why


def test_someone_not_in_the_file_is_named_and_not_a_grade_file_is_refused(s):
    got = ag.compare_grades(s, "[STUDENT]\nname=Nobody\nid=9\ncomments=Hi\n")
    assert got.unknown == ["Nobody"] and got.rows == []
    for text in ("Hello", "[STUDENT]\nid=1\nid=2\n", "[ASSIGNMENT]\nid=1\n"):
        with pytest.raises(InvalidInput):
            ag.compare_grades(s, text)


def test_a_returned_grade_file_is_found_with_or_without_a_block(s):
    c = cv.start()
    for reply in (f"Here:\n\n```text\n{ag.done_text(s)}```\nOK?", f"Here:\n\n{ag.done_text(s)}"):
        x = cv.Exchange(cv.new_id(), cv.now(), "Go", category=cats.GRADES,
                        answers=[cv.Answer(cv.now(), text=reply)])
        c.exchanges.append(x)
        f, = rep.files_in(c, x)
        assert f.grades and ag.compare_grades(s, f.found.text).same == 3
        assert "[STUDENT]" not in rep.shown_text(x, [f])


# ---- done when: it posts, keeps its record and survives a rebuild --------------------------
def test_accepted_wording_keeps_its_record_and_survives_a_rebuild(setup, s):  # noqa: F811
    req, gf = setup
    got = ag.compare_grades(s, returned(s, edge_cases_missed="Your tests miss edge cases.\n\n"
                                        "    Look at empty input.", good_team="Well done, both."))
    ag.take_in(s, got.rows)
    save_session(s)
    assert export_grades(s).problems == []
    assert "Look at empty input." in parse_grade_file(gf).students[0].comments
    now = datetime(2026, 12, 30, 12)
    record = write_record(s, [{"file": gf.name, "problems": ""}], now)
    assert record is not None and "Well done, both." in record.read_text(encoding="utf-8")
    want = {k: comment_for(s, k) for k in (DOE, ROE, ANA)}
    for with_record in (True, False):
        delete_session(s)
        if not with_record:
            record.unlink()
        again = opened(req)
        report = rebuild_session(again)
        assert report.not_rebuilt == [] and {k: comment_for(again, k) for k in want} == want
        assert again.state(DOE).note.split() == s.state(DOE).note.split()


def test_its_session_is_found_from_the_file_alone(setup, s, tmp_path):  # noqa: F811
    save_session(s)
    text = ag.done_text(s)
    assert ag.session_for(text, s.root) == (str(s.grade_file), s.rubric_file)
    assert ag.session_for(text.replace("id=7001", "id=1"), s.root) is None
    assert ag.session_for("[STUDENT]\nid=5\n", s.root) is None


# ---- after posting -----------------------------------------------------------------------------
def chat_about(store, s, key=None, shared=False, sections=None):
    about = ag.about_student(s, key) if key else ag.about_section(s, shared)
    whose = ag.whose(s, key)
    if sections:
        whose["sections"] = sections
    c = cv.start(title=key or "Section", about=about, whose=whose)
    store.save(c)
    return c.id


def row(uid, problems="", sent="9", aid=7001):
    return {"assignment_id": aid, "user_id": uid, "grade_sent": sent, "comment_sent": "",
            "problems": problems}


def test_only_students_canvas_confirmed_are_offered(s, tmp_path):
    store = ChatStore(tmp_path / "chats")
    doe, group, poe = (chat_about(store, s, k) for k in (DOE, ROE, POE))
    section = chat_about(store, s)

    def offered(*rows, there=()):
        got = ag.finished(store.list(), list(rows), [s.grade_file], set(there), s.root)
        return set(got.students), [(i, whole) for i, _, whole in got.sections]
    assert offered(row(501), row(502), row(503, "score is None")) == ({doe}, [(section, False)])
    assert offered(row(501), row(502), row(503)) == ({doe, group}, [(section, False)])
    assert offered(row(501), row(502), row(503), row(504)) == \
        ({doe, group, poe}, [(section, True)])
    assert offered(row(501), there={(7001, 502), (7001, 503), (7001, 504)}) == \
        ({doe, group, poe}, [(section, True)])               # Canvas had theirs already
    assert offered(row(501, aid=8)) == (set(), [])           # another assignment
    assert offered(row(501, "couldn't check")) == (set(), [])
    store.mark(doe, cv.now())
    assert offered(row(501)) == (set(), [(section, False)])  # listed already


def test_one_shared_by_sections_waits_for_the_last(setup, s, tmp_path):  # noqa: F811
    store = ChatStore(tmp_path / "chats")
    shared = chat_about(store, s, shared=True, sections=[12, 13])
    (tmp_path / "B").mkdir()
    other = grade_file(tmp_path / "B")
    other.write_text(other.read_text().replace("id=12", "id=13").replace("id=50", "id=60"))
    every = [row(u) for u in (501, 502, 503, 504)]
    assert not ag.finished(store.list(), every, [s.grade_file], set(), s.root)
    more = [row(u) for u in (601, 602, 603, 604)]
    got = ag.finished(store.list(), every + more, [s.grade_file, other], set(), s.root)
    assert got.sections == [(shared, "Section", True)]


def test_whose_and_who_was_open_are_kept_with_the_conversation(s, tmp_path):
    store = ChatStore(tmp_path)
    c = cv.start(whose=ag.whose(s, ROE), about=ag.about_student(s, ROE))
    c.exchanges = [cv.Exchange(cv.new_id(), cv.now(), "Hi", subject=ag.subject(s, ROE),
                               answers=[cv.Answer(cv.now(), text="x", usage=m.Usage(5, 1))])]
    store.save(c)
    assert store.load(c.id) == c and store.list()[0].whose["students"] == [ROE, ANA]
    store.mark(c.id, "2026")                                 # the list isn't an old one
    assert store.list()[0].to_delete == "2026"
