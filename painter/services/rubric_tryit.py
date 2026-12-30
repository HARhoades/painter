"""Trying a rubric on a pretend student (rubric authoring; `painter rubric try`,
and the editor's Try it panel in R3).

A scratch session holds one pretend student and no files, so the Grade
screen's own rules (grading_actions.Editor: exclusive groups, covered codes,
shared limits, quick entry) and its comment (grading_session.comment_for)
are used unchanged: what a try-out shows is what grading does.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re

from painter.rubric.model import INSTRUCTOR, PER, Rubric
from painter.rubric.load import rubric_hash
from painter.rubric.score import Result
from painter.services.grade_files import GradeEntry
from painter.services.grading_actions import Editor
from painter.services.grading_session import Session, comment_for, result_for

STUDENT = "id:0"
_POINTS = re.compile(r"^([A-Za-z]+\d+[A-Za-z]*)=(\d+(?:\.\d{1,2})?)(?::(.*))?$")


def scratch_session(rubric: Rubric) -> Session:
    """An in-memory session with one pretend student; nothing is ever written."""
    nowhere = Path("(try-out)")
    return Session(nowhere, nowhere, nowhere, rubric, "", rubric_hash(rubric), 0,
                   "Try-out", None, "", "",
                   entries=[GradeEntry(0, "Pretend student", "0", "", "")])


def carry_over(s: Session, sel: dict) -> tuple[dict, list[str]]:
    """Put selections made with an earlier version of the rubric onto the pretend
    student, by the same rules as ticking them. Returns what was kept, and a line
    for each code that no longer fits: deleted, covered now, over a limit."""
    ed = Editor(s, STUDENT)
    dropped = []
    for old, value in sel.items():
        code = s.rubric.resolve(old)
        if code is None:
            dropped.append(f"{old} is no longer a code")
            continue
        kind, before = s.rubric.codes[code].deduction.kind, len(ed.messages)
        if kind == PER:
            ed.set_count(code, value if isinstance(value, int) and value is not True else 1)
        else:
            ed.set_on(code, True)
            if kind == INSTRUCTOR and code in ed.sel and isinstance(value, dict):
                ed.set_instructor(code, str(value.get("points") or ""),
                                  str(value.get("note") or ""))
        dropped += [m.text for m in ed.messages[before:]]
    return dict(ed.sel), dropped


@dataclass
class TryOut:
    sel: dict
    result: Result
    comment: str
    done: list[str] = field(default_factory=list)       # "A4 on", "B2 x3"
    messages: list[str] = field(default_factory=list)   # refusals and notes, as grading shows
    unknown: list[str] = field(default_factory=list)    # tokens that aren't codes


def try_codes(rubric: Rubric, tokens: list[str], adjustments=None) -> TryOut:
    """Apply codes as quick entry does ("A4", "A4x2", "-A4"); an instructor code
    takes its points as CODE=POINTS or CODE=POINTS:note."""
    s = scratch_session(rubric)
    ed = Editor(s, STUDENT)
    out = TryOut({}, None, "")
    for token in tokens:
        m = _POINTS.match(token)
        code = rubric.resolve(m.group(1)) if m else None
        if m and code and rubric.codes[code].deduction.kind == INSTRUCTOR:
            ed.set_instructor(code, m.group(2), m.group(3) or "")
            out.done.append(f"{code} {m.group(2)}")
            continue
        quick = ed.quick_entry(token)
        out.done += quick.done
        out.unknown += quick.unknown
    s.state(STUDENT).adjustments = list(adjustments or [])
    out.messages = [m.text for m in ed.messages]
    out.sel = dict(s.state(STUDENT).sel)
    out.result = result_for(s, STUDENT)
    out.comment = comment_for(s, STUDENT)
    return out
