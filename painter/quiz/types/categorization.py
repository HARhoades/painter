"""Categorization: students sort answers into categories; extra answers that
belong nowhere can be added. Canvas slug: categorization.

Canvas keeps every answer (right and wrong) in interaction_data.distractors and
says which belong to each category in scoring_data. Painter keeps the answers
under their category and the wrong ones apart."""
from __future__ import annotations

from painter.quiz.fields import Field
from painter.quiz.types._shared import Encoded, by_position_map, new_id

SLUG = "categorization"
LABEL = "Categorization"
DESCRIPTION = "Students sort answers into the right categories."

FIELDS = (
    Field("categories", "category_list", "Categories and their answers",
          "Each category's answers, one per line.", required=True),
    Field("distractors", "text_rows", "Wrong answers",
          "Answers that belong in no category, one per line."),
)


def default_body() -> dict:
    return {"categories": [{"id": new_id(), "text": "", "members": []} for _ in range(2)],
            "distractors": []}


def check(body: dict, points, problems) -> None:
    cats = body.get("categories") or []
    if not cats:
        problems("categories", "needs at least one category")
    names = [str(c.get("text") or "").strip() for c in cats]
    for n, (c, name) in enumerate(zip(cats, names), start=1):
        if not name:
            problems("categories", f"category {n} has no name")
        if not c.get("members"):
            problems("categories", f"category {n} has no answers")
    if len({x.casefold() for x in names if x}) != len([x for x in names if x]):
        problems("categories", "two categories have the same name")
    every = [str(m.get("text") or "").strip() for c in cats for m in c.get("members") or []] + \
        [str(d.get("text") or "").strip() for d in body.get("distractors") or []]
    if any(not t for t in every):
        problems("categories", "an answer is empty")
    if len({t.casefold() for t in every}) != len(every):
        problems("categories", "the same answer appears twice", blocking=False)


def encode(body: dict) -> Encoded:
    cats = body.get("categories") or []
    answers = [m for c in cats for m in c.get("members") or []] + \
        list(body.get("distractors") or [])
    return Encoded(
        interaction_data={
            "categories": {c["id"]: {"id": c["id"], "item_body": c.get("text") or ""}
                           for c in cats},
            "distractors": {a["id"]: {"id": a["id"], "item_body": a.get("text") or ""}
                            for a in answers},
            "category_order": [c["id"] for c in cats]},
        properties={"shuffle_rules": {"questions": {"shuffled": False}}},
        scoring_data={"value": [{"id": c["id"],
                                 "scoring_data": {"value": [m["id"] for m in c.get("members")
                                                            or []]},
                                 "scoring_algorithm": "AllOrNothing"} for c in cats],
                      "score_method": "all_or_nothing"},
        scoring_algorithm="Categorization")


def editable_entry(entry: dict) -> bool:
    data = entry.get("interaction_data") or {}
    rows = (entry.get("scoring_data") or {}).get("value") or []
    return isinstance(data.get("categories"), dict) and all(
        isinstance(r, dict) and r.get("scoring_algorithm", "AllOrNothing") == "AllOrNothing"
        for r in rows)


def decode(entry: dict) -> dict:
    data = entry.get("interaction_data") or {}
    cats = {c.get("id"): c for c in by_position_map(data.get("categories"))}
    order = [i for i in data.get("category_order") or [] if i in cats]
    order += [i for i in cats if i not in order]
    answers = {a.get("id"): a for a in by_position_map(data.get("distractors"))}
    members = {r.get("id"): (r.get("scoring_data") or {}).get("value") or []
               for r in (entry.get("scoring_data") or {}).get("value") or []
               if isinstance(r, dict)}
    used = {a for ids in members.values() for a in ids}
    return {"categories": [{"id": i, "text": cats[i].get("item_body") or "",
                            "members": [{"id": a, "text": answers[a].get("item_body") or ""}
                                        for a in members.get(i, []) if a in answers]}
                           for i in order],
            "distractors": [{"id": a, "text": v.get("item_body") or ""}
                            for a, v in answers.items() if a not in used]}
