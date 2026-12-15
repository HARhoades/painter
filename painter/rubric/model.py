"""A deduction rubric: categories, subcategories and codes. No I/O.

Points are kept in hundredths (integers) everywhere, as the browser grader
did, so sums and caps never drift: 3.75 points is 375.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
import re

SCHEMA = "painter.rubric/1"
ENGINE_VERSION = 1          # bump when a scoring or comment rule changes

FIXED, PER, INSTRUCTOR = "fixed", "per", "instructor"
KINDS = (FIXED, PER, INSTRUCTOR)
CAPPED, OFF_THE_TOP = "capped", "off_the_top"


# ---- points ----------------------------------------------------------------------
def to_c(points) -> int:
    """Points -> hundredths, rounding half away from zero (3.755 -> 376)."""
    d = Decimal(str(points)) * 100
    return int(d.to_integral_value(rounding="ROUND_HALF_UP"))


def parse_points(text) -> Decimal | None:
    """A number typed or stored as points, or None if it isn't one."""
    if text is None or isinstance(text, bool):
        return None
    try:
        d = Decimal(str(text).strip())
    except InvalidOperation:
        return None
    return d if d.is_finite() else None


def has_two_decimals_at_most(d: Decimal) -> bool:
    return d == d.quantize(Decimal("0.01"))


def fmt(c: int) -> str:
    """Hundredths as points with two decimals: 375 -> '3.75', 1000 -> '10.00'."""
    sign = "-" if c < 0 else ""
    c = abs(c)
    return f"{sign}{c // 100}.{c % 100:02d}"


def fmt_grade(c: int) -> str:
    """Hundredths as a grade, without trailing zeros: 7500 -> '75', 6825 -> '68.25'."""
    text = fmt(c)
    return text.rstrip("0").rstrip(".") if "." in text else text


# ---- problems --------------------------------------------------------------------
ERROR, WARNING = "error", "warning"


class Problem(str):
    """A message about a rubric that also knows where it is. It is the message
    itself (a str), so it compares equal to the plain text the parity tests
    and the CLI use. where: ("rubric", field?), ("category", cid, field?),
    ("sub", cid, sid, field?), ("code", code, field?),
    ("rule", cid, "exclusive" | "limit", i), ("case", i, field?)."""
    level: str
    where: tuple

    def __new__(cls, text: str, where=(), level: str = ERROR):
        obj = super().__new__(cls, text)
        obj.where = tuple(where)
        obj.level = level
        return obj

    @property
    def text(self) -> str:
        return str.__str__(self)


def problem(text, where=(), level: str = ERROR) -> Problem:
    """text as a Problem; one that already is keeps its place unless given one."""
    if isinstance(text, Problem) and not where:
        return Problem(text.text, text.where, level)
    return Problem(str(text), where, level)


# ---- the rubric ------------------------------------------------------------------
@dataclass
class Deduction:
    kind: str                         # fixed | per | instructor
    points_c: int | None = None       # fixed and per: the deduction (per occurrence)
    max_count: int | None = None      # per
    max_points_c: int | None = None   # per
    min_c: int | None = None          # instructor: limits on what may be entered
    max_c: int | None = None
    default_c: int | None = None      # instructor: suggested points
    comment_required: bool = True     # instructor: a note must explain the points


@dataclass
class Code:
    code: str
    name: str
    category: str                     # the category's id
    deduction: Deduction
    sub: str | None = None            # subcategory id; None: straight in the category
    covers: list[str] = field(default_factory=list)       # as written (ranges allowed)
    covered: tuple[str, ...] = ()     # covers, expanded to codes when loaded
    zeroes_category: bool = False
    review_flag: bool = False
    aliases: list[str] = field(default_factory=list)      # former codes
    desc: str = ""
    example: str = ""
    note: str = ""
    tags: list[str] = field(default_factory=list)
    objective: str = ""
    extra: dict = field(default_factory=dict)             # keys Painter doesn't use


@dataclass
class SubCategory:
    id: str
    name: str
    cap_c: int | None = None          # None: shares the category's cap ("Miscellaneous")
    extra: dict = field(default_factory=dict)


@dataclass
class Limit:
    """Codes whose counts together may not exceed max: item-level exclusivity
    (N items, each carrying at most one of the codes)."""
    codes: list[str]
    max: int
    note: str = ""


@dataclass
class Category:
    id: str
    name: str
    scoring: str = CAPPED             # capped | off_the_top
    cap_c: int | None = None          # capped: the category's value
    subcategories: list[SubCategory] = field(default_factory=list)
    exclusive: list[list[str]] = field(default_factory=list)
    limits: list[Limit] = field(default_factory=list)
    codes: list[Code] = field(default_factory=list)
    extra: dict = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)          # for reports; not scored
    objective: str = ""
    retired: list[str] = field(default_factory=list)       # deleted codes, never reused

    @property
    def off_the_top(self) -> bool:
        return self.scoring == OFF_THE_TOP

    def sub(self, sub_id: str) -> SubCategory | None:
        return next((s for s in self.subcategories if s.id == sub_id), None)


@dataclass
class DerivedFrom:
    """The rubric this one was copied from (Duplicate), for following a rubric
    across terms."""
    id: str
    title: str = ""
    hash: str = ""                    # the source's rubric_hash when copied
    copied_on: str = ""               # ISO date
    renumbered: dict[str, str] = field(default_factory=dict)  # old -> new code, if gaps
                                                              # were closed after copying
    extra: dict = field(default_factory=dict)


@dataclass
class Expect:
    """What a saved test case should score: the total and each category (a capped
    category's score; an off-the-top category's deduction)."""
    total_c: int | None = None
    categories_c: dict[str, int] = field(default_factory=dict)


@dataclass
class RubricCase:                     # not "TestCase": pytest would try to collect it
    """A saved try-out: selections and adjustments as a session holds them."""
    name: str
    sel: dict = field(default_factory=dict)
    adjustments: list = field(default_factory=list)
    expect: Expect | None = None      # None: shown, but can't be checked
    extra: dict = field(default_factory=dict)


@dataclass
class Rubric:
    id: str
    title: str
    categories: list[Category]
    total_points_c: int | None = None    # as declared; checked against the caps
    minimum_c: int | None = None         # deduction_rules: instructor-entered points
    increment_c: int | None = None
    notes: list[str] = field(default_factory=list)
    extra: dict = field(default_factory=dict)
    source_format: str = SCHEMA          # SCHEMA, or "page" for the browser grader's
    derived_from: DerivedFrom | None = None
    tests: list[RubricCase] = field(default_factory=list)

    def __post_init__(self):
        self._index()

    def _index(self) -> None:
        self.codes: dict[str, Code] = {c.code: c for cat in self.categories for c in cat.codes}
        self.by_alias: dict[str, str] = {a.upper(): c.code for c in self.codes.values()
                                         for a in c.aliases}
        self.category_by_id = {cat.id: cat for cat in self.categories}

    def resolve(self, code: str) -> str | None:
        """A code as typed (any capitals, or a former code) -> the code, or None."""
        up = (code or "").strip().upper()
        hit = next((c for c in self.codes if c.upper() == up), None)
        return hit or self.by_alias.get(up)

    def category_of(self, code: str) -> Category:
        return self.category_by_id[self.codes[code].category]

    @property
    def max_c(self) -> int:
        return sum(cat.cap_c or 0 for cat in self.categories if not cat.off_the_top)


# ---- covers ranges ---------------------------------------------------------------
_RANGE = re.compile(r"^([A-Za-z]+)(\d+)-([A-Za-z]+)?(\d+)$")


def expand_range(token: str, known) -> list[str]:
    """'B2-B10' or 'B2-10' -> the known codes B2..B10; anything else as is."""
    m = _RANGE.match(token.strip())
    if not m:
        return [token.strip()]
    prefix, lo, hi = m.group(1), int(m.group(2)), int(m.group(4))
    return [f"{prefix}{i}" for i in range(lo, hi + 1) if f"{prefix}{i}" in known]


def deduction_text(d: Deduction) -> str:
    """What a deduction does, in a few words: "-1.50", "-0.50 each, at most 4 times
    (-1.50)", "instructor enters 0.25-3.00, note required"."""
    if d.kind == FIXED:
        return f"-{fmt(d.points_c or 0)}"
    if d.kind == PER:
        text = f"-{fmt(d.points_c or 0)} each"
        limits = [f"at most {d.max_count} time{'s' * (d.max_count != 1)}"
                  if d.max_count is not None else "",
                  f"at most -{fmt(d.max_points_c)}" if d.max_points_c is not None else ""]
        limits = [x for x in limits if x]
        return text + (", " + ", ".join(limits) if limits else "")
    span = ""
    if d.min_c is not None or d.max_c is not None:
        lo = fmt(d.min_c) if d.min_c is not None else "any"
        span = f" {lo}-{fmt(d.max_c)}" if d.max_c is not None else f" from {lo}"
    note = ", note required" if d.comment_required else ""
    return f"instructor enters points{span}{note}"
