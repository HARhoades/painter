"""Section figures from many students' results: the Grade screen's summary,
and what analytics will reuse. No I/O."""
from __future__ import annotations

from dataclasses import dataclass, field
import re

from painter.rubric.model import Rubric
from painter.rubric.score import Result


@dataclass
class CodeCount:
    code: str
    name: str
    students: int                     # students with at least one line for the code


@dataclass
class Summary:
    students: int
    mean_c: float | None              # hundredths; None with no students
    low_c: int | None
    high_c: int | None
    codes: list[CodeCount] = field(default_factory=list)       # most frequent first
    flagged: list[tuple[str, list[str]]] = field(default_factory=list)  # (who, codes)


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
    return Summary(len(results), sum(totals) / len(totals) if totals else None,
                   min(totals) if totals else None, max(totals) if totals else None,
                   [CodeCount(c, rubric.codes[c].name, n) for c, n in codes], flagged)
