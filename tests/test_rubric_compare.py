"""A suggested version of a rubric against the open one (painter/rubric/compare.py)."""
from __future__ import annotations

import copy
import json
from pathlib import Path

from hypothesis import given, settings, strategies as st
import pytest

from painter.rubric import edit
from painter.rubric.compare import (
    EDITED, GONE, IN_USE, MOVED, NEW, ORDER, Comparison,
)
from painter.rubric.load import load_rubric, rubric_to_data
from painter.rubric.match import match

GOLD = Path(__file__).parent / "golden" / "rubrics"


def code(cid, name, points=1, **kw):
    return {"code": cid, "name": name, "deduction": {"kind": "fixed", "points": points}, **kw}


def doc(*cats, **kw):
    raw = {"schema": "painter.rubric/1", "id": "p2", "title": "Project 2",
           "total_points": sum(c.get("cap", 0) for c in cats), "categories": list(cats), **kw}
    return rubric_to_data(load_rubric(raw).rubric)


def cat(cid, name, cap, *codes, **kw):
    return {"id": cid, "name": name, "scoring": "capped", "cap": cap, "codes": list(codes), **kw}


@pytest.fixture
def mine():
    return doc(cat("A", "Planning", 40, code("A1", "Plan missing", 15),
                   code("A2", "Step missing from the plan", 2)),
               cat("B", "Code", 60, code("B1", "Program does not run", 20, covers=["B2-B3"]),
                   code("B2", "Requirement not met", 5), code("B3", "Unclear names", 1),
                   retired=["B4"], exclusive=[["B2", "B3"]]),
               tests=[{"name": "One", "sel": {"B3": True}, "expect": {"total": 99}}])


def changed(d, fn):
    d = copy.deepcopy(d)
    fn(d)
    return rubric_to_data(load_rubric(d).rubric)


def cats(d):
    return {c["id"]: c for c in d["categories"]}


def names(d):
    return {c["code"]: c["name"] for x in d["categories"] for c in x["codes"]}


def everything(c: Comparison) -> dict:
    return c.accept([x.key for x in c.changes]).doc


def kinds(c):
    return [(x.kind, x.where) for x in c.changes]


# ---- nothing, and small changes ------------------------------------------------------------
def test_the_same_rubric_has_no_changes_whatever_it_leaves_out_of_painters_own(mine):
    theirs = changed(mine, lambda d: (d.pop("tests"), cats(d)["B"].pop("retired"),
                                      d.update(id="another")))
    assert Comparison(mine, theirs).changes == []


def test_one_field_is_one_change_and_nothing_else_moves(mine):
    theirs = changed(mine, lambda d: cats(d)["B"]["codes"][1]["deduction"].update(points=8))
    c = Comparison(mine, theirs)
    assert kinds(c) == [(EDITED, ("code", "B2"))]
    assert c.changes[0].lines == ("Points: -5.00 → -8.00",)
    out = everything(c)
    assert out["categories"][1]["codes"][1]["deduction"]["points"] == 8
    assert out["id"] == "p2" and out["tests"] == mine["tests"]
    assert cats(out)["B"]["retired"] == ["B4"]


# ---- numbers -------------------------------------------------------------------------------
def test_codes_keep_their_numbers_when_the_model_counts_again(mine):
    """It dropped B1 and called B2, B3 by the numbers before them."""
    def renumbered(d):
        b = cats(d)["B"]
        b["codes"] = [code("B1", "Requirement not met", 5), code("B2", "Unclear names", 1)]
        b["exclusive"] = [["B1", "B2"]]
    c = Comparison(mine, changed(mine, renumbered))
    assert kinds(c) == [(GONE, ("code", "B1"))]
    out = everything(c)
    assert names(out)["B2"] == "Requirement not met" and names(out)["B3"] == "Unclear names"
    assert cats(out)["B"]["retired"] == ["B4", "B1"]
    assert cats(out)["B"]["exclusive"] == [["B2", "B3"]]


def test_a_category_put_in_front_doesnt_rename_the_others(mine):
    def shifted(d):
        for c in d["categories"]:
            old, c["id"] = c["id"], chr(ord(c["id"]) + 1)
            text = json.dumps(c["codes"]).replace(f'"{old}', f'"{c["id"]}')
            c["codes"] = json.loads(text.replace(f"-{old}", f"-{c['id']}"))
            c.pop("retired", None)
        cats(d)["C"]["exclusive"] = [["C2", "C3"]]
        d["categories"].insert(0, cat("A", "Setup", 10, code("A1", "No repository", 10)))
        d["total_points"] = 110
    c = Comparison(mine, changed(mine, shifted))
    assert [(k, w[0]) for k, w in kinds(c)] == [(EDITED, "rubric"), (NEW, "category"),
                                                (NEW, "code")]
    out = everything(c)
    assert [(x["id"], x["name"]) for x in out["categories"]] == \
        [("C", "Setup"), ("A", "Planning"), ("B", "Code")]
    assert names(out) == {**names(mine), "C1": "No repository"}


def test_a_new_code_never_gets_a_number_that_was_used(mine):
    theirs = changed(mine, lambda d: cats(d)["B"]["codes"].append(code("B4", "No comments", 3)))
    out = Comparison(mine, theirs).accept([(NEW, "code", "B4")])
    assert out.made[(NEW, "code", "B4")] == ("code", "B5") and names(out.doc)["B5"] == "No comments"


def test_late_days_arent_taken_for_each_other():
    mine = doc(cat("A", "Late", 10, code("A1", "1 day late"), code("A2", "2 days late"),
                   code("A3", "3 days late")))
    theirs = doc(cat("A", "Late", 10, code("A1", "2 days late"), code("A2", "3 days late")))
    assert match(mine, theirs).codes == {"A1": "A2", "A2": "A3"}


def test_other_in_two_categories_isnt_a_code_that_moved():
    mine = doc(cat("A", "One", 5, code("A1", "Other")), cat("B", "Two", 5, code("B1", "Late")))
    theirs = doc(cat("A", "One", 5, code("A1", "Other")),
                 cat("B", "Two", 5, code("B1", "Late"), code("B2", "Other")))
    assert kinds(Comparison(mine, theirs)) == [(NEW, ("code", "B2"))]


# ---- a split category, as in the drawing ---------------------------------------------------
@pytest.fixture
def split(mine):
    def change(d):
        b = cats(d)["B"]
        b.update(name="Correctness", cap=45, codes=b["codes"][:2])
        b.pop("exclusive")
        b["codes"][0]["covers"] = ["B2"]
        d["categories"].append(cat("E", "Style", 15, code("E1", "Unclear names"),
                                   code("E2", "No comments", 3), exclusive=[["E1", "E2"]]))
    return changed(mine, change)


def test_a_code_the_model_moves_gets_a_number_there_and_stays_readable(mine, split):
    c = Comparison(mine, split)
    assert (MOVED, ("code", "B3")) in kinds(c) and (NEW, ("category", "E")) in kinds(c)
    out = everything(c)
    style = out["categories"][-1]
    assert (style["id"], [x["code"] for x in style["codes"]]) == ("C", ["C1", "C2"])
    assert style["codes"][0]["aliases"] == ["B3"] and style["exclusive"] == [["C1", "C2"]]
    assert out["tests"][0]["sel"] == {"C1": True} and load_rubric(out).ok
    assert Comparison(out, split, mine).changes == []


def test_in_use_codes_stay_put_and_the_rest_can_be_accepted(mine, split):
    c = Comparison(mine, split, locked=True)
    moved = c.by_key[(MOVED, "code", "B3")]
    assert moved.blocked == IN_USE
    out = everything(c)
    assert set(names(mine)) <= set(names(out)) and names(out)["B3"] == "Unclear names"
    assert [x["code"] for x in out["categories"][-1]["codes"]] == ["C1"]
    assert [x.key for x in Comparison(out, split, mine, True).changes if not x.blocked] == []


def test_a_new_category_brings_its_codes_and_a_code_brings_only_its_category(mine, split):
    c = Comparison(mine, split)
    whole = c.accept([(NEW, "category", "E")]).doc
    assert [x["name"] for x in whole["categories"][-1]["codes"]] == ["Unclear names", "No comments"]
    one = c.accept([(NEW, "code", "E2")]).doc
    assert [x["name"] for x in one["categories"][-1]["codes"]] == ["No comments"]
    assert names(one)["B3"] == "Unclear names"


def test_accepting_one_at_a_time_ends_where_accepting_all_does(mine, split):
    now, n = mine, 0
    while todo := Comparison(now, split, mine).changes:
        now = Comparison(now, split, mine).accept([todo[-1].key]).doc
        n += 1
        assert n < 20
    assert sorted(names(now).values()) == sorted(names(split).values())
    assert Comparison(now, split, mine).changes == [] and load_rubric(now).ok


# ---- deleting ------------------------------------------------------------------------------
def test_a_category_left_out_goes_with_its_codes_unless_in_use(mine):
    theirs = changed(mine, lambda d: d["categories"].pop())
    c = Comparison(mine, theirs)
    assert [x["id"] for x in c.accept([(GONE, "category", "B")]).doc["categories"]] == ["A"]
    assert Comparison(mine, theirs, locked=True).by_key[(GONE, "category", "B")].blocked == IN_USE


def test_a_category_with_a_code_of_your_own_isnt_deleted(mine):
    theirs = changed(mine, lambda d: d["categories"].pop())
    yours = edit.add_code(mine, "B", "Mine alone").doc
    c = Comparison(yours, theirs, mine)
    assert "B5 is still in it" in c.by_key[(GONE, "category", "B")].blocked


def test_an_answer_with_a_part_of_the_rubric_is_noticed(mine):
    theirs = changed(mine, lambda d: d["categories"].pop(0))
    assert Comparison(mine, theirs).warning == ""
    theirs = changed(theirs, lambda d: d["categories"][0].update(
        codes=d["categories"][0]["codes"][1:2], exclusive=[]))
    assert "leaves out 4 of your 5 codes" in Comparison(mine, theirs).warning


# ---- edited here meanwhile -----------------------------------------------------------------
def test_what_you_edited_since_isnt_undone(mine):
    theirs = changed(mine, lambda d: cats(d)["A"]["codes"][0].update(name="No plan at all"))
    now = edit.set_field(mine, ("code", "B2"), "name", "My wording").doc
    now = edit.delete_code(now, "A2").doc
    c = Comparison(now, theirs, mine)
    assert kinds(c) == [(EDITED, ("code", "A1"))]
    assert names(everything(c))["B2"] == "My wording"
    assert len(Comparison(now, theirs).changes) == 3       # without the version it was given


def test_a_code_of_your_own_with_the_same_number_doesnt_hide_the_models(mine):
    theirs = changed(mine, lambda d: cats(d)["B"]["codes"].append(code("B5", "No comments", 3)))
    yours = edit.add_code(mine, "B", "My own new one").doc
    assert "B5" in names(yours)
    c = Comparison(yours, theirs, mine)
    assert kinds(c) == [(NEW, ("code", "B5"))]
    out = everything(c)
    assert (names(out)["B5"], names(out)["B6"]) == ("My own new one", "No comments")


def test_a_category_of_your_own_with_the_same_letter_doesnt_either(mine, split):
    yours = edit.add_category(mine, "Mine alone", 5).doc
    assert (NEW, "category", "E") in Comparison(yours, split, mine).by_key


def test_what_was_accepted_and_reworded_isnt_suggested_again(mine, split):
    got = Comparison(mine, split).accept([(NEW, "category", "E")])
    now = edit.set_field(got.doc, ("code", "C2"), "name", "Say what it does").doc
    now = edit.set_field(now, ("category", "C"), "name", "Readability").doc
    left = Comparison(now, split, mine, made=got.made).changes
    assert not [x for x in left if x.kind == NEW]


def test_two_codes_of_one_name_in_a_category_are_told_apart():
    """"Miscellaneous" moved beside another "Miscellaneous"."""
    mine = doc(cat("A", "One", 5, code("A1", "Clear"), code("A2", "Miscellaneous")),
               cat("B", "Two", 5, code("B1", "Late"), code("B2", "Miscellaneous")))
    theirs = doc(cat("A", "One", 5, code("A1", "Miscellaneous"), code("A2", "Clear"),
                     code("A3", "Miscellaneous")), cat("B", "Two", 5, code("B1", "Late")))
    out = everything(Comparison(mine, theirs))
    assert Comparison(out, theirs, mine).changes == []


def test_a_change_to_something_deleted_since_isnt_offered(mine):
    theirs = changed(mine, lambda d: cats(d)["A"]["codes"][1].update(name="Step gone"))
    now = edit.delete_code(mine, "A2").doc
    assert Comparison(now, theirs, mine).changes == []


def test_gaps_closed_since_still_find_the_right_codes(mine):
    base = edit.delete_code(mine, "B1").doc
    theirs = changed(base, lambda d: cats(d)["B"]["codes"][1]["deduction"].update(points=4))
    now = edit.renumber(base).doc                          # B2, B3 are B1, B2 now
    c = Comparison(now, theirs, base)
    assert kinds(c) == [(EDITED, ("code", "B2"))]


# ---- subcategories, rules, order -----------------------------------------------------------
def test_subcategories_come_go_and_change(mine):
    base = edit.add_subcategory(mine, "B", "Function", 40, "fn").doc
    base = edit.add_subcategory(base, "B", "Form", 20, "form").doc
    base = edit.set_field(base, ("code", "B3"), "sub", "form").doc

    def change(d):
        b = cats(d)["B"]
        b["subcategories"] = [{"id": "function", "name": "Function", "cap": 45},
                              {"id": "looks", "name": "Appearance", "cap": 15}]
        b["codes"][1]["sub"], b["codes"][2]["sub"] = "function", "looks"
    theirs = changed(base, change)
    c = Comparison(base, theirs)
    out = everything(c)
    b = cats(out)["B"]
    assert b["subcategories"] == [{"id": "fn", "name": "Function", "cap": 45},
                                  {"id": "looks", "name": "Appearance", "cap": 15}]
    assert [x.get("sub") for x in b["codes"]] == [None, "fn", "looks"]
    assert Comparison(out, theirs, base).changes == []
    one = c.accept([(EDITED, "code", "bB3")]).doc          # brings the heading it goes under
    assert [s["id"] for s in cats(one)["B"]["subcategories"]] == ["fn", "form", "looks"]


def test_a_rule_that_names_a_code_not_accepted_waits_for_it(mine):
    def change(d):
        b = cats(d)["B"]
        b["codes"].append(code("B5", "No comments", 3))
        b["codes"][0]["covers"] = ["B2-B5"]
        b["limits"] = [{"codes": ["B3", "B5"], "max": 2, "note": "Per file"}]
    theirs = changed(mine, change)
    c = Comparison(mine, theirs)
    assert "“No comments” (new)" in c.by_key[(EDITED, "code", "bB1")].lines[0]
    assert c.accept([(EDITED, "code", "bB1")]).doc == mine
    now = c.accept([(NEW, "code", "B5")]).doc
    now = everything(Comparison(now, theirs, mine))
    b = cats(now)["B"]
    assert b["limits"] == [{"codes": ["B3", "B5"], "max": 2, "note": "Per file"}]
    assert b["codes"][0]["covers"] == ["B2", "B3", "B5"]


def test_another_order_is_a_change_of_its_own(mine):
    def change(d):
        d["categories"].reverse()
        cats(d)["A"]["codes"].reverse()
    c = Comparison(mine, changed(mine, change))
    assert kinds(c) == [(ORDER, ("rubric",)), (ORDER, ("category", "A"))]
    out = everything(c)
    assert [x["id"] for x in out["categories"]] == ["B", "A"]
    assert [x["code"] for x in cats(out)["A"]["codes"]] == ["A2", "A1"]


def test_a_category_taken_off_the_top(mine):
    base = edit.add_subcategory(mine, "A", "Early", 10, "early").doc

    def change(d):
        a = cats(d)["A"]
        a["scoring"] = "off_the_top"
        a.pop("cap"), a.pop("subcategories")
        d["total_points"] = 60
    c = Comparison(base, changed(base, change))
    out = c.accept([(EDITED, "category", "A")]).doc
    assert cats(out)["A"]["scoring"] == "off_the_top" and "cap" not in cats(out)["A"]


def test_the_preview_shows_only_whats_new_and_where(mine, split):
    seen = Comparison(mine, split).preview([(NEW, "category", "E"), (NEW, "code", "E2")])
    assert seen.made[(NEW, "code", "E2")] == ("code", "C1")
    assert cats(seen.doc)["B"]["name"] == "Code" and names(seen.doc)["B3"] == "Unclear names"


# ---- anything a model might do -------------------------------------------------------------
REAL = [rubric_to_data(load_rubric(json.loads(p.read_text(encoding="utf-8"))).rubric)
        for p in sorted(GOLD.glob("*.json"))]


@st.composite
def suggestions(draw):
    """A real rubric, and what some edits, a new count of the numbers, or both make of it."""
    start = now = draw(st.sampled_from(REAL))
    for n in range(draw(st.integers(1, 7))):
        codes = [c["code"] for x in now["categories"] for c in x["codes"]]
        ids = [x["id"] for x in now["categories"]]
        cid, one = draw(st.sampled_from(ids)), draw(st.sampled_from(codes))
        what = draw(st.sampled_from(["name", "points", "delete", "add", "move", "cat", "order",
                                     "drop", "sub"]))
        try:
            if what == "name":
                now = edit.set_field(now, ("code", one), "name", f"Reworded {n}").doc
            elif what == "points":
                now = edit.set_field(now, ("code", one), "deduction",
                                     {"kind": "fixed", "points": n + 1}).doc
            elif what == "delete" and len(codes) > 2:
                now = edit.delete_code(now, one).doc
            elif what == "add":
                now = edit.add_code(now, cid, f"Something new {'x' * n}").doc
            elif what == "move":
                now = edit.move_to_category(now, one, cid).doc
            elif what == "cat":
                now = edit.add_category(now, f"Part {'y' * n}", 5).doc
            elif what == "order":
                now = edit.move(now, ("code", one), draw(st.integers(0, 6))).doc
            elif what == "sub":
                now = edit.add_subcategory(now, cid, f"Piece {'z' * n}").doc
            elif what == "drop" and len(ids) > 2:
                for c in cats(now)[cid]["codes"]:
                    now = edit.delete_code(now, c["code"]).doc
                now = edit.delete_category(now, cid).doc
        except edit.EditError:
            pass
    if draw(st.booleans()):
        now = edit.renumber(now).doc
    return start, now


@settings(max_examples=150, deadline=None)
@given(suggestions(), st.data())
def test_whatever_it_suggests_accepting_it_settles_it(pair, data):
    start, theirs = pair
    c = Comparison(start, theirs)
    out = everything(c)
    assert Comparison(out, theirs, start).changes == []
    old = {x: n for x, n in names(start).items()}
    kept = {x["code"] for z in out["categories"] for x in z["codes"]}
    retired = {r for z in out["categories"] for r in z.get("retired", [])}
    gone_with_cat = {x["code"] for z in start["categories"] if z["id"] not in cats(out)
                     for x in z["codes"]}
    assert set(old) <= kept | retired | gone_with_cat        # no number is lost or reused
    keys = [x.key for x in c.changes]
    some = data.draw(st.lists(st.sampled_from(keys), unique=True)) if keys else []
    part = c.accept(some).doc
    assert part["id"] == start["id"] and load_rubric(part).rubric is not None
    used = Comparison(start, theirs, locked=True)
    held = everything(used)
    for x, (z, item) in ((x["code"], (z["id"], x)) for z in held["categories"]
                         for x in z["codes"]):
        if x in old:
            assert any(k["code"] == x for k in cats(start)[z]["codes"])     # none moved
