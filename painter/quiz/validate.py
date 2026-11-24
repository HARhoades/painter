"""Checks a draft before it can be pushed. Saving is never blocked."""
from __future__ import annotations

from painter.quiz import types
from painter.quiz.document import GRADING_TYPES, SCHEMA, SCORE_TO_KEEP
from painter.quiz.fields import Problem, Problems
from painter.quiz.items import CALCULATORS, read_only
from painter.quiz.types._shared import html_empty


def card_label(n: int, item: dict) -> str:
    """How a card is named in messages: "Q3" (its place), plus its title."""
    title = (item.get("title") or "").strip()
    same = title.casefold() in ("", f"q{n}", f"question {n}")
    return f"Q{n}" + ("" if same else f" {title!r}")


def check_item(item: dict) -> list[Problem]:
    p = Problems(item.get("id"))
    if read_only(item):
        p("", f"{item.get('type')} questions can't be edited in Painter yet; "
              "this card goes back to Canvas unchanged", blocking=False)
        return p.found
    pts = item.get("points")
    if not isinstance(pts, (int, float)) or isinstance(pts, bool) or pts <= 0:
        p("points", "must be more than 0")
    if html_empty(item.get("stem_html")):
        p("stem_html", "the question has no text")
    if item.get("calculator") not in (None, *CALCULATORS):
        p("calculator", "is none, basic or scientific")
    types.get(item["type"]).check(item.get("body") or {}, pts, p)
    return p.found


def _check_settings(s: dict, p: Problems) -> None:
    limit = s.get("time_limit_minutes")
    if limit is not None and (not isinstance(limit, int) or isinstance(limit, bool)
                              or limit < 1):
        p("settings", "the time limit is a whole number of minutes, 1 or more")
    a = s.get("attempts") or {}
    allowed = a.get("allowed", 1)
    if allowed is not None and (not isinstance(allowed, int) or allowed < 1):
        p("settings", "attempts allowed is 1 or more, or unlimited")
    if a.get("score_to_keep") not in SCORE_TO_KEEP:
        p("settings", "score to keep is highest, latest, average or first")
    if s.get("calculator") not in ("none", *CALCULATORS):
        p("settings", "the calculator is none, basic or scientific")
    if s.get("access_code") is not None and not str(s["access_code"]).strip():
        p("settings", "the access code is empty; turn it off instead")


def check_quiz(doc: dict) -> list[Problem]:
    """Every problem in the draft, the quiz's own first, then card by card."""
    p = Problems(None)
    if doc.get("schema") != SCHEMA:
        p("schema", f"this file is {doc.get('schema')!r}, not {SCHEMA}")
        return p.found
    if not str(doc.get("title") or "").strip():
        p("title", "the quiz has no title")
    gb = doc.get("gradebook") or {}
    if gb.get("grading_type") not in GRADING_TYPES:
        p("gradebook", f"grading type is one of {', '.join(GRADING_TYPES)}")
    _check_settings(doc.get("settings") or {}, p)
    items = doc.get("items")
    if not isinstance(items, list) or not items:
        p("items", "the quiz has no questions", blocking=False)
        return p.found
    ids = [i.get("id") for i in items]
    if len(set(ids)) != len(ids):
        p("items", "two cards share an id")
    found = p.found
    for item in items:
        found += check_item(item)
    return found


def blocking(problems: list[Problem]) -> list[Problem]:
    return [x for x in problems if x.blocking]
