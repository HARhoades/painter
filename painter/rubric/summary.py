"""Section figures from many students' results: the Grade screen's summary,
and what analytics will reuse. No I/O."""
from __future__ import annotations

from dataclasses import dataclass, field
import re
from statistics import fmean, pstdev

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


@dataclass
class Summary:
    students: int
    mean_c: float | None              # hundredths; None with no students
    low_c: int | None
    high_c: int | None
    codes: list[CodeCount] = field(default_factory=list)       # most frequent first
    flagged: list[tuple[str, list[str]]] = field(default_factory=list)  # (who, codes)
    sd_c: float | None = None         # population standard deviation of the totals
    max_c: int = 0
    categories: list[CategoryAverage] = field(default_factory=list)    # rubric order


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
                   categories=_category_averages([r for _, r in results]))


def _category_averages(results: list[Result]) -> list[CategoryAverage]:
    if not results:
        return []
    out = []
    for i, first in enumerate(results[0].categories):
        cats = [r.categories[i] for r in results]
        if first.off_the_top:
            mean = fmean(c.ded_c for c in cats)
        else:
            mean = fmean(c.score_c for c in cats)
        subs = [(sub.name, fmean(c.subs[j].ded_c for c in cats), sub.cap_c)
                for j, sub in enumerate(first.subs)]
        out.append(CategoryAverage(first.id, first.name, first.off_the_top, first.cap_c,
                                   mean, subs))
    return out
