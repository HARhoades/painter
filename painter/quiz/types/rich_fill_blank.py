"""Fill in the blank: one or more blanks in the question text. Each blank is a
typed answer (open entry), a dropdown, or a word bank blank (students drag a
word from the question's word bank). Canvas slug: rich-fill-blank.

The author writes the blanks into the question text as [[red]]. The text
between the brackets is what Canvas calls blank_text (what teachers see in
the build view). Blank n of body["blanks"] belongs to the n-th marker.

body = {"blanks": [...], "word_bank": [{"id", "text"}], "reuse_word_bank": bool}
  open:     {"id", "kind": "open", "match": exact|close|contains|regex, "answers": [...],
             "ignore_case": bool, "edit_distance": int}       (the last two: close only)
  dropdown: {"id", "kind": "dropdown", "choices": [{"id", "text", "correct"}], "shuffle"}
  wordbank: {"id", "kind": "wordbank", "answer": <word bank id>, "shuffle"}
The word bank is shared by all word bank blanks; words no blank uses are the
wrong answers students also see.

To Canvas, the stem is sent twice:
- scoring_data.working_item_body: blanks wrapped in backticks, as documented
  ("`Roses` are `red`").
- item_body: each marker replaced by blank_span(). The API appendix doesn't show
  item_body for this type, so blank_span() is Painter's best reading of what
  Canvas stores. Push one item to a sandbox course and compare before relying
  on it; if Canvas differs, only blank_span() and STEM_SPAN change.
"""
from __future__ import annotations

import re

from painter.quiz.fields import Field
from painter.quiz.types._shared import Encoded, as_bool, new_id, sorted_by_position

SLUG = "rich-fill-blank"
LABEL = "Fill in the blank"
DESCRIPTION = "Students fill in missing words: typed, from a dropdown, or from a word bank."
USES_STEM = True            # encode/check also get the question text

MARKER = re.compile(r"\[\[(.*?)\]\]")
WORKING = re.compile(r"`([^`]*)`")
STEM_SPAN = re.compile(r'<span id="blank_([^"]+)"></span>')

# Open-entry matching: Painter's name -> Canvas scoring_algorithm.
MATCH = {"exact": "TextInChoices", "close": "TextCloseEnough",
         "contains": "TextContainsAnswer", "regex": "TextRegex"}
CANVAS_MATCH = {v: k for k, v in MATCH.items()}
KINDS = {"open": "openEntry", "dropdown": "dropdown", "wordbank": "wordbank"}
CANVAS_KINDS = {v: k for k, v in KINDS.items()}
ALGORITHMS = {"open": set(MATCH.values()) | {"TextEquivalence"},
              "dropdown": {"Equivalence"}, "wordbank": {"TextEquivalence"}}

FIELDS = (
    Field("blanks", "blank_list", "Blanks",
          "Put [[ ]] around each missing word in the question text, for example "
          "\"Roses are [[red]]\". Each one becomes a blank here: a typed answer, a "
          "dropdown, or a word from the word bank.", required=True),
)


# ---- the question text -------------------------------------------------------
def markers(stem_html: str) -> list[str]:
    """The text inside each [[ ]] in the stem, in order (HTML as written)."""
    return MARKER.findall(stem_html or "")


def plain(html: str) -> str:
    from painter.qti.builder import strip_html
    return strip_html(html)


def blank_span(blank_id: str) -> str:
    return f'<span id="blank_{blank_id}"></span>'


def _sub_markers(stem_html: str, blanks: list, make) -> str:
    """The stem with marker n replaced by make(blank n, marker text)."""
    it = iter(blanks)

    def one(m):
        b = next(it, None)
        return make(b, m.group(1)) if b is not None else m.group(0)
    return MARKER.sub(one, stem_html or "")


# ---- the word bank -------------------------------------------------------------
def bank_word(bank: list, word_id) -> dict | None:
    return next((w for w in bank or [] if w.get("id") == word_id), None)


def bank_entry_for(bank: list, text: str, taken=()) -> dict:
    """The word bank entry for text: an existing one not in taken, else a new one
    (added to the bank)."""
    hit = next((w for w in bank if (w.get("text") or "") == text and w.get("id") not in taken),
               None)
    if hit is None:
        hit = {"id": new_id(), "text": text}
        bank.append(hit)
    return hit


# ---- new cards and syncing with the stem ---------------------------------------
def new_blank(kind: str, text: str = "", bank: list | None = None, taken=()) -> dict:
    """A blank prefilled from its marker's text. A word bank blank's answer is
    the bank's entry for text not in taken (added to bank if missing)."""
    if kind == "dropdown":
        return {"id": new_id(), "kind": "dropdown", "shuffle": True,
                "choices": [{"id": new_id(), "text": text, "correct": True},
                            {"id": new_id(), "text": "", "correct": False}]}
    if kind == "wordbank":
        word = bank_entry_for(bank if bank is not None else [], text, taken)
        return {"id": new_id(), "kind": "wordbank", "answer": word["id"], "shuffle": True}
    return {"id": new_id(), "kind": "open", "match": "exact",
            "answers": [text] if text else [], "ignore_case": True, "edit_distance": 1}


def default_body() -> dict:
    return {"blanks": [], "word_bank": [], "reuse_word_bank": False}


def blank_key(b: dict, bank: list | None = None) -> str:
    """The answer a blank stands for: its first accepted answer, its correct
    choice, or its word."""
    if b.get("kind") == "dropdown":
        return next((c.get("text") or "" for c in b.get("choices") or [] if c.get("correct")), "")
    if b.get("kind") == "wordbank":
        return (bank_word(bank, b.get("answer")) or {}).get("text") or ""
    return next(iter(b.get("answers") or []), "")


def sync_blanks(stem_html: str, blanks: list, bank: list | None = None) -> list:
    """The blanks matched to the stem's markers, for after the stem was edited.

    A marker keeps the blank whose answer is its text; the rest keep the
    remaining blanks in order (so editing a marker's text keeps its settings);
    new markers get new typed-answer blanks, and blanks with no marker are
    dropped (a dropped word bank blank's word stays in the bank)."""
    texts = [plain(t) for t in markers(stem_html)]
    free = list(blanks)
    out: list = [None] * len(texts)
    for n, t in enumerate(texts):
        hit = next((b for b in free if blank_key(b, bank) == t), None)
        if hit is not None:
            out[n] = hit
            free.remove(hit)
    for n, t in enumerate(texts):
        if out[n] is None:
            out[n] = free.pop(0) if free else new_blank("open", t)
    return out


# ---- checks ---------------------------------------------------------------------
def _check_stem(stem_html: str, blanks: list, problems) -> list[str]:
    found = markers(stem_html)
    if "`" in MARKER.sub("", plain(stem_html) if stem_html else ""):
        problems("stem_html", "Canvas uses ` to mark blanks; take it out of the question text")
    if not found:
        problems("blanks", "the question has no blanks yet: put [[ ]] around each missing word")
    elif len(found) != len(blanks):
        problems("blanks", f"the question text has {len(found)} blank(s) but "
                 f"{len(blanks)} are set up")
    for n, t in enumerate(found, start=1):
        if "<" in t or ">" in t:
            problems("stem_html", f"blank {n} has formatting inside [[ ]]; take it out")
        elif not plain(t):
            problems("stem_html", f"blank {n} is empty: write its answer inside [[ ]]")
        elif "`" in t:
            problems("stem_html", f"blank {n} contains `, which Canvas can't store")
    return [plain(t) for t in found]


def _check_open(n: int, b: dict, problems) -> None:
    answers = [a for a in b.get("answers") or [] if str(a).strip()]
    if b.get("match") not in MATCH:
        problems("blanks", f"blank {n}: choose exact, close enough, contains or pattern")
    if not answers:
        problems("blanks", f"blank {n} needs an accepted answer")
    elif b.get("match") != "exact" and len(answers) > 1:
        problems("blanks", f"blank {n}: only the first answer is used unless the "
                 "match is exact", blocking=False)
    if b.get("match") == "close":
        d = b.get("edit_distance")
        if not str(d).isdigit() or not 0 <= int(d) <= 10:
            problems("blanks", f"blank {n}: letters allowed off is a whole number, 0 to 10")
    if b.get("match") == "regex" and answers:
        try:
            re.compile(answers[0])
        except re.error:
            problems("blanks", f"blank {n}: the pattern doesn't look valid; check it "
                     "in Canvas's preview", blocking=False)


def _check_dropdown(n: int, b: dict, problems) -> None:
    choices = b.get("choices") or []
    if len(choices) < 2:
        problems("blanks", f"blank {n}: a dropdown needs at least 2 choices")
    if any(not str(c.get("text") or "").strip() for c in choices):
        problems("blanks", f"blank {n}: a dropdown choice is empty")
    words = [str(c.get("text") or "").strip().casefold() for c in choices]
    if len(set(words)) != len(words):
        problems("blanks", f"blank {n}: two dropdown choices are the same")
    if sum(1 for c in choices if c.get("correct")) != 1:
        problems("blanks", f"blank {n}: mark exactly one correct choice")


def _check_word_bank(body: dict, problems) -> None:
    bank = body.get("word_bank") or []
    users = [b for b in body.get("blanks") or [] if b.get("kind") == "wordbank"]
    for n, b in enumerate(body.get("blanks") or [], start=1):
        if b.get("kind") == "wordbank" and bank_word(bank, b.get("answer")) is None:
            problems("blanks", f"blank {n}: choose its answer from the word bank")
    texts = [str(w.get("text") or "").strip() for w in bank]
    if any(not t for t in texts):
        problems("blanks", "a word in the word bank is empty")
    if len({t.casefold() for t in texts}) != len(texts):
        problems("blanks", "the word bank has the same word twice")
    answers = [b.get("answer") for b in users]
    if not body.get("reuse_word_bank") and len(set(answers)) != len(answers):
        problems("blanks", "two blanks use the same word; allow words to be used "
                 "more than once, or add the word again")
    if users and len(bank) <= len(set(answers)):
        problems("blanks", "every word in the bank is an answer; add a wrong word or two "
                 "so the last blank isn't a giveaway", blocking=False)
    if bank and not users:
        problems("blanks", "no blank uses the word bank; it won't be shown",
                 blocking=False)


def _check_marker_text(n: int, b: dict, text: str | None, bank: list, problems) -> None:
    if text is None or b.get("kind") not in ("dropdown", "wordbank"):
        return
    key = blank_key(b, bank).strip()
    if key and key != text:
        problems("blanks", f"blank {n}: the question text shows [[{text}]] but the "
                 f"answer is \"{key}\"", blocking=False)


def check(body: dict, points, problems, stem_html: str = "") -> None:
    blanks = body.get("blanks") or []
    bank = body.get("word_bank") or []
    texts = _check_stem(stem_html, blanks, problems)
    for n, b in enumerate(blanks, start=1):
        b = b if isinstance(b, dict) else {}
        if b.get("kind") == "open":
            _check_open(n, b, problems)
        elif b.get("kind") == "dropdown":
            _check_dropdown(n, b, problems)
        elif b.get("kind") != "wordbank":
            problems("blanks", f"blank {n}: a typed answer, a dropdown or a word bank blank")
        _check_marker_text(n, b, texts[n - 1] if n <= len(texts) else None, bank, problems)
    _check_word_bank(body, problems)


# ---- to Canvas --------------------------------------------------------------------
def _blank_to_canvas(b: dict) -> dict:
    extra = (b.get("canvas_extra") or {}).get("blank") or {}
    out = {**extra, "id": b["id"], "answer_type": KINDS.get(b.get("kind"), "openEntry")}
    if b.get("kind") == "dropdown":
        out["choices"] = [{"id": c["id"], "position": n, "item_body": c.get("text") or ""}
                          for n, c in enumerate(b.get("choices") or [], start=1)]
    elif b.get("kind") == "wordbank":
        out["choices"] = None
    return out


def _open_scoring(b: dict, text: str) -> tuple[str, dict]:
    answers = [str(a) for a in b.get("answers") or []]
    match = b.get("match")
    hint = (b.get("canvas_extra") or {}).get("algorithm")
    if match == "exact" and hint == "TextEquivalence" and len(answers) == 1:
        return "TextEquivalence", {"value": answers[0], "blank_text": text}
    if match == "exact":
        return "TextInChoices", {"value": answers, "blank_text": text}
    inner = {"value": answers[0] if answers else "", "blank_text": text}
    if match == "close":
        inner.update(ignore_case=bool(b.get("ignore_case")),
                     edit_distance=b.get("edit_distance"))
    return MATCH.get(match, "TextInChoices"), inner


def _scoring_entry(b: dict, text: str, bank: list) -> dict:
    extra = b.get("canvas_extra") or {}
    if b.get("kind") == "dropdown":
        correct = next((c for c in b.get("choices") or [] if c.get("correct")), {})
        algo, inner = "Equivalence", {"value": correct.get("id"), "blank_text": text}
    elif b.get("kind") == "wordbank":
        word = bank_word(bank, b.get("answer")) or {}
        algo, inner = "TextEquivalence", {"value": word.get("text") or "",
                                          "choice_id": b.get("answer"), "blank_text": text}
    else:
        algo, inner = _open_scoring(b, text)
    return {**(extra.get("entry") or {}), "id": b["id"],
            "scoring_data": {**(extra.get("scoring") or {}), **inner},
            "scoring_algorithm": algo}


def _shuffle(blanks: list) -> dict:
    kids = {str(n): {"children": {"choices": {"shuffled": bool(b.get("shuffle"))}}}
            if b.get("kind") in ("dropdown", "wordbank") else {"children": None}
            for n, b in enumerate(blanks)}
    return {"blanks": {"children": kids}}


def _bank_to_canvas(bank: list) -> list:
    return [{**(w.get("canvas_extra") or {}), "id": w["id"], "item_body": w.get("text") or ""}
            for w in bank]


def encode(body: dict, stem_html: str = "") -> Encoded:
    blanks = body.get("blanks") or []
    bank = body.get("word_bank") or []
    texts = [plain(t) for t in markers(stem_html)]
    texts += [""] * (len(blanks) - len(texts))
    return Encoded(
        interaction_data={"blanks": [_blank_to_canvas(b) for b in blanks],
                          "word_bank_choices": _bank_to_canvas(bank),
                          "reuse_word_bank_choices": bool(body.get("reuse_word_bank"))},
        properties={"shuffle_rules": _shuffle(blanks)},
        scoring_data={"value": [_scoring_entry(b, t, bank) for b, t in zip(blanks, texts)],
                      "working_item_body": _sub_markers(stem_html, blanks,
                                                        lambda b, t: f"`{t}`")},
        scoring_algorithm="MultipleMethods",
        item_body=_sub_markers(stem_html, blanks, lambda b, t: blank_span(b["id"])))


# ---- from Canvas -------------------------------------------------------------------
def _scorings(entry: dict) -> dict:
    rows = (entry.get("scoring_data") or {}).get("value") or []
    return {r.get("id"): r for r in rows if isinstance(r, dict)}


def editable_entry(entry: dict) -> bool:
    """False when Painter can't edit this item without losing something
    (an algorithm it doesn't model, a word bank answer it can't find, blanks it
    can't line up with the text)."""
    data = entry.get("interaction_data") or {}
    blanks = data.get("blanks")
    if not isinstance(blanks, list) or not blanks:
        return False
    bank_ids = {w.get("id") for w in data.get("word_bank_choices") or [] if isinstance(w, dict)}
    scores = _scorings(entry)
    for b in blanks:
        kind = CANVAS_KINDS.get((b or {}).get("answer_type"))
        row = scores.get(b.get("id")) or {}
        if row.get("scoring_algorithm") not in ALGORITHMS.get(kind, set()):
            return False
        if kind == "wordbank" and (row.get("scoring_data") or {}).get("choice_id") not in bank_ids:
            return False
    working = (entry.get("scoring_data") or {}).get("working_item_body")
    return working is None or len(WORKING.findall(working)) == len(blanks)


def stem_from_canvas(entry: dict) -> str:
    """The question text with [[ ]] markers, from working_item_body if there
    is one, else from item_body's blank spans."""
    working = (entry.get("scoring_data") or {}).get("working_item_body")
    if working is not None:
        return WORKING.sub(lambda m: f"[[{m.group(1)}]]", working)
    scores = _scorings(entry)
    return STEM_SPAN.sub(lambda m: "[[{}]]".format(
        ((scores.get(m.group(1)) or {}).get("scoring_data") or {}).get("blank_text") or ""),
        entry.get("item_body") or "")


def _leftovers(d: dict, known: set) -> dict:
    return {k: v for k, v in (d or {}).items() if k not in known}


def _open_from_canvas(row: dict) -> tuple[dict, set]:
    inner = row.get("scoring_data") or {}
    algo = row.get("scoring_algorithm")
    value = inner.get("value")
    out = {"kind": "open", "match": CANVAS_MATCH.get(algo, "exact"),
           "answers": [str(v) for v in value] if isinstance(value, list)
           else ([] if value in (None, "") else [str(value)]),
           "ignore_case": as_bool(inner.get("ignore_case"), True),
           "edit_distance": inner.get("edit_distance", 1)}
    known = {"value", "blank_text"} | ({"ignore_case", "edit_distance"}
                                       if algo == "TextCloseEnough" else set())
    return out, known


def _kind_from_canvas(b: dict, row: dict, shuffled: bool) -> tuple[dict, set]:
    inner = row.get("scoring_data") or {}
    if b.get("answer_type") == "dropdown":
        return {"kind": "dropdown", "shuffle": shuffled,
                "choices": [{"id": c.get("id"), "text": c.get("item_body") or "",
                             "correct": c.get("id") == inner.get("value")}
                            for c in sorted_by_position(b.get("choices"))]}, \
            {"value", "blank_text"}
    if b.get("answer_type") == "wordbank":
        return {"kind": "wordbank", "answer": inner.get("choice_id"), "shuffle": shuffled}, \
            {"value", "blank_text", "choice_id"}
    return _open_from_canvas(row)


def _blank_from_canvas(b: dict, row: dict, shuffled: bool) -> dict:
    out, known = _kind_from_canvas(b, row, shuffled)
    extra = {"blank": _leftovers(b, {"id", "answer_type", "choices"}),
             "entry": _leftovers(row, {"id", "scoring_data", "scoring_algorithm"}),
             "scoring": _leftovers(row.get("scoring_data") or {}, known)}
    if out["kind"] == "open" and row.get("scoring_algorithm") == "TextEquivalence":
        extra["algorithm"] = "TextEquivalence"
    out = {"id": b.get("id"), **out}
    extras = {k: v for k, v in extra.items() if v}
    if extras:
        out["canvas_extra"] = extras
    return out


def _bank_from_canvas(rows) -> list:
    out = []
    for w in rows or []:
        if not isinstance(w, dict):
            continue
        word = {"id": w.get("id"), "text": w.get("item_body") or ""}
        extra = _leftovers(w, {"id", "item_body"})
        if extra:
            word["canvas_extra"] = extra
        out.append(word)
    return out


def decode(entry: dict) -> dict:
    data = entry.get("interaction_data") or {}
    rules = ((entry.get("properties") or {}).get("shuffle_rules") or {}).get("blanks") or {}
    kids = rules.get("children") or {}
    scores = _scorings(entry)
    blanks = []
    for n, b in enumerate(data.get("blanks") or []):
        kid = (kids.get(str(n)) or {}).get("children") or {}
        shuffled = as_bool((kid.get("choices") or {}).get("shuffled"))
        blanks.append(_blank_from_canvas(b, scores.get(b.get("id")) or {}, shuffled))
    return {"blanks": blanks, "word_bank": _bank_from_canvas(data.get("word_bank_choices")),
            "reuse_word_bank": as_bool(data.get("reuse_word_bank_choices"))}
