"""Section figures from many students' results: the Grade screen's summary,
and what analytics will reuse. No I/O."""
from __future__ import annotations

from dataclasses import dataclass, field
import re
from statistics import fmean, median, pstdev

from painter.rubric.model import Rubric
from painter.rubric.score import Result


@dataclass
class CodeCount:
    code: str
    name: str
    students: int                     # students with at least one line for the code


@dataclass
class CategoryAverage:
    id: str
    name: str
    off_the_top: bool
    cap_c: int
    mean_c: float                     # capped: the average score; off the top: the average taken off
    subs: list[tuple[str, float, int]] = field(default_factory=list)   # (name, average off, cap)
    values_c: list[int] = field(default_factory=list)   # each student's score (or amount taken off)
    top_code: CodeCount | None = None   # the code in this category the most students got


@dataclass
class Summary:
    students: int
    mean_c: float | None              # hundredths; None with no students
    low_c: int | None
    high_c: int | None
    codes: list[CodeCount] = field(default_factory=list)       # most frequent first
    flagged: list[tuple[str, list[str]]] = field(default_factory=list)  # (who, codes)
    sd_c: float | None = None         # population standard deviation of the totals
    median_c: float | None = None
    max_c: int = 0
    categories: list[CategoryAverage] = field(default_factory=list)    # rubric order


PACE_AFTER = 3                        # done units needed before a time-left estimate


@dataclass
class Pace:
    """Time left at the grader's pace. A unit is what is graded at once: a student
    on their own, or a whole group (its members' time added up)."""
    units_done: int                   # done units with time recorded
    units_left: int
    unit_seconds: float | None        # median time per done unit; None below PACE_AFTER
    seconds_left: float | None        # unit_seconds x units_left


def time_left(done_seconds: list[float], units_left: int, least: int = PACE_AFTER) -> Pace:
    """done_seconds: the active time of each unit marked done (units with no time
    recorded, e.g. rebuilt from a record, left out). A median, so one long
    interruption doesn't skew it; nothing until `least` units are done."""
    times = [s for s in done_seconds if s and s > 0]
    if len(times) < least:
        return Pace(len(times), units_left, None, None)
    per = median(times)
    return Pace(len(times), units_left, per, per * units_left)


def _natural(code: str):
    return [int(t) if t.isdigit() else t.casefold() for t in re.split(r"(\d+)", code)]


def summarize(rubric: Rubric, results: list[tuple[str, Result]]) -> Summary:
    """results: (who, their result) for the students to count, e.g. those marked done."""
    totals = [r.total_c for _, r in results]
    freq: dict[str, int] = {}
    flagged = []
    for who, r in results:
        for code in {ln.code for ln in r.lines}:
            freq[code] = freq.get(code, 0) + 1
        if r.flags:
            flagged.append((who, [code for code, _ in r.flags]))
    codes = sorted(freq.items(), key=lambda kv: (-kv[1], _natural(kv[0])))
    return Summary(len(results), fmean(totals) if totals else None,
                   min(totals) if totals else None, max(totals) if totals else None,
                   [CodeCount(c, rubric.codes[c].name, n) for c, n in codes], flagged,
                   sd_c=pstdev(totals) if totals else None, max_c=rubric.max_c,
                   median_c=median(totals) if totals else None,
                   categories=_category_averages(rubric, [r for _, r in results]))


def _category_averages(rubric: Rubric, results: list[Result]) -> list[CategoryAverage]:
    if not results:
        return []
    out = []
    for i, first in enumerate(results[0].categories):
        cats = [r.categories[i] for r in results]
        values = [c.ded_c if first.off_the_top else c.score_c for c in cats]
        subs = [(sub.name, fmean(c.subs[j].ded_c for c in cats), sub.cap_c)
                for j, sub in enumerate(first.subs)]
        out.append(CategoryAverage(first.id, first.name, first.off_the_top, first.cap_c,
                                   fmean(values), subs, values,
                                   _top_code(rubric, results, first.id)))
    return out


def _top_code(rubric: Rubric, results: list[Result], cat_id: str) -> CodeCount | None:
    freq: dict[str, int] = {}
    for r in results:
        for code in {ln.code for ln in r.lines if ln.category == cat_id}:
            freq[code] = freq.get(code, 0) + 1
    if not freq:
        return None
    code, n = min(freq.items(), key=lambda kv: (-kv[1], _natural(kv[0])))
    return CodeCount(code, rubric.codes[code].name, n)
