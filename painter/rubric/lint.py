"""Checks beyond loading (rubric authoring): things worth a look while writing a
rubric. All are warnings; none stops grading. No I/O.

lint() takes a rubric that loaded (load_rubric), so covers are expanded.
Checks that need more than the rubric (in use, another file with the same
id) belong to the services that can see those.
"""
from __future__ import annotations

from painter.rubric.model import (
    INSTRUCTOR, PER, WARNING, Category, Code, Problem, Rubric, fmt, problem,
)


def lint(rubric: Rubric) -> list[Problem]:
    out: list[Problem] = []
    for cat in rubric.categories:
        for code in cat.codes:
            out += _deduction_checks(cat, code)
            if not code.desc.strip():
                out.append(_warn(f"{code.code}: has no description.", code.code, "desc"))
        out += _covers_in_own_group(rubric, cat)
    out += _cycles(rubric)
    out += _same_names(rubric)
    if not rubric.minimum_c and not rubric.increment_c and any(
            c.deduction.kind == INSTRUCTOR for c in rubric.codes.values()):
        out.append(problem("Instructor-entered codes exist but the deduction rules (minimum "
                           "and increment) are empty.", ("rubric", "deduction_rules"),
                           WARNING))
    return out


def _warn(text: str, code: str, name: str) -> Problem:
    return problem(text, ("code", code, name), WARNING)


def _cap(cat: Category, code: Code) -> int | None:
    sub = cat.sub(code.sub) if code.sub else None
    return sub.cap_c if sub and sub.cap_c else cat.cap_c


def _deduction_checks(cat: Category, code: Code) -> list[Problem]:
    """Per-occurrence and instructor codes (fixed codes over their cap: load warns)."""
    d, c, cap = code.deduction, code.code, _cap(cat, code)
    out = []
    if d.kind == PER and d.points_c:
        if cap is not None and d.points_c > cap:
            out.append(_warn(f"{c}: one occurrence ({fmt(d.points_c)}) is more than its cap "
                             f"({fmt(cap)}).", c, "deduction"))
        if d.max_points_c is not None and d.max_points_c < d.points_c:
            out.append(_warn(f"{c}: at most {fmt(d.max_points_c)} points is less than one "
                             f"deduction ({fmt(d.points_c)}).", c, "deduction"))
        elif d.max_points_c is not None and d.max_count is not None and \
                d.max_count * d.points_c < d.max_points_c:
            out.append(_warn(f"{c}: {d.max_count} × {fmt(d.points_c)} never reaches the "
                             f"{fmt(d.max_points_c)}-point limit.", c, "deduction"))
    if d.kind == INSTRUCTOR and d.max_c is not None and cap is not None and d.max_c > cap:
        out.append(_warn(f"{c}: its maximum ({fmt(d.max_c)}) is more than its cap "
                         f"({fmt(cap)}).", c, "deduction"))
    return out


def _covers_in_own_group(rubric: Rubric, cat: Category) -> list[Problem]:
    out = []
    for group in cat.exclusive:
        for g in group:
            code = rubric.codes.get(g)
            for x in (code.covered if code else ()):
                if x in group and x != g:
                    out.append(_warn(f"{g}: covers {x}, which is in its own exclusive group.",
                                     g, "covers"))
    return out


def _cycles(rubric: Rubric) -> list[Problem]:
    """Covers that come back round (A covers B covers A): reported once each."""
    out, seen = [], set()
    for start in rubric.codes:
        path = _cycle_from(rubric, start, [start])
        if path and frozenset(path) not in seen:
            seen.add(frozenset(path))
            out.append(_warn(f"{start}: covers go round in a circle "
                             f"({' → '.join(path + [path[0]])}).", start, "covers"))
    return out


def _cycle_from(rubric: Rubric, code: str, path: list[str]) -> list[str] | None:
    for x in rubric.codes[code].covered:
        if x == path[0]:
            return path
        if x not in path and x in rubric.codes:
            found = _cycle_from(rubric, x, path + [x])
            if found:
                return found
    return None


def _same_names(rubric: Rubric) -> list[Problem]:
    first: dict[str, str] = {}
    out = []
    for code in rubric.codes.values():
        key = " ".join(code.name.lower().split())
        if not key:
            out.append(_warn(f"{code.code}: has no name.", code.code, "name"))
        elif key in first:
            out.append(_warn(f"{code.code}: has the same name as {first[key]}.",
                             code.code, "name"))
        else:
            first[key] = code.code
    return out
