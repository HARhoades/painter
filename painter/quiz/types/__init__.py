"""Question types: one module per Canvas interaction_type_slug.

Each module defines SLUG, LABEL, DESCRIPTION, FIELDS, default_body(),
check(body, points, problems), encode(body) -> Encoded and decode(entry) -> body.
quiz.items does the parts every type shares (stem, points, feedback, the
pass-through of what Painter doesn't model).

A slug without a module here (matching, ordering, formula, hot spot, rich
fill in the blank until the sandbox test pins its item_body format...) is
still kept: quiz.items stores it as a read-only card that goes back to Canvas
exactly as it came.
"""
from __future__ import annotations

from types import ModuleType

from painter.quiz.types import choice, essay, multi_answer, numeric, true_false

TYPES: dict[str, ModuleType] = {m.SLUG: m for m in (
    choice, multi_answer, true_false, essay, numeric,
)}

# The order the type picker shows them in.
PICKER = ("choice", "multi-answer", "true-false", "essay", "numeric")


def get(slug: str) -> ModuleType | None:
    """The module for a slug Painter can edit, or None (kept read-only)."""
    return TYPES.get(slug)


def editable(slug: str) -> bool:
    return slug in TYPES
