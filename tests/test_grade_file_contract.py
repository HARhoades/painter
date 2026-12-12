"""The grade-file contract (rubric grading phase G0).

Painter and the standalone browser grader exchanged grade files until the page
was retired (G6). tests/golden/grade_files holds the inputs, what the page read
and wrote for each (page/, committed when the page still ran: the fixed
reference now) and what Painter writes for each (painter/, from
make_painter_exports.py). These tests hold Painter to it, so grade files
written by either still read the same:

- both read the same students, grades and comments from every file Painter accepts;
- every file the page exports reads back as written and plans cleanly;
- the page reads Painter's own edits back as written;
- the two known differences (a comment line that starts like a key, a key
  Painter doesn't know) stay refused by Painter, with the line named.

Also course= in [ASSIGNMENT]: written by grades new, optional when reading,
and a file can't be posted to another course.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from conftest import BASE
from painter.canvas.client import Canvas
from painter.services.grade_files import GradeFileError, parse_grade_file, render_grade_file
from painter.services.grading import plan_grades

GOLD = Path(__file__).resolve().parent / "golden" / "grade_files"
INPUTS = sorted(p.name for p in (GOLD / "inputs").glob("*.txt"))
UPDATES = json.loads((GOLD / "updates.json").read_text(encoding="utf-8"))
REFUSED = {  # input -> (line, words in Painter's error): the known differences
    "04_key_lookalike.txt": (16, "'grade' appears twice"),
    "05_unknown_key.txt": (10, "unexpected line: 'sis_id=A2-8-SIS'"),
}
ACCEPTED = [n for n in INPUTS if n not in REFUSED]


def stem(name: str) -> str:
    return name[:-len(".txt")]


def norm(comments: str) -> str:
    """Comments as Painter reads them: each line stripped, ends trimmed."""
    return "\n".join(ln.strip() for ln in comments.strip().splitlines()).strip()


def page_parse(name: str, kind: str = "parse") -> dict[str, dict]:
    rows = json.loads((GOLD / "page" / f"{stem(name)}.{kind}.json").read_text(encoding="utf-8"))
    return {r["id"]: r for r in rows}


def painter_students(path: Path) -> dict[str, tuple]:
    return {e.id: (e.name, e.grade, e.comments) for e in parse_grade_file(path).students}


def exporter():
    spec = importlib.util.spec_from_file_location("make_painter_exports",
                                                  GOLD / "make_painter_exports.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_every_input_is_covered():
    assert set(UPDATES) == set(INPUTS)
    assert set(REFUSED) < set(INPUTS)
    for name in INPUTS:
        assert (GOLD / "page" / f"{stem(name)}.parse.json").exists()
        assert (GOLD / "page" / f"{stem(name)}.export.txt").exists()


# ---- reading ---------------------------------------------------------------------
@pytest.mark.parametrize("name", ACCEPTED)
def test_page_and_painter_read_the_same(name):
    page = page_parse(name)
    painter = painter_students(GOLD / "inputs" / name)
    assert set(page) == set(painter)
    for sid, (pname, grade, comments) in painter.items():
        assert (page[sid]["name"], page[sid]["grade"]) == (pname, grade)
        assert norm(page[sid]["comments"]) == comments


@pytest.mark.parametrize("name", sorted(REFUSED))
def test_painter_refuses_the_known_differences(name):
    line, words = REFUSED[name]
    with pytest.raises(GradeFileError) as exc:
        parse_grade_file(GOLD / "inputs" / name)
    assert f"{name}:{line}:" in str(exc.value) and words in str(exc.value)


def test_the_page_keeps_a_key_lookalike_as_comment_text():
    """Why the page must refuse such lines too (its side of G0)."""
    roe = page_parse("04_key_lookalike.txt")["502"]
    assert roe["comments"].endswith("Grade = 0 because no file was submitted.")


# ---- the page's exports ----------------------------------------------------------
@pytest.mark.parametrize("name", ACCEPTED)
def test_page_exports_read_back_as_written(name):
    before = painter_students(GOLD / "inputs" / name)
    after = painter_students(GOLD / "page" / f"{stem(name)}.export.txt")
    assert set(after) == set(before)
    for sid, (pname, grade, comments) in after.items():
        want = UPDATES[name].get(sid)
        if want:
            assert (grade, comments) == (want["grade"], norm(want["comments"]))
        else:
            assert (pname, grade, comments) == before[sid]


def test_page_exports_drop_the_bom_and_keep_crlf():
    raw = (GOLD / "page" / "02_old_crlf_bom.export.txt").read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    assert raw.count(b"\r\n") == raw.count(b"\n")


@pytest.mark.parametrize("name", ACCEPTED)
def test_page_exports_plan_cleanly(fake_canvas, name):
    path = GOLD / "page" / f"{stem(name)}.export.txt"
    plans = plan_grades(Canvas(BASE, "test-token"), [path])
    assert plans.errors == []
    (plan,) = plans.plans
    graded = {int(sid) for sid, (_, grade, _c) in painter_students(path).items() if grade}
    assert {it.user_id for it in plan.to_send} == graded


@pytest.mark.parametrize("name", sorted(REFUSED))
def test_page_exports_of_refused_files_stay_refused(fake_canvas, name):
    plans = plan_grades(Canvas(BASE, "test-token"), [GOLD / "page" / f"{stem(name)}.export.txt"])
    assert plans.plans == [] and len(plans.errors) == 1


# ---- Painter's exports, read by the page -----------------------------------------
@pytest.mark.parametrize("name", ACCEPTED)
def test_painter_exports_are_current(name):
    """painter/*.txt is what Painter writes today; rerun make_painter_exports.py
    if this fails after a deliberate change (the page is retired, so the
    page/*.reads-painter.json goldens can't be regenerated: keep the format)."""
    text = exporter().painter_export(name, UPDATES[name])
    assert text.encode("utf-8") == (GOLD / "painter" / name).read_bytes()


@pytest.mark.parametrize("name", ACCEPTED)
def test_the_page_reads_painter_exports_as_written(name):
    page = page_parse(name, "reads-painter")
    for sid, want in UPDATES[name].items():
        assert page[sid]["grade"] == want["grade"]
        assert norm(page[sid]["comments"]) == norm(want["comments"])


# ---- course= ---------------------------------------------------------------------
def test_course_is_read_when_there_and_optional():
    assert parse_grade_file(GOLD / "inputs" / "01_new_blank.txt").course_id == 100
    assert parse_grade_file(GOLD / "inputs" / "02_old_crlf_bom.txt").course_id is None
    assert parse_grade_file(GOLD / "page" / "01_new_blank.export.txt").course_id == 100


def test_render_writes_course_after_the_assignment_id():
    text = render_grade_file({"id": 7001, "name": "DATE Scenario"}, "DATE",
                             {"id": 12, "name": "A2-8"}, "Rhoades", [], course_id=100)
    assert text.splitlines()[:5] == ["[ASSIGNMENT]", "title=DATE Scenario", "id=7001",
                                     "course=100", ""]
    assert "course=" not in render_grade_file(None, "DATE", {"id": 12, "name": "A2-8"},
                                              "Rhoades", [])


def test_grades_new_writes_the_course(fake_canvas, run_cli, tmp_path):
    code, out, err = run_cli("--base-url", BASE, "--course", "100", "--make-grade-files",
                             "--assignment", "7001", "--grade-file-dir", str(tmp_path))
    assert code == 0, err
    files = sorted(tmp_path.glob("*.txt"))
    assert files and all(parse_grade_file(f).course_id == 100 for f in files)


def with_course(tmp_path, course: int) -> Path:
    text = (GOLD / "inputs" / "01_new_blank.txt").read_text(encoding="utf-8")
    p = tmp_path / "graded.txt"
    p.write_text(text.replace("course=100", f"course={course}")
                 .replace("grade=\ncomments=\n", "grade=9\ncomments=Good.\n", 1),
                 encoding="utf-8")
    return p


def test_a_file_for_another_course_is_refused(fake_canvas, tmp_path):
    plans = plan_grades(Canvas(BASE, "test-token"), [with_course(tmp_path, 999)], course_id=100)
    assert plans.plans == []
    assert plans.errors == ["graded.txt: the file is for course 999, not course 100; "
                            "it can't be posted here"]


def test_the_file_names_its_course_without_a_section_lookup(fake_canvas, tmp_path):
    plans = plan_grades(Canvas(BASE, "test-token"), [with_course(tmp_path, 100)])
    assert plans.errors == [] and plans.plans[0].course_id == 100
    assert not [c for c in fake_canvas.calls if "/sections/12" in c[1]]


def test_a_course_that_does_not_exist_is_an_error_not_a_crash(fake_canvas, tmp_path):
    plans = plan_grades(Canvas(BASE, "test-token"), [with_course(tmp_path, 999)])
    assert plans.plans == [] and len(plans.errors) == 1
    assert "course 999" in plans.errors[0]
