"""Reading what came back: the files in an answer, read as the category it was asked
for, and which of them later messages still need.

A rubric is read by the same reader the rubric editor uses. Points, caps and codes
are left exactly as the model wrote them, and what's wrong is said, not fixed.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field, replace
from difflib import get_close_matches
from functools import lru_cache
import json
import re

from painter.llm import conversation as cv
from painter.llm import model as m
from painter.llm.replies import Found, find_files, joined
from painter.rubric.lint import lint
from painter.rubric.load import (
    CATEGORY_KEYS, CODE_KEYS, PAGE, RUBRIC_KEYS, load_rubric, rubric_to_data,
)
from painter.rubric.model import Rubric
from painter.services.ai_categories import GRADES, NEWEST, OPEN, RUBRIC

READY, PROBLEMS, NOT_ONE = "ready", "problems", "not one"
OLDER_VERSION = "[An earlier version of the {} was here. A newer one replaces it.]"
# Only Painter writes these; a draft starts without them.
PAINTERS_OWN = {"rubric": ("derived_from", "tests"), "category": ("retired",),
                "code": ("aliases",)}
STUDENT_BLOCK = re.compile(r"^\s*\[\s*STUDENT\s*\]\s*$", re.I | re.M)
FIRST_BLOCK = re.compile(r"^\s*\[\s*(?:ASSIGNMENT|SECTION|STUDENT)\s*\]\s*$", re.I | re.M)
DEDUCTION_KEYS = {"kind", "points", "max_count", "max_points", "min", "max", "default",
                  "comment_required"}


# ---- a rubric ------------------------------------------------------------------------
@dataclass(frozen=True)
class RubricReading:
    """What Painter made of a file. doc: Painter's format, ready to save; not to be
    changed, because readings are shared."""
    state: str
    why: str = ""                      # NOT_ONE: why
    doc: dict = field(default_factory=dict)
    rubric: Rubric | None = None
    errors: tuple[str, ...] = ()       # what stops grading
    notes: tuple[str, ...] = ()        # worth a look


@lru_cache(maxsize=64)
def read_rubric(text: str) -> RubricReading:
    try:
        raw = json.loads(text)
    except RecursionError:
        return RubricReading(NOT_ONE, "This isn't valid JSON.")
    except ValueError as exc:
        return RubricReading(NOT_ONE, f"This isn't valid JSON: {exc}")
    raw, dropped = _without_painters_own(raw)
    check = load_rubric(raw)
    if check.rubric is None:
        return RubricReading(NOT_ONE, str(check.errors[0]))
    unknown = [] if check.rubric.source_format == PAGE else unknown_keys(raw)
    notes = [*unknown, *map(str, check.warnings), *map(str, lint(check.rubric)), *dropped]
    return RubricReading(PROBLEMS if check.errors else READY, "", rubric_to_data(check.rubric),
                         check.rubric, tuple(map(str, check.errors)), tuple(notes))


def _rows(raw, key: str) -> list[dict]:
    rows = raw.get(key) if isinstance(raw, dict) else None
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def _without_painters_own(raw) -> tuple[object, list[str]]:
    """The draft without the keys only Painter writes, and a line for each it had."""
    raw, gone = copy.deepcopy(raw), []

    def drop(d, kind: str, what: str) -> None:
        for key in PAINTERS_OWN[kind]:
            if isinstance(d, dict) and d.pop(key, None):
                gone.append(f"{what}\"{key}\" was left out: only Painter writes it.")
    drop(raw, "rubric", "")
    for cat in _rows(raw, "categories"):
        drop(cat, "category", f"Category {cat.get('id')}: ")
        for code in _rows(cat, "codes"):
            drop(code, "code", f"{code.get('code')}: ")
    return raw, gone


def unknown_keys(raw: dict) -> list[str]:
    """Keys Painter doesn't know, which may be ones the model misspelled."""
    out = []

    def look(d, known: set, what: str) -> None:
        for key in d if isinstance(d, dict) else ():
            if key not in known:
                near = get_close_matches(key, known, 1, 0.7)
                out.append(f"{what}\"{key}\" isn't a key Painter knows, so it does nothing."
                           + (f" Was \"{near[0]}\" meant?" if near else ""))
    look(raw, RUBRIC_KEYS, "")
    look(raw.get("deduction_rules"), {"minimum", "increment"}, "Deduction rules: ")
    for cat in _rows(raw, "categories"):
        name = f"Category {cat.get('id')}: "
        look(cat, CATEGORY_KEYS, name)
        for s in _rows(cat, "subcategories"):
            look(s, {"id", "name", "cap"}, f"{name}subcategory {s.get('id')}: ")
        for limit in _rows(cat, "limits"):
            look(limit, {"codes", "max", "note"}, f"{name}a limit: ")
        for code in _rows(cat, "codes"):
            look(code, CODE_KEYS, f"{code.get('code')}: ")
            look(code.get("deduction"), DEDUCTION_KEYS, f"{code.get('code')}: deduction: ")
    return out


def fix_message(r: RubricReading) -> str:
    """What to ask the model after Painter found problems, for the user to read and send."""
    if r.state == NOT_ONE:
        return (f"Painter can't read that as a rubric. {r.why}\n\nPlease give the whole rubric "
                "again, as one painter.rubric/1 file in a json block.")
    listed = "\n".join(f"- {e}" for e in r.errors)
    return (f"Painter checked the rubric and found these problems:\n{listed}\n\nPlease fix them "
            "and give the whole rubric again. Keep everything else as it is, with the same "
            "code numbers.")


# ---- the files in an answer -----------------------------------------------------------------
@dataclass(frozen=True)
class ReplyFile:
    """A file on a card. number: which in its answer."""
    number: int
    found: Found
    rubric: RubricReading | None = None
    joined: bool = False               # read from this answer and those it continues
    grades: bool = False               # it has students' blocks, as a grade file does

    @property
    def key(self) -> str:
        """What Answer.saved knows it by."""
        return f"{'joined' if self.joined else ''}{self.number}"

    @property
    def is_version(self) -> bool:
        """A whole file of the category's kind: a later one takes its place."""
        return self.grades or self.rubric is not None and self.rubric.state != NOT_ONE


def wanted(x: cv.Exchange) -> str:
    return x.read_as or x.category


def _read(found: list[Found], category: str) -> list[ReplyFile]:
    out = []
    for n, f in enumerate(found):
        if category == GRADES and STUDENT_BLOCK.search(f.text):
            out.append(ReplyFile(n, f if f.name else replace(f, name="grades.txt"),
                                 grades=f.closed))
            continue
        if category == RUBRIC and f.is_json and not f.name:
            f = replace(f, name="rubric.json")
        r = read_rubric(f.text) if category == RUBRIC and f.is_json and f.closed else None
        if r is not None or f.worth_a_card or (category == RUBRIC and f.is_json):
            out.append(ReplyFile(n, f, r))
    return out


def _chain(conv: cv.Conversation, x: cv.Exchange) -> tuple[str, list[tuple[str, int, int]]]:
    """(an answer with the ones it continues in front, where each is in that text: the
    exchange's id, where it starts, and how much of its own beginning was dropped)."""
    run, i = [x], conv.exchanges.index(x)
    while run[0].continues and i > 0:
        i -= 1
        run.insert(0, conv.exchanges[i])
    text, places = "", []
    for e in run:
        own = e.answer.text if e.answer else ""
        whole, skipped = joined(text, own) if text else (own, 0)
        places.append((e.id, len(text), skipped))
        text = whole
    return text, places


def whole(conv: cv.Conversation, x: cv.Exchange) -> str:
    """An answer's words, with those it continues in front."""
    return _chain(conv, x)[0]


def _found(text: str, category: str) -> list[Found]:
    """The files in a reply. A grade file may have been written without a block."""
    found = find_files(text)
    bare = FIRST_BLOCK.search(text) if category == GRADES and STUDENT_BLOCK.search(text) else None
    if bare is None or any(STUDENT_BLOCK.search(f.text) for f in found):
        return found
    return [Found(text[bare.start():].strip(), bare.start(), len(text), "grades.txt")]


def files_in(conv: cv.Conversation, x: cv.Exchange) -> list[ReplyFile]:
    """The files in an exchange's answer. If it is the rest of a cut-off answer and
    holds none that can be read by itself, the parts are read as one."""
    if x.answer is None:
        return []
    own = _read(_found(x.answer.text, wanted(x)), wanted(x))
    if not x.continues or any(f.is_version for f in own):
        return own
    text, places = _chain(conv, x)
    start = places[-1][1]
    whole = [replace(f, joined=True) for f in _read(find_files(text), wanted(x))
             if f.found.end > start]
    return whole if any(f.is_version for f in whole) else own


def as_given(doc: dict) -> str:
    """The open rubric, for the model: without its test cases and where it was copied
    from, which stay as they are whatever the model writes."""
    return json.dumps({k: v for k, v in doc.items() if k not in PAINTERS_OWN["rubric"]},
                      ensure_ascii=False, indent=1)


def given(conv: cv.Conversation, x: cv.Exchange) -> dict | None:
    """The open rubric as the model had it when it wrote this answer; None if it
    wasn't given one."""
    asked = conv.exchanges[:conv.exchanges.index(x) + 1]
    files = [f for e in asked for f in e.files if f.role == OPEN and f.text]
    try:
        check = load_rubric(json.loads(files[-1].text)) if files else None
    except (ValueError, RecursionError):
        return None
    return rubric_to_data(check.rubric) if check and check.rubric else None


def shown_text(x: cv.Exchange, files: list[ReplyFile]) -> str:
    """The answer to read, with a line in place of each file that has a card."""
    text = x.answer.text
    for f in reversed(files):
        if not f.joined:
            text = (f"{text[:f.found.start]}*[{f.found.file_name}, below]*\n"
                    f"{text[f.found.end:]}")
    return text


# ---- only the newest version goes -------------------------------------------------------------
def versions(conv: cv.Conversation) -> list[tuple[cv.Exchange, ReplyFile]]:
    """Every version of the category's file the model has written, oldest first. An
    answer with two (two suggestions, say) has two."""
    return [(x, f) for x in conv.exchanges for f in files_in(conv, x) if f.is_version]


def trim(conv: cv.Conversation) -> cv.Trim:
    """Leave earlier versions out of what is sent, if the user wants that. The newest
    goes even when its message is left out."""
    found = versions(conv)
    if not conv.newest_only or not found:
        return cv.Trim()
    newest = found[-1][0]
    said = {x.id: x.answer.text for x in conv.exchanges if x.answer}
    note = OLDER_VERSION.format(wanted(newest))
    for x, f in reversed(found):                   # from the end, so places stay right
        if x is not newest:
            _cut(conv, x, f, said, note)
    parts = tuple(m.Part(m.FILE_TEXT, f.found.text, name=f"Newest {f.found.file_name}")
                  for x, f in found if x is newest and not _goes(conv, x, f))
    older = frozenset(f.id for f in conv.files if f.role == NEWEST)
    return cv.Trim(said, older, parts)


def _goes(conv, x: cv.Exchange, f: ReplyFile) -> bool:
    """Whether every answer the file is in is sent."""
    ids = {i for i, _, _ in _chain(conv, x)[1]} if f.joined else {x.id}
    return all(e.included for e in conv.exchanges if e.id in ids)


def _cut(conv, x: cv.Exchange, f: ReplyFile, said: dict, note: str) -> None:
    """Take one version out of the answer, or answers, it is in."""
    whole, places = _chain(conv, x) if f.joined else (x.answer.text, [(x.id, 0, 0)])
    ends = [start for _, start, _ in places[1:]] + [len(whole)]
    for (xid, start, skipped), end in zip(places, ends):
        a, b = max(f.found.start, start), min(f.found.end, end)
        if a >= b:
            continue
        text = said[xid]
        first = 0 if a == start else a - start + skipped     # a reopened fence goes too
        said[xid] = f"{text[:first]}{note}\n{text[b - start + skipped:]}".rstrip("\n")


def newest_file(conv: cv.Conversation) -> cv.Attachment | None:
    """The newest version as a file, for a fresh conversation."""
    found = versions(conv)
    if not found:
        return None
    f = found[-1][1].found
    return cv.Attachment(cv.new_id(), f"Newest {f.file_name}", m.FILE_TEXT, f.text, role=NEWEST)
