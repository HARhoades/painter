"""Essay: graded by hand in SpeedGrader."""
from __future__ import annotations

from painter.quiz.fields import Field
from painter.quiz.types._shared import Encoded, as_bool

SLUG = "essay"
LABEL = "Essay"
DESCRIPTION = "Students write an answer; you grade it in SpeedGrader."

FIELDS = (
    Field("grader_notes_html", "html", "Notes for graders",
          "Only graders see these, in SpeedGrader."),
    Field("rich_text", "bool", "Rich text editor for students"),
    Field("word_count", "bool", "Show a word count"),
    Field("spell_check", "bool", "Spell check"),
    Field("word_limit", "word_limit", "Word limit", "Leave both empty for no limit."),
)


def default_body() -> dict:
    return {"grader_notes_html": "", "rich_text": True, "word_count": False,
            "spell_check": False, "word_limit": None}


def _limit(value) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(str(value).strip())
    except ValueError:
        return None


def check(body: dict, points, problems) -> None:
    lim = body.get("word_limit")
    if lim is None:
        return
    if not isinstance(lim, dict):
        problems("word_limit", "should have a minimum and/or a maximum")
        return
    lo, hi = lim.get("min"), lim.get("max")
    for name, v in (("minimum", lo), ("maximum", hi)):
        if v is not None and (not isinstance(v, int) or isinstance(v, bool) or v < 1):
            problems("word_limit", f"the {name} must be a whole number of words, 1 or more")
    if lo is None and hi is None:
        problems("word_limit", "give a minimum, a maximum, or no limit")
    if isinstance(lo, int) and isinstance(hi, int) and lo > hi:
        problems("word_limit", "the minimum is more than the maximum")


def encode(body: dict) -> Encoded:
    lim = body.get("word_limit") or None
    lo, hi = (lim.get("min"), lim.get("max")) if lim else (None, None)
    return Encoded(
        interaction_data={"rce": bool(body.get("rich_text")), "essay": None,
                          "word_count": bool(body.get("word_count")), "file_upload": False,
                          "spell_check": bool(body.get("spell_check")),
                          "word_limit_enabled": bool(lim),
                          "word_limit_max": "" if hi is None else str(hi),
                          "word_limit_min": "" if lo is None else str(lo)},
        properties={},
        scoring_data={"value": body.get("grader_notes_html") or ""},
        scoring_algorithm="None")


def decode(entry: dict) -> dict:
    data = entry.get("interaction_data") or {}
    lim = None
    if as_bool(data.get("word_limit_enabled")):
        lim = {"min": _limit(data.get("word_limit_min")),
               "max": _limit(data.get("word_limit_max"))}
    notes = (entry.get("scoring_data") or {}).get("value")
    return {"grader_notes_html": notes if isinstance(notes, str) else "",
            "rich_text": as_bool(data.get("rce"), True),
            "word_count": as_bool(data.get("word_count")),
            "spell_check": as_bool(data.get("spell_check")),
            "word_limit": lim}
