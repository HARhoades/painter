"""The rubric folder (rubric authoring R1b): Settings › Rubrics › Rubric folder.

    <rubric folder>/
      si105-lab-4.json                   one file per rubric (either format)
      _notes/<rubric id>.json            saved notes (grading G10, storage/notebank.py)
      _deleted/<name>-<time>.json        deleted rubrics, kept, never listed

Rubrics hold no student data, so the folder may be on OneDrive or in git. A
missing folder is reported (LibraryUnavailable); Painter never falls back to
another one. Files are written in Painter's format (rubric_to_data's key
order, two-space indents, UTF-8, LF, a final newline), atomically, and read
back before the write counts.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path
import re
import shutil

from painter.domain.naming import slug
from painter.errors import LibraryUnavailable, RubricFileError
from painter.rubric.edit import duplicate as duplicate_doc, set_field
from painter.rubric.load import load_rubric, rubric_hash, rubric_to_data
from painter.storage.atomic import atomic_write
from painter.storage.notebank import notes_path, read_notes, update_notes
from painter.storage.rubricfile import read_rubric_file

DELETED = "_deleted"


def dumps(doc: dict) -> str:
    """A rubric document as it is saved: the document's own key order (the
    editor's documents are in rubric_to_data's), two-space indents."""
    return json.dumps(doc, indent=2, ensure_ascii=False) + "\n"


def save_rubric(path: Path, doc: dict) -> Path:
    """Write a Painter-format document atomically, flushed to disk, and check it
    reads back the same. RubricFileError if it isn't a rubric."""
    path = Path(path)
    if load_rubric(doc).rubric is None:
        raise RubricFileError(f"{path}: this isn't a rubric, so it wasn't saved")
    text = dumps(doc)
    with atomic_write(path, "w", durable=True, encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    if json.loads(path.read_text(encoding="utf-8")) != json.loads(text):
        raise RubricFileError(f"{path}: what was written doesn't read back the same")
    return path


def read_doc(path: Path) -> dict:
    """A rubric file as a Painter-format document (a browser grader file is
    converted; the file itself is untouched). RubricFileError if it isn't one."""
    return rubric_to_data(read_rubric_file(Path(path)).rubric)


@dataclass(frozen=True)
class RubricSummary:
    """One row of the library list."""
    path: Path
    id: str = ""
    title: str = ""
    points: float | None = None        # total_points as declared
    categories: int = 0
    codes: int = 0
    errors: int = 0
    warnings: int = 0
    hash: str = ""
    gaps: bool = False                 # code numbers with gaps (A1, A3): Renumber would close
    painter_format: bool = True        # False: a browser grader file
    mtime: float = 0.0
    problem: str = ""                  # why it isn't a rubric, if it isn't

    @property
    def ready(self) -> bool:
        return not self.problem and not self.errors


def summarize_file(path: Path) -> RubricSummary:
    path = Path(path)
    mtime = path.stat().st_mtime if path.exists() else 0.0
    try:
        check = read_rubric_file(path)
    except RubricFileError as exc:
        return RubricSummary(path, title=path.stem, mtime=mtime, problem=str(exc))
    r = check.rubric
    return RubricSummary(
        path, r.id, r.title or path.stem,
        None if r.total_points_c is None else r.total_points_c / 100,
        len(r.categories), len(r.codes), len(check.errors), len(check.warnings),
        rubric_hash(r), has_gaps(rubric_to_data(r)), r.source_format != "page", mtime)


def has_gaps(doc: dict) -> bool:
    """Whether any category's codes aren't numbered 1, 2, 3… in outline order."""
    return any(c["code"] != f"{cat['id']}{n}"
               for cat in doc["categories"]
               for n, c in enumerate(cat.get("codes", []), start=1))


class RubricLibrary:
    def __init__(self, root):
        if not root:
            raise LibraryUnavailable("No rubric folder is set. Choose one in Settings › "
                                     "Rubrics, or pass --folder.")
        self.root = Path(root)

    def check(self) -> "RubricLibrary":
        if not self.root.is_dir():
            raise LibraryUnavailable(f"The rubric folder {self.root} isn't there. If it's on "
                                     "a removable drive or OneDrive, make it available, or "
                                     "choose the folder again.")
        return self

    def files(self) -> list[Path]:
        """The rubric files: .json files at the top of the folder, not _notes or _deleted."""
        return sorted(p for p in self.check().root.glob("*.json")
                      if p.is_file() and not p.name.startswith(("_", ".")))

    def rubrics(self) -> list[RubricSummary]:
        """Every file, by title; files that aren't rubrics are listed with why."""
        return sorted((summarize_file(p) for p in self.files()),
                      key=lambda s: (s.title.casefold(), s.path.name))

    def path_for(self, title: str) -> Path:
        """A file name from the title that no file in the folder uses yet."""
        base = slug(title, 60).lower()
        taken = {p.name.casefold() for p in self.check().root.iterdir()}
        name, n = base, 2
        while f"{name}.json".casefold() in taken or name.startswith(("_", ".")):
            name, n = f"{base}-{n}", n + 1
        return self.root / f"{name}.json"

    def create(self, doc: dict) -> Path:
        """Save a new rubric document in its own new file (named from its title)."""
        return save_rubric(self.path_for(doc.get("title") or doc.get("id") or "rubric"), doc)

    def duplicate(self, path: Path, new_id: str, new_title: str, copied_on: str) -> Path:
        """A copy in a new file: derived_from names the source; its saved notes are
        copied to the new id (when the new id has none yet)."""
        source = read_doc(path)
        doc = duplicate_doc(source, new_id, new_title, copied_on).doc
        new = self.create(doc)
        old_notes = notes_path(Path(path), source["id"])
        new_notes = notes_path(new, new_id)
        if old_notes.exists() and not new_notes.exists() and old_notes != new_notes:
            data = read_notes(old_notes, source["id"])
            update_notes(new_notes, new_id, lambda d: d.update(
                codes=data.get("codes", {}), adjustments=data.get("adjustments", [])))
        return new

    def rename(self, path: Path, new_title: str) -> Path:
        """New title, and a file name to match; the id (and so the notes) stay."""
        path = Path(path)
        doc = set_field(read_doc(path), ("rubric",), "title", new_title).doc
        target = self.path_for(new_title)
        save_rubric(target, doc)
        path.unlink()
        return target

    def delete(self, path: Path, now: datetime | None = None) -> Path:
        """Move the file to _deleted/ with the time in its name; nothing is removed.
        Its saved notes stay where they are."""
        path = Path(path)
        stamp = (now or datetime.now()).strftime("%Y%m%d-%H%M%S")
        target = self.root / DELETED / f"{path.stem}-{stamp}{path.suffix}"
        n = 2
        while target.exists():
            target = self.root / DELETED / f"{path.stem}-{stamp}-{n}{path.suffix}"
            n += 1
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(path), str(target))
        return target


# ---- saved notes kept in step with the rubric ---------------------------------------------
def move_notes(rubric_file: Path, old_id: str, new_id: str) -> Path | None:
    """The rubric's id changed: its saved notes follow (unless the new id has some)."""
    old, new = notes_path(rubric_file, old_id), notes_path(rubric_file, new_id)
    if old == new or not old.exists() or new.exists():
        return None
    data = read_notes(old, old_id)
    update_notes(new, new_id, lambda d: d.update(codes=data.get("codes", {}),
                                                 adjustments=data.get("adjustments", [])))
    old.unlink()
    return new


def renumber_notes(rubric_file: Path, rubric_id: str, plan: dict[str, str]) -> bool:
    """Codes were renumbered (old -> new): saved notes follow their codes."""
    path = notes_path(rubric_file, rubric_id)
    if not plan or not path.exists():
        return False

    def change(data: dict) -> None:
        codes = data.get("codes", {})
        data["codes"] = {plan.get(k, k): v for k, v in codes.items()}
    update_notes(path, rubric_id, change)
    return True


ID_TERM = re.compile(r"AY(\d{2})-(\d)")


def next_term_id(rubric_id: str) -> str:
    """The id with its term moved on one semester (AY27-1 -> AY27-2 -> AY28-1), for
    Duplicate's suggestion; an id with no term gets "-copy"."""
    m = ID_TERM.search(rubric_id or "")
    if not m:
        return f"{rubric_id}-copy" if rubric_id else "rubric-copy"
    year, term = int(m.group(1)), int(m.group(2))
    year, term = (year, 2) if term == 1 else (year + 1, 1)
    return rubric_id[:m.start()] + f"AY{year:02d}-{term}" + rubric_id[m.end():]
