"""Scoring a student against a rubric. No I/O.

A port of the retired browser grader's grading-core.js (its results and messages
are kept, tests/golden/rubrics), plus shared limits, codes straight in a
category beside its subcategories, per-code limits on instructor-entered
points, and adjustments that add points as well as take them off.

Selections map a code to: True (a fixed code), a count (per occurrence), or
{"points": ..., "note": ...} (instructor-entered). Adjustments are
{"points": ..., "reason": ...} with signed points: -0.5 takes half a point
off, 2 (or +2) adds two.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math

from painter.rubric.model import (
    FIXED, INSTRUCTOR, PER, Category, Code, Rubric, fmt, fmt_grade,
    has_two_decimals_at_most, parse_points, to_c,
)


@dataclass
class Line:
    code: str
    name: str
    category: str
    sub: str | None
    kind: str
    count: int
    points_c: int
    note: str = ""
    source: str = "shared"            # shared | individual (a group member's own)


@dataclass
class SubResult:
    id: str
    name: str
    cap_c: int
    raw_c: int
    ded_c: int
    capped: bool


@dataclass
class CategoryResult:
    id: str
    name: str
    off_the_top: bool
    cap_c: int
    raw_c: int
    ded_c: int
    score_c: int = 0
    zeroed: bool = False
    capped: bool = False
    over_cap: bool = False
    subs: list[SubResult] = field(default_factory=list)


@dataclass
class Adjustment:
    change_c: int                     # signed: < 0 takes points off, > 0 adds
    reason: str


@dataclass
class Result:
    total_c: int
    max_c: int
    categories: list[CategoryResult]
    lines: list[Line]
    flags: list[tuple[str, str]]      # (code, name) to review
    warnings: list[str]
    errors: list[str]
    floored: bool
    adjustments: list[Adjustment] = field(default_factory=list)
    adjustment_c: int = 0             # their net effect
    rubric_c: int = 0                 # the total before adjustments

    @property
    def valid(self) -> bool:
        return not self.errors

    @property
    def above_max(self) -> bool:
        return self.total_c > self.max_c


# ---- one selection ------------------------------------------------------------------
def is_on(value) -> bool:
    if value is True:
        return True
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value > 0
    return isinstance(value, dict)


def count_of(value) -> int:
    """How many times a selection counts: a number's whole part, else 1 (0 if absent)."""
    if value is None:
        return 0
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return math.floor(value)
    return 1


def _covered_by(rubric: Rubric, sel: dict) -> dict[str, str]:
    """Code -> the chosen code that covers it (the first, in rubric order)."""
    out: dict[str, str] = {}
    for code, c in rubric.codes.items():
        if is_on(sel.get(code)):
            for a in c.covered:
                out.setdefault(a, code)
    return out


def _instructor_points(rubric: Rubric, code: Code, value, errors: list[str]) -> tuple[int, str]:
    d, c = code.deduction, code.code
    raw = value.get("points") if isinstance(value, dict) else None
    note = str(value.get("note") or "").strip() if isinstance(value, dict) else ""
    p = parse_points(raw)
    points_c = 0
    if p is None or not p > 0:
        errors.append(f"{c}: enter a point deduction.")
    else:
        points_c = to_c(p)
        if rubric.increment_c == 1 and not has_two_decimals_at_most(p):
            errors.append(f"{c}: use at most two decimal places.")
        if points_c < (rubric.minimum_c or 0):
            errors.append(f"{c}: deduction {fmt(points_c)} is below the "
                          f"{fmt(rubric.minimum_c)} minimum.")
        if rubric.increment_c and points_c % rubric.increment_c:
            errors.append(f"{c}: deduction must be in {fmt(rubric.increment_c)}-point increments.")
        if d.min_c is not None and points_c < d.min_c:
            errors.append(f"{c}: deduction {fmt(points_c)} is below this code's "
                          f"{fmt(d.min_c)} minimum.")
        if d.max_c is not None and points_c > d.max_c:
            errors.append(f"{c}: deduction {fmt(points_c)} is above this code's "
                          f"{fmt(d.max_c)} maximum.")
    if d.comment_required and not note:
        errors.append(f"{c}: a note explaining the deduction is required.")
    return points_c, note


def _line(rubric: Rubric, code: Code, value, warnings: list[str], errors: list[str]) -> Line:
    d, c = code.deduction, code.code
    count, note = 1, ""
    if d.kind == FIXED:
        points_c = d.points_c or 0
    elif d.kind == PER:
        count = count_of(value) if isinstance(value, (int, float)) else 1
        if d.max_count is not None and count > d.max_count:
            warnings.append(f"{c}: {count} occurrences entered, limited to {d.max_count}.")
            count = d.max_count
        points_c = (d.points_c or 0) * count
        if d.max_points_c is not None and points_c > d.max_points_c:
            points_c = d.max_points_c
    else:
        points_c, note = _instructor_points(rubric, code, value, errors)
    return Line(c, code.name, code.category, code.sub, d.kind, count, points_c, note)


# ---- one category -------------------------------------------------------------------
def _group_errors(cat: Category, sel: dict, covered: dict, errors: list[str]) -> None:
    for group in cat.exclusive:
        on = [g for g in group if is_on(sel.get(g)) and g not in covered]
        if len(on) > 1:
            errors.append(f"{' and '.join(on)} are mutually exclusive; select only one.")
    for lim in cat.limits:
        on = [g for g in lim.codes if is_on(sel.get(g)) and g not in covered]
        total = sum(count_of(sel.get(g)) for g in on)
        if total > lim.max:
            errors.append(f"{', '.join(lim.codes)} share a limit of {lim.max} together; "
                          f"{total} are charged ({', '.join(on)}).")


def _category_lines(rubric: Rubric, cat: Category, sel: dict, covered: dict,
                    out: dict) -> tuple[list[Line], bool]:
    lines, zeroed = [], False
    for code in cat.codes:
        value = sel.get(code.code)
        if not is_on(value):
            continue
        if code.code in covered:
            out["warnings"].append(f"{code.code} ignored: absorbed by {covered[code.code]}.")
            continue
        lines.append(_line(rubric, code, value, out["warnings"], out["errors"]))
        zeroed = zeroed or code.zeroes_category
        if code.review_flag:
            out["flags"].append((code.code, code.name))
    return lines, zeroed


def _capped_deduction(cat: Category, lines: list[Line]) -> tuple[int, list[SubResult]]:
    """Subcategory caps, then codes straight in the category. A subcategory
    without a cap shares the category's."""
    if not cat.subcategories:
        return sum(ln.points_c for ln in lines), []
    subs, ded = [], 0
    for s in cat.subcategories:
        cap = s.cap_c if s.cap_c is not None else cat.cap_c
        raw = sum(ln.points_c for ln in lines if ln.sub == s.id)
        sub_ded = min(raw, cap)
        subs.append(SubResult(s.id, s.name, cap, raw, sub_ded, raw > sub_ded))
        ded += sub_ded
    return ded + sum(ln.points_c for ln in lines if not ln.sub), subs


def _category_result(cat: Category, lines: list[Line], zeroed: bool) -> CategoryResult:
    raw = sum(ln.points_c for ln in lines)
    if cat.off_the_top:
        return CategoryResult(cat.id, cat.name, True, 0, raw, raw)
    cap = cat.cap_c or 0
    ded, subs = _capped_deduction(cat, lines)
    if zeroed:
        ded = cap
    over_cap = ded > cap and not zeroed
    ded = min(ded, cap)
    return CategoryResult(cat.id, cat.name, False, cap, raw, ded, cap - ded, zeroed,
                          raw > ded and not zeroed, over_cap, subs)


def score(rubric: Rubric, selections: dict) -> Result:
    """The rubric's score for these selections, before any adjustments."""
    sel = selections or {}
    out = {"warnings": [], "errors": [], "flags": []}
    covered = _covered_by(rubric, sel)
    cats, lines = [], []
    for cat in rubric.categories:
        _group_errors(cat, sel, covered, out["errors"])
        cat_lines, zeroed = _category_lines(rubric, cat, sel, covered, out)
        cats.append(_category_result(cat, cat_lines, zeroed))
        lines += cat_lines
    for code in sel:
        if code not in rubric.codes and is_on(sel[code]):
            out["errors"].append(f"{code} is not a code in this rubric.")
    total = sum(c.score_c for c in cats if not c.off_the_top)
    off_top = sum(c.ded_c for c in cats if c.off_the_top)
    return Result(max(0, total - off_top), rubric.max_c, cats, lines, out["flags"],
                  out["warnings"], out["errors"], off_top > total,
                  rubric_c=max(0, total - off_top))


# ---- groups, individual codes and adjustments ---------------------------------------
@dataclass
class Merged:
    sel: dict
    individual_only: set[str]
    split: dict[str, int]             # per-occurrence codes counted by both: the group's count
    warnings: list[str]


def merge_selections(rubric: Rubric, shared: dict, individual: dict) -> Merged:
    """A group's shared selection plus one member's own codes. Per-occurrence
    codes add their counts; a fixed or instructor code already shared isn't
    applied twice."""
    sel, only, split, warnings = dict(shared or {}), set(), {}, []
    for code, value in (individual or {}).items():
        c = rubric.codes.get(code)
        if c is None or value is None:
            continue
        if code not in sel:
            sel[code] = value
            only.add(code)
        elif c.deduction.kind == PER:
            split[code] = count_of(sel[code])
            sel[code] = count_of(sel[code]) + count_of(value)
        else:
            warnings.append(f"{code} is already applied to the whole group, so the "
                            "individual entry has no effect.")
    return Merged(sel, only, split, warnings)


def _attribute(rubric: Rubric, merged: Merged, res: Result) -> tuple[list[Line], list[str]]:
    """Each line marked shared or individual; a per-occurrence code counted by
    both is split, the group's share first."""
    lines, warnings = [], []
    for ln in res.lines:
        if ln.code in merged.individual_only:
            lines.append(_with(ln, source="individual"))
            continue
        if ln.code not in merged.split:
            lines.append(ln)
            continue
        d = rubric.codes[ln.code].deduction
        g = min(merged.split[ln.code], d.max_count if d.max_count is not None else math.inf)
        g_pts = (d.points_c or 0) * g
        if d.max_points_c is not None:
            g_pts = min(g_pts, d.max_points_c)
        g_pts = min(g_pts, ln.points_c)
        if g > 0:
            lines.append(_with(ln, count=int(g), points_c=g_pts))
        ic, ip = ln.count - g, ln.points_c - g_pts
        if ic > 0 and ip > 0:
            lines.append(_with(ln, count=int(ic), points_c=ip, source="individual"))
        else:
            warnings.append(f"{ln.code}: the individual count adds nothing because the "
                            "code's limit is already reached.")
    return lines, warnings


def _with(ln: Line, **changes) -> Line:
    return Line(**{**ln.__dict__, **changes})


def _adjustments(rubric: Rubric, items, errors: list[str]) -> list[Adjustment]:
    out = []
    for k, it in enumerate(items or [], start=1):
        raw = (it or {}).get("points")
        reason = str((it or {}).get("reason") or "").strip()
        if (raw is None or str(raw).strip() == "") and not reason:
            continue                                   # a blank row
        p = parse_points(raw)
        if p is None or p == 0:
            errors.append(f"Point adjustment {k}: enter the points to take off or add.")
        elif not has_two_decimals_at_most(p):
            errors.append(f"Point adjustment {k}: use at most two decimal places.")
        elif rubric.increment_c and to_c(p) % rubric.increment_c:
            errors.append(f"Point adjustment {k}: points must be in "
                          f"{fmt(rubric.increment_c)}-point increments.")
        if not reason:
            errors.append(f"Point adjustment {k}: a reason is required (it goes in the comment).")
        if p is not None and p != 0:
            out.append(Adjustment(to_c(p), reason))
    return out


def score_member(rubric: Rubric, shared: dict, individual: dict | None = None,
                 adjustments=None) -> Result:
    """One student: shared (or their own) codes, a group member's own codes,
    then adjustments. Caps and the floor at 0 apply to the codes; adjustments
    then move the total, which still never goes below 0. A total above the
    rubric's is allowed, with a warning."""
    merged = merge_selections(rubric, shared, individual or {})
    res = score(rubric, merged.sel)
    lines, split_warnings = _attribute(rubric, merged, res)
    errors = list(res.errors)
    items = _adjustments(rubric, adjustments, errors)
    net = sum(a.change_c for a in items)
    total = max(0, res.total_c + net)
    warnings = res.warnings + merged.warnings + split_warnings
    if total > res.max_c:
        warnings.append(f"The total {fmt_grade(total)} is above the rubric's "
                        f"{fmt_grade(res.max_c)} because of added points.")
    return Result(total, res.max_c, res.categories, lines, res.flags, warnings, errors,
                  res.floored or res.total_c + net < 0, items, net, res.total_c)
