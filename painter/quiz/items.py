"""Question cards: Painter's item <-> a Canvas New Quiz item.

The parts every type shares live here (stem, points, title, feedback,
calculator); the type module does the body. Anything Canvas sends that the
schema doesn't model is kept in canvas_extra and sent back untouched, so
pull -> push never drops data. A type Painter can't edit (matching,
stimulus, bank entry...) is kept whole as a read-only card.
"""
from __future__ import annotations

import copy

from painter.quiz import types
from painter.quiz.types._shared import Encoded, new_id

# Item keys Canvas sets itself: never stored, never sent. Position comes from
# the card's place in the quiz; the Canvas id lives in the sync binding.
SERVER_ITEM_KEYS = {"id", "position", "status"}
ITEM_KEYS = {"entry_type", "points_possible", "entry"}
ENTRY_KEYS = {"title", "item_body", "interaction_type_slug", "interaction_data",
              "properties", "scoring_data", "scoring_algorithm", "feedback",
              "answer_feedback", "calculator_type"}
SECTIONS = ("interaction_data", "properties", "scoring_data", "feedback")
FEEDBACK = ("correct", "incorrect", "neutral")
CALCULATORS = ("basic", "scientific")


def new_item(slug: str, points: float = 1) -> dict:
    """A blank card of an editable type, as "＋ Question" makes it."""
    mod = types.get(slug)
    if mod is None:
        raise ValueError(f"{slug!r} can't be created in Painter")
    return {"id": new_id(), "type": slug, "points": points, "title": "",
            "stem_html": "", "feedback": {k: None for k in FEEDBACK},
            "calculator": None, "body": mod.default_body(),
            "from_bank": None, "canvas_extra": {}}


def read_only(item: dict) -> bool:
    """A card Painter keeps as it came: a type it can't edit, or an item of an
    editable type that uses something it doesn't model (a word bank blank)."""
    return not types.editable(item.get("type") or "") or \
        "canvas_item" in (item.get("body") or {})


def encode(item: dict) -> Encoded:
    """The type's part of the Canvas entry (types with USES_STEM see the stem)."""
    mod, body = types.get(item["type"]), item.get("body") or {}
    if getattr(mod, "USES_STEM", False):
        return mod.encode(body, item.get("stem_html") or "")
    return mod.encode(body)


# ---- to Canvas --------------------------------------------------------------
def _entry(item: dict, enc: Encoded) -> dict:
    extra = item.get("canvas_extra") or {}
    fb = {k: v for k, v in (item.get("feedback") or {}).items() if v}
    entry = {**(extra.get("entry") or {}),
             "title": item.get("title") or "",
             "item_body": (item.get("stem_html") or "") if enc.item_body is None
             else enc.item_body,
             "interaction_type_slug": item["type"],
             "interaction_data": {**(extra.get("interaction_data") or {}),
                                  **enc.interaction_data},
             "properties": {**(extra.get("properties") or {}), **enc.properties},
             "scoring_data": {**(extra.get("scoring_data") or {}), **enc.scoring_data},
             "scoring_algorithm": enc.scoring_algorithm,
             "feedback": {**(extra.get("feedback") or {}), **fb}}
    if enc.answer_feedback is not None:
        entry["answer_feedback"] = enc.answer_feedback
    if item.get("calculator") in CALCULATORS:
        entry["calculator_type"] = item["calculator"]
    return entry


def item_to_canvas(item: dict) -> dict:
    """The item as the items API takes it (without position: the push adds it)."""
    if read_only(item):
        return copy.deepcopy((item.get("body") or {}).get("canvas_item") or {})
    enc = encode(item)
    out = {**((item.get("canvas_extra") or {}).get("item") or {}),
           "entry_type": "Item", "points_possible": item.get("points"),
           "entry": _entry(item, enc)}
    return out


# ---- from Canvas ------------------------------------------------------------
def _kept_whole(qi: dict, item_id: str | None) -> dict:
    entry = qi.get("entry") or {}
    slug = entry.get("interaction_type_slug")
    kind = slug if qi.get("entry_type") == "Item" and slug else \
        (qi.get("entry_type") or "unknown").lower()
    return {"id": item_id or new_id(), "type": kind, "points": qi.get("points_possible"),
            "title": entry.get("title") or "", "stem_html": entry.get("item_body") or "",
            "feedback": {k: None for k in FEEDBACK}, "calculator": None,
            "body": {"canvas_item": {k: copy.deepcopy(v) for k, v in qi.items()
                                     if k not in SERVER_ITEM_KEYS}},
            "from_bank": None, "canvas_extra": {}}


def _leftovers(original: dict, sent: dict) -> dict:
    return {k: copy.deepcopy(v) for k, v in (original or {}).items() if k not in sent}


def item_from_canvas(qi: dict, item_id: str | None = None) -> dict:
    """A Canvas quiz item as a card. item_id: the card's id if it's already
    bound (sync), else a new one."""
    entry = qi.get("entry") or {}
    mod = types.get(entry.get("interaction_type_slug") or "")
    if qi.get("entry_type") != "Item" or mod is None or \
            not getattr(mod, "editable_entry", lambda e: True)(entry):
        return _kept_whole(qi, item_id)
    stem = getattr(mod, "stem_from_canvas", lambda e: e.get("item_body") or "")(entry)
    fb = entry.get("feedback") or {}
    calc = entry.get("calculator_type")
    item = {"id": item_id or new_id(), "type": mod.SLUG, "points": qi.get("points_possible"),
            "title": entry.get("title") or "", "stem_html": stem,
            "feedback": {k: fb.get(k) or None for k in FEEDBACK},
            "calculator": calc if calc in CALCULATORS else None,
            "body": mod.decode(entry), "from_bank": None, "canvas_extra": {}}
    sent = _entry(item, encode(item))
    extra = {"item": _leftovers({k: v for k, v in qi.items()
                                 if k not in SERVER_ITEM_KEYS}, ITEM_KEYS),
             "entry": _leftovers(entry, ENTRY_KEYS)}
    for section in SECTIONS:
        extra[section] = _leftovers(entry.get(section), sent[section])
    item["canvas_extra"] = {k: v for k, v in extra.items() if v}
    return item


# ---- card operations (the editor's list) ------------------------------------
def copy_item(item: dict) -> dict:
    """A duplicate card: same content, new ids (its own and its choices' and
    answers'), no Canvas pass-through of per-item keys, no bank origin."""
    out = copy.deepcopy(item)
    out["id"] = new_id()
    body = out.get("body") or {}
    _new_row_ids(body)
    if read_only(out):
        return out
    out["canvas_extra"] = {k: v for k, v in (out.get("canvas_extra") or {}).items()
                           if k != "item"}
    out["from_bank"] = None
    return out


ROW_KEYS = ("choices", "answers", "blanks", "pairs", "items", "categories", "members",
            "distractors")


def _new_row_ids(body: dict) -> None:
    """New ids for a card's rows (choices, answers, blanks, pairs, items,
    categories and their answers...), nested ones included."""
    for key in ROW_KEYS:
        for row in body.get(key) or []:
            if isinstance(row, dict) and row.get("id"):
                row["id"] = new_id()
                _new_row_ids(row)


def insert_item(items: list, item: dict, position: int) -> int:
    """Put a card at 1-based position (clamped to 1..len+1); returns where it went."""
    at = max(1, min(int(position), len(items) + 1))
    items.insert(at - 1, item)
    return at


def move_item(items: list, item_id: str, position: int) -> int:
    """Move a card to 1-based position (clamped); returns where it went."""
    i = next(n for n, it in enumerate(items) if it.get("id") == item_id)
    item = items.pop(i)
    return insert_item(items, item, position)
