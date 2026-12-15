"""Multiple answer: students tick every correct choice."""
from __future__ import annotations

from painter.quiz.fields import Field
from painter.quiz.types._shared import (
    Encoded, check_choices, check_locks, choices_data, new_id, shuffle_of, shuffle_rules,
    sorted_by_position,
)

SLUG = "multi-answer"
LABEL = "Multiple answer"
DESCRIPTION = "Students tick every answer that applies."

SCORING = {"all_or_nothing": "AllOrNothing", "partial": "PartialScore"}

FIELDS = (
    Field("choices", "choice_list", "Choices", "Mark every correct choice.", required=True),
    Field("shuffle", "bool", "Shuffle the choices",
          "Tick \"Stay in place\" on a choice to keep it where it is."),
    Field("scoring", "enum", "Scoring", options=(
        ("all_or_nothing", "All or nothing"), ("partial", "Partial credit"))),
)


def default_body() -> dict:
    return {"choices": [{"id": new_id(), "html": "", "correct": n == 0} for n in range(4)],
            "shuffle": False, "locked": [], "scoring": "all_or_nothing"}


def check(body: dict, points, problems) -> None:
    choices = body.get("choices") or []
    check_choices(choices, problems)
    check_locks(body, problems)
    if not any(c.get("correct") for c in choices):
        problems("choices", "mark at least one correct choice")
    if body.get("scoring") not in SCORING:
        problems("scoring", "choose all or nothing, or partial credit")


def encode(body: dict) -> Encoded:
    choices = body.get("choices") or []
    return Encoded(
        interaction_data=choices_data(choices),
        properties={"shuffle_rules": shuffle_rules(body.get("shuffle"),
                                                   body.get("locked") or [])},
        scoring_data={"value": [c["id"] for c in choices if c.get("correct")]},
        scoring_algorithm=SCORING.get(body.get("scoring"), "AllOrNothing"))


def decode(entry: dict) -> dict:
    data = entry.get("interaction_data") or {}
    correct = set((entry.get("scoring_data") or {}).get("value") or [])
    shuffled, locked = shuffle_of(entry.get("properties") or {})
    algo = entry.get("scoring_algorithm")
    return {"choices": [{"id": c.get("id"), "html": c.get("item_body") or "",
                         "correct": c.get("id") in correct}
                        for c in sorted_by_position(data.get("choices"))],
            "shuffle": shuffled, "locked": locked,
            "scoring": "partial" if algo == "PartialScore" else "all_or_nothing"}
