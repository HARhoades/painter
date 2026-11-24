"""Numeric: one or more accepted answers (exact, margin, range, precision).

Numbers are kept as the text the author typed ("10.50" stays "10.50"),
which is also how Canvas stores them, so a round trip changes nothing."""
from __future__ import annotations

from painter.quiz.fields import Field
from painter.quiz.types._shared import Encoded, new_id

SLUG = "numeric"
LABEL = "Numeric"
DESCRIPTION = "Students type a number; any accepted answer is right."

KINDS = {"exact": "exactResponse", "margin": "marginOfError",
         "range": "withinARange", "precise": "preciseResponse"}
CANVAS_KINDS = {v: k for k, v in KINDS.items()}
KEYS = {"exact": ("value",), "margin": ("value", "margin", "margin_type"),
        "range": ("start", "end"), "precise": ("value", "precision", "precision_type")}
PRECISION = {"decimals": "decimals", "significant_digits": "significantDigits"}
MARGIN = ("absolute", "percent")

FIELDS = (
    Field("answers", "numeric_answers", "Accepted answers",
          "Exact, within a margin, within a range, or to a precision.", required=True),
)


def default_body() -> dict:
    return {"answers": [{"id": new_id(), "kind": "exact", "value": ""}]}


def _num(text) -> float | None:
    try:
        return float(str(text).strip())
    except (TypeError, ValueError):
        return None


def _check_one(n: int, a: dict, problems) -> None:
    kind = a.get("kind")
    if kind not in KINDS:
        problems("answers", f"answer {n}: choose exact, margin, range or precision")
        return
    for key in ("value", "margin", "start", "end"):
        if key in KEYS[kind] and _num(a.get(key)) is None:
            problems("answers", f"answer {n}: {key} is not a number")
    if kind == "margin":
        if (_num(a.get("margin")) or 0) < 0:
            problems("answers", f"answer {n}: the margin can't be negative")
        if a.get("margin_type") not in MARGIN:
            problems("answers", f"answer {n}: the margin is absolute or a percent")
    if kind == "range" and None not in (_num(a.get("start")), _num(a.get("end"))) \
            and _num(a["start"]) > _num(a["end"]):
        problems("answers", f"answer {n}: the range starts after it ends")
    if kind == "precise":
        p = str(a.get("precision", "")).strip()
        if not p.isdigit():
            problems("answers", f"answer {n}: precision is a whole number")
        if a.get("precision_type") not in PRECISION:
            problems("answers", f"answer {n}: precision is decimals or significant digits")


def check(body: dict, points, problems) -> None:
    answers = body.get("answers")
    if not isinstance(answers, list) or not answers:
        problems("answers", "needs at least one accepted answer")
        return
    for n, a in enumerate(answers, start=1):
        _check_one(n, a if isinstance(a, dict) else {}, problems)


def _to_canvas(a: dict) -> dict:
    kind = a.get("kind")
    out = {"id": a.get("id") or new_id(), "type": KINDS.get(kind, kind)}
    for key in KEYS.get(kind, ()):
        value = a.get(key)
        if key == "precision_type":
            value = PRECISION.get(value, value)
        out[key] = value if key in ("margin_type", "precision_type") else str(value or "")
    return out


def _from_canvas(a: dict) -> dict:
    kind = CANVAS_KINDS.get(a.get("type"), a.get("type"))
    out = {"id": a.get("id"), "kind": kind}
    for key in KEYS.get(kind, ()):
        value = a.get(key)
        if key == "precision_type":
            value = {v: k for k, v in PRECISION.items()}.get(value, value)
        elif key != "margin_type":
            value = "" if value is None else str(value)
        out[key] = value
    return out


def encode(body: dict) -> Encoded:
    return Encoded(interaction_data={}, properties={},
                   scoring_data={"value": [_to_canvas(a) for a in body.get("answers") or []]},
                   scoring_algorithm="Numeric")


def decode(entry: dict) -> dict:
    answers = (entry.get("scoring_data") or {}).get("value") or []
    return {"answers": [_from_canvas(a) for a in answers if isinstance(a, dict)]}
