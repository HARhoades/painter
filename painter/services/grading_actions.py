"""Choosing codes for a student, as the Grade screen does it (rubric grading G3).

The rules of the browser grader's screen, without Qt: ticking a code in an
exclusive group clears the others; a code covered by a chosen one can't be
chosen; a shared limit refuses a choice that would go over it; quick entry
reads "A4 A4x2 B5 -F6". For a group member the screen edits either the
group's shared codes or the student's own (the scope). Each change returns
messages for the screen, marked when they report a refusal.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import re

from painter.rubric.model import FIXED, INSTRUCTOR, PER, fmt
from painter.rubric.score import count_of, is_on, merge_selections
from painter.services.grading_session import Session

GROUP, INDIVIDUAL = "group", "individual"
_TOKEN = re.compile(r"^(-?)([A-Za-z]+\d+[A-Za-z]*)(?:[x*](\d+))?$")


@dataclass
class Message:
    text: str
    bad: bool = False                  # a refusal or a clash, not just news


@dataclass
class QuickResult:
    done: list[str] = field(default_factory=list)       # "A4 on", "A2 x3", "F6 off"
    messages: list[Message] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)    # tokens that aren't codes
    focus: str | None = None           # an instructor code just added: its points next


class Editor:
    """Edits one student's codes in one scope."""

    def __init__(self, session: Session, key: str, scope: str = GROUP):
        self.s, self.key = session, key
        self.group = session.group_of(key)
        self.scope = scope if self.group else GROUP
        self.rubric = session.rubric
        self.messages: list[Message] = []

    # ---- which selection ----
    @property
    def individual(self) -> bool:
        return self.group is not None and self.scope == INDIVIDUAL

    @property
    def sel(self) -> dict:
        st = self.s.state(self.key)
        if not self.group:
            return st.sel
        return self.group.sel if self.scope == GROUP else st.individual

    @property
    def other(self) -> dict:
        if not self.group:
            return {}
        st = self.s.state(self.key)
        return st.individual if self.scope == GROUP else self.group.sel

    def combined(self, sel: dict | None = None) -> dict:
        """What the student is scored on, with `sel` in place of the edited selection."""
        sel = self.sel if sel is None else sel
        if not self.group:
            return dict(sel)
        shared, own = (sel, self.other) if self.scope == GROUP else (self.other, sel)
        return merge_selections(self.rubric, shared, own).sel

    def covered(self, sel: dict | None = None) -> dict[str, str]:
        """Code -> the chosen code that covers it."""
        out: dict[str, str] = {}
        for code, value in self.combined(sel).items():
            c = self.rubric.codes.get(code)
            if c and is_on(value):
                for a in c.covered:
                    out.setdefault(a, code)
        return out

    def _say(self, text: str, bad: bool = False) -> None:
        self.messages.append(Message(text, bad))

    # ---- rules ----
    def _over_limit(self, trial: dict) -> str | None:
        combined, covered = self.combined(trial), self.covered(trial)
        for cat in self.rubric.categories:
            for lim in cat.limits:
                total = sum(count_of(combined.get(c)) for c in lim.codes
                            if is_on(combined.get(c)) and c not in covered)
                if total > lim.max:
                    note = f" ({lim.note})" if lim.note else ""
                    return f"{', '.join(lim.codes)} share a limit of {lim.max}{note}"
        return None

    def _clear_exclusive(self, code: str) -> None:
        cat = self.rubric.category_of(code)
        group = next((g for g in cat.exclusive if code in g), None)
        if not group:
            return
        cleared = [c for c in group if c != code and c in self.sel]
        for c in cleared:
            del self.sel[c]
        if cleared:
            self._say(f"Cleared {', '.join(cleared)} (only one of {', '.join(group)} can apply)")
        clash = [c for c in group if c != code and c in self.other]
        if clash:
            where = "to the whole group" if self.individual else "to this student only"
            self._say(f"{', '.join(clash)} is applied {where}; only one of "
                      f"{', '.join(group)} can apply", True)

    def _blocked(self, code: str) -> bool:
        by = self.covered().get(code)
        if by:
            self._say(f"{code} is covered by {by}", True)
        return bool(by)

    def _commit(self, code: str, value) -> bool:
        """Put value in the selection unless a shared limit refuses it."""
        trial = dict(self.sel)
        if value is None:
            trial.pop(code, None)
        else:
            trial[code] = value
        why = self._over_limit(trial) if value is not None else None
        if why:
            self._say(why, True)
            return False
        self.sel.clear()
        self.sel.update(trial)
        return True

    # ---- changes ----
    def set_on(self, code: str, on: bool) -> list[Message]:
        """Tick or untick a fixed or instructor code (a per-occurrence one goes to 1)."""
        d = self.rubric.codes[code].deduction
        if not on:
            self.sel.pop(code, None)
            return self.messages
        if self.individual and d.kind != PER and code in self.other:
            self._say(f"{code} is already applied to the whole group", True)
            return self.messages
        if self._blocked(code):
            return self.messages
        if d.kind == FIXED:
            value = True
        elif d.kind == PER:
            value = max(1, count_of(self.sel.get(code)))
        else:
            old = self.sel.get(code)
            value = old if isinstance(old, dict) else {
                "points": fmt(d.default_c) if d.default_c is not None else "", "note": ""}
        was = code in self.sel
        if self._commit(code, value) and not was:
            self._clear_exclusive(code)
        return self.messages

    def set_count(self, code: str, n: int) -> list[Message]:
        """A per-occurrence code's count (0 removes it)."""
        d = self.rubric.codes[code].deduction
        if n > 0 and self._blocked(code):
            return self.messages
        if d.max_count is not None and n > d.max_count:
            self._say(f"{code} is limited to {d.max_count}", True)
            n = d.max_count
        was = code in self.sel
        if self._commit(code, n if n > 0 else None) and not was and n > 0:
            self._clear_exclusive(code)
        return self.messages

    def set_instructor(self, code: str, points: str | None = None,
                       note: str | None = None) -> None:
        value = dict(self.sel.get(code) or {"points": "", "note": ""})
        if points is not None:
            value["points"] = points
        if note is not None:
            value["note"] = note
        self.sel[code] = value

    def clear(self) -> None:
        """Every code in the edited selection goes."""
        self.sel.clear()

    def quick_entry(self, text: str) -> QuickResult:
        """'A4' toggles (a per-occurrence code adds one), 'A4x2' sets a count,
        '-A4' removes (one occurrence). Former codes work too."""
        out = QuickResult()
        for token in re.split(r"[\s,;]+", text or ""):
            if token:
                self._quick_token(token, out)
        out.messages = self.messages
        return out

    def _quick_token(self, token: str, out: QuickResult) -> None:
        m = _TOKEN.match(token)
        code = self.rubric.resolve(m.group(2)) if m else None
        if not code:
            out.unknown.append(token)
            return
        kind, before = self.rubric.codes[code].deduction.kind, self.sel.get(code)
        if m.group(1):
            if kind == PER:
                self.set_count(code, count_of(before) - 1)
            else:
                self.set_on(code, False)
        elif m.group(3):
            self.set_count(code, int(m.group(3))) if kind == PER else self.set_on(code, True)
        elif kind == FIXED:
            self.set_on(code, before is None)
        elif kind == PER:
            self.set_count(code, count_of(before) + 1)
        else:
            self.set_on(code, True)
            out.focus = code if code in self.sel else out.focus
        after = self.sel.get(code)
        if before is None and after is None and not m.group(1):
            return                                   # refused; the message says why
        out.done.append(f"{code} off" if after is None else
                        f"{code} x{after}" if kind == PER else f"{code} on")


def describe(session: Session, code: str) -> str:
    """The line under a code's name: limits, rules and what covers what."""
    c = session.rubric.codes[code]
    d, bits = c.deduction, []
    if d.kind == PER:
        text = f"{fmt(d.points_c or 0)} each"
        if d.max_count is not None:
            text += f", max {d.max_count}"
        if d.max_points_c is not None:
            text += f", {fmt(d.max_points_c)} total max"
        bits.append(text)
    if d.kind == INSTRUCTOR:
        span = [f"from {fmt(d.min_c)}" if d.min_c is not None else "",
                f"up to {fmt(d.max_c)}" if d.max_c is not None else ""]
        bits.append("Instructor-determined" + (" " + " ".join(x for x in span if x)
                                               if any(span) else "")
                    + ("; note required" if d.comment_required else ""))
    if c.zeroes_category:
        bits.append("Sets category to 0")
    cat = session.rubric.category_of(code)
    group = next((g for g in cat.exclusive if code in g), None)
    if group:
        bits.append(f"Only one of {', '.join(group)}")
    for lim in cat.limits:
        if code in lim.codes:
            others = [x for x in lim.codes if x != code]
            bits.append(f"Shares {lim.max} with {', '.join(others)}")
    if c.covered:
        bits.append(f"Covers {c.covered[0]}–{c.covered[-1]}" if len(c.covered) > 1
                    else f"Covers {c.covered[0]}")
    return ". ".join(bits)
