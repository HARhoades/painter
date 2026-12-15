"""Saved test cases ("Try it", rubric authoring R3): checking and running them. No I/O.

A case holds selections and adjustments exactly as a grading session does,
and what they should score. Running a case scores it with score_member, the
same call grading uses; a case whose total or a category's score moved after
an edit is "changed". Problems with a case are warnings only: a broken case
never stops a rubric from being graded with.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from painter.rubric.model import (
    FIXED, INSTRUCTOR, PER, WARNING, Expect, Problem, Rubric, RubricCase, fmt, problem,
)
from painter.rubric.score import Result, score_member

PASSED, CHANGED, BROKEN, CANT_RUN = "passed", "changed", "broken", "can't run"


@dataclass
class CaseResult:
    name: str
    state: str                        # passed | changed | broken | can't run
    expected_c: int | None = None
    actual_c: int | None = None
    moved: dict[str, tuple] = field(default_factory=dict)   # category -> (expected, now)
    reason: str = ""

    @property
    def ok(self) -> bool:
        return self.state == PASSED


def category_scores(res: Result) -> dict[str, int]:
    """Each category's figure as a case stores it: a capped category's score, an
    off-the-top category's deduction."""
    return {c.id: (c.ded_c if c.off_the_top else c.score_c) for c in res.categories}


def make_case(rubric: Rubric, name: str, sel: dict, adjustments=None) -> RubricCase:
    """A case from what is ticked now, expecting what it scores now."""
    adjustments = list(adjustments or [])
    res = score_member(rubric, dict(sel), None, adjustments)
    return RubricCase(name, dict(sel), adjustments, Expect(res.total_c, category_scores(res)))


# ---- checks ---------------------------------------------------------------------------
def case_problems(rubric: Rubric, i: int, case: RubricCase) -> list[Problem]:
    """What's wrong with a saved case, as warnings that name it."""
    label = f"Test case {case.name!r}" if case.name else f"Test case {i + 1}"
    out = [problem(f"{label}: {text}", ("case", i, where), WARNING)
           for where, text in _case_faults(rubric, i, case)]
    return out


def _case_faults(rubric: Rubric, i: int, case: RubricCase):
    if not case.name.strip():
        yield "name", "it has no name."
    elif any(t.name == case.name for t in rubric.tests[:i]):
        yield "name", "another case has the same name."
    yield from _selection_faults(rubric, case.sel)
    for adj in case.adjustments:
        if not isinstance(adj, dict) or not str(adj.get("reason") or "").strip():
            yield "adjustments", "an adjustment has no reason."
    if case.expect is None or case.expect.total_c is None:
        yield "expect", "it has no expected total, so it can't be checked."


def _selection_faults(rubric: Rubric, sel: dict):
    retired = {r.upper() for cat in rubric.categories for r in cat.retired}
    for code, value in sel.items():
        if code in rubric.codes:
            if not _shape_ok(rubric.codes[code].deduction.kind, value):
                yield "sel", f"{code} is given {value!r}, which doesn't fit its kind."
        elif code.upper() in retired:
            yield "sel", f"it names {code}, which was deleted (retired)."
        else:
            yield "sel", f"it names {code}, which isn't a code."


def _shape_ok(kind: str, value) -> bool:
    if kind == FIXED:
        return isinstance(value, bool)
    if kind == PER:
        return isinstance(value, int) and not isinstance(value, bool) and value >= 0
    if kind == INSTRUCTOR:
        return isinstance(value, dict) and "points" in value
    return False


# ---- running --------------------------------------------------------------------------
def run_cases(rubric: Rubric, cases=None, ready: bool = True) -> list[CaseResult]:
    """Run the cases (the rubric's own by default). ready: False when the rubric
    has errors; then nothing is scored."""
    cases = rubric.tests if cases is None else cases
    return [run_case(rubric, i, case, ready) for i, case in enumerate(cases)]


def run_case(rubric: Rubric, i: int, case: RubricCase, ready: bool = True) -> CaseResult:
    expected = case.expect.total_c if case.expect else None
    if not ready:
        return CaseResult(case.name, CANT_RUN, expected, reason="the rubric has errors")
    faults = [text for where, text in _case_faults(rubric, i, case)
              if where in ("sel", "adjustments")]
    if faults:
        return CaseResult(case.name, BROKEN, expected, reason=faults[0])
    if expected is None:
        return CaseResult(case.name, CANT_RUN, reason="no expected total")
    res = score_member(rubric, dict(case.sel), None, list(case.adjustments))
    if res.errors:
        return CaseResult(case.name, BROKEN, expected, res.total_c, reason=res.errors[0])
    now = category_scores(res)
    moved = {cid: (was, now.get(cid)) for cid, was in case.expect.categories_c.items()
             if now.get(cid) != was}
    state = PASSED if res.total_c == expected and not moved else CHANGED
    reason = "" if state == PASSED else _changed_text(expected, res.total_c, moved)
    return CaseResult(case.name, state, expected, res.total_c, moved, reason)


def _changed_text(expected: int, actual: int, moved: dict) -> str:
    parts = [f"total {fmt(expected)} → {fmt(actual)}"] if expected != actual else []
    parts += [f"{cid} {fmt(was)} → {'gone' if now is None else fmt(now)}"
              for cid, (was, now) in moved.items()]
    return "; ".join(parts)
