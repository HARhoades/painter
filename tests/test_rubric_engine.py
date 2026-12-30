"""Painter's rubric model beyond the browser grader (rubric grading G1).

Parity with the page is tests/test_rubric_parity.py. Here: reading both
formats, the checks, codes straight in a category, subcategories sharing the
category's cap, shared limits, signed adjustments, instructor limits,
off-the-top as a switch, reading comments back, the section summary, and
the package doing no I/O.
"""
from __future__ import annotations

import copy
import io
import json
from pathlib import Path
import tokenize

import pytest

from painter.errors import RubricFileError
from painter.rubric import (
    GROUP_LABEL, SINGLE_LABEL, format_comment, load_rubric, parse_comment, rubric_hash,
    rubric_to_data, score, score_member, summarize,
)
from painter.storage.rubricfile import read_rubric_file, write_rubric_file

GOLD = Path(__file__).resolve().parent / "golden" / "rubrics"
PAGE_FILES = ["ai105-digital-footprint.json", "ai105-strategic-proposal.json",
              "si105-usma-dashboard.json", "si105-incremental-game.json",
              "si105-create-an-application.json", "synthetic-page.json"]


def rubric(name: str):
    check = read_rubric_file(GOLD / name)
    assert check.ok, check.errors
    return check.rubric


def raw(name: str) -> dict:
    return json.loads((GOLD / name).read_text(encoding="utf-8"))


def errors_of(data: dict) -> list[str]:
    return load_rubric(data).errors


# ---- reading ------------------------------------------------------------------------
@pytest.mark.parametrize("name", PAGE_FILES)
def test_every_rubric_in_use_loads_and_converts_without_loss(name, tmp_path):
    r = rubric(name)
    again = load_rubric(rubric_to_data(r))
    assert again.ok and not again.warnings
    assert rubric_hash(again.rubric) == rubric_hash(r)
    written = write_rubric_file(tmp_path / "r.json", r)
    assert rubric_hash(read_rubric_file(written).rubric) == rubric_hash(r)


def test_strategic_proposal_loads_although_the_page_refused_it():
    r = rubric("ai105-strategic-proposal.json")
    a = r.category_by_id["A"]
    assert a.sub("misc").cap_c is None                  # shares the category's 15
    assert a.sub("intro").cap_c == 200
    assert r.codes["A16"].sub is None                   # straight in the category
    assert r.codes["A17"].deduction.kind == "instructor" and r.codes["A17"].deduction.comment_required


def test_codes_straight_in_a_category_count_against_its_cap():
    r = rubric("ai105-strategic-proposal.json")
    res = score(r, {"A16": True, "A2": True})          # 2 direct + 2 in "intro"
    a = res.categories[0]
    assert (a.ded_c, a.score_c) == (400, 1100)


def test_a_shared_cap_subcategory_is_limited_by_the_category_only():
    r = rubric("ai105-strategic-proposal.json")
    res = score(r, {"A2": True, "A17": {"points": "14", "note": "Off-topic slides"}})
    a = res.categories[0]
    assert a.ded_c == 1500 and a.over_cap and res.valid
    assert "Part A: Vision & Branding: deductions capped at 15.00." in format_comment(res)


def test_former_codes_resolve_to_today_s():
    r = rubric("si105-usma-dashboard.json")
    assert r.resolve("a1p") == "A7" and r.resolve("A7") == "A7" and r.resolve("A99") is None
    assert r.codes["A7"].aliases == ["A1P"]


def test_painter_format_keeps_keys_it_doesn_t_know():
    data = rubric_to_data(rubric("synthetic-page.json"))
    data["owner"] = "Rhoades"
    data["categories"][0]["codes"][0]["rationale"] = "kept"
    back = rubric_to_data(load_rubric(data).rubric)
    assert back["owner"] == "Rhoades"
    assert back["categories"][0]["codes"][0]["rationale"] == "kept"


def test_unreadable_files_are_refused_with_the_reason(tmp_path):
    bad = tmp_path / "x.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(RubricFileError, match="valid JSON"):
        read_rubric_file(bad)
    bad.write_text("[1, 2]", encoding="utf-8")
    with pytest.raises(RubricFileError, match="no list of categories"):
        read_rubric_file(bad)
    with pytest.raises(RubricFileError, match="no such file"):
        read_rubric_file(tmp_path / "missing.json")


# ---- checks -------------------------------------------------------------------------
def page_with(change) -> dict:
    data = raw("synthetic-page.json")
    change(data)
    return data


@pytest.mark.parametrize("change, words", [
    (lambda d: d.update(totalPoints=21), "Category caps total 20.00"),
    (lambda d: d["categories"][3].update(cap=5), "off-the-top deductions cannot have a cap"),
    (lambda d: d["categories"][0]["codes"][0].update(sub="zz"), "has no subcategory zz"),
    (lambda d: d["categories"][1]["codes"][0].update(sub="a1"), "but category B has none"),
    (lambda d: d["categories"][0]["codes"][0].update(absorbs=["B1"]), "different category"),
    (lambda d: d["categories"][0]["codes"][0].update(absorbs=["Q9"]), "covers unknown code Q9"),
    (lambda d: d["categories"][0]["exclusive"].append(["A1", "B1"]), "from another category"),
    (lambda d: d["categories"][1]["codes"][1].update(code="A1"), "Duplicate code A1"),
    (lambda d: d["categories"][0]["subcaps"][0].update(cap=4), "subcategories total 9.00"),
    (lambda d: d["categories"][0]["codes"][1].update(mode="sometimes"), "mode must be once"),
    (lambda d: d["categories"][0]["codes"][1].update(deduction=0), "needs a positive deduction"),
    (lambda d: d["categories"][3]["codes"][0].update(zeroesCategory=True), "cannot zero"),
    (lambda d: d.update(codeMapping={"B1": "A2"}), "already a code"),
    (lambda d: d["categories"][0]["subcaps"][2].update(cap=5), "must equal the category cap"),
])
def test_rubric_problems_are_errors(change, words):
    errs = errors_of(page_with(change))
    assert any(words in e for e in errs), errs


def test_subcategories_short_of_the_cap_are_a_warning_not_an_error():
    data = page_with(lambda d: (d["categories"][0]["subcaps"].pop(),
                                d["categories"][0]["subcaps"][1].update(cap=4),
                                d["categories"][0]["codes"][6].update(sub="a2")))
    check = load_rubric(data)
    assert check.ok
    assert check.warnings == ["Category A: subcategories total 7.00 of its 8.00, so no "
                              "deduction can reach the last 1.00."]


def test_a_fixed_deduction_bigger_than_its_cap_is_a_warning():
    check = load_rubric(page_with(lambda d: d["categories"][0]["codes"][2].update(deduction=6)))
    assert check.ok and any("A3: deducts 6.00 but can never take more than 5.00" in w
                            for w in check.warnings)


# ---- shared limits (item-level exclusivity) ------------------------------------------
def footprint():
    return rubric("ai105-digital-footprint.painter.json")


@pytest.mark.parametrize("sel, ok", [
    ({"A1": 1, "A4": 2}, True),                 # one item missing, two others uncited
    ({"A1": 1, "A4": 3}, False),                # the missing item can't be uncited too
    ({"A1": 2, "A6": 1}, True),
    ({"A1": 1, "A6": 2, "A7": True}, False),    # 4 charges for 3 items
    ({"A6": 2, "A7": True}, True),              # A6 on two items, A7 on the third
    ({"A6": 3, "A7": True}, False),             # an item with both A6 and A7
])
def test_shared_limits_enforce_one_code_per_item(sel, ok):
    res = score(footprint(), sel)
    assert res.valid is ok, res.errors
    if not ok:
        assert any("share a limit of 3 together" in e for e in res.errors)


def test_the_limit_and_its_note_are_in_the_rubric():
    a = footprint().category_by_id["A"]
    assert [(lim.codes, lim.max) for lim in a.limits] == [(["A1", "A4"], 3),
                                                          (["A1", "A6", "A7"], 3)]
    assert all("Three research items" in lim.note for lim in a.limits)


def test_covered_codes_dont_count_toward_a_limit():
    data = rubric_to_data(footprint())
    data["categories"][0]["codes"][0]["covers"] = ["A4"]       # A1 covers A4
    res = score(load_rubric(data).rubric, {"A1": 2, "A4": 3})
    assert not any("share a limit" in e for e in res.errors)


# ---- adjustments: taking off and adding ------------------------------------------------
def test_added_points_raise_the_total_and_say_so():
    r = rubric("synthetic-page.json")
    res = score_member(r, {"C1": 1}, None, [{"points": "+2", "reason": "Strong demo"},
                                            {"points": "-0.5", "reason": "Late (1 day)"}])
    assert (res.rubric_c, res.adjustment_c, res.total_c) == (1850, 150, 2000)
    assert format_comment(res, "", SINGLE_LABEL).splitlines() == [
        "Score: 20/20", "C1 Gamma issue: -1.50", "Adjustments:", "Strong demo: +2.00",
        "Late (1 day): -0.50"]


def test_a_total_above_the_rubric_s_is_allowed_with_a_warning():
    r = rubric("synthetic-page.json")
    res = score_member(r, {}, None, [{"points": "3", "reason": "Bump"}])
    assert res.valid and res.total_c == 2300 and res.above_max
    assert res.warnings == ["The total 23 is above the rubric's 20 because of added points."]


def test_taking_off_never_goes_below_zero():
    r = rubric("synthetic-page.json")
    res = score_member(r, {"B1": True, "A1": True, "A5": True, "C1": 4}, None,
                       [{"points": "-5", "reason": "Late"}])
    assert res.total_c == 0 and res.floored
    assert format_comment(res).endswith("Score cannot go below 0.")


@pytest.mark.parametrize("item, words", [
    ({"points": "0", "reason": "x"}, "enter the points to take off or add"),
    ({"points": "abc", "reason": "x"}, "enter the points to take off or add"),
    ({"points": "1.234", "reason": "x"}, "at most two decimal places"),
    ({"points": "0.1", "reason": "x"}, "0.25-point increments"),
    ({"points": "1", "reason": ""}, "a reason is required"),
])
def test_adjustment_problems(item, words):
    res = score_member(rubric("synthetic-page.json"), {}, None, [item])
    assert any(words in e for e in res.errors), res.errors


def test_a_blank_adjustment_row_is_ignored():
    res = score_member(rubric("synthetic-page.json"), {}, None, [{"points": "", "reason": " "}])
    assert res.valid and res.adjustments == []


# ---- instructor-entered points -----------------------------------------------------------
def with_limits(**limits):
    data = rubric_to_data(rubric("synthetic-page.json"))
    data["categories"][1]["codes"][3]["deduction"].update(limits)      # B4
    return load_rubric(data)


def test_instructor_points_respect_the_code_s_own_limits():
    r = with_limits(min=1, max=3, default=2).rubric
    assert score(r, {"B4": {"points": "2", "note": "x"}}).valid
    low = score(r, {"B4": {"points": "0.75", "note": "x"}}).errors
    high = score(r, {"B4": {"points": "3.25", "note": "x"}}).errors
    assert low == ["B4: deduction 0.75 is below this code's 1.00 minimum."]
    assert high == ["B4: deduction 3.25 is above this code's 3.00 maximum."]


def test_instructor_limits_are_checked():
    assert "B4: min is more than max." in with_limits(min=3, max=1).errors
    assert "B4: the default 5.00 is outside its limits." in with_limits(max=3, default=5).errors


def test_the_comment_can_be_optional_for_an_instructor_code():
    data = rubric_to_data(rubric("synthetic-page.json"))
    data["categories"][1]["codes"][3]["deduction"]["comment_required"] = False
    r = load_rubric(data).rubric
    res = score(r, {"B4": {"points": "1", "note": ""}})
    assert res.valid and format_comment(res).splitlines()[1] == "B4 Other beta: -1.00"


# ---- off the top as a switch --------------------------------------------------------------
def test_switching_a_category_to_off_the_top():
    data = rubric_to_data(rubric("si105-create-an-application.json"))
    admin = data["categories"][4]
    assert admin["scoring"] == "off_the_top"
    sel = {"E1": {"points": "5", "note": "2 days late"}, "A8": {"points": "41", "note": "x"}}
    before = score(load_rubric(data).rubric, sel)
    assert (before.total_c, before.floored) == (3000, False)    # 75 - 40 (A's cap) - 5
    admin.update(scoring="capped", cap=5)
    data["categories"][0]["cap"] = 35
    after = score(load_rubric(data).rubric, sel)
    assert after.total_c == 3500                                  # A floored at 0, E at 0


# ---- reading a comment back ---------------------------------------------------------------
def parity_cases():
    for f in sorted((GOLD / "page").glob("*.cases.json")):
        r = rubric(f.name.replace(".cases.json", ".json"))
        for case in json.loads(f.read_text(encoding="utf-8")):
            if not case["expect"]["errors"]:
                yield r, case


def test_every_valid_comment_reads_back_to_the_same_comment():
    count = 0
    for r, case in parity_cases():
        text = case["expect"]["comment"]
        p = parse_comment(r, text)
        assert p is not None, text
        label = GROUP_LABEL if case["group"] else SINGLE_LABEL
        res = score_member(r, p.shared, p.individual or None, p.adjustments)
        again = format_comment(res, p.notes, label)
        assert again == text, (text, again)
        count += 1
    assert count > 200


def test_reading_back_added_points_and_groups():
    r = rubric("synthetic-page.json")
    res = score_member(r, {"C1": 2, "A2": 1}, {"C1": 1, "B2": 1},
                       [{"points": "2", "reason": "Bonus"}])
    text = format_comment(res, ["Group note.", "Own."], GROUP_LABEL)
    p = parse_comment(r, text)
    assert p.shared == {"C1": 2, "A2": 1} and p.individual == {"C1": 1, "B2": 1}
    assert p.adjustments == [{"points": "2.00", "reason": "Bonus"}]
    assert p.notes == "Group note.\nOwn." and p.label == GROUP_LABEL


def test_text_that_isn_t_a_rubric_comment_reads_as_none():
    assert parse_comment(rubric("synthetic-page.json"), "Great job!") is None


def test_an_edited_comment_doesn_t_read_back_the_same():
    r = rubric("synthetic-page.json")
    text = format_comment(score_member(r, {"C1": 1}), "Nice.", SINGLE_LABEL)
    edited = text.replace("C1 Gamma issue: -1.50", "C1 Gamma issue: -1.25")
    p = parse_comment(r, edited)
    assert format_comment(score_member(r, p.shared, None, p.adjustments), p.notes,
                          SINGLE_LABEL) != edited


# ---- summary ------------------------------------------------------------------------------
def test_summary_counts_students_per_code_and_flags():
    r = rubric("synthetic-page.json")
    results = [("Doe", score_member(r, {"C1": 2, "C2": True})),
               ("Roe", score_member(r, {"C1": 1})),
               ("Poe", score_member(r, {}))]
    s = summarize(r, results)
    assert (s.students, s.low_c, s.high_c) == (3, 1650, 2000)
    assert round(s.mean_c) == 1833                  # (16.5 + 18.5 + 20) / 3
    assert [(c.code, c.students) for c in s.codes] == [("C1", 2), ("C2", 1)]
    assert s.flagged == [("Doe", ["C2"])]
    assert summarize(r, []).mean_c is None


def test_summary_gives_the_spread_and_each_category_s_average():
    r = rubric("synthetic-page.json")
    s = summarize(r, [("Doe", score_member(r, {"C1": 2, "C2": True})),
                      ("Roe", score_member(r, {"C1": 1})),
                      ("Poe", score_member(r, {}))])
    assert round(s.sd_c) == 143 and s.max_c == 2000       # population SD of 16.5, 18.5, 20
    cats = {c.id: c for c in s.categories}
    assert [c.id for c in s.categories] == [c.id for c in r.categories]
    assert cats["A"].mean_c == cats["A"].cap_c            # nobody lost points in A
    assert round(cats["C"].mean_c) == round((150 + 350 + 500) / 3)   # 1.5, 3.5, 5 of 5
    assert s.median_c == 1850
    assert cats["C"].values_c == [150, 350, 500]
    assert (cats["C"].top_code.code, cats["C"].top_code.students) == ("C1", 2)
    assert cats["A"].top_code is None
    assert summarize(r, []).categories == [] and summarize(r, []).sd_c is None


# ---- no I/O in painter/rubric ---------------------------------------------------------------
FORBIDDEN_IMPORTS = {"pathlib", "os", "io", "shutil", "requests", "tempfile", "glob"}


def test_the_rubric_package_does_no_io():
    pkg = Path(__file__).resolve().parent.parent / "painter" / "rubric"
    found = []
    for path in sorted(pkg.glob("*.py")):
        toks = list(tokenize.generate_tokens(io.StringIO(path.read_text(encoding="utf-8")).readline))
        for i, t in enumerate(toks):
            nxt = toks[i + 1].string if i + 1 < len(toks) else ""
            prev = toks[i - 1].string if i else ""
            if t.type == tokenize.NAME and t.string == "open" and nxt == "(" and prev != ".":
                found.append(f"{path.name}:{t.start[0]} open()")
            if t.type == tokenize.NAME and t.string in ("import", "from"):
                if nxt.split(".")[0] in FORBIDDEN_IMPORTS:
                    found.append(f"{path.name}:{t.start[0]} {t.string} {nxt}")
    assert not found, found


def test_rubric_selections_are_left_unchanged():
    r = rubric("synthetic-page.json")
    shared, mine = {"C1": 2}, {"C1": 1}
    before = copy.deepcopy((shared, mine))
    score_member(r, shared, mine)
    assert (shared, mine) == before


# ---- painter rubric check ------------------------------------------------------------------
def test_rubric_check_reports_ready_problems_and_unreadable(run_cli, tmp_path):
    code, out, err = run_cli("rubric", "check", str(GOLD / "ai105-strategic-proposal.json"))
    assert code == 0 and "110 codes in 5 categories, 75 points" in out
    assert "ready to grade with" in out
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(page_with(lambda d: d.update(totalPoints=21))), encoding="utf-8")
    code, out, err = run_cli("rubric", "check", str(bad))
    assert code == 1 and "  x Category caps total 20.00" in out
    code, out, err = run_cli("rubric", "check", str(tmp_path / "missing.json"))
    assert code == 2 and "no such file" in err


def test_time_left_is_the_median_done_unit_times_those_left():
    """G7: nothing until three are done; units with no time recorded don't count."""
    from painter.rubric import time_left
    p = time_left([300.0, 0.0, 240.0], 10)
    assert (p.units_done, p.unit_seconds, p.seconds_left) == (2, None, None)
    p = time_left([300.0, 240.0, 3600.0, 0.0], 10)             # one long interruption
    assert p.units_done == 3 and p.unit_seconds == 300.0 and p.seconds_left == 3000.0
    assert time_left([60.0] * 4, 0).seconds_left == 0.0


def test_time_left_reads_as_an_estimate():
    pytest.importorskip("PySide6")
    from painter.gui.grade_summary import about, pace_figure
    from painter.rubric import Pace
    assert about(30) == "under 1 min" and about(1500) == "≈ 25 min"
    assert about(4210) == "≈ 1 h 10 min" and about(3550) == "≈ 59 min"
    assert pace_figure(Pace(1, 5, None, None))[0] == "—"
    assert pace_figure(Pace(3, 0, 60.0, 0.0))[1] == "left · all done"
    big, caption, tip = pace_figure(Pace(3, 14, 300.0, 4200.0))
    assert big == "≈ 1 h 10 min" and caption == "left at your pace · 14 to go"
    assert "median" in tip and "a group counting once" in tip


# ---- the version line -------------------------------------------------------------------
PAINTERS = "ai105-digital-footprint.painter.json"


def without_version(schema=None) -> dict:
    data = raw(PAINTERS)
    del data["schema"]
    return data if schema is None else {"schema": schema, **data}


@pytest.mark.parametrize("schema", [None, "", "rubric", 1])
def test_a_missing_version_line_is_read_as_version_1(schema):
    """It used to be read as the browser grader's format, with an error per code."""
    check = load_rubric(without_version(schema))
    assert check.ok and "version line" in check.warnings[0]
    assert rubric_to_data(check.rubric) == rubric_to_data(rubric(PAINTERS))
    assert rubric_hash(check.rubric) == rubric_hash(rubric(PAINTERS))


def test_one_sign_of_painters_format_is_enough():
    codes = [{"code": "A1", "name": "Late", "deduction": {"kind": "fixed", "points": 1}}]
    for cat in ({"id": "A", "cap": 5, "codes": codes},
                {"id": "A", "cap": 5, "scoring": "capped", "codes": []}):
        check = load_rubric({"id": "x", "title": "x", "categories": [cat]})
        assert check.ok and check.rubric.source_format != "page"


@pytest.mark.parametrize("schema, says", [
    ("painter.rubric/2", "newer format (painter.rubric/2)"),
    ("painter.rubric/0", "isn't one Painter knows"),
    ("painter.rubric/new", "isn't one Painter knows"),
    ("painter.quiz/1", "isn't a rubric: it says it is painter.quiz/1"),
])
def test_another_version_is_refused_with_one_reason(schema, says):
    """Not guessed at: saving it again could drop what the newer version added."""
    check = load_rubric(without_version(schema))
    assert check.rubric is None and len(check.errors) == 1 and says in check.errors[0]


@pytest.mark.parametrize("name", PAGE_FILES)
def test_the_browser_graders_files_are_still_told_apart(name):
    data = raw(name)
    assert load_rubric(data).rubric.source_format == "page"
    del data["schemaVersion"]                             # by its keys, too
    assert load_rubric(data).rubric.source_format == "page"


def test_a_rubric_from_a_newer_painter_is_never_written_over(tmp_path):
    from painter.services.rubric_authoring import SaveRequest, save_rubric
    path = tmp_path / "newer.json"
    path.write_text(json.dumps(without_version("painter.rubric/2")), encoding="utf-8")
    before = path.read_bytes()
    with pytest.raises(RubricFileError, match="newer format"):
        save_rubric(SaveRequest(path, raw(PAINTERS)))
    assert path.read_bytes() == before


def test_saving_a_rubric_without_its_version_line_puts_it_back(tmp_path):
    from painter.services.rubric_authoring import SaveRequest, open_rubric, save_rubric
    path = tmp_path / "mine.json"
    path.write_text(json.dumps(without_version()), encoding="utf-8")
    opened = open_rubric(path)
    assert not opened.converted                           # not a browser grader file
    saved = save_rubric(SaveRequest(path, opened.doc, opened.mtime, opened.doc["id"]))
    assert saved.path == path
    assert json.loads(path.read_text(encoding="utf-8"))["schema"] == "painter.rubric/1"
    assert not load_rubric(path.read_text(encoding="utf-8")).warnings
