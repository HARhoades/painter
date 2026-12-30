"""Did Canvas save the grade that was sent? One rule per way of grading.

What Canvas does with a posted_grade: "85%" is a share of the points possible,
a plain number is points, a letter (or a GPA name) must be in the grading scheme
and gives the top of its range, pass/complete is full points and
fail/incomplete is zero. entered_grade and entered_score are what was posted;
grade and score are after a late policy's deduction, so only the entered ones
are compared, and a deduction is a note, not a problem.
"""
from __future__ import annotations

import re

UNCHECKED = "couldn't check"            # a problem starting so: unknown, not wrong
NUMBER = re.compile(r"(-?\d+(?:\.\d+)?)\s*(%?)")
TOLERANCE = 0.011                       # Canvas may round to two decimals
PASS, FAIL = {"pass", "complete"}, {"fail", "incomplete"}


def _entered(sub: dict, what: str):
    """entered_grade / entered_score, or the final one if Canvas left it out."""
    value = sub.get(f"entered_{what}")
    return sub.get(what) if value is None else value


def _score(sub: dict) -> float | None:
    try:
        return float(_entered(sub, "score"))
    except (TypeError, ValueError):
        return None


def _is(score: float | None, expected: float) -> bool:
    return score is not None and abs(score - expected) <= TOLERANCE


def _number_problem(value: float, percent: bool, sent: str, sub: dict,
                    points: float | None) -> str:
    score, shown = _score(sub), str(_entered(sub, "grade") or "").strip()
    if not percent:
        # On a grading scheme a number may also be a grade's name ("4.0").
        ok = _is(score, value) or shown.casefold() == sent.casefold()
        return "" if ok else f"score is {score}, expected {sent}"
    if points:
        want = points * value / 100
        return "" if _is(score, want) else \
            f"score is {score}, expected {want:g} ({sent} of {points:g})"
    number = NUMBER.fullmatch(shown)            # no points possible: a share of nothing
    if number and number.group(2) and _is(float(number.group(1)), value):
        return ""
    return f"{UNCHECKED} {sent}: the assignment has no points to take a percentage of"


def grade_problem(sent: str, sub: dict, gtype: str, points: float | None) -> str:
    """"" if Canvas holds the grade sent; else what's wrong, in words."""
    sent = sent.strip()
    shown = str(_entered(sub, "grade") or "").strip()
    if not shown and _score(sub) is None:
        return "no grade recorded"
    number = NUMBER.fullmatch(sent)
    if number:
        return _number_problem(float(number.group(1)), bool(number.group(2)), sent, sub, points)
    word = sent.casefold()
    if gtype == "pass_fail" or word in PASS | FAIL:
        same = PASS if word in PASS else FAIL
        if shown:
            return "" if shown.casefold() in same else f"grade is {shown}, expected {sent}"
        full = (points or 0) if same is PASS else 0
        return "" if _is(_score(sub), full) else f"score is {_score(sub)}, expected {sent}"
    if not shown:
        return f"{UNCHECKED}: Canvas shows a score of {_score(sub)} but no grade"
    return "" if shown.casefold() == word else f"grade is {shown}, expected {sent}"


def late_note(sub: dict | None) -> str:
    """What Canvas's late policy took off, if anything."""
    if not sub:
        return ""
    off = sub.get("points_deducted")
    if off is None and sub.get("entered_score") is not None and sub.get("score") is not None:
        off = float(sub["entered_score"]) - float(sub["score"])
    if not off or float(off) <= 0:
        return ""
    return f"Canvas took off {float(off):g} point{'s' * (float(off) != 1)} for lateness"


def outcome(problems: list[str]) -> str:
    """One word for the log: verified, wrong or couldn't check."""
    if not problems:
        return "verified"
    return UNCHECKED if all(p.startswith(UNCHECKED) for p in problems) else "wrong"
