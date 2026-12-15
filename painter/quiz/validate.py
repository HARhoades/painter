"""Checks a draft before it can be pushed. Saving is never blocked."""
from __future__ import annotations

from painter.quiz import points, types
from painter.quiz.media import check_images, html_in, images_in, is_local
from painter.quiz.document import (
    CORRECTNESS_QUALIFIERS, DATE_KEYS, GRADING_TYPES, RESPONSE_QUALIFIERS, RESULT_DATES, SCHEMA,
    SCORE_TO_KEEP, bad_ip_ranges, parse_when, set_in_canvas_on,
)
from painter.quiz.fields import Problem, Problems
from painter.quiz.items import CALCULATORS, read_only
from painter.quiz.types._shared import html_empty


def card_label(n: int, item: dict) -> str:
    """How a card is named in messages: "Q3" (its place), plus its title."""
    title = (item.get("title") or "").strip()
    same = title.casefold() in ("", f"q{n}", f"question {n}")
    return f"Q{n}" + ("" if same else f" {title!r}")


def check_item(item: dict, media_exists=None) -> list[Problem]:
    """media_exists(src): whether a media/ image is in the draft's folder; None
    skips that check (the rest still runs)."""
    p = Problems(item.get("id"))
    if read_only(item):
        what = "this question uses something Painter doesn't model yet" \
            if types.editable(item.get("type") or "") else \
            f"{item.get('type')} questions can't be edited in Painter yet"
        p("", f"{what}; this card goes back to Canvas unchanged", blocking=False)
        return p.found
    pts = item.get("points")
    if not isinstance(pts, (int, float)) or isinstance(pts, bool) or pts <= 0:
        p("points", "must be more than 0")
    if html_empty(item.get("stem_html")):
        p("stem_html", "the question has no text")
    if item.get("calculator") not in (None, *CALCULATORS):
        p("calculator", "is none, basic or scientific")
    check_images({k: v for k, v in item.items() if k not in ("id", "type")}, p, media_exists)
    mod = types.get(item["type"])
    if getattr(mod, "USES_STEM", False):
        mod.check(item.get("body") or {}, pts, p, item.get("stem_html") or "")
    else:
        mod.check(item.get("body") or {}, pts, p)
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
    for bad in bad_ip_ranges(s.get("ip_filter")):
        p("settings", f"the IP filter entry {bad!r} isn't an address, a range (start-end) "
          "or a network (10.0.0.0/8)")
    _check_results(s.get("results") or {}, p)
    _check_set_in_canvas(s, p)


def _check_results(r: dict, p: Problems) -> None:
    """Hide results from students: qualifiers and show/hide dates."""
    if r.get("display_item_response_qualifier") not in (None, *RESPONSE_QUALIFIERS):
        p("results", "which attempts show responses is not one Canvas knows")
    if r.get("display_item_response_correctness_qualifier") not in \
            (None, *CORRECTNESS_QUALIFIERS):
        p("results", "which attempts show right and wrong is not one Canvas knows")
    for key in RESULT_DATES:
        if r.get(key) and parse_when(r[key]) is None:
            p("results", f"{key.replace('_', ' ')} is not a date and time")
    for what, show, hide in (("responses", *RESULT_DATES[:2]),
                             ("right and wrong", *RESULT_DATES[2:])):
        a, b = parse_when(r.get(show)), parse_when(r.get(hide))
        if a and b and a >= b:
            p("results", f"students' {what} are hidden before they are shown")


def _check_points(doc: dict, p: Problems) -> None:
    """The proposed total, the categories' budgets and the split."""
    target = (doc.get("gradebook") or {}).get("target_points")
    if target is not None and (not isinstance(target, (int, float)) or
                               isinstance(target, bool) or target <= 0):
        p("points", "the proposed total is a number of points, more than 0")
    state, have, want = points.tally(doc)
    if state in ("under", "over"):
        p("points", f"the questions add up to {have:g} of the {want:g} points proposed "
          f"({abs(want - have):g} {'to go' if state == 'under' else 'over'})", blocking=False)
    pl = points.plan(doc)
    names = [str(c.get("name") or "").strip() for c in pl["categories"]]
    if any(not n for n in names):
        p("points", "a category has no name")
    if len({n.casefold() for n in names if n}) != len([n for n in names if n]):
        p("points", "two categories have the same name")
    budgets = 0.0
    for c in pl["categories"]:
        name, pts = c.get("name"), c.get("points")
        group = points.members(doc, name)
        if pts is None:
            continue
        if not points.splittable(pts):
            p("points", f"category {name!r}: its points are a whole number, 0 or more")
            continue
        budgets += pts
        if pl["auto_split"] and group and pts < len(group):
            p("points", f"category {name!r}: {pts:g} points can't give each of its "
              f"{len(group)} questions at least 1")
        if not group:
            p("points", f"category {name!r} has no questions yet", blocking=False)
    if isinstance(target, (int, float)) and budgets > target:
        p("points", f"the categories' points ({budgets:g}) are more than the proposed "
          f"total ({target:g})", blocking=False)


def _check_dates(doc: dict, p: Problems) -> None:
    """Available from <= due <= until."""
    d = doc.get("dates") or {}
    when = {}
    for key, name in zip(DATE_KEYS, ("available from", "due", "until")):
        if d.get(key) and parse_when(d[key]) is None:
            p("dates", f"the {name} date is not a date and time")
        when[key] = parse_when(d.get(key))
    un, due, lock = (when[k] for k in DATE_KEYS)
    if un and due and un > due:
        p("dates", "the quiz is due before it is available")
    if due and lock and due > lock:
        p("dates", "the quiz is due after it closes (until)")
    if un and lock and un >= lock:
        p("dates", "the quiz closes before it opens")


def _check_set_in_canvas(s: dict, p: Problems) -> None:
    """The settings Canvas's API can't take: a heads-up to set them in Canvas."""
    by_hand = s.get("set_in_canvas") or {}
    font = by_hand.get("default_font")
    if font is not None:
        size = font.get("size_pt") if isinstance(font, dict) else None
        if not isinstance(font, dict) or not str(font.get("family") or "").strip():
            p("settings", "the editor default font has no font chosen")
        elif not isinstance(size, int) or isinstance(size, bool) or not 6 <= size <= 72:
            p("settings", "the editor default font size is a whole number of points, 6 to 72")
    fb = by_hand.get("results_feedback_html")
    if fb is not None and html_empty(fb):
        p("settings", "the custom feedback with results is empty; turn it off instead")
    on = set_in_canvas_on(s)
    if on:
        p("settings", "Canvas's API can't set these, so after pushing, turn them on in the "
          "quiz's Settings tab in Canvas: " + "; ".join(on), blocking=False)


def check_quiz(doc: dict, media_exists=None) -> list[Problem]:
    """Every problem in the draft, the quiz's own first, then card by card.
    media_exists(src): whether a media/ image is in the draft's folder (None:
    not checked)."""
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
    _check_dates(doc, p)
    _check_points(doc, p)
    check_images({"instructions_html": doc.get("instructions_html"),
                  "settings": doc.get("settings")}, p, media_exists)
    local = {img.get("src") for _, html in html_in(doc) for img in images_in(html)
             if is_local(img.get("src"))}
    if local:
        p("images", f"{len(local)} image(s) from the draft's media folder will be uploaded "
          "to the course's files when the quiz is pushed", blocking=False)
    items = doc.get("items")
    if not isinstance(items, list) or not items:
        p("items", "the quiz has no questions", blocking=False)
        return p.found
    ids = [i.get("id") for i in items]
    if len(set(ids)) != len(ids):
        p("items", "two cards share an id")
    found = p.found
    for item in items:
        found += check_item(item, media_exists)
    return found


def blocking(problems: list[Problem]) -> list[Problem]:
    return [x for x in problems if x.blocking]
