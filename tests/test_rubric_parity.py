"""Painter's rubric engine gives the browser grader's results (rubric grading G1).

tests/golden/rubrics/page/*.cases.json hold generated cases and what the
page's own grading-core.js made of each: the total, errors, warnings,
review flags and the comment, word for word. The page is retired (G6) and its
scripts are gone; these committed results are the fixed reference, and
Painter must match all of it.

The page only took points off in its adjustments; Painter's adjustments are
signed, so the page's "2" is Painter's "-2" here.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from painter.rubric import GROUP_LABEL, SINGLE_LABEL, format_comment, load_rubric, score_member

GOLD = Path(__file__).resolve().parent / "golden" / "rubrics"
CASE_FILES = sorted((GOLD / "page").glob("*.cases.json"))


def rubric_for(cases_file: Path):
    name = cases_file.name.replace(".cases.json", ".json")
    check = load_rubric((GOLD / name).read_text(encoding="utf-8"))
    assert check.ok, check.errors
    return check.rubric


def painter_items(items):
    return [{"points": f"-{it['points']}" if str(it["points"]).strip() else it["points"],
             "reason": it["reason"]} for it in items]


def run_case(rubric, case):
    res = score_member(rubric, case["shared"], case["individual"] if case["group"] else None,
                       painter_items(case["items"]))
    if case["group"]:
        comment = format_comment(res, case["notes"], GROUP_LABEL)
    else:
        comment = format_comment(res, case["notes"][0], SINGLE_LABEL)
    return {"total_c": res.total_c, "max_c": res.max_c, "floored": res.floored,
            "errors": res.errors, "warnings": res.warnings,
            "flags": [code for code, _ in res.flags], "comment": comment}


def test_there_are_cases_for_every_rubric_the_page_could_load():
    assert {p.name.replace(".cases.json", "") for p in CASE_FILES} == {
        "synthetic-page", "ai105-digital-footprint", "si105-usma-dashboard",
        "si105-incremental-game", "si105-create-an-application"}


@pytest.mark.parametrize("cases_file", CASE_FILES, ids=lambda p: p.name.split(".")[0])
def test_every_case_matches_the_page(cases_file):
    rubric = rubric_for(cases_file)
    cases = json.loads(cases_file.read_text(encoding="utf-8"))
    mismatches = []
    for i, case in enumerate(cases):
        got = run_case(rubric, case)
        if got != case["expect"]:
            diff = {k: (got[k], case["expect"][k]) for k in got if got[k] != case["expect"][k]}
            mismatches.append((i, diff))
    assert not mismatches, mismatches[:3]


def test_the_cases_cover_what_matters():
    """Guard against a generator change that stops exercising the hard parts."""
    cases = json.loads((GOLD / "page" / "synthetic-page.cases.json").read_text(encoding="utf-8"))
    comments = [c["expect"]["comment"] for c in cases]
    assert sum(c["group"] for c in cases) >= 30
    assert sum(bool(c["expect"]["errors"]) for c in cases) >= 20
    assert sum(c["expect"]["floored"] for c in cases) >= 5
    for words in ("deductions capped at", "category score set to 0", "Individual adjustments:",
                  "Adjustments:", "(x", "No deficiencies noted.", "Score cannot go below 0."):
        assert any(words in c for c in comments), words
    assert any("absorbed by" in w for c in cases for w in c["expect"]["warnings"])
    assert any("mutually exclusive" in e for c in cases for e in c["expect"]["errors"])
