"""Small pieces the question types share."""
from __future__ import annotations

from dataclasses import dataclass, field
import uuid


@dataclass
class Encoded:
    """What a type contributes to the Canvas entry."""
    interaction_data: dict
    properties: dict
    scoring_data: dict
    scoring_algorithm: str
    answer_feedback: dict | None = None      # choice only
    extra_entry: dict = field(default_factory=dict)


def new_id() -> str:
    return str(uuid.uuid4())


def html_empty(html) -> bool:
    """True for None, "", "<p></p>", "<p>&nbsp;</p>" and the like."""
    from painter.qti.builder import strip_html
    return not strip_html(html or "").replace("\xa0", " ").strip()


def as_bool(value, default: bool = False) -> bool:
    return value if isinstance(value, bool) else default


def sorted_by_position(rows) -> list[dict]:
    return sorted((r for r in rows or [] if isinstance(r, dict)),
                  key=lambda r: (r.get("position") is None, r.get("position") or 0))


# ---- choices (multiple choice and multiple answer) ----------------------------
def shuffle_of(properties: dict) -> tuple[bool, list[int]]:
    """(shuffled, locked positions). Canvas's own examples use both
    shuffle_rules/to_lock and shuffleRules/toLock, so both are read."""
    rules = properties.get("shuffle_rules") or properties.get("shuffleRules") or {}
    ch = rules.get("choices") or {}
    locked = ch.get("to_lock", ch.get("toLock")) or []
    return as_bool(ch.get("shuffled")), [int(p) for p in locked if isinstance(p, int)]


def shuffle_rules(shuffled: bool, locked: list[int]) -> dict:
    return {"choices": {"to_lock": list(locked), "shuffled": bool(shuffled)}}


def choices_data(choices: list[dict]) -> dict:
    return {"choices": [{"id": c["id"], "position": n, "item_body": c.get("html") or ""}
                        for n, c in enumerate(choices, start=1)]}


def choice_letter(n: int) -> str:
    """Choices are lettered A, B, C… in the window and in messages."""
    return chr(64 + n) if n <= 26 else str(n)


def check_choices(choices, problems, at_least: int = 2) -> None:
    if not isinstance(choices, list) or len(choices) < at_least:
        problems("choices", f"needs at least {at_least} choices")
        return
    ids = [c.get("id") for c in choices]
    if len(set(ids)) != len(ids) or not all(ids):
        problems("choices", "every choice needs its own id")
    for n, c in enumerate(choices, start=1):
        if html_empty(c.get("html")):
            problems("choices", f"choice {choice_letter(n)} is empty")
