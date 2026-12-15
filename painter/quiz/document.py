"""The quiz document: settings <-> Canvas quiz_settings, and the whole quiz.

The draft holds the quiz's own dates (doc["dates"]: due, available from,
until), which Canvas's quiz API takes and which apply to everyone. Dates per
section or student, and who takes the quiz, belong to the assignment step
(plan section 4).
Result-view settings are kept under Canvas's own names, which already read
plainly (display_items, show_item_responses_at...), so nothing is lost in
translation. Quiz-level keys Canvas sends that aren't modelled are kept in
canvas_extra for reference; only documented parameters are ever sent.

Some of Canvas's quiz settings aren't in its API (detect multiple sessions,
clearing a multiple-choice selection, custom feedback with results, the editor
default font, disabling document uploads). The draft keeps them under
settings["set_in_canvas"]: they are never sent, never read back from Canvas,
and the checks list the ones turned on as steps to do in Canvas by hand.
"""
from __future__ import annotations

import copy
import ipaddress
from datetime import datetime, timezone

from painter.quiz.items import item_from_canvas, item_to_canvas
from painter.quiz.types._shared import as_bool, new_id

SCHEMA = "painter.quiz/1"
# The grading types the New Quizzes API documents.
GRADING_TYPES = ("points", "percent", "pass_fail", "letter_grade", "gpa_scale")
DATE_KEYS = ("unlock_at", "due_at", "lock_at")
# result_view_settings qualifiers (which attempts show responses / correctness)
RESPONSE_QUALIFIERS = ("always", "once_per_attempt", "after_last_attempt",
                       "once_after_last_attempt")
CORRECTNESS_QUALIFIERS = ("always", "after_last_attempt")
RESULT_DATES = ("show_item_responses_at", "hide_item_responses_at",
                "show_item_response_correctness_at", "hide_item_response_correctness_at")
SCORE_TO_KEEP = ("highest", "latest", "average", "first")

# quiz_settings keys the settings block covers
MAPPED = {"calculator_type", "filter_ip_address", "filters", "one_at_a_time_type",
          "allow_backtracking", "shuffle_answers", "shuffle_questions",
          "require_student_access_code", "student_access_code", "has_time_limit",
          "session_time_limit_in_seconds", "multiple_attempts", "result_view_settings"}
# quiz keys the document covers, or that belong to other steps (dates, the
# Canvas ids) and so are never kept
QUIZ_KEYS = {"title", "instructions", "points_possible", "grading_type",
             "assignment_group_id", "quiz_settings", "id", "assignment_id",
             "due_at", "lock_at", "unlock_at", "published"}


# ---- IP ranges ----------------------------------------------------------------
def ip_range(text) -> list[str] | str:
    """One IP filter entry as Canvas takes it, [start, end], from what an author
    types: "10.0.0.0-10.10.0.0", "10.0.0.0/8" or "10.1.2.3". A pair passes
    through. Anything else comes back as the text, for the checks to flag."""
    if isinstance(text, (list, tuple)) and len(text) == 2:
        return [str(text[0]).strip(), str(text[1]).strip()]
    t = str(text).strip()
    try:
        if "/" in t:
            net = ipaddress.ip_network(t, strict=False)
            return [str(net[0]), str(net[-1])]
        if "-" in t:
            a, b = (x.strip() for x in t.split("-", 1))
            return [str(ipaddress.ip_address(a)), str(ipaddress.ip_address(b))]
        return [str(ipaddress.ip_address(t))] * 2
    except ValueError:
        return t


def bad_ip_ranges(ranges) -> list[str]:
    """The entries that aren't a valid [start, end] pair of one IP version."""
    bad = []
    for r in ranges or []:
        try:
            a, b = (ipaddress.ip_address(x) for x in r) if isinstance(r, list) and \
                len(r) == 2 else (None, None)
            if a is None or a.version != b.version or a > b:
                raise ValueError
        except ValueError:
            bad.append(r if isinstance(r, str) else "-".join(map(str, r)))
    return bad


def ip_range_text(r) -> str:
    """How an entry reads in the window: "a-b", or "a" when start and end match."""
    if isinstance(r, list) and len(r) == 2:
        return r[0] if r[0] == r[1] else f"{r[0]}-{r[1]}"
    return str(r)


# ---- dates --------------------------------------------------------------------
def parse_when(value) -> datetime | None:
    """A Canvas date-time (ISO 8601, "Z" or an offset) as an aware datetime."""
    if not value:
        return None
    try:
        d = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else None


def utc_text(d: datetime) -> str:
    """How the draft stores a date-time: UTC, to the second, as Canvas sends them."""
    return d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# Settings Canvas's API doesn't take: key -> the name Canvas's Settings tab uses.
SET_IN_CANVAS = {"detect_multiple_sessions": "Detect multiple sessions",
                 "allow_clear_choice": "Allow clearing selection (multiple choice)",
                 "results_feedback_html": "Show custom feedback with results",
                 "default_font": "Editor default font",
                 "disable_document_uploads": "Disable document uploads"}


def default_set_in_canvas() -> dict:
    """All off. results_feedback_html: the message, or None (off);
    default_font: {"family": str, "size_pt": int}, or None (Canvas's default)."""
    return {"detect_multiple_sessions": False, "allow_clear_choice": False,
            "results_feedback_html": None, "default_font": None,
            "disable_document_uploads": False}


def set_in_canvas_on(settings: dict) -> list[str]:
    """Canvas's names for the settings turned on that must be set in Canvas."""
    by_hand = settings.get("set_in_canvas") or {}
    return [name for key, name in SET_IN_CANVAS.items()
            if by_hand.get(key) not in (None, False, "")]


def default_settings() -> dict:
    return {"time_limit_minutes": None, "shuffle_questions": False,
            "shuffle_answers": False, "one_at_a_time": None, "allow_backtracking": True,
            "calculator": "none", "access_code": None, "ip_filter": [],
            "attempts": {"allowed": 1, "score_to_keep": "highest", "wait_minutes": None},
            "results": {}, "set_in_canvas": default_set_in_canvas()}


def new_quiz(title: str) -> dict:
    return {"schema": SCHEMA, "id": new_id(), "title": title, "instructions_html": "",
            "gradebook": {"assignment_group": None, "grading_type": "points",
                          "points_possible": "auto", "target_points": None},
            "point_plan": {"auto_split": False, "categories": []},
            "dates": {k: None for k in DATE_KEYS},
            "settings": default_settings(), "items": [], "canvas_extra": {}}


def total_points(doc: dict) -> float:
    return sum(i.get("points") or 0 for i in doc.get("items") or []
               if isinstance(i.get("points"), (int, float)))


def points_possible(doc: dict) -> float:
    pp = (doc.get("gradebook") or {}).get("points_possible", "auto")
    return total_points(doc) if pp == "auto" else pp


# ---- settings ---------------------------------------------------------------
def _attempts_to_canvas(a: dict) -> dict:
    allowed = a.get("allowed", 1)
    wait = a.get("wait_minutes")
    return {"multiple_attempts_enabled": allowed != 1,
            "attempt_limit": allowed is not None,
            "max_attempts": allowed if isinstance(allowed, int) else None,
            "score_to_keep": a.get("score_to_keep") or "highest",
            "cooling_period": bool(wait),
            "cooling_period_seconds": int(wait) * 60 if wait else None}


def _attempts_from_canvas(m: dict) -> dict:
    if not as_bool(m.get("multiple_attempts_enabled")):
        allowed = 1
    elif as_bool(m.get("attempt_limit")):
        allowed = m.get("max_attempts") if isinstance(m.get("max_attempts"), int) else 1
    else:
        allowed = None                                     # unlimited
    secs = m.get("cooling_period_seconds") if as_bool(m.get("cooling_period")) else None
    return {"allowed": allowed, "score_to_keep": m.get("score_to_keep") or "highest",
            "wait_minutes": int(secs) // 60 if isinstance(secs, (int, float)) and secs else None}


def settings_to_canvas(s: dict) -> dict:
    limit = s.get("time_limit_minutes")
    code = s.get("access_code")
    ips = [ip_range(r) for r in s.get("ip_filter") or []]
    return {"has_time_limit": bool(limit),
            "session_time_limit_in_seconds": int(limit) * 60 if limit else None,
            "shuffle_questions": bool(s.get("shuffle_questions")),
            "shuffle_answers": bool(s.get("shuffle_answers")),
            "one_at_a_time_type": s.get("one_at_a_time") or "none",
            "allow_backtracking": bool(s.get("allow_backtracking", True)),
            "calculator_type": s.get("calculator") or "none",
            "require_student_access_code": bool(code), "student_access_code": code or None,
            "filter_ip_address": bool(ips), "filters": {"ips": ips} if ips else {},
            "multiple_attempts": _attempts_to_canvas(s.get("attempts") or {}),
            "result_view_settings": copy.deepcopy(s.get("results") or {})}


def settings_from_canvas(qs: dict) -> dict:
    secs = qs.get("session_time_limit_in_seconds")
    timed = as_bool(qs.get("has_time_limit")) and isinstance(secs, (int, float)) and secs
    ips = (qs.get("filters") or {}).get("ips") if as_bool(qs.get("filter_ip_address")) else []
    code = qs.get("student_access_code") if as_bool(qs.get("require_student_access_code")) \
        else None
    one = qs.get("one_at_a_time_type")
    return {"time_limit_minutes": int(secs) // 60 if timed else None,
            "shuffle_questions": as_bool(qs.get("shuffle_questions")),
            "shuffle_answers": as_bool(qs.get("shuffle_answers")),
            "one_at_a_time": None if one in (None, "", "none") else one,
            "allow_backtracking": as_bool(qs.get("allow_backtracking"), True),
            "calculator": qs.get("calculator_type") or "none",
            "access_code": code or None,
            "ip_filter": [ip_range(r) for r in ips or []],
            "attempts": _attempts_from_canvas(qs.get("multiple_attempts") or {}),
            "results": copy.deepcopy(qs.get("result_view_settings") or {})}


# ---- the whole quiz ---------------------------------------------------------
def quiz_to_canvas(doc: dict, assignment_group_id: int | None = None) -> dict:
    """The quiz as POST/PATCH /api/quiz/v1/.../quizzes takes it (under "quiz").

    The assignment group is stored by name in the draft; the caller resolves
    it to this course's id. Items go through the items API separately."""
    gb = doc.get("gradebook") or {}
    out = {"title": doc.get("title") or "",
           "instructions": doc.get("instructions_html") or "",
           "points_possible": points_possible(doc),
           "grading_type": gb.get("grading_type") or "points",
           **{k: (doc.get("dates") or {}).get(k) for k in DATE_KEYS},
           "quiz_settings": settings_to_canvas(doc.get("settings") or {})}
    if assignment_group_id is not None:
        out["assignment_group_id"] = assignment_group_id
    return out


def items_to_canvas(doc: dict) -> list[dict]:
    """Every card as the items API takes it, with positions 1..n in card order."""
    return [{**item_to_canvas(it), "position": n}
            for n, it in enumerate(doc.get("items") or [], start=1)]


def quiz_from_canvas(quiz: dict, items: list[dict],
                     group_names: dict | None = None) -> dict:
    """A Canvas New Quiz and its items as a new draft (items in Canvas order)."""
    from painter.qti.builder import QtiBuilder
    doc = new_quiz(quiz.get("title") or "")
    doc["instructions_html"] = quiz.get("instructions") or ""
    doc["dates"] = {k: utc_text(parse_when(quiz.get(k))) if parse_when(quiz.get(k)) else None
                    for k in DATE_KEYS}
    gid = quiz.get("assignment_group_id")
    doc["gradebook"] = {"assignment_group": (group_names or {}).get(gid),
                        "grading_type": quiz.get("grading_type") or "points",
                        "points_possible": "auto", "target_points": None}
    qs = quiz.get("quiz_settings") or {}
    doc["settings"] = {**settings_from_canvas(qs), "set_in_canvas": default_set_in_canvas()}
    doc["items"] = [item_from_canvas(qi) for qi in QtiBuilder.ordered(items)]
    if quiz.get("points_possible") is not None and \
            quiz["points_possible"] != total_points(doc):
        doc["gradebook"]["points_possible"] = quiz["points_possible"]
    extra = {"quiz": {k: copy.deepcopy(v) for k, v in quiz.items() if k not in QUIZ_KEYS},
             "quiz_settings": {k: copy.deepcopy(v) for k, v in qs.items()
                               if k not in MAPPED}}
    doc["canvas_extra"] = {k: v for k, v in extra.items() if v}
    return doc
