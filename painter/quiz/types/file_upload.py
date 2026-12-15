"""File upload: students upload files; you grade them in SpeedGrader.
Canvas slug: file-upload."""
from __future__ import annotations

from painter.quiz.fields import Field
from painter.quiz.types._shared import Encoded, as_bool

SLUG = "file-upload"
LABEL = "File upload"
DESCRIPTION = "Students upload files; you grade them in SpeedGrader."

FIELDS = (
    Field("limit_count", "bool", "Limit how many files students can upload"),
    Field("files_count", "int", "Most files allowed"),
    Field("limit_types", "bool", "Only allow some file types"),
    Field("allowed_types", "text", "Allowed file types",
          "File endings separated by commas, for example .pdf,.docx"),
)


def default_body() -> dict:
    return {"limit_count": False, "files_count": 1, "limit_types": False, "allowed_types": ""}


def types_list(text) -> list[str]:
    return [t.strip() for t in str(text or "").split(",") if t.strip()]


def check(body: dict, points, problems) -> None:
    n = body.get("files_count")
    if body.get("limit_count") and (not isinstance(n, int) or isinstance(n, bool) or n < 1):
        problems("files_count", "is a whole number, 1 or more")
    kinds = types_list(body.get("allowed_types"))
    if body.get("limit_types"):
        if not kinds:
            problems("allowed_types", "list at least one file ending, or allow every type")
        for k in kinds:
            if not k.startswith(".") or len(k) < 2 or " " in k:
                problems("allowed_types", f"\"{k}\" is not a file ending like .pdf")


def encode(body: dict) -> Encoded:
    n = body.get("files_count")
    return Encoded(
        interaction_data={"files_count": "" if n is None else str(n),
                          "restrict_count": bool(body.get("limit_count"))},
        properties={"allowed_types": ",".join(types_list(body.get("allowed_types"))),
                    "restrict_types": bool(body.get("limit_types"))},
        scoring_data={"value": ""},
        scoring_algorithm="None")


def decode(entry: dict) -> dict:
    data = entry.get("interaction_data") or {}
    props = entry.get("properties") or {}
    try:
        n = int(str(data.get("files_count")).strip())
    except ValueError:
        n = 1
    return {"limit_count": as_bool(data.get("restrict_count")), "files_count": n,
            "limit_types": as_bool(props.get("restrict_types")),
            "allowed_types": props.get("allowed_types") or ""}
