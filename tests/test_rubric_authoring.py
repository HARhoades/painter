"""Rubric authoring R1a: the engine's new pieces (design 1.3-1.6, 3.4).

Problems with a place, the new fields (derived_from, tests, category tags,
objective and retired), edit operations, lint and saved test cases.
test_rubric_rebuild.py has the acceptance tests on real rubrics.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from painter.rubric import load_rubric, rubric_hash, rubric_to_data
from painter.rubric import edit
from painter.rubric.cases import BROKEN, CANT_RUN, CHANGED, PASSED, run_cases
from painter.rubric.lint import lint
from painter.rubric.model import ERROR, WARNING, Problem

GOLD = Path(__file__).resolve().parent / "golden" / "rubrics"


def small() -> dict:
    """Two capped categories (A 10 with a subcategory, B 10) and an off-the-top C."""
    doc = edit.new_rubric("T-1", "Small", 20).doc
    doc = edit.add_category(doc, "Alpha", 10).doc
    doc = edit.add_category(doc, "Beta", 10).doc
    doc = edit.add_category(doc, "Admin", scoring="off_the_top").doc
    doc = edit.add_subcategory(doc, "A", "Intro", 4).doc
    for name in ("One", "Two", "Three"):
        doc = edit.add_code(doc, "A", name, desc="d").doc
    doc = edit.add_code(doc, "B", "Four", desc="d").doc
    return edit.add_code(doc, "C", "Late", {"kind": "instructor"}, desc="d").doc


def warnings_of(doc) -> list[str]:
    return load_rubric(doc).warnings


# ---- problems with a place ---------------------------------------------------------------
def test_a_problem_is_its_message_and_knows_where_it_is():
    doc = small()
    doc["categories"][0]["cap"] = "ten"
    doc["id"] = "has spaces"                              # a warning too
    check = load_rubric(doc)
    p = next(e for e in check.errors if "cap is" in e)
    assert isinstance(p, Problem) and p == "Category A: cap is 'ten', which isn't a number."
    assert p.where == ("category", "A", "cap") and p.level == ERROR
    assert [x.level for x in check.problems] == [ERROR] * len(check.errors) + \
        [WARNING] * len(check.warnings) and check.warnings


@pytest.mark.parametrize("change, where", [
    (lambda d: d["categories"][0]["codes"][0].update(sub="nope"), ("code", "A1", "sub")),
    (lambda d: d["categories"][0].update(exclusive=[["A1", "B1"]]),
     ("rule", "A", "exclusive", 0)),
    (lambda d: d["categories"][0]["subcategories"][0].update(cap=-1),
     ("sub", "A", "intro", "cap")),
    (lambda d: d.update(total_points=99), ("rubric", "total_points")),
])
def test_errors_point_at_the_field(change, where):
    doc = small()
    change(doc)
    assert where in [e.where for e in load_rubric(doc).errors]


# ---- the new fields ----------------------------------------------------------------------
def test_existing_files_are_written_byte_for_byte_as_before():
    path = GOLD / "ai105-digital-footprint.painter.json"
    text = path.read_text(encoding="utf-8")
    data = rubric_to_data(load_rubric(text).rubric)
    assert json.dumps(data, indent=2, ensure_ascii=False) + "\n" == text


def test_new_fields_are_fields_not_unknown_keys():
    doc = small()
    doc["categories"][0].update(tags=["LO1"], objective="o", retired=["A9"])
    doc["derived_from"] = {"id": "S", "title": "Source", "hash": "h", "copied_on": "2026-12-14"}
    doc["tests"] = [{"name": "n", "sel": {"A1": True}, "expect": {"total": 19}}]
    r = load_rubric(doc).rubric
    assert not r.extra and not r.categories[0].extra
    assert r.categories[0].retired == ["A9"] and r.derived_from.title == "Source"
    assert r.tests[0].expect.total_c == 1900
    assert rubric_to_data(r) == edit.convert(doc).doc


def test_test_cases_that_can_t_be_read_are_kept_as_they_are():
    doc = small()
    doc["tests"] = [{"name": "ok"}, {"name": "bad", "expect": {"total": "lots"}}]
    check = load_rubric(doc)
    assert check.ok and check.rubric.tests == []
    assert any("can't be read" in w for w in check.warnings)
    assert rubric_to_data(check.rubric)["tests"] == doc["tests"]


def test_derived_from_needs_the_source_s_id_and_hash():
    doc = small()
    doc["derived_from"] = {"id": "S"}
    assert any("incomplete" in w for w in warnings_of(doc))
    doc["derived_from"] = "S"
    check = load_rubric(doc)
    assert check.ok and rubric_to_data(check.rubric)["derived_from"] == "S"


def test_category_tags_must_be_text():
    doc = small()
    doc["categories"][0]["tags"] = ["LO1", 7]
    check = load_rubric(doc)
    assert check.rubric.categories[0].tags == ["LO1"]
    assert any("tags must be text" in w for w in check.warnings)


@pytest.mark.parametrize("retired, level, words", [
    (["A1"], "errors", "is still a code"),
    (["B7"], "warnings", "isn't one of this category's codes"),
    (["A9", "a9"], "warnings", "listed twice"),
])
def test_retired_codes_are_checked(retired, level, words):
    doc = small()
    doc["categories"][0]["retired"] = retired
    assert any(words in m for m in getattr(load_rubric(doc), level))


@pytest.mark.parametrize("rid, words", [("SI105 lab/4", "characters other than"),
                                        ("x" * 61, "longer than 60")])
def test_ids_that_make_poor_file_names_are_warned_about(rid, words):
    doc = small()
    doc["id"] = rid
    check = load_rubric(doc)
    assert check.ok and any(words in w for w in check.warnings)


def test_the_hash_ignores_key_order_and_unknown_keys():
    doc = small()
    shuffled = json.loads(json.dumps(doc))
    shuffled["categories"][0] = dict(reversed(list(shuffled["categories"][0].items())))
    shuffled["x-anything"] = 1
    assert rubric_hash(load_rubric(shuffled).rubric) == rubric_hash(load_rubric(doc).rubric)


# ---- edit operations -----------------------------------------------------------------------
def test_operations_never_change_the_document_given():
    doc = small()
    before = copy.deepcopy(doc)
    for result in (edit.delete_code(doc, "A1"), edit.add_code(doc, "B", "x"),
                   edit.move_to_category(doc, "A2", "B"), edit.set_field(doc, ("rubric",),
                                                                         "title", "New")):
        assert result.doc != doc
    assert doc == before


def test_letters_go_on_after_z():
    doc = edit.new_rubric("T", "T").doc
    for _ in range(27):
        doc = edit.add_category(doc).doc
    assert [c["id"] for c in doc["categories"]][-2:] == ["Z", "AA"]


def test_next_code_skips_retired_and_former_codes():
    doc = edit.delete_code(small(), "A3").doc
    assert edit.next_code(doc, "A") == "A4"
    doc = edit.set_field(doc, ("code", "A1"), "aliases", ["A7"]).doc
    assert edit.next_code(doc, "A") == "A8"
    with pytest.raises(edit.EditError, match="retired or former"):
        edit.add_code(doc, "A", "again", code="A3")


def test_deleting_a_code_retires_it_and_clears_every_reference():
    doc = edit.set_field(small(), ("category", "A"), "exclusive", [["A1", "A2"]]).doc
    doc = edit.set_field(doc, ("category", "A"), "limits",
                         [{"codes": ["A1", "A2"], "max": 1}]).doc
    doc = edit.set_field(doc, ("code", "A3"), "covers", ["A1-A2"]).doc
    res = edit.delete_code(doc, "A2")
    a = res.doc["categories"][0]
    assert a["retired"] == ["A2"] and "exclusive" not in a and "limits" not in a
    assert a["codes"][-1]["covers"] == ["A1"]
    assert len(res.messages) == 4 and load_rubric(res.doc).ok


def test_undo_of_a_delete_takes_the_id_off_the_retired_list():
    doc = small()
    item = copy.deepcopy(doc["categories"][0]["codes"][1])
    gone = edit.delete_code(doc, "A2").doc
    back = edit.restore_code(gone, "A", item, 1).doc
    assert back == doc


def test_off_the_top_drops_the_cap_and_refuses_subcategories():
    doc = small()
    res = edit.set_field(doc, ("category", "B"), "scoring", "off_the_top")
    assert "cap" not in res.doc["categories"][1] and res.messages
    with pytest.raises(edit.EditError, match="subcategories"):
        edit.set_field(doc, ("category", "A"), "scoring", "off_the_top")


def test_moving_a_code_under_another_heading_and_place():
    doc = edit.move(small(), ("code", "A3"), 0, sub="intro").doc
    first = doc["categories"][0]["codes"][0]
    assert first["code"] == "A3" and first["sub"] == "intro"


def test_ids_can_t_be_set_directly():
    with pytest.raises(edit.EditError):
        edit.set_field(small(), ("code", "A1"), "code", "A9")


def test_renumbering_twice_keeps_the_mapping_back_to_the_source():
    doc = edit.duplicate(small(), "T-2", "Copy", "2026-12-14").doc
    doc = edit.delete_code(doc, "A1").doc
    doc = edit.renumber(doc).doc                         # A2->A1, A3->A2
    assert doc["derived_from"]["renumbered"] == {"A2": "A1", "A3": "A2"}
    doc = edit.delete_code(doc, "A1").doc                # the source's A2 is gone
    res = edit.renumber(doc)                             # A2->A1
    assert res.plan == {"A2": "A1"}
    assert res.doc["derived_from"]["renumbered"] == {"A3": "A1"}


def test_duplicate_names_its_source_and_drops_former_codes():
    doc = edit.set_field(small(), ("code", "A1"), "aliases", ["Z1"]).doc
    doc = edit.delete_code(doc, "A3").doc
    doc = edit.save_case(doc, "none", {}).doc
    res = edit.duplicate(doc, "T-2", "Copy", "2026-12-14")
    d = res.doc["derived_from"]
    assert d == {"id": "T-1", "title": "Small", "copied_on": "2026-12-14",
                 "hash": rubric_hash(load_rubric(doc).rubric)}
    assert "aliases" not in res.doc["categories"][0]["codes"][0]
    assert res.doc["categories"][0]["retired"] == ["A3"] and res.doc["tests"]


def test_only_painter_documents_are_edited_and_others_convert():
    page = (GOLD / "synthetic-page.json").read_text(encoding="utf-8")
    with pytest.raises(edit.EditError, match="convert it first"):
        edit.add_category(json.loads(page))
    res = edit.convert(page)
    assert res.doc["schema"] == "painter.rubric/1" and res.messages


# ---- lint --------------------------------------------------------------------------------------
def lint_of(doc) -> list[str]:
    return [str(p) for p in lint(load_rubric(doc).rubric)]


@pytest.mark.parametrize("change, words", [
    (lambda d: d["categories"][0]["codes"][0].update(
        sub="intro", deduction={"kind": "per", "points": 5}), "one occurrence"),
    (lambda d: d["categories"][0]["codes"][0].update(
        deduction={"kind": "per", "points": 2, "max_points": 1}), "less than one deduction"),
    (lambda d: d["categories"][0]["codes"][0].update(
        deduction={"kind": "per", "points": 1, "max_count": 2, "max_points": 5}),
     "never reaches"),
    (lambda d: d["categories"][0]["codes"][0].update(
        deduction={"kind": "instructor", "max": 12}), "maximum (12.00) is more than its cap"),
    (lambda d: d["categories"][0]["codes"][1].update(name="One"), "same name as A1"),
    (lambda d: d["categories"][0]["codes"][1].update(name=""), "has no name"),
    (lambda d: d["categories"][0]["codes"][1].pop("desc"), "has no description"),
    (lambda d: d.pop("deduction_rules"), "deduction rules (minimum and increment) are empty"),
])
def test_each_lint_warning(change, words):
    doc = small()
    assert not lint_of(doc)
    change(doc)
    assert any(words in w for w in lint_of(doc)), lint_of(doc)


def test_covers_in_a_circle_and_in_its_own_group():
    doc = edit.set_field(small(), ("code", "A1"), "covers", ["A2"]).doc
    doc = edit.set_field(doc, ("code", "A2"), "covers", ["A1"]).doc
    doc = edit.set_field(doc, ("category", "A"), "exclusive", [["A1", "A2"]]).doc
    found = lint_of(doc)
    assert sum("in a circle" in w for w in found) == 1
    assert any("in its own exclusive group" in w for w in found)


def test_lint_problems_say_where_they_are():
    doc = small()
    doc["categories"][0]["codes"][1].pop("desc")
    assert [p.where for p in lint(load_rubric(doc).rubric)] == [("code", "A2", "desc")]


# ---- saved test cases ----------------------------------------------------------------------------
def test_a_saved_case_passes_then_shows_what_moved():
    doc = edit.save_case(small(), "two off", {"A1": True, "B1": True}).doc
    assert [r.state for r in run_cases(load_rubric(doc).rubric)] == [PASSED]
    doc = edit.set_field(doc, ("category", "B"), "cap", 0.5).doc
    doc = edit.set_field(doc, ("rubric",), "total_points", 10.5).doc
    res = run_cases(load_rubric(doc).rubric)[0]
    assert res.state == CHANGED and res.moved == {"B": (900, 0)}
    assert "total 18.00 → 9.00" in res.reason


def test_saving_a_case_again_accepts_its_new_totals():
    doc = edit.save_case(small(), "c", {"A1": True}).doc
    doc = edit.set_field(doc, ("code", "A1"), "deduction", {"kind": "fixed", "points": 2}).doc
    res = edit.save_case(doc, "c", {"A1": True})
    assert res.messages == ["Test case 'c' updated."] and len(res.doc["tests"]) == 1
    assert run_cases(load_rubric(res.doc).rubric)[0].state == PASSED


@pytest.mark.parametrize("sel, state, words", [
    ({"A1": 2}, BROKEN, "doesn't fit its kind"),
    ({"Q1": True}, BROKEN, "isn't a code"),
    ({"C1": {"points": "x"}}, BROKEN, "C1"),
])
def test_cases_that_can_t_score_are_broken(sel, state, words):
    doc = small()
    doc["tests"] = [{"name": "c", "sel": sel, "expect": {"total": 20}}]
    res = run_cases(load_rubric(doc).rubric)[0]
    assert res.state == state and words in res.reason


def test_cases_without_a_total_or_on_a_draft_can_t_run():
    doc = small()
    doc["tests"] = [{"name": "c", "sel": {}}]
    check = load_rubric(doc)
    assert run_cases(check.rubric)[0].state == CANT_RUN
    assert any("no expected total" in w for w in check.warnings)
    doc["total_points"] = 99
    check = load_rubric(doc)
    assert [r.reason for r in run_cases(check.rubric, ready=check.ok)] == \
        ["the rubric has errors"]
    with pytest.raises(edit.EditError, match="errors"):
        edit.save_case(doc, "d", {})


def test_removing_a_subcategory_keeps_its_codes_and_a_category_must_be_empty():
    doc = edit.move(small(), ("code", "A1"), 0, sub="intro").doc
    res = edit.delete_subcategory(doc, "A", "intro")
    a = res.doc["categories"][0]
    assert "subcategories" not in a and "sub" not in a["codes"][0]
    assert "A1 now straight" in res.messages[1]
    with pytest.raises(edit.EditError, match="still has codes"):
        edit.delete_category(doc, "B")
    gone = edit.delete_category(edit.delete_code(doc, "B1").doc, "B").doc
    assert [c["id"] for c in gone["categories"]] == ["A", "C"]
