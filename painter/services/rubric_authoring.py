"""Writing rubrics (rubric authoring R1b): what the Rubrics screen and `painter rubric`
do with files. No Qt.

The editor holds a Painter-format document and edits it with painter.rubric.edit;
these functions open, save, copy, rename and delete rubric files in the rubric
folder, keep saved notes (_notes/) and Grade setup's choices in step, and refuse
what would break grading already done: changing the id, renumbering or moving
codes between categories once the rubric is in use (rubric_usage).
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
import re

from painter.config import Settings
from painter.errors import InvalidInput, RubricFileError
from painter.rubric.cases import CHANGED, CaseResult, run_cases
from painter.rubric.edit import add_category, add_code, new_rubric as blank, renumber
from painter.rubric.lint import lint
from painter.rubric.load import RubricCheck, load_rubric, rubric_hash
from painter.rubric.model import Problem
from painter.services.rubric_usage import Usage, UsageIndex, repoint_choices, same_file
from painter.storage.rubriclib import (
    RubricLibrary, has_gaps, move_notes, next_term_id, read_doc, renumber_notes,
    save_rubric as write_rubric,
)
from painter.storage.rubricfile import read_rubric_file

CODES, INSTRUCTOR_SCORED, EMPTY = "codes", "instructor", "empty"
SHAPES = (CODES, INSTRUCTOR_SCORED, EMPTY)


COURSE_NUMBER = re.compile(r"\b([A-Za-z]{2,4})[ _]?(\d{3}[A-Za-z]?)\b")
AY_TERM = re.compile(r"\bAY ?(\d{2})[-_ ]?([1-4])\b", re.IGNORECASE)
YEAR_TERM = re.compile(r"\b20(\d{2})[-_ ]([1-4])\b")
ID_LONGEST = 60


def course_prefix(code: str = "", name: str = "", term: str = "") -> str:
    """The start of a rubric id: the course number, academic year and semester
    only, e.g. AI105-AY27-1 from "AI105-COMPUTING-FUNDAMENTALS-2027-1-MERG".
    Each part is taken from the first of code, name and term that has it, and
    left out when none does."""
    number = next((m for m in (COURSE_NUMBER.search(t or "") for t in (code, name)) if m),
                  None)
    term_m = next(((m, kind) for t in (term, code, name) for kind, rx in
                   (("ay", AY_TERM), ("year", YEAR_TERM)) if (m := rx.search(t or ""))),
                  None)
    parts = [f"{number.group(1).upper()}{number.group(2).upper()}"] if number else []
    if term_m:
        m, _ = term_m
        parts.append(f"AY{m.group(1)}-{m.group(2)}")
    return "-".join(parts)


def suggest_id(prefix: str, title: str) -> str:
    """PREFIX-title, e.g. AI105-AY27-1-lab-4: letters, digits and '-', never longer
    than 60 (the title is cut at a word)."""
    words = re.sub(r"[^a-z0-9]+", "-", (title or "").lower()).strip("-")
    head = re.sub(r"[^A-Za-z0-9-]+", "-", prefix or "").strip("-")
    room = ID_LONGEST - len(head) - (1 if head else 0)
    if len(words) > room:
        words = words[:room]
        words = words[:words.rfind("-")] if "-" in words else words
    return "-".join(p for p in (head, words.strip("-")) if p) or "rubric"


# ---- new ------------------------------------------------------------------------------
@dataclass
class NewRubric:
    folder: Path
    title: str
    rubric_id: str = ""               # "" -> from the title
    total_points: float = 100
    shape: str = CODES                # codes | instructor | empty


def new_document(req: NewRubric) -> dict:
    """The starting document. Codes: one capped category worth the total.
    Instructor-scored: that, with an off-the-top "Administrative" category, as
    the rubrics graded by instructor-entered points have."""
    if req.shape not in SHAPES:
        raise InvalidInput(f"A new rubric starts as one of {', '.join(SHAPES)}.")
    rid = req.rubric_id.strip() or suggest_id("", req.title)
    doc = blank(rid, req.title.strip(), req.total_points).doc
    if req.shape in (CODES, INSTRUCTOR_SCORED):
        doc = add_category(doc, "Category A", req.total_points).doc
    if req.shape == INSTRUCTOR_SCORED:
        doc = add_code(doc, "A", "Category A", {"kind": "instructor"}).doc
        doc = add_category(doc, "Administrative", scoring="off_the_top").doc
        doc = add_code(doc, "B", "Late", {"kind": "instructor"}).doc
    return doc


def new_rubric(req: NewRubric) -> Path:
    if not req.title.strip():
        raise InvalidInput("A new rubric needs a title.")
    return RubricLibrary(req.folder).check().create(new_document(req))


def add_draft(folder: Path, doc: dict, prefix: str = "") -> Path:
    """A rubric written elsewhere (by a model), as a new file in the rubric folder,
    problems and all. Its id is suggested as New rubric does, and is one no rubric in
    the folder has, so it can't share another's grading sessions or notes. prefix: the
    open course's (course_prefix); otherwise it comes from the id the draft has."""
    library = RubricLibrary(folder).check()
    rid = suggest_id(prefix or course_prefix(str(doc.get("id") or "").replace("-", " ", 1)),
                     str(doc.get("title") or ""))
    taken = {r.id.casefold() for r in library.rubrics()}
    free, n = rid, 2
    while free.casefold() in taken:
        free, n = f"{rid[:ID_LONGEST - 4]}-{n}", n + 1
    return library.create({**copy.deepcopy(doc), "id": free})


def find_rubric(folder, rubric_id: str) -> Path | None:
    """The file in the rubric folder with this id."""
    if not folder or not rubric_id or not Path(folder).is_dir():
        return None
    return next((r.path for r in RubricLibrary(Path(folder)).rubrics() if r.id == rubric_id), None)


# ---- open -----------------------------------------------------------------------------
@dataclass
class OpenedRubric:
    path: Path
    doc: dict                          # Painter's format (a browser grader file converted)
    check: RubricCheck
    lint: list[Problem]
    cases: list[CaseResult]
    usage: Usage
    converted: bool                    # read from the browser grader's format
    same_id: list[Path] = field(default_factory=list)   # other files, same id, other version
    mtime: float = 0.0

    @property
    def hash(self) -> str:
        return rubric_hash(self.check.rubric)


def open_rubric(path: Path, index: UsageIndex | None = None,
                folder: Path | None = None) -> OpenedRubric:
    """A rubric file for editing: its document, checks, saved cases and usage."""
    path = Path(path)
    check = read_rubric_file(path)
    doc = read_doc(path)
    usage = index.of(path, doc["id"]) if index else Usage()
    return OpenedRubric(path, doc, check, lint(check.rubric),
                        run_cases(check.rubric, ready=check.ok), usage,
                        check.rubric.source_format == "page",
                        same_id_conflicts(folder or path.parent, path, check),
                        path.stat().st_mtime)


def same_id_conflicts(folder: Path, path: Path, check: RubricCheck) -> list[Path]:
    """Other rubric files in the folder with this id and a different version: they
    would share grading sessions and saved notes (a warning the user may override)."""
    r = check.rubric
    if not r.id or not Path(folder).is_dir():
        return []
    mine = rubric_hash(r)
    return [s.path for s in RubricLibrary(folder).rubrics()
            if s.id == r.id and not same_file(s.path, path) and s.hash != mine]


# ---- save -----------------------------------------------------------------------------
@dataclass
class SaveRequest:
    path: Path
    doc: dict
    opened_mtime: float | None = None  # the file's time when opened: refuse if it changed
    original_id: str | None = None     # the id when opened: notes follow a change
    usage: Usage = field(default_factory=Usage)
    renumbered: dict[str, str] = field(default_factory=dict)   # Renumber's plan, if used


@dataclass
class Saved:
    path: Path                         # where it was written (new for a browser grader file)
    check: RubricCheck
    cases: list[CaseResult]
    converted_from: Path | None = None # the browser grader file left as it was
    notes_moved: bool = False

    @property
    def moved(self) -> list[CaseResult]:
        """Saved test cases whose totals moved with this save."""
        return [c for c in self.cases if c.state == CHANGED]


def save_rubric(req: SaveRequest) -> Saved:
    path = Path(req.path)
    _refuse_stale(path, req.opened_mtime)
    new_id = str(req.doc.get("id") or "")
    id_changed = bool(req.original_id) and new_id != req.original_id
    if id_changed and req.usage.in_use:
        raise InvalidInput(f"The rubric's id can't change: it is in use "
                           f"({req.usage.text().lower()}). Duplicate it instead.")
    if req.renumbered and req.usage.in_use:
        raise InvalidInput("Codes can't be renumbered: the rubric is in use. Duplicate it "
                           "instead.")
    target, original = _target(path)
    write_rubric(target, req.doc)
    moved = bool(id_changed and move_notes(target, req.original_id, new_id))
    if req.renumbered:
        renumber_notes(target, new_id, req.renumbered)
    check = load_rubric(req.doc)
    return Saved(target, check, run_cases(check.rubric, ready=check.ok), original, moved)


def _refuse_stale(path: Path, opened_mtime: float | None) -> None:
    if opened_mtime is not None and path.exists() and path.stat().st_mtime != opened_mtime:
        raise RubricFileError(f"{path} was changed by another program since it was opened. "
                              "Open it again, or save your version as a copy.")


def _target(path: Path) -> tuple[Path, Path | None]:
    """Where to write: the file itself, or, for a browser grader file, a new
    .painter.json beside it (the original is never overwritten)."""
    if not path.exists() or read_rubric_file(path).rubric.source_format != "page":
        return path, None
    target, n = path.with_name(f"{path.stem}.painter.json"), 2
    while target.exists():
        target, n = path.with_name(f"{path.stem}.painter-{n}.json"), n + 1
    return target, path


def adopt_converted(settings: Settings, original: Path, converted: Path,
                    folder: Path) -> Path:
    """After a browser grader file was saved in Painter's format: choices that named
    the original name the new file, and the original goes to _deleted/."""
    repoint_choices(settings, original, converted)
    return RubricLibrary(folder).delete(original)


# ---- copies, names, deleting, gaps ----------------------------------------------------
def duplicate_rubric(path: Path, folder: Path, new_title: str, new_id: str = "",
                     today: date | None = None) -> Path:
    """A copy for another term: the id's term moved on one (AY27-1 -> AY27-2) unless
    one is given; derived_from names the source; saved notes are copied."""
    source = read_doc(path)
    rid = new_id.strip() or next_term_id(source["id"])
    return RubricLibrary(folder).check().duplicate(
        Path(path), rid, new_title.strip() or source.get("title", ""),
        (today or date.today()).isoformat())


def rename_rubric(settings: Settings, path: Path, folder: Path, new_title: str) -> Path:
    """New title and file name; choices that named the file follow it (the caller
    saves Settings). The id, and so sessions, records and notes, stay."""
    if not new_title.strip():
        raise InvalidInput("A rubric needs a title.")
    target = RubricLibrary(folder).check().rename(Path(path), new_title.strip())
    repoint_choices(settings, path, target)
    return target


def delete_rubric(path: Path, folder: Path) -> Path:
    """Move it to _deleted/ in the rubric folder. Nothing is removed; choices that
    named it are left (Grade setup asks for a rubric again)."""
    return RubricLibrary(folder).check().delete(Path(path))


def close_gaps(path: Path, usage: Usage) -> dict[str, str]:
    """Renumber a rubric no grading has used yet (Grade setup's offer before the first
    Start): codes 1, 2, 3… in each category; saved notes follow. Returns old -> new."""
    if usage.in_use:
        raise InvalidInput("Codes can't be renumbered: the rubric is in use.")
    if read_rubric_file(Path(path)).rubric.source_format == "page":
        raise InvalidInput(f"{path} is in the browser grader's format; open it in the "
                           "Rubrics screen and save it in Painter's format first.")
    doc = read_doc(path)
    if not has_gaps(doc):
        return {}
    res = renumber(doc)
    save_rubric(SaveRequest(Path(path), res.doc, renumbered=res.plan))
    return res.plan
