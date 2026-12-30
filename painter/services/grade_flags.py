"""Yellow "check this" flags: a grade that can be posted, but that Canvas may read
differently from what was meant. They never block anything, and each says how
Canvas will read the grade. Pure, so they show wherever the assignment's points
are known: Preview, Review, the confirm window, the Grade screen, the command line.
"""
from __future__ import annotations

import re

NUMBER = re.compile(r"(-?\d+(?:\.\d+)?)\s*(%?)")
SCORE_LINE = re.compile(r"\s*Score:\s*-?[\d.]+\s*/\s*(\d+(?:\.\d+)?)", re.I)
PASS_FAIL = {"pass", "fail", "complete", "incomplete"}


def _of(points: float | None) -> str:
    return f" of {points:g}" if points else ""


def grade_flags(grade: str, gtype: str, points: float | None) -> list[str]:
    """How Canvas will read this grade, where that may surprise."""
    grade = (grade or "").strip()
    m = NUMBER.fullmatch(grade)
    if gtype in ("letter_grade", "gpa_scale"):
        return _scheme_flags(grade, m, gtype, points)
    if m is None or gtype not in ("points", "percent"):
        return []
    value, percent = float(m.group(1)), bool(m.group(2))
    out = []
    if percent:
        if value > 100:
            out.append(f"grade {grade} is above 100%")
        if gtype == "points":
            out.append(f"{grade} will post as {points * value / 100:g} of {points:g}" if points
                       else f"{grade} is a percentage, but the assignment has no points")
        return out
    if gtype == "points":
        return [f"grade {grade} is above points possible ({points:g})"] \
            if points is not None and value > points else []
    if points == 100:                             # 95 points of 100 is 95%
        return [f"grade {grade} is above 100%"] if value > 100 else []
    share = f" ({value / points * 100:g}%)" if points else ""
    return [f"{grade} has no % sign: it will post as {value:g} points{_of(points)}{share}. "
            f"Meant {grade}%?"]


def _scheme_flags(grade: str, m, gtype: str, points: float | None) -> list[str]:
    what = "letter grade" if gtype == "letter_grade" else "grade on the GPA scale"
    if grade.casefold() in PASS_FAIL:
        return [f"{grade} isn't a {what}: Canvas gives it full points or none"]
    if m is None:
        return []
    value = float(m.group(1))
    if m.group(2):
        return [f"{grade} isn't a {what}: Canvas turns it into one"]
    if gtype == "gpa_scale" and value <= 5:       # "3.5" is a name on the scale
        return []
    return [f"{grade} isn't a {what}: it will post as {value:g} points{_of(points)}"]


def rubric_total(comment: str) -> float | None:
    """What a rubric comment was scored out of ("Score: 66/75"), if it is one."""
    m = SCORE_LINE.match(comment or "")
    return float(m.group(1)) if m else None


def total_flag(total: float | None, gtype: str, points: float | None) -> str:
    """The rubric's total isn't the assignment's points: 66 of 75 posts as 66."""
    if total is None or not points or abs(total - points) < 1e-9:
        return ""
    return (f"the rubric is out of {total:g}, the assignment out of {points:g}: a score of "
            f"{total:g} will post as {total:g} of {points:g}")


def rubric_flags(comments: list[str], gtype: str, points: float | None) -> list[str]:
    """One flag per different rubric total among a file's comments."""
    totals = sorted({t for c in comments if (t := rubric_total(c)) is not None})
    return [f for t in totals if (f := total_flag(t, gtype, points))]
