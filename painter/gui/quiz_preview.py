"""A card roughly as students see it (and, on request, with the answers marked).

Plain HTML for a QTextBrowser; nothing here talks to Canvas, so it is an
approximation of Canvas's own rendering, good for checking wording and keys.
"""
from __future__ import annotations

from html import escape

from painter.quiz import types
from painter.quiz.items import read_only
from painter.quiz.types.rich_fill_blank import MARKER, blank_key

RIGHT = "<span style='color:#3E5A2B'><b>✓</b></span>"
BOX = "<span style='border:1px solid #A89C85'>&nbsp;{}&nbsp;</span>"


def _choices(rows, marker: str, answers: bool, points: bool = False, fixed=()) -> str:
    out = []
    for n, r in enumerate(rows or []):
        key = f" {RIGHT}" if answers and r.get("correct") else ""
        pts = f" <i>({r.get('points') or 0:g} pt)</i>" if answers and points else ""
        pts += " <i>(stays in place)</i>" if answers and n in fixed else ""
        out.append(f"<tr><td valign='top' width='26'>{marker}</td>"
                   f"<td>{r.get('html') or '<i>(empty)</i>'}{key}{pts}</td></tr>")
    return f"<table cellspacing='4'>{''.join(out)}</table>"


def _fixed(body: dict) -> set:
    """Choices that stay in place, when the choices are shuffled."""
    return set(body.get("locked") or []) if body.get("shuffle") else set()


def _word_bank(body: dict, answers: bool) -> str:
    """The word bank under a fill-in-the-blank stem, if it has words."""
    words = [escape(w.get("text") or "") for w in body.get("word_bank") or []]
    if not words or not any(b.get("kind") == "wordbank" for b in body.get("blanks") or []):
        return ""
    chips = " ".join(BOX.format(w) for w in words)
    reuse = " <i>(words can be used more than once)</i>" if answers and \
        body.get("reuse_word_bank") else ""
    return f"<p><b>Word bank:</b> {chips}{reuse}</p>"


def _table(rows: list[str]) -> str:
    return f"<table cellspacing='4'>{''.join(rows)}</table>"


def _matching(b: dict, answers: bool) -> str:
    from painter.quiz.types.matching import answers as all_answers
    rows = [f"<tr><td>{p.get('question_html') or '<i>(empty)</i>'}</td><td>→</td><td>"
            + (f"{RIGHT} {escape(p.get('answer') or '')}" if answers else BOX.format("▾" * 1))
            + "</td></tr>" for p in b.get("pairs") or []]
    choices = ", ".join(escape(a) for a in all_answers(b))
    wrong = ", ".join(escape(d) for d in b.get("distractors") or [])
    tail = f"<p><i>Wrong answers: {wrong}</i></p>" if answers and wrong else \
        f"<p><i>Answers to choose from: {choices}</i></p>" if not answers else ""
    return _table(rows) + tail


def _ordering(b: dict, answers: bool) -> str:
    items = list(b.get("items") or [])
    if not answers:
        items = items[1::2] + items[0::2]          # not in the right order
    rows = [f"<tr><td valign='top' width='26'>{n}.</td><td>{i.get('html') or '<i>(empty)</i>'}"
            "</td></tr>" for n, i in enumerate(items, start=1)]
    labels = (f"<p><i>Top: {escape(b.get('top_label') or '')} · Bottom: "
              f"{escape(b.get('bottom_label') or '')}</i></p>") if b.get("include_labels") else ""
    return labels + _table(rows) + (f"<p>{RIGHT} in this order</p>" if answers else "")


def _categorization(b: dict, answers: bool) -> str:
    cats = b.get("categories") or []
    if answers:
        rows = [f"<tr><td><b>{escape(c.get('text') or '')}</b></td><td>{RIGHT} "
                + ", ".join(escape(m.get("text") or "") for m in c.get("members") or [])
                + "</td></tr>" for c in cats]
        wrong = ", ".join(escape(d.get("text") or "") for d in b.get("distractors") or [])
        return _table(rows) + (f"<p><i>Wrong answers: {wrong}</i></p>" if wrong else "")
    words = [m for c in cats for m in c.get("members") or []] + list(b.get("distractors") or [])
    names = ", ".join(f"<b>{escape(c.get('text') or '')}</b>" for c in cats)
    chips = " ".join(BOX.format(escape(w.get("text") or "")) for w in words)
    return f"<p>Categories: {names}</p><p>{chips}</p>"


def _file_upload(b: dict, answers: bool) -> str:
    rules = []
    if b.get("limit_count"):
        rules.append(f"at most {b.get('files_count')} file(s)")
    if b.get("limit_types"):
        rules.append("only " + escape(b.get("allowed_types") or ""))
    return ("<p>" + BOX.format("Upload a file") + (f" <i>({'; '.join(rules)})</i>"
                                                    if rules else "") + "</p>")


def _formula(b: dict, answers: bool) -> str:
    box = "<p>Answer: " + BOX.format("&nbsp;" * 12) + "</p>"
    if not answers:
        return box
    sols = b.get("solutions") or []
    first = sols[0] if sols else None
    example = (", ".join(f"{escape(i['name'])} = {escape(str(i['value']))}"
                         for i in first.get("inputs") or []) + f" → {escape(str(first['output']))}"
               ) if first else "<i>no solutions generated yet</i>"
    pct = "%" if b.get("margin_type") == "percent" else ""
    return (box + f"<p>{RIGHT} {escape(b.get('formula') or '')}, within "
            f"{escape(str(b.get('margin') or '0'))}{pct}"
            f"</p><p><i>For example: {example} ({len(sols)} solutions)</i></p>")


def _hot_spot(b: dict, answers: bool) -> str:
    where = escape(b.get("image_file") or b.get("image_url") or "no image yet")
    shape = {"square": "a rectangle", "oval": "an oval", "polygon": "a polygon"}.get(
        b.get("shape"), "a region")
    return (f"<p><i>Image: {where}</i></p>" + (f"<p>{RIGHT} Right region: {shape} with "
                                                f"{len(b.get('points') or [])} point(s)</p>"
                                                if answers else "<p><i>Students click on the "
                                                "image.</i></p>"))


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


def _blank_stem(item: dict, answers: bool) -> str:
    """The stem with each [[ ]] drawn as an empty box or a closed dropdown;
    with answers, the box holds the answer (a dropdown also lists its choices)."""
    body = item.get("body") or {}
    blanks = iter(body.get("blanks") or [])

    def one(m):
        b = next(blanks, None) or {}
        drop = b.get("kind") == "dropdown"
        if not answers:
            return BOX.format("&nbsp;" * 10 + (" ▾" if drop else ""))
        shown = f"{RIGHT} {escape(blank_key(b, body.get('word_bank'))) or '<i>?</i>'}"
        others = [escape(c.get("text") or "") for c in b.get("choices") or []
                  if not c.get("correct")]
        tail = f" <i>(also: {', '.join(others)})</i>" if drop and others else ""
        more = [escape(str(a)) for a in (b.get("answers") or [])[1:]]
        tail += f" <i>(or {', '.join(more)})</i>" if more else ""
        return BOX.format(shown + (" ▾" if drop else "")) + tail
    return MARKER.sub(one, item.get("stem_html") or "")


def _body(item: dict, answers: bool) -> str:
    t, b = item.get("type"), item.get("body") or {}
    if t == "choice":
        return _choices(b.get("choices"), "○", answers, b.get("vary_points_by_answer"),
                        _fixed(b))
    if t == "multi-answer":
        return _choices(b.get("choices"), "☐", answers, fixed=_fixed(b))
    if t == "rich-fill-blank":
        return _word_bank(b, answers)
    more = {"matching": _matching, "ordering": _ordering, "categorization": _categorization,
            "file-upload": _file_upload, "formula": _formula, "hot-spot": _hot_spot}.get(t)
    if more is not None:
        return more(b, answers)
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
    if item.get("type") == "rich-fill-blank" and item.get("stem_html"):
        stem = _blank_stem(item, answers)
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
