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
    item_body: str | None = None             # None: the stem as written


def new_id() -> str:
    return str(uuid.uuid4())


def html_empty(html) -> bool:
    """True for None, "", "<p></p>", "<p>&nbsp;</p>" and the like. An image
    counts as content."""
    from painter.qti.builder import strip_html
    if "<img" in (html or ""):
        return False
    return not strip_html(html or "").replace("\xa0", " ").strip()


def as_bool(value, default: bool = False) -> bool:
    return value if isinstance(value, bool) else default


def sorted_by_position(rows) -> list[dict]:
    return sorted((r for r in rows or [] if isinstance(r, dict)),
                  key=lambda r: (r.get("position") is None, r.get("position") or 0))


# ---- choices (multiple choice and multiple answer) ----------------------------
def shuffle_of(properties: dict) -> tuple[bool, list[int]]:
    """(shuffled, locked positions). Locked positions are 0-based places of
    choices that stay put when the rest are shuffled (Canvas's to_lock).
    Canvas's own examples use both shuffle_rules/to_lock and
    shuffleRules/toLock, so both are read."""
    rules = properties.get("shuffle_rules") or properties.get("shuffleRules") or {}
    ch = rules.get("choices") or {}
    locked = ch.get("to_lock", ch.get("toLock")) or []
    return as_bool(ch.get("shuffled")), [int(p) for p in locked if isinstance(p, int)]


def shuffle_rules(shuffled: bool, locked: list[int]) -> dict:
    return {"choices": {"to_lock": list(locked), "shuffled": bool(shuffled)}}


def check_locks(body: dict, problems) -> None:
    """Choices kept in place while the rest shuffle (body["locked"], 0-based)."""
    n = len(body.get("choices") or [])
    locked = body.get("locked") or []
    if any(not isinstance(p, int) or isinstance(p, bool) or not 0 <= p < n for p in locked):
        problems("choices", "a choice marked to stay in place no longer exists; "
                 "mark it again")
    elif body.get("shuffle") and n and len(set(locked)) >= n:
        problems("choices", "every choice stays in place, so nothing is shuffled",
                 blocking=False)


def locks_after_move(locked: list[int], i: int, j: int) -> list[int]:
    """The locked places after choices i and j swap: a lock follows its choice."""
    swap = {i: j, j: i}
    return sorted(swap.get(p, p) for p in locked)


def locks_after_remove(locked: list[int], i: int) -> list[int]:
    """The locked places after choice i is removed."""
    return [p - (p > i) for p in locked if p != i]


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


# ---- lists of short texts with ids ---------------------------------------------
def relist(old: list[dict], texts: list[str], key: str = "text") -> list[dict]:
    """Rows for texts, keeping each old row's id where its text (else its place)
    still matches, so editing a list as lines of text keeps ids stable."""
    free = list(old or [])
    out: list = [None] * len(texts)
    for n, t in enumerate(texts):
        hit = next((r for r in free if r.get(key) == t), None)
        if hit is not None:
            out[n] = {**hit, key: t}
            free.remove(hit)
    for n, t in enumerate(texts):
        if out[n] is None:
            out[n] = {**free.pop(0), key: t} if free else {"id": new_id(), key: t}
    return out


def by_position_map(mapping) -> list[dict]:
    """The values of a Canvas id -> object map, in the map's own order."""
    return [v for v in (mapping or {}).values() if isinstance(v, dict)]
