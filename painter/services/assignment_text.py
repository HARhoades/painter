"""An assignment's instructions from Canvas, as text. Reads only."""
from __future__ import annotations

from dataclasses import dataclass
import re

from painter.canvas.client import Canvas
from painter.domain.assignments import require_one
from painter.domain.html_text import html_to_text

FILE_LINK = re.compile(r"/files/\d+")


@dataclass(frozen=True)
class Instructions:
    name: str                          # the assignment's
    text: str                          # "" when Canvas has none
    linked_files: tuple[str, ...] = () # files the instructions link to, which aren't included
    id: int | None = None
    points: float | None = None


def instructions(canvas: Canvas, course_id: int, assignment_id: int) -> Instructions:
    """The assignment's name, points and description. No dates, overrides or students."""
    a = require_one(canvas, course_id, (assignment_id,), "Choose one assignment.")
    name = str(a.get("name") or "Assignment")
    body, links = html_to_text(a.get("description") or "")
    points = a.get("points_possible")
    head = f"Assignment: {name}\n" + (f"Points: {points:g}\n" if points is not None else "")
    linked = tuple(dict.fromkeys(words or "a file" for words, url in links
                                 if FILE_LINK.search(url)))
    return Instructions(name, f"{head}\n{body}" if body else "", linked,
                        a.get("id"), points)
