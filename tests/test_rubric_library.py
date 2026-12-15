"""Rubric authoring R1b: the rubric folder, where a rubric is used, the authoring
services and `painter rubric new | show | try` (plan, phase R1b)."""
from __future__ import annotations

from datetime import date, datetime
import json
from pathlib import Path
import shutil

import pytest

from painter.config import Settings
from painter.errors import InvalidInput, LibraryUnavailable, RubricFileError
from painter.rubric import edit, format_comment, load_rubric, rubric_hash, score_member
from painter.rubric.comment import SINGLE_LABEL
from painter.services.rubric_authoring import (
    INSTRUCTOR_SCORED, NewRubric, SaveRequest, adopt_converted, close_gaps, course_prefix,
    delete_rubric, duplicate_rubric, new_document, new_rubric, open_rubric, rename_rubric,
    save_rubric, suggest_id,
)
from painter.services.rubric_tryit import try_codes
from painter.services.rubric_usage import Usage, grades_roots, scan_usage
from painter.storage import grading_store as store
from painter.storage.notebank import notes_path, read_notes, update_notes
from painter.storage.rubriclib import RubricLibrary, next_term_id, read_doc

GOLD = Path(__file__).resolve().parent / "golden" / "rubrics"
DASHBOARD = "si105-usma-dashboard.json"


@pytest.fixture
def folder(tmp_path) -> Path:
    f = tmp_path / "Rubrics"
    f.mkdir()
    return f


def painter_copy(folder: Path, name: str = DASHBOARD) -> Path:
    """A golden rubric saved in Painter's format in the folder."""
    lib = RubricLibrary(folder)
    return lib.create(read_doc(GOLD / name))


def with_notes(rubric_file: Path, rubric_id: str, codes: dict) -> Path:
    path = notes_path(rubric_file, rubric_id)
    update_notes(path, rubric_id, lambda d: d.update(codes=codes))
    return path


def session_file(root: Path, rubric_id: str, name: str = "7001_11_x.json") -> Path:
    path = store.sessions_dir(root) / name
    store.write_json(path, {"schema": store.SESSION_SCHEMA, "rubric": {"data": {"id": rubric_id}}})
    return path


def record_file(root: Path, rubric_id: str) -> Path:
    path = store.records_dir(root) / "100_7001_11_20261210-120000.json"
    store.write_json(path, {"schema": store.RECORD_SCHEMA, "rubric": {"id": rubric_id},
                            "assignment": {"id": 7001}, "section": {"id": 11},
                            "posted_at": "2026-12-10T12:00:00"})
    return path


# ---- the folder ------------------------------------------------------------------------------
def test_no_folder_or_a_missing_one_is_reported(tmp_path):
    with pytest.raises(LibraryUnavailable, match="No rubric folder"):
        RubricLibrary("")
    with pytest.raises(LibraryUnavailable, match="isn't there"):
        RubricLibrary(tmp_path / "gone").rubrics()


def test_the_list_shows_every_file_and_why_one_isn_t_a_rubric(folder):
    shutil.copy(GOLD / "synthetic-page.json", folder / "old-page.json")
    painter_copy(folder)
    (folder / "notes.json").write_text("{\"not\": \"a rubric\"}", encoding="utf-8")
    (folder / "_deleted").mkdir()
    shutil.copy(GOLD / DASHBOARD, folder / "_deleted" / "gone.json")
    rows = RubricLibrary(folder).rubrics()
    assert [r.path.name for r in rows] == ["notes.json", "si-105-usma-dashboard.json",
                                           "old-page.json"]
    bad, dash, page = rows
    assert bad.problem and not bad.ready
    assert dash.ready and dash.codes == 55 and dash.categories == 7 and dash.points == 50
    assert dash.painter_format and not page.painter_format and dash.gaps


def test_a_saved_rubric_is_written_as_the_editor_writes_it(folder):
    path = painter_copy(folder)
    text = path.read_bytes().decode("utf-8")
    assert "\r" not in text and text.endswith("}\n") and text.startswith('{\n  "schema"')
    assert json.loads(text) == read_doc(GOLD / DASHBOARD)


def test_new_files_never_take_an_existing_name(folder):
    lib = RubricLibrary(folder)
    first = lib.create(new_document(NewRubric(folder, "Lab 4")))
    second = lib.create(new_document(NewRubric(folder, "Lab 4")))
    assert (first.name, second.name) == ("lab-4.json", "lab-4-2.json")


# ---- new, duplicate, rename, delete ------------------------------------------------------------
def test_new_rubrics_start_in_one_of_three_shapes(folder):
    path = new_rubric(NewRubric(folder, "SI105 Lab 4", "SI105-AY27-1-lab-4", 50,
                                INSTRUCTOR_SCORED))
    check = load_rubric(path.read_text(encoding="utf-8"))
    assert check.ok and check.rubric.id == "SI105-AY27-1-lab-4"
    assert [c.scoring for c in check.rubric.categories] == ["capped", "off_the_top"]
    assert load_rubric(new_document(NewRubric(folder, "x", shape="codes"))).ok
    assert new_document(NewRubric(folder, "x", shape="empty"))["categories"] == []
    with pytest.raises(InvalidInput):
        new_rubric(NewRubric(folder, "  "))


def test_suggested_ids_start_with_the_course_number_year_and_semester_only():
    assert course_prefix("AI105-COMPUTING-FUNDAMENTALS-2027-1-MERG", "AI105 Computing "
                         "Fundamentals", "2027-1") == "AI105-AY27-1"
    assert course_prefix("SI 105", "Information Technology", "AY 28-2") == "SI105-AY28-2"
    assert course_prefix("MA104", "Calculus", "") == "MA104"
    assert course_prefix("", "", "") == ""
    assert suggest_id("AI105-AY27-1", "Lab 4: Pivot Tables") == "AI105-AY27-1-lab-4-pivot-tables"
    assert suggest_id("", "Lab 4") == "lab-4"
    long = suggest_id("AI105-AY27-1", "A very long title that goes on about the assignment "
                                      "and its many parts")
    assert len(long) <= 60 and long.startswith("AI105-AY27-1-a-very-long") and \
        not long.endswith("-")


def test_the_next_term():
    assert next_term_id("SI105-AY27-1-lab-4") == "SI105-AY27-2-lab-4"
    assert next_term_id("SI105-AY27-2-lab-4") == "SI105-AY28-1-lab-4"
    assert next_term_id("lab-4") == "lab-4-copy"


def test_duplicate_names_its_source_and_copies_its_saved_notes(folder):
    path = painter_copy(folder)
    with_notes(path, "SI105-USMA-dashboard-50", {"E9": [{"text": "x", "points": "1"}]})
    new = duplicate_rubric(path, folder, "Dashboard AY27-2", "SI105-AY27-2-dashboard",
                           today=date(2026, 12, 14))
    doc = json.loads(new.read_text(encoding="utf-8"))
    assert doc["derived_from"] == {"id": "SI105-USMA-dashboard-50", "title": "SI 105 USMA Dashboard",
                                   "hash": rubric_hash(load_rubric(read_doc(path)).rubric),
                                   "copied_on": "2026-12-14"}
    assert read_notes(notes_path(new, "SI105-AY27-2-dashboard"))["codes"] == \
        {"E9": [{"text": "x", "points": "1"}]}
    assert not any("aliases" in c for cat in doc["categories"] for c in cat["codes"])


def test_rename_keeps_the_id_and_moves_the_choices(folder):
    path = painter_copy(folder)
    s = Settings(rubric_choices={"7001": str(path), "7002": "elsewhere.json"},
                 last_grading={"grade_file": "g.txt", "rubric": str(path)})
    new = rename_rubric(s, path, folder, "Dashboard (AY27)")
    assert not path.exists() and new.name == "dashboard-ay27.json"
    doc = json.loads(new.read_text(encoding="utf-8"))
    assert doc["title"] == "Dashboard (AY27)" and doc["id"] == "SI105-USMA-dashboard-50"
    assert s.rubric_choices == {"7001": str(new), "7002": "elsewhere.json"}
    assert s.last_grading["rubric"] == str(new)


def test_delete_moves_the_file_aside(folder):
    path = painter_copy(folder)
    gone = delete_rubric(path, folder)
    assert not path.exists() and gone.parent.name == "_deleted" and gone.exists()
    assert RubricLibrary(folder).rubrics() == []
    again = RubricLibrary(folder).delete(painter_copy(folder), datetime(2026, 1, 1))
    twice = RubricLibrary(folder).delete(painter_copy(folder), datetime(2026, 1, 1))
    assert again != twice and again.name.endswith("-20260101-000000.json")


# ---- where a rubric is used ------------------------------------------------------------------
def test_usage_finds_choices_by_file_and_grading_by_id(folder, tmp_path):
    path = painter_copy(folder)
    root = tmp_path / "grades"
    s1 = session_file(root, "SI105-USMA-dashboard-50")
    session_file(root, "other-rubric", "7002_11_y.json")
    (store.sessions_dir(root) / "broken.json").write_text("{", encoding="utf-8")
    rec = record_file(root, "SI105-USMA-dashboard-50")
    s = Settings(rubric_choices={"7001": str(path)}, grades_folder=str(root))
    idx = scan_usage(s, grades_roots(s))
    u = idx.of(path, "SI105-USMA-dashboard-50")
    assert (u.choices, u.sessions, u.records) == (["7001"], [s1], [rec])
    assert u.in_use and u.graded and len(idx.warnings) == 1
    assert u.text() == "Chosen for 1 assignment; used by 1 grading session and 1 record"
    assert not idx.of(folder / "x.json", "nobody").in_use


def test_a_pin_from_a_choice_alone_ends_when_the_choice_moves(folder, tmp_path):
    path = painter_copy(folder)
    s = Settings(rubric_choices={"7001": str(path)})
    idx = scan_usage(s, [])
    assert idx.of(path, "SI105-USMA-dashboard-50").in_use
    assert not idx.pinned_after_choice_moves(path, "SI105-USMA-dashboard-50", 7001)
    session_file(tmp_path / "g", "SI105-USMA-dashboard-50")
    idx = scan_usage(s, [tmp_path / "g"])
    assert idx.pinned_after_choice_moves(path, "SI105-USMA-dashboard-50", 7001)


def test_two_files_with_one_id_and_different_versions_are_flagged(folder):
    path = painter_copy(folder)
    doc = edit.set_field(read_doc(path), ("category", "A"), "cap", 9).doc
    doc = edit.set_field(doc, ("rubric",), "total_points", 49).doc
    other = RubricLibrary(folder).create(edit.set_field(doc, ("rubric",), "title", "B").doc)
    copy = RubricLibrary(folder).create(edit.set_field(read_doc(path), ("rubric",), "title",
                                                       "C").doc)
    opened = open_rubric(path)
    assert opened.same_id == [other] and copy not in opened.same_id


# ---- saving ---------------------------------------------------------------------------------------
def test_a_browser_grader_file_is_saved_beside_itself(folder):
    original = folder / "dashboard.json"
    shutil.copy(GOLD / DASHBOARD, original)
    before = original.read_bytes()
    opened = open_rubric(original)
    assert opened.converted
    saved = save_rubric(SaveRequest(original, opened.doc, opened.mtime))
    assert saved.path.name == "dashboard.painter.json" and saved.converted_from == original
    assert original.read_bytes() == before and saved.check.ok
    s = Settings(rubric_choices={"7001": str(original)})
    gone = adopt_converted(s, original, saved.path, folder)
    assert s.rubric_choices == {"7001": str(saved.path)} and gone.parent.name == "_deleted"


def test_a_file_changed_since_it_was_opened_is_not_overwritten(folder):
    path = painter_copy(folder)
    opened = open_rubric(path)
    path.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    import os
    os.utime(path, (opened.mtime + 5, opened.mtime + 5))
    with pytest.raises(RubricFileError, match="changed by another program"):
        save_rubric(SaveRequest(path, opened.doc, opened.mtime))


def test_changing_the_id_moves_the_notes_unless_the_rubric_is_in_use(folder):
    path = painter_copy(folder)
    with_notes(path, "SI105-USMA-dashboard-50", {"E9": []})
    doc = edit.set_field(read_doc(path), ("rubric",), "id", "SI105-AY27-1-dashboard").doc
    with pytest.raises(InvalidInput, match="in use"):
        save_rubric(SaveRequest(path, doc, original_id="SI105-USMA-dashboard-50",
                                usage=Usage(choices=["7001"])))
    saved = save_rubric(SaveRequest(path, doc, original_id="SI105-USMA-dashboard-50"))
    assert saved.notes_moved
    assert notes_path(path, "SI105-AY27-1-dashboard").exists()
    assert not notes_path(path, "SI105-USMA-dashboard-50").exists()


def test_saving_reports_the_test_cases_whose_totals_moved(folder):
    path = painter_copy(folder)
    doc = edit.save_case(read_doc(path), "one", {"D7": True}).doc
    save_rubric(SaveRequest(path, doc))
    doc = edit.set_field(doc, ("code", "D7"), "deduction", {"kind": "fixed", "points": 2}).doc
    saved = save_rubric(SaveRequest(path, doc))
    assert [c.name for c in saved.moved] == ["one"]


def test_closing_gaps_renumbers_codes_and_their_notes(folder):
    path = painter_copy(folder, "synthetic-page.json")
    doc = edit.delete_code(read_doc(path), "A1").doc
    path.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    rid = doc["id"]
    with_notes(path, rid, {"A3": [{"text": "kept"}]})
    with pytest.raises(InvalidInput, match="in use"):
        close_gaps(path, Usage(choices=["1"]))
    plan = close_gaps(path, Usage())
    assert plan["A2"] == "A1" and plan["A3"] == "A2"
    assert read_notes(notes_path(path, rid))["codes"] == {"A2": [{"text": "kept"}]}
    assert close_gaps(path, Usage()) == {}


# ---- trying codes ----------------------------------------------------------------------------------
def test_a_try_out_follows_the_grade_screen_s_rules():
    r = load_rubric((GOLD / DASHBOARD).read_text(encoding="utf-8")).rubric
    out = try_codes(r, ["A1", "A7", "D7", "Q9"])
    assert out.sel == {"A7": True, "D7": True} and out.unknown == ["Q9"]
    assert any("Cleared A1" in m for m in out.messages)
    expected = score_member(r, {"A7": True, "D7": True})
    assert out.comment == format_comment(expected, "", SINGLE_LABEL)


def test_a_try_out_takes_instructor_points_and_a_note():
    r = load_rubric((GOLD / "si105-create-an-application.json").read_text(encoding="utf-8")).rubric
    out = try_codes(r, ["A1=1.5:Missing part"])
    assert out.sel == {"A1": {"points": "1.5", "note": "Missing part"}}
    assert "A1 Application Quality: Missing part: -1.50" in out.comment


# ---- the command line -----------------------------------------------------------------------------
def test_rubric_new_show_and_try(run_cli, folder):
    code, out, _ = run_cli("rubric", "new", "SI105 Lab 4", "--folder", str(folder),
                           "--id", "SI105-AY27-1-lab-4", "--points", "50", "--start", "instructor")
    made = folder / "si105-lab-4.json"
    assert code == 0 and f"Made {made}" in out
    code, out, _ = run_cli("rubric", "show", str(made))
    assert code == 0 and "SI105 Lab 4  [SI105-AY27-1-lab-4]" in out and "(off the top)" in out
    code, out, _ = run_cli("rubric", "try", str(GOLD / DASHBOARD), "D7", "E7")
    assert code == 0 and out.startswith("Score: 48/50\nD7 Cohorts: minor error: -1.00")
    code, out, err = run_cli("rubric", "try", str(GOLD / DASHBOARD), "Q9")
    assert code == 1 and "Q9 isn't a code" in err


def test_rubric_show_says_when_a_rubric_can_t_be_graded_with(run_cli, tmp_path):
    doc = read_doc(GOLD / DASHBOARD)
    doc["total_points"] = 99
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(doc), encoding="utf-8")
    code, out, _ = run_cli("rubric", "show", str(bad))
    assert code == 1 and "1 problem(s) that stop grading" in out
    code, _, err = run_cli("rubric", "show", str(tmp_path / "missing.json"))
    assert code == 2 and "no such file" in err


def test_rubric_new_needs_a_folder_that_is_there(run_cli, tmp_path):
    code, _, err = run_cli("rubric", "new", "Lab", "--folder", str(tmp_path / "nope"))
    assert code == 5 and "isn't there" in err
