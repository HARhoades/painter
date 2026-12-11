"""True or false."""
from __future__ import annotations

from painter.quiz.fields import Field
from painter.quiz.types._shared import Encoded

SLUG = "true-false"
LABEL = "True or false"
DESCRIPTION = "Students choose true or false."

FIELDS = (
    Field("answer", "bool", "The statement is true", required=True),
    Field("true_label", "text", "Label for true"),
    Field("false_label", "text", "Label for false"),
)


def default_body() -> dict:
    return {"answer": True, "true_label": "True", "false_label": "False"}


def check(body: dict, points, problems) -> None:
    if not isinstance(body.get("answer"), bool):
        problems("answer", "say whether the statement is true or false")
    for key in ("true_label", "false_label"):
        if not str(body.get(key) or "").strip():
            problems(key, "needs a label")


def encode(body: dict) -> Encoded:
    return Encoded(
        interaction_data={"true_choice": body.get("true_label") or "True",
                          "false_choice": body.get("false_label") or "False"},
        properties={},
        scoring_data={"value": bool(body.get("answer"))},
        scoring_algorithm="Equivalence")


def decode(entry: dict) -> dict:
    data = entry.get("interaction_data") or {}
    value = (entry.get("scoring_data") or {}).get("value")
    return {"answer": value if isinstance(value, bool) else str(value).lower() == "true",
            "true_label": data.get("true_choice") or "True",
            "false_label": data.get("false_choice") or "False"}
