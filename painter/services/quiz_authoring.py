"""Drafts in the quiz library: make, check, read (plan phase 9). No Canvas here."""
from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path

from painter.errors import InvalidInput, LibraryUnavailable, QuizFileError
from painter.quiz.document import new_quiz, quiz_from_canvas
from painter.quiz.fields import Problem
from painter.quiz.validate import check_quiz
from painter.storage.quizbind import host_of, unfinished
from painter.storage.quizlib import QuizLibrary, load_quiz, quiz_file


def draft_from_export(path: Path, title: str | None = None) -> dict:
    """A draft from a `painter quiz export` file (<Quiz>_new-quiz.json).

    The export holds the quiz and its items exactly as Canvas returned them,
    so this works offline, for quizzes exported in earlier terms too."""
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise InvalidInput(f"{path}: can't be read as JSON ({exc})") from None
    if not isinstance(data, dict) or not isinstance(data.get("quiz"), dict) \
            or not isinstance(data.get("items"), list):
        raise InvalidInput(f"{path}: not a New Quiz export (expected \"quiz\" and "
                           "\"items\", as `painter quiz export` writes)")
    doc = quiz_from_canvas(data["quiz"], data["items"])
    if title:
        doc["title"] = title
    elif not doc["title"]:
        doc["title"] = data.get("assignment_name") or path.stem
    return doc


def create_draft(library, title: str | None = None,
                 from_export: Path | None = None) -> Path:
    """A new draft folder in the library: blank, or from an export file."""
    if from_export is None and not (title or "").strip():
        raise InvalidInput("Give the new quiz a title.")
    doc = draft_from_export(from_export, title) if from_export else new_quiz(title.strip())
    return QuizLibrary(library).check().create(doc["title"], doc)


def duplicate_draft(library, source: Path, title: str) -> Path:
    """A whole copy of a draft, under the title the user gave (see
    QuizLibrary.duplicate: images too, Canvas records not)."""
    title = (title or "").strip()
    if not title:
        raise InvalidInput("Give the copy a title.")
    return QuizLibrary(library).check().duplicate(Path(source), title)


def pushed_to(draft: Path) -> list[str]:
    """The courses a draft has a Canvas record for ("host, course 12290")."""
    folder = quiz_file(Path(draft)).parent / ".canvas"
    if not folder.is_dir():
        return []
    out = []
    for p in sorted(folder.glob("*.json")):
        host, _, course = p.stem.rpartition("__")
        out.append(f"{host}, course {course}" if host else p.stem)
    return out


@dataclass
class UnfinishedPush:
    draft: Path
    title: str
    course_id: int


def unfinished_pushes(library, base_url: str) -> list[UnfinishedPush]:
    """Drafts whose last push to this Canvas was interrupted (none if the library
    isn't there: its own screen says that)."""
    try:
        drafts = QuizLibrary(library).drafts()
    except (LibraryUnavailable, OSError):
        return []
    return [UnfinishedPush(d.folder, d.title, course) for d in drafts if not d.problem
            for host, course in unfinished(d.folder) if host == host_of(base_url)]


def delete_draft(library, draft: Path) -> None:
    """Delete a draft for good (QuizLibrary.delete). Nothing in Canvas changes."""
    QuizLibrary(library).delete(Path(draft))


@dataclass
class DraftCheck:
    path: Path
    doc: dict | None = None
    error: str = ""                                   # the file couldn't be read
    problems: list[Problem] = field(default_factory=list)

    @property
    def blocking(self) -> list[Problem]:
        return [p for p in self.problems if p.blocking]


def media_checker(draft: Path):
    """media_exists(src) for a draft: is src in its folder (media/...)?"""
    folder = quiz_file(Path(draft)).parent
    return lambda src: (folder / src).is_file()


def check_drafts(paths) -> list[DraftCheck]:
    """Read and check each draft (a folder or its quiz.json)."""
    out = []
    for path in paths:
        try:
            doc = load_quiz(Path(path))
        except QuizFileError as exc:
            out.append(DraftCheck(Path(path), error=str(exc)))
            continue
        out.append(DraftCheck(Path(path), doc,
                              problems=check_quiz(doc, media_checker(Path(path)))))
    return out
