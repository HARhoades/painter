"""Matching: each question (left) has one correct answer (right); extra wrong
answers (distractors) can be added. Canvas slug: matching."""
from __future__ import annotations

from painter.quiz.fields import Field
from painter.quiz.types._shared import Encoded, as_bool, html_empty, new_id

SLUG = "matching"
LABEL = "Matching"
DESCRIPTION = "Students match each item on the left to an answer on the right."

SCORING = {"all_or_nothing": "DeepEquals", "partial": "PartialDeep"}

FIELDS = (
    Field("pairs", "pair_list", "Pairs",
          "Each item on the left and its correct answer. Several items can share an "
          "answer.", required=True),
    Field("distractors", "text_lines", "Wrong answers",
          "Extra answers that match nothing, one per line."),
    Field("shuffle", "bool", "Shuffle the items on the left"),
    Field("scoring", "enum", "Scoring", options=(
        ("all_or_nothing", "All or nothing"), ("partial", "Partial credit"))),
)


def default_body() -> dict:
    return {"pairs": [{"id": new_id(), "question_html": "", "answer": ""} for _ in range(3)],
            "distractors": [], "shuffle": True, "scoring": "all_or_nothing"}


def answers(body: dict) -> list[str]:
    """Every answer students see: the pairs' answers, then the wrong ones (no repeats)."""
    out: list[str] = []
    for a in [p.get("answer") or "" for p in body.get("pairs") or []] + \
            list(body.get("distractors") or []):
        if a not in out:
            out.append(a)
    return out


def check(body: dict, points, problems) -> None:
    pairs = body.get("pairs") or []
    if not pairs:
        problems("pairs", "needs at least one pair")
    for n, p in enumerate(pairs, start=1):
        if html_empty(p.get("question_html")):
            problems("pairs", f"item {n} on the left is empty")
        if not str(p.get("answer") or "").strip():
            problems("pairs", f"item {n} has no answer")
    right = {str(p.get("answer") or "").strip() for p in pairs}
    for d in body.get("distractors") or []:
        if not str(d).strip():
            problems("distractors", "a wrong answer is empty")
        elif str(d).strip() in right:
            problems("distractors", f"\"{d}\" is also a correct answer", blocking=False)
    if body.get("scoring") not in SCORING:
        problems("scoring", "choose all or nothing, or partial credit")


def encode(body: dict) -> Encoded:
    pairs = body.get("pairs") or []
    return Encoded(
        interaction_data={"questions": [{"id": p["id"], "item_body": p.get("question_html") or ""}
                                        for p in pairs],
                          "answers": answers(body)},
        properties={"shuffle_rules": {"questions": {"shuffled": bool(body.get("shuffle"))}}},
        scoring_data={"value": {p["id"]: p.get("answer") or "" for p in pairs},
                      "edit_data": {"matches": [{"answer_body": p.get("answer") or "",
                                                 "question_id": p["id"],
                                                 "question_body": p.get("question_html") or ""}
                                                for p in pairs],
                                    "distractors": list(body.get("distractors") or [])}},
        scoring_algorithm=SCORING.get(body.get("scoring"), "DeepEquals"))


def editable_entry(entry: dict) -> bool:
    return isinstance((entry.get("interaction_data") or {}).get("questions"), list)


def decode(entry: dict) -> dict:
    data = entry.get("interaction_data") or {}
    sd = entry.get("scoring_data") or {}
    value = sd.get("value") or {}
    pairs = [{"id": q.get("id"), "question_html": q.get("item_body") or "",
              "answer": value.get(q.get("id")) or ""}
             for q in data.get("questions") or [] if isinstance(q, dict)]
    used = {p["answer"] for p in pairs}
    wrong = (sd.get("edit_data") or {}).get("distractors")
    if wrong is None:
        wrong = [a for a in data.get("answers") or [] if a not in used]
    rules = ((entry.get("properties") or {}).get("shuffle_rules") or {}).get("questions") or {}
    return {"pairs": pairs, "distractors": [str(d) for d in wrong],
            "shuffle": as_bool(rules.get("shuffled")),
            "scoring": "partial" if entry.get("scoring_algorithm") == "PartialDeep"
            else "all_or_nothing"}
