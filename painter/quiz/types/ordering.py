"""Ordering: students put the items in the right order. Canvas slug: ordering."""
from __future__ import annotations

from painter.quiz.fields import Field
from painter.quiz.types._shared import Encoded, as_bool, by_position_map, html_empty, new_id

SLUG = "ordering"
LABEL = "Ordering"
DESCRIPTION = "Students put the items in the right order."

FIELDS = (
    Field("items", "order_list", "Items, in the right order",
          "Students see them shuffled.", required=True),
    Field("include_labels", "bool", "Label the two ends of the list"),
    Field("top_label", "text", "Label for the top", "For example: earliest."),
    Field("bottom_label", "text", "Label for the bottom", "For example: latest."),
    Field("paragraph", "bool", "Show the items as a paragraph",
          "Off: the items are shown as a list."),
)


def default_body() -> dict:
    return {"items": [{"id": new_id(), "html": ""} for _ in range(3)],
            "include_labels": False, "top_label": "", "bottom_label": "", "paragraph": False}


def check(body: dict, points, problems) -> None:
    items = body.get("items") or []
    if len(items) < 2:
        problems("items", "needs at least 2 items")
    for n, it in enumerate(items, start=1):
        if html_empty(it.get("html")):
            problems("items", f"item {n} is empty")
    if body.get("include_labels"):
        for key, where in (("top_label", "top"), ("bottom_label", "bottom")):
            if not str(body.get(key) or "").strip():
                problems(key, f"the label for the {where} is empty")


def encode(body: dict) -> Encoded:
    items = body.get("items") or []
    return Encoded(
        interaction_data={"choices": {it["id"]: {"id": it["id"], "item_body": it.get("html") or ""}
                                      for it in items}},
        properties={"top_label": body.get("top_label") or "",
                    "bottom_label": body.get("bottom_label") or "",
                    "shuffle_rules": None,
                    "include_labels": bool(body.get("include_labels")),
                    "display_answers_paragraph": bool(body.get("paragraph"))},
        scoring_data={"value": [it["id"] for it in items]},
        scoring_algorithm="DeepEquals")


def editable_entry(entry: dict) -> bool:
    return isinstance((entry.get("interaction_data") or {}).get("choices"), dict)


def decode(entry: dict) -> dict:
    choices = by_position_map((entry.get("interaction_data") or {}).get("choices"))
    by_id = {c.get("id"): c for c in choices}
    order = [i for i in (entry.get("scoring_data") or {}).get("value") or [] if i in by_id]
    order += [c.get("id") for c in choices if c.get("id") not in order]
    props = entry.get("properties") or {}
    return {"items": [{"id": i, "html": by_id[i].get("item_body") or ""} for i in order],
            "include_labels": as_bool(props.get("include_labels")),
            "top_label": props.get("top_label") or "",
            "bottom_label": props.get("bottom_label") or "",
            "paragraph": as_bool(props.get("display_answers_paragraph"))}
