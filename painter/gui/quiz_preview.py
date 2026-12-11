"""A card roughly as students see it (and, on request, with the answers marked).

Plain HTML for a QTextBrowser; nothing here talks to Canvas, so it is an
approximation of Canvas's own rendering, good for checking wording and keys.
"""
from __future__ import annotations

from html import escape

from painter.quiz import types
from painter.quiz.items import read_only

RIGHT = "<span style='color:#3E5A2B'><b>✓</b></span>"


def _choices(rows, marker: str, answers: bool, points: bool = False) -> str:
    out = []
    for r in rows or []:
        key = f" {RIGHT}" if answers and r.get("correct") else ""
        pts = f" <i>({r.get('points') or 0:g} pt)</i>" if answers and points else ""
        out.append(f"<tr><td valign='top' width='26'>{marker}</td>"
                   f"<td>{r.get('html') or '<i>(empty)</i>'}{key}{pts}</td></tr>")
    return f"<table cellspacing='4'>{''.join(out)}</table>"


def _numeric_key(a: dict) -> str:
    k = a.get("kind")
    if k == "exact":
        return escape(str(a.get("value", "")))
    if k == "margin":
        unit = "%" if a.get("margin_type") == "percent" else ""
        return f"{escape(str(a.get('value', '')))} ± {escape(str(a.get('margin', '')))}{unit}"
    if k == "range":
        return f"{escape(str(a.get('start', '')))} to {escape(str(a.get('end', '')))}"
    if k == "precise":
        what = "significant digits" if a.get("precision_type") == "significant_digits" \
            else "decimal places"
        return f"{escape(str(a.get('value', '')))} to {escape(str(a.get('precision', '')))} {what}"
    return "?"


def _body(item: dict, answers: bool) -> str:
    t, b = item.get("type"), item.get("body") or {}
    if t == "choice":
        return _choices(b.get("choices"), "○", answers, b.get("vary_points_by_answer"))
    if t == "multi-answer":
        return _choices(b.get("choices"), "☐", answers)
    if t == "true-false":
        rows = [{"html": escape(b.get("true_label") or "True"), "correct": b.get("answer")},
                {"html": escape(b.get("false_label") or "False"),
                 "correct": b.get("answer") is False}]
        return _choices(rows, "○", answers)
    if t == "essay":
        lim = b.get("word_limit") or {}
        words = " · ".join(x for x in (f"at least {lim['min']} words" if lim.get("min") else "",
                                       f"at most {lim['max']} words" if lim.get("max") else "")
                           if x)
        box = ("<table width='100%' cellpadding='14' style='background:#FFFFFF; "
               "border:1px solid #A89C85'><tr><td><i>The student writes here"
               f"{' (' + words + ')' if words else ''}.</i></td></tr></table>")
        notes = b.get("grader_notes_html")
        return box + (f"<p><b>Notes for graders:</b></p>{notes}" if answers and notes else "")
    if t == "numeric":
        box = "<p>Answer: <span style='border:1px solid #A89C85'>&nbsp;&nbsp;&nbsp;&nbsp;" \
              "&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;&nbsp;</span></p>"
        keys = ", ".join(_numeric_key(a) for a in b.get("answers") or [])
        return box + (f"<p>{RIGHT} Accepted: {keys or '<i>none yet</i>'}</p>" if answers else "")
    return ""


def item_preview_html(item: dict, number: int, answers: bool = False) -> str:
    pts = item.get("points")
    head = f"<p><b>Question {number}</b>" + \
        (f" <span style='color:#5E574C'>({pts:g} point{'s' * (pts != 1)})</span>"
         if isinstance(pts, (int, float)) else "") + "</p>"
    stem = item.get("stem_html") or "<p><i>(no question text yet)</i></p>"
    if read_only(item):
        note = (f"<p style='color:#5E574C'><i>A {escape(str(item.get('type')))} question: "
                "Painter shows its text only.</i></p>")
        return head + stem + note
    mod = types.get(item["type"])
    fb = item.get("feedback") or {}
    extra = ""
    if answers:
        for key, title in (("correct", "If right"), ("incorrect", "If wrong"),
                           ("neutral", "Feedback")):
            if fb.get(key):
                extra += f"<p><b>{title}:</b></p>{fb[key]}"
    return head + stem + _body(item, answers) + extra if mod else head + stem
