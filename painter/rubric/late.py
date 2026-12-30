"""Late penalties (grading G11): a course's policy, and what it suggests for one
student's lateness. Pure: no I/O, points in hundredths like the rest of the
rubric engine. A suggestion is only that: the Grade screen applies nothing until
the instructor confirms it, student by student.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from math import ceil

from painter.rubric.model import fmt, fmt_grade, to_c

NONE, PERCENT, POINTS = "none", "percent", "points"
UNIT_SECONDS = {"day": 86400, "hour": 3600}


@dataclass
class LatePolicy:
    kind: str = NONE                  # none | percent (of the rubric's total) | points
    amount: float = 10.0              # per unit late
    unit: str = "day"                 # day | hour
    cap: float | None = 50.0          # at most, in the same kind; None: no cap
    grace_minutes: int = 0            # this late or less: on time
    round_up: bool = True             # 1 h late counts as a whole day (else a part of one)
    zero_after_days: int | None = None  # later than this: suggest a zero

    def to_data(self) -> dict:
        return asdict(self)

    @classmethod
    def from_data(cls, data) -> "LatePolicy":
        if not isinstance(data, dict):
            return cls()
        p = cls()
        p.kind = data.get("kind") if data.get("kind") in (NONE, PERCENT, POINTS) else NONE
        p.unit = data.get("unit") if data.get("unit") in UNIT_SECONDS else "day"
        p.amount = _number(data.get("amount"), p.amount)
        if "cap" in data:                                 # absent: the default cap
            p.cap = None if data.get("cap") is None else _number(data.get("cap"), None)
        p.grace_minutes = int(_number(data.get("grace_minutes"), 0) or 0)
        p.round_up = bool(data.get("round_up", True))
        z = data.get("zero_after_days")
        p.zero_after_days = None if z in (None, "") else int(_number(z, 0) or 0) or None
        return p

    def describe(self) -> str:
        """'10% per day late, at most 50%'; 'none'."""
        if self.kind == NONE:
            return "none"
        each = f"{self.amount:g}%" if self.kind == PERCENT else f"{self.amount:g} points"
        text = f"{each} per {self.unit} late"
        if self.cap is not None:
            text += f", at most {self.cap:g}{'%' if self.kind == PERCENT else ' points'}"
        if self.grace_minutes:
            text += f", {self.grace_minutes} min grace"
        if self.zero_after_days:
            text += f", zero after {self.zero_after_days} days"
        return text


def default_policy() -> LatePolicy:
    """Used until a course or assignment has a policy of its own: 10% of the
    rubric's total per day late (part of a day counts as a day), no cap beyond
    the total itself. Applied as an adjustment, so off the top of the score."""
    return LatePolicy(PERCENT, 10.0, "day", None, 0, True, None)


def _number(value, default):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


@dataclass
class LateSuggestion:
    units: float                      # days (or hours) counted
    unit: str
    points_c: int                     # to take off, positive hundredths
    zero: bool                        # beyond zero_after_days
    text: str                         # how it was worked out

    @property
    def points(self) -> str:
        """As an adjustment's points: '-7.50'."""
        return f"-{fmt(self.points_c)}"


def lateness_text(seconds: int) -> str:
    """'1 day 2 h 5 min', '45 min', 'under 1 min'."""
    d, rem = divmod(max(int(seconds), 0), 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    parts = [f"{d} day{'s' * (d != 1)}" if d else "", f"{h} h" if h else "",
             f"{m} min" if m else ""]
    return " ".join(p for p in parts if p) or "under 1 min"


def suggest_late(seconds_late: int | None, policy: LatePolicy,
                 total_c: int) -> LateSuggestion | None:
    """What the policy suggests taking off, or None (no policy, on time, or within
    the grace period). Never more than the rubric's total."""
    if policy.kind == NONE or not seconds_late or seconds_late <= policy.grace_minutes * 60:
        return None
    per = UNIT_SECONDS[policy.unit]
    units = ceil(seconds_late / per) if policy.round_up else round(seconds_late / per, 2)
    label = f"{units:g} {policy.unit}{'s' * (units != 1)}"
    if policy.zero_after_days and seconds_late > policy.zero_after_days * 86400:
        return LateSuggestion(units, policy.unit, total_c, True,
                              f"{label} late, more than {policy.zero_after_days} days: "
                              f"a zero ({fmt_grade(total_c)} off)")
    if policy.kind == PERCENT:
        each_c = total_c * policy.amount / 100
        cap_c = None if policy.cap is None else round(total_c * policy.cap / 100)
        how = f"{policy.amount:g}% of {fmt_grade(total_c)}"
    else:
        each_c = to_c(policy.amount)
        cap_c = None if policy.cap is None else to_c(policy.cap)
        how = f"{policy.amount:g} points"
    off = round(each_c * units)
    capped = cap_c is not None and off > cap_c
    off = min(off, cap_c if capped else off, total_c)
    text = f"{label} late × {how} per {policy.unit} = −{fmt(off)}"
    return LateSuggestion(units, policy.unit, off, False,
                          text + (f" (the most it takes, {policy.cap:g}"
                                  f"{'%' if policy.kind == PERCENT else ' points'})"
                                  if capped else ""))
