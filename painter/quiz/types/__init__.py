"""Question types: one module per Canvas interaction_type_slug.

Each module defines SLUG, LABEL, DESCRIPTION, FIELDS, default_body(),
check(body, points, problems), encode(body) -> Encoded and decode(entry) -> body.
quiz.items does the parts every type shares (stem, points, feedback, the
pass-through of what Painter doesn't model).

Optional, for types that need them (fill in the blank):
- USES_STEM = True: encode() and check() also get the stem HTML.
- stem_from_canvas(entry): the stem as Painter stores it.
- editable_entry(entry): False keeps that Canvas item read-only.

Every type the API can create has a module. What it can't (stimulus passages,
item bank entries) and an item that uses something a module can't model
(editable_entry() is False) are kept as read-only cards that go back to
Canvas exactly as they came.
"""
from __future__ import annotations

from types import ModuleType

from painter.quiz.types import (
    categorization, choice, essay, file_upload, formula, hot_spot, matching, multi_answer,
    numeric, ordering, rich_fill_blank, true_false,
)

TYPES: dict[str, ModuleType] = {m.SLUG: m for m in (
    choice, multi_answer, true_false, essay, numeric, rich_fill_blank, matching,
    ordering, categorization, file_upload, formula, hot_spot,
)}

# The order the type picker shows them in: every type Canvas's API can create.
PICKER = ("choice", "multi-answer", "true-false", "essay", "numeric", "rich-fill-blank",
          "matching", "ordering", "categorization", "file-upload", "formula", "hot-spot")


def get(slug: str) -> ModuleType | None:
    """The module for a slug Painter can edit, or None (kept read-only)."""
    return TYPES.get(slug)


def editable(slug: str) -> bool:
    return slug in TYPES

