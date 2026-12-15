"""What the composer asks for, per question type: field specs and problems."""
from __future__ import annotations

from dataclasses import dataclass, field

# Widget kinds the window knows how to draw (gui/quiz_fields.py).
KINDS = {"text", "html", "number", "int", "bool", "enum", "choice_list",
         "numeric_answers", "word_limit", "blank_list", "datetime", "canvas_raw",
         "pair_list", "text_lines", "text_rows", "order_list", "category_list",
         "variable_list", "formula_solutions", "hotspot"}


@dataclass(frozen=True)
class Field:
    """One input on a question card. `name` is the key in the item's body."""
    name: str
    kind: str
    label: str
    help: str = ""
    required: bool = False
    options: tuple = ()          # enum: ((value, label), ...)

    def __post_init__(self):
        if self.kind not in KINDS:
            raise ValueError(f"unknown field kind {self.kind!r}")


@dataclass(frozen=True)
class Problem:
    """Something to fix before a push. Saving is never blocked by one.

    item is the item's id (None for the quiz itself); where is the field name
    or "" for the whole card; blocking False means a heads-up only."""
    item: str | None
    where: str
    message: str
    blocking: bool = True

    def text(self, label: str = "") -> str:
        place = " · ".join(p for p in (label, self.where) if p)
        return f"{place}: {self.message}" if place else self.message


@dataclass
class Problems:
    """Collects problems for one item (or the quiz)."""
    item: str | None
    found: list[Problem] = field(default_factory=list)

    def __call__(self, where: str, message: str, blocking: bool = True) -> None:
        self.found.append(Problem(self.item, where, message, blocking))
