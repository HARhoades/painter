"""Filling in a saved prompt, and which group a conversation could join. No I/O.

A place is where a conversation's instructions are from: {"course_id", "course",
"assignment_id", "assignment", "points"}, as far as known.
"""
from __future__ import annotations

import re

from painter.services.ai_categories import INSTRUCTIONS
from painter.storage.promptlib import Prompt

FILL_INS = {"course": "the course's name", "assignment": "the assignment's name",
            "points": "what it is worth"}
_FILL = re.compile(r"\{(" + "|".join(FILL_INS) + r")\}")


def fill(text: str, place: dict) -> str:
    """The text with what is known filled in; the rest stays as it is, to be seen."""
    def value(m) -> str:
        v = place.get(m.group(1))
        return m.group() if v in (None, "") else f"{v:g}" if isinstance(v, float) else str(v)
    return _FILL.sub(value, text)


def to_fill(text: str) -> list[str]:
    """The fill-ins still in a text, once each."""
    return list(dict.fromkeys(m.group() for m in _FILL.finditer(text)))


def asks_for_assignment(p: Prompt) -> bool:
    return INSTRUCTIONS in p.attach or bool({"{assignment}", "{points}"} & set(to_fill(p.text)))


def place_of(course, got) -> dict:
    """course: the open one; got: assignment_text.Instructions."""
    return {"course_id": course.id, "course": course.name, "assignment_id": got.id,
            "assignment": got.name, "points": got.points}


# ---- groups --------------------------------------------------------------------------
def groups(summaries) -> dict[str, dict]:
    """The groups conversations are in, by name, the last used first."""
    out: dict[str, dict] = {}
    for s in sorted(summaries, key=lambda s: s.used, reverse=True):
        if s.group:
            out.setdefault(s.group["name"], s.group)
    return out


def suggested(place: dict, group: dict, there: dict[str, dict]) -> dict:
    """The group for a conversation about an assignment that is in none yet: the
    assignment's, or a new one named after it. {} for no suggestion."""
    if group or not place.get("assignment_id"):
        return {}
    same = [g for g in there.values() if g.get("assignment_id") == place["assignment_id"]
            and g.get("course_id") == place.get("course_id")]
    if same:
        return same[0]
    name = place.get("assignment") or "This assignment"
    if name in there:                  # another course's
        name = f"{name} ({place.get('course')})"
    return new_group(name, place) if name not in there else {}


def new_group(name: str, place: dict) -> dict:
    keep = ("course_id", "course", "assignment_id", "assignment")
    return {"name": name, **{k: place[k] for k in keep if place.get(k) not in (None, "")}}


def totals(summaries, name: str) -> tuple[int, int]:
    """(sent, received) over a group's conversations."""
    mine = [s for s in summaries if s.group.get("name") == name]
    return sum(s.sent for s in mine), sum(s.received for s in mine)
