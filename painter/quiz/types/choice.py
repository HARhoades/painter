"""Multiple choice: one correct answer (or points per answer)."""
from __future__ import annotations

from painter.quiz.fields import Field
from painter.quiz.types._shared import (
    Encoded, as_bool, check_choices, check_locks, choices_data, new_id, shuffle_of,
    shuffle_rules, sorted_by_position,
)

SLUG = "choice"
LABEL = "Multiple choice"
DESCRIPTION = "Students pick one answer."

FIELDS = (
    Field("choices", "choice_list", "Choices",
          "Mark the one correct choice. Each choice can have its own feedback.",
          required=True),
    Field("shuffle", "bool", "Shuffle the choices",
          "Tick \"Stay in place\" on a choice (such as \"All of the above\") to keep it "
          "where it is."),
    Field("vary_points_by_answer", "bool", "Different points for each choice",
          "Give partial credit by choice instead of right or wrong."),
)


def default_body() -> dict:
    return {"choices": [{"id": new_id(), "html": "", "correct": n == 0,
                         "feedback_html": None, "points": None} for n in range(4)],
            "shuffle": False, "locked": [], "vary_points_by_answer": False}


def check(body: dict, points, problems) -> None:
    choices = body.get("choices") or []
    check_choices(choices, problems)
    check_locks(body, problems)
    correct = [c for c in choices if c.get("correct")]
    if len(correct) != 1:
        problems("choices", "mark exactly one correct choice")
    if body.get("vary_points_by_answer"):
        for n, c in enumerate(choices, start=1):
            p = c.get("points")
            if not isinstance(p, (int, float)) or isinstance(p, bool) or p < 0:
                problems("choices", f"choice {n} needs points (0 or more)")
        best = max((c.get("points") or 0 for c in choices
                    if isinstance(c.get("points"), (int, float))), default=0)
        if isinstance(points, (int, float)) and best != points:
            problems("choices", f"the best choice earns {best:g}, the question is worth "
                     f"{points:g}", blocking=False)


def encode(body: dict) -> Encoded:
    choices = body.get("choices") or []
    vary = bool(body.get("vary_points_by_answer"))
    correct = next((c["id"] for c in choices if c.get("correct")), None)
    scoring: dict = {"value": correct}
    if vary:
        scoring["values"] = [{"value": c["id"], "points": c.get("points") or 0}
                             for c in choices]
    feedback = {c["id"]: c["feedback_html"] for c in choices if c.get("feedback_html")}
    return Encoded(
        interaction_data=choices_data(choices),
        properties={"shuffle_rules": shuffle_rules(body.get("shuffle"),
                                                   body.get("locked") or []),
                    "vary_points_by_answer": vary},
        scoring_data=scoring,
        scoring_algorithm="VaryPointsByAnswer" if vary else "Equivalence",
        answer_feedback=feedback)


def decode(entry: dict) -> dict:
    data = entry.get("interaction_data") or {}
    props = entry.get("properties") or {}
    sd = entry.get("scoring_data") or {}
    vary = as_bool(props.get("vary_points_by_answer")) or \
        entry.get("scoring_algorithm") == "VaryPointsByAnswer"
    pts = {v.get("value"): v.get("points") for v in sd.get("values") or []
           if isinstance(v, dict)}
    fb = entry.get("answer_feedback") or {}
    shuffled, locked = shuffle_of(props)
    return {"choices": [{"id": c.get("id"), "html": c.get("item_body") or "",
                         "correct": c.get("id") == sd.get("value"),
                         "feedback_html": fb.get(c.get("id")) or None,
                         "points": pts.get(c.get("id")) if vary else None}
                        for c in sorted_by_position(data.get("choices"))],
            "shuffle": shuffled, "locked": locked, "vary_points_by_answer": vary}
