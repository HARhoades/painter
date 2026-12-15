"""Rubric authoring R1a: acceptance tests (design 4.1).

Real rubrics rebuilt from blank with painter.rubric.edit give exactly the
rubric that was graded with, and grade the same; a fixture built the same way
uses every feature and is checked byte for byte; random edits always save and
reload unchanged. The .ops.json files are lists of edit operations
(tests/golden/rubrics/authoring/make_ops.py wrote those for the goldens).
"""
from __future__ import annotations

import json
from pathlib import Path

from hypothesis import HealthCheck, given, settings, strategies as st
import pytest

from painter.rubric import load_rubric, parse_comment, rubric_hash, rubric_to_data
from painter.rubric import edit
from painter.rubric.cases import BROKEN, PASSED, run_cases
from test_rubric_parity import run_case

GOLD = Path(__file__).resolve().parent / "golden" / "rubrics"
AUTHORING = GOLD / "authoring"
REBUILT = ["si105-usma-dashboard", "ai105-digital-footprint.painter", "ai105-strategic-proposal",
           "si105-create-an-application", "si105-incremental-game", "synthetic-page"]


def apply_ops(ops: list[dict]) -> dict:
    doc = None
    for step in ops:
        args = dict(step.get("args", {}))
        if "where" in args:
            args["where"] = tuple(args["where"])
        fn = getattr(edit, step["op"])
        res = fn(**args) if doc is None else fn(doc, **args)
        assert step.get("made") in (None, res.made), (step, res.made)
        doc = res.doc
    return doc


def rebuilt(name: str) -> dict:
    return apply_ops(json.loads((AUTHORING / f"{name}.ops.json").read_text(encoding="utf-8")))


def golden_doc(name: str) -> dict:
    return edit.convert((GOLD / f"{name}.json").read_text(encoding="utf-8")).doc


# ---- USMA Dashboard: the base ----------------------------------------------------------
def test_dashboard_rebuilt_from_blank_equals_the_rubric_graded_with():
    doc, gold = rebuilt("si105-usma-dashboard"), golden_doc("si105-usma-dashboard")
    # The page left a meaningless "misc": true on code G8; Painter keeps unknown
    # keys but the editor never writes one, so the rebuild has everything else.
    extras = {c.code: c.extra for c in load_rubric(gold).rubric.codes.values() if c.extra}
    assert extras == {"G8": {"misc": True}}
    next(c for c in gold["categories"][-1]["codes"] if c["code"] == "G8").pop("misc")
    assert json.dumps(doc, indent=2) == json.dumps(gold, indent=2)      # order too
    assert rubric_hash(load_rubric(doc).rubric) == rubric_hash(load_rubric(gold).rubric)


def test_dashboard_rebuild_adds_codes_in_number_order_then_moves_them():
    ops = json.loads((AUTHORING / "si105-usma-dashboard.ops.json").read_text(encoding="utf-8"))
    assert sum(op["op"] == "move" for op in ops) >= 5       # partial codes placed by hand
    assert all("code" not in op["args"] for op in ops if op["op"] == "add_code")


def test_rebuilt_dashboard_grades_every_recorded_page_case_word_for_word():
    r = load_rubric(rebuilt("si105-usma-dashboard")).rubric
    cases = json.loads((GOLD / "page" / "si105-usma-dashboard.cases.json").read_text("utf-8"))
    assert len(cases) == 60
    bad = [i for i, case in enumerate(cases) if run_case(r, case) != case["expect"]]
    assert not bad


def test_a_moved_code_s_old_comments_still_read_back():
    cases = json.loads((GOLD / "page" / "si105-usma-dashboard.cases.json").read_text("utf-8"))
    comment = cases[0]["expect"]["comment"]                 # names D7 and E7
    doc = rebuilt("si105-usma-dashboard")
    before = parse_comment(load_rubric(doc).rubric, comment)
    moved = edit.move_to_category(doc, "D7", "F")
    after = parse_comment(load_rubric(moved.doc).rubric, comment)
    new = moved.made
    assert after.shared == {(new if k == "D7" else k): v for k, v in before.shared.items()}
    assert after.notes == before.notes == "Nice work."


# ---- the other rubrics in use ----------------------------------------------------------
@pytest.mark.parametrize("name", REBUILT[1:])
def test_every_rubric_in_use_can_be_rebuilt_with_edit_operations(name):
    assert rebuilt(name) == golden_doc(name)


# ---- every feature, byte for byte -------------------------------------------------------
def test_the_every_feature_fixture_is_written_byte_for_byte():
    doc = rebuilt("every-feature")
    text = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
    assert text == (AUTHORING / "every-feature.painter.json").read_text(encoding="utf-8")


def test_the_every_feature_fixture_uses_every_feature():
    doc = rebuilt("every-feature")
    check = load_rubric(doc)
    r = check.rubric
    a, b = r.category_by_id["A"], r.category_by_id["B"]
    assert check.ok
    assert a.limits and any(len(g) >= 3 for g in a.exclusive)
    assert r.codes["A7"].covers == ["A1-A2"] and r.codes["A7"].covered == ("A1", "A2")
    assert r.codes["A5"].zeroes_category and r.codes["A6"].review_flag
    assert r.category_by_id["C"].off_the_top
    assert r.codes["A4"].sub is None and a.subcategories                  # straight in A
    assert r.codes["A4"].deduction.default_c == 100
    assert a.sub("miscellaneous").cap_c is None                          # shared cap
    assert a.tags == ["LO1", "LO2"] and a.objective
    assert r.derived_from.copied_on == "2026-12-14"
    assert r.derived_from.renumbered == {"A8": "A7"}
    assert r.codes["A8"].aliases == ["B2"] and b.retired == ["B2"] and a.retired == ["A9"]
    assert [c.code for c in b.codes] == ["B3", "B1"]                     # B2 never reused
    states = [res.state for res in run_cases(r)]
    assert states == [PASSED, PASSED, BROKEN]


# ---- the version --------------------------------------------------------------------------
UNVERSIONED = [
    lambda d: d.update(title="Another title"),
    lambda d: d.update(notes=["Another note"]),
    lambda d: d.update(tests=[{"name": "x", "sel": {}}]),
    lambda d: d.update(derived_from={"id": "x", "hash": "y"}),
    lambda d: d["categories"][0].update(tags=["LO9"], objective="x", retired=["A99"]),
    lambda d: d["categories"][0]["codes"][0].update(desc="x", example="y", note="z",
                                                    tags=["t"], objective="o"),
    lambda d: d["categories"][0]["codes"][0].update(unknown_key=1),
]
VERSIONED = [
    lambda d: d["categories"][0].update(cap=d["categories"][0].get("cap", 1) + 1),
    lambda d: d["categories"][0]["codes"][0].update(name="Renamed"),
    lambda d: d["categories"][0]["codes"][0].update(aliases=["ZZ1"]),
    lambda d: d["categories"][0]["codes"][0]["deduction"].update(comment_required=False,
                                                                 points=9.75),
    lambda d: d["categories"].reverse(),
]


@pytest.mark.parametrize("name", REBUILT)
def test_the_version_follows_only_what_scoring_and_comments_use(name):
    gold = golden_doc(name)
    base = rubric_hash(load_rubric(gold).rubric)
    for i, change in enumerate(UNVERSIONED):
        d = json.loads(json.dumps(gold))
        change(d)
        assert rubric_hash(load_rubric(d).rubric) == base, f"unversioned change {i}"
    for i, change in enumerate(VERSIONED):
        d = json.loads(json.dumps(gold))
        change(d)
        assert rubric_hash(load_rubric(d).rubric) != base, f"versioned change {i}"


def test_a_subcategory_name_is_part_of_the_version():
    gold = golden_doc("si105-usma-dashboard")
    d = json.loads(json.dumps(gold))
    d["categories"][0]["subcategories"][0]["name"] = "Renamed"
    assert rubric_hash(load_rubric(d).rubric) != rubric_hash(load_rubric(gold).rubric)


# ---- random edits ----------------------------------------------------------------------------
KINDS = [{"kind": "fixed", "points": 1}, {"kind": "per", "points": 0.5, "max_count": 3},
         {"kind": "instructor", "max": 2}]


def _codes(doc):
    return [c["code"] for cat in doc["categories"] for c in cat.get("codes", [])]


def _random_step(data, doc):
    cats, codes = [c["id"] for c in doc["categories"]], _codes(doc)
    choice = data.draw(st.sampled_from(
        ["add", "add", "add", "delete", "move", "to_category", "sub", "renumber", "case"]))
    if choice == "add" or not codes:
        return edit.add_code(doc, data.draw(st.sampled_from(cats)), "code",
                             data.draw(st.sampled_from(KINDS)))
    code = data.draw(st.sampled_from(codes))
    if choice == "delete":
        return edit.delete_code(doc, code)
    if choice == "move":
        return edit.move(doc, ("code", code), data.draw(st.integers(0, 6)))
    if choice == "to_category":
        here = next(c["id"] for c in doc["categories"] if code in _codes({"categories": [c]}))
        return edit.move_to_category(doc, code, next(c for c in cats if c != here))
    if choice == "sub":
        return edit.add_subcategory(doc, data.draw(st.sampled_from(cats)), "Part")
    if choice == "renumber":
        return edit.renumber(doc)
    return edit.save_case(doc, f"case {len(doc.get('tests', []))}", {})


def _invariants(doc):
    check = load_rubric(doc)
    assert rubric_to_data(check.rubric) == doc
    assert json.loads(json.dumps(doc)) == doc
    live = {c.upper() for c in _codes(doc)}
    retired = {r.upper() for cat in doc["categories"] for r in cat.get("retired", [])}
    assert not live & retired
    for cat in doc["categories"]:
        assert edit.next_code(doc, cat["id"]).upper() not in edit._taken(doc)


@settings(max_examples=60, deadline=None, derandomize=True,
          suppress_health_check=[HealthCheck.too_slow])
@given(st.data())
def test_random_edits_always_save_and_reload_unchanged(data):
    doc = edit.new_rubric("R-1", "Random", 30).doc
    for name in ("One", "Two", "Three"):
        doc = edit.add_category(doc, name, 10).doc
    for _ in range(data.draw(st.integers(1, 25))):
        try:
            doc = _random_step(data, doc).doc
        except edit.EditError:
            continue
        _invariants(doc)
