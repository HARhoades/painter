"""The quiz library: a folder the user chose, one sub-folder per draft.

    <library>/
      hamlet-act-3/
        quiz.json                          the draft
        media/                             images (hot spot questions)
        .canvas/<host>__<course>.json      sync binding + base snapshot (phase 10)
      _banks/                              local question banks (phase 14)

Drafts hold no student data, so the folder may be on OneDrive or in git.
A missing folder is reported (LibraryUnavailable); Painter never falls back
to another one. Files are written atomically and read back before the write
counts, with sorted keys and two-space indents so diffs stay readable.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import shutil

from painter.domain.naming import slug
from painter.errors import LibraryUnavailable, QuizFileError
from painter.quiz.document import SCHEMA, new_quiz, points_possible
from painter.quiz.types._shared import new_id
from painter.storage.atomic import atomic_write

QUIZ_FILE = "quiz.json"
BANKS_DIR = "_banks"


def dumps(doc: dict) -> str:
    return json.dumps(doc, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def quiz_file(path: Path) -> Path:
    """A draft's quiz.json, given either the file or its folder."""
    path = Path(path)
    return path if path.name == QUIZ_FILE or path.suffix == ".json" else path / QUIZ_FILE


def load_quiz(path: Path) -> dict:
    """Read a draft. QuizFileError if it isn't one (with the reason)."""
    f = quiz_file(path)
    try:
        doc = json.loads(f.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise QuizFileError(f"{f}: no such file") from None
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise QuizFileError(f"{f}: can't be read as JSON ({exc})") from None
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
        found = doc.get("schema") if isinstance(doc, dict) else type(doc).__name__
        raise QuizFileError(f"{f}: not a Painter quiz (schema {found!r}, "
                            f"expected {SCHEMA})")
    if not isinstance(doc.get("items"), list):
        raise QuizFileError(f"{f}: \"items\" should be a list")
    return doc


def save_quiz(path: Path, doc: dict) -> Path:
    """Write a draft atomically, flushed to disk, and check it reads back."""
    f = quiz_file(path)
    text = dumps(doc)
    with atomic_write(f, "w", durable=True, encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    if json.loads(f.read_text(encoding="utf-8")) != json.loads(text):
        raise QuizFileError(f"{f}: what was written doesn't read back the same")
    return f


MEDIA = "media"


def add_media(draft: Path, source: Path) -> str:
    """Copy an image into the draft's media folder; returns its path relative to
    the draft folder ("media/castle.png"). A different file with the same name
    gets a numbered name; the same file again is reused."""
    folder = quiz_file(Path(draft)).parent / MEDIA
    folder.mkdir(exist_ok=True)
    data = Path(source).read_bytes()
    stem, suffix, n = Path(source).stem, Path(source).suffix.lower(), 1
    target = folder / f"{stem}{suffix}"
    while target.exists() and target.read_bytes() != data:
        n += 1
        target = folder / f"{stem}-{n}{suffix}"
    if not target.exists():
        with atomic_write(target, "wb") as fh:
            fh.write(data)
    return f"{MEDIA}/{target.name}"


@dataclass(frozen=True)
class DraftSummary:
    """One row of the library list."""
    folder: Path
    title: str
    items: int
    points: float
    problem: str = ""              # why it couldn't be read, if it couldn't


class QuizLibrary:
    def __init__(self, root):
        if not root:
            raise LibraryUnavailable("No quiz library folder is set. Choose one in "
                                     "Settings › Quizzes, or pass --library.")
        self.root = Path(root)

    def check(self) -> "QuizLibrary":
        if not self.root.is_dir():
            raise LibraryUnavailable(f"The quiz library folder {self.root} isn't there. "
                                     "If it's on a removable drive or OneDrive, make it "
                                     "available, or choose the folder again.")
        return self

    def drafts(self) -> list[DraftSummary]:
        """Every draft folder, by title; unreadable ones are listed with why."""
        out = []
        for folder in sorted(p for p in self.check().root.iterdir() if p.is_dir()):
            if folder.name.startswith((".", "_")) or not (folder / QUIZ_FILE).exists():
                continue
            try:
                doc = load_quiz(folder)
            except QuizFileError as exc:
                out.append(DraftSummary(folder, folder.name, 0, 0, str(exc)))
                continue
            out.append(DraftSummary(folder, doc.get("title") or folder.name,
                                    len(doc["items"]), points_possible(doc)))
        return sorted(out, key=lambda d: (d.title.casefold(), d.folder.name))

    def new_folder(self, title: str) -> Path:
        """A folder name from the title that no draft uses yet."""
        base = slug(title, 50).lower()
        taken = {p.name.casefold() for p in self.check().root.iterdir()}
        name, n = base, 2
        while name.casefold() in taken or name.startswith(("_", ".")):
            name, n = f"{base}-{n}", n + 1
        return self.root / name

    def create(self, title: str, doc: dict | None = None) -> Path:
        """A new draft (blank, or the given document) in its own folder."""
        doc = doc if doc is not None else new_quiz(title)
        folder = self.new_folder(title)
        folder.mkdir()
        save_quiz(folder, doc)
        return folder

    def delete(self, folder: Path) -> None:
        """Remove a draft's folder for good: quiz.json, its images and its Canvas
        records. Only a draft folder directly in this library is removed."""
        folder = Path(folder).resolve()
        if folder.parent != self.check().root.resolve() or not (folder / QUIZ_FILE).is_file() \
                or folder.name.startswith(("_", ".")):
            raise QuizFileError(f"{folder} isn't a draft in the library {self.root}; "
                                "nothing was deleted.")
        shutil.rmtree(folder)

    def duplicate(self, source: Path, title: str) -> Path:
        """A whole copy of a draft under a new title: every question, setting and
        image, with a new quiz id. Its Canvas records (.canvas/) are not copied,
        so the copy is a new quiz wherever it is pushed, never an update of the
        original's."""
        doc = load_quiz(source)
        doc["id"] = new_id()
        doc["title"] = title
        folder = self.new_folder(title)
        folder.mkdir()
        media = quiz_file(Path(source)).parent / MEDIA
        try:
            if media.is_dir():
                shutil.copytree(media, folder / MEDIA)
            save_quiz(folder, doc)
        except OSError:
            shutil.rmtree(folder, ignore_errors=True)     # no half-made copy left behind
            raise
        return folder
