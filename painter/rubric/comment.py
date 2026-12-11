"""The comment a student gets, and reading one back. No I/O.

format_comment() writes exactly what the browser grader wrote (its
formatComment), plus "+" lines for added points. parse_comment() reads such
a comment back into the codes, counts, points and notes that produced it,
for rebuilding a grading session from a grade file; the caller re-scores
and re-formats, and trusts it only when that gives the same text.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import re

from painter.rubric.model import FIXED, PER, Rubric, fmt, fmt_grade
from painter.rubric.score import Line, Result

GROUP_LABEL = "Individual adjustments:"     # a group member's own codes and adjustments
SINGLE_LABEL = "Adjustments:"               # a student graded on their own
NO_DEFICIENCIES = "No deficiencies noted."
FLOORED = "Score cannot go below 0."


def line_text(ln: Line) -> str:
    text = f"{ln.code} {ln.name}"
    if ln.kind == PER and ln.count > 1:
        text += f" (x{ln.count})"
    if ln.note:
        text += f": {ln.note}"
    return text + f": -{fmt(ln.points_c)}"


def adjustment_text(change_c: int, reason: str) -> str:
    return f"{reason}: {'+' if change_c > 0 else '-'}{fmt(abs(change_c))}"


def format_comment(result: Result, notes=(), individual_label: str = GROUP_LABEL) -> str:
    """One line per item, as the instructor's practice has it. Review flags
    aren't in the comment. notes: the group's comment, then the student's own."""
    out = [f"Score: {fmt_grade(result.total_c)}/{fmt_grade(result.max_c)}"]
    shared = [ln for ln in result.lines if ln.source != "individual"]
    own = [ln for ln in result.lines if ln.source == "individual"]
    if not result.lines and not result.adjustments:
        out.append(NO_DEFICIENCIES)
    for cat in result.categories:
        out += [line_text(ln) for ln in shared if ln.category == cat.id]
        out += [f"{s.name} deductions capped at {fmt(s.cap_c)}." for s in cat.subs if s.capped]
        if cat.zeroed and cat.raw_c != cat.cap_c:
            out.append(f"{cat.name}: category score set to 0.")
        elif cat.over_cap or (cat.capped and not any(s.capped for s in cat.subs)):
            out.append(f"{cat.name}: deductions capped at {fmt(cat.cap_c)}.")
    if own or result.adjustments:
        out.append(individual_label)
        for cat in result.categories:
            out += [line_text(ln) for ln in own if ln.category == cat.id]
        out += [adjustment_text(a.change_c, a.reason) for a in result.adjustments]
    if result.floored:
        out.append(FLOORED)
    if isinstance(notes, str):
        notes = [notes]
    out += [str(n or "").strip() for n in notes if str(n or "").strip()]
    return "\n".join(out)


# ---- reading a comment back ----------------------------------------------------------
@dataclass
class ParsedComment:
    total_c: int
    max_c: int
    shared: dict = field(default_factory=dict)       # code -> selection, as score() takes
    individual: dict = field(default_factory=dict)   # after an adjustments heading
    adjustments: list[dict] = field(default_factory=list)
    notes: str = ""
    label: str | None = None                         # the adjustments heading, if any


_SCORE = re.compile(r"^Score: (\d+(?:\.\d{1,2})?)/(\d+(?:\.\d{1,2})?)$")
_CODE_REST = re.compile(r"^(?: \(x(\d+)\))?(?:: (.*))?: -(\d+\.\d\d)$")
_ADJUSTMENT = re.compile(r"^(.*): ([+-])(\d+\.\d\d)$")
_DERIVED = (re.compile(r"^.* deductions capped at \d+\.\d\d\.$"),
            re.compile(r"^.*: category score set to 0\.$"))


def _hundredths(text: str) -> int:
    whole, _, frac = text.partition(".")
    return int(whole) * 100 + int((frac + "00")[:2])


def _code_line(rubric: Rubric, line: str):
    """(code, selection value) if the line is a code's line, else None."""
    token, _, rest = line.partition(" ")
    code = rubric.resolve(token)
    if not code:
        return None
    c = rubric.codes[code]
    if not rest.startswith(c.name):
        return None
    m = _CODE_REST.match(rest[len(c.name):])
    if not m:
        return None
    count, note, points = m.group(1), m.group(2) or "", m.group(3)
    if c.deduction.kind == FIXED:
        return code, True
    if c.deduction.kind == PER:
        return code, int(count) if count else 1
    return code, {"points": points, "note": note}


def parse_comment(rubric: Rubric, text: str) -> ParsedComment | None:
    """The selections behind a comment format_comment() wrote, or None when
    the text doesn't start like one. Lines after the first one that isn't
    a code, adjustment or derived line are the notes."""
    lines = (text or "").replace("\r\n", "\n").split("\n")
    m = _SCORE.match(lines[0].strip()) if lines else None
    if not m:
        return None
    out = ParsedComment(_hundredths(m.group(1)), _hundredths(m.group(2)))
    for i, line in enumerate(lines[1:], start=1):
        if not _read_line(rubric, line, out):
            out.notes = "\n".join(lines[i:]).strip()
            break
    return out


def _read_line(rubric: Rubric, line: str, out: ParsedComment) -> bool:
    if line in (NO_DEFICIENCIES, FLOORED) or any(p.match(line) for p in _DERIVED):
        return True
    if line in (GROUP_LABEL, SINGLE_LABEL) and out.label is None:
        out.label = line
        return True
    hit = _code_line(rubric, line)
    if hit:
        (out.individual if out.label else out.shared)[hit[0]] = hit[1]
        return True
    adj = _ADJUSTMENT.match(line) if out.label else None
    if adj:
        sign = "-" if adj.group(2) == "-" else ""
        out.adjustments.append({"points": sign + adj.group(3), "reason": adj.group(1)})
        return True
    return False
