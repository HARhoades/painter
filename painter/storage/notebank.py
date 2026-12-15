"""Saved notes on disk (grading G10): one file per rubric, beside the rubric file,
in `_notes/<rubric id>.json`. Not student data: shared like the rubric itself
(OneDrive, git), and across every section and assignment graded with it.

Writes merge: the file is read again just before writing and the change is applied
to what is there, so two Painter windows (or two computers on OneDrive) lose
nothing but a simultaneous edit of the same note.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Callable

from painter.storage.atomic import atomic_write

SCHEMA = "painter.notes/1"
FOLDER = "_notes"


def notes_path(rubric_file: Path, rubric_id: str) -> Path:
    """Where a rubric's saved notes live: `_notes/` in the rubric file's own folder,
    named by the rubric's id (or the file's name when the id is empty, as in old
    browser-grader files)."""
    key = re.sub(r"[^A-Za-z0-9._-]+", "-", (rubric_id or "").strip()).strip("-.")
    return Path(rubric_file).parent / FOLDER / f"{key or Path(rubric_file).stem}.json"


def empty(rubric_id: str = "") -> dict:
    return {"schema": SCHEMA, "rubric_id": rubric_id, "codes": {}, "adjustments": []}


def read_notes(path: Path, rubric_id: str = "") -> dict:
    """The saved notes, or an empty set when there's no file or it can't be read
    (an unreadable file is never written over: see update_notes)."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return empty(rubric_id)
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        return empty(rubric_id)
    data.setdefault("codes", {})
    data.setdefault("adjustments", [])
    if not isinstance(data["codes"], dict):
        data["codes"] = {}
    if not isinstance(data["adjustments"], list):
        data["adjustments"] = []
    return data


def update_notes(path: Path, rubric_id: str, change: Callable[[dict], None]) -> dict:
    """Read the file again, apply change(data) to it, write it atomically and read
    it back. Returns what was written. A file that exists but isn't a notes file
    is left alone (OSError)."""
    path = Path(path)
    if path.exists():
        try:
            json.loads(path.read_text(encoding="utf-8-sig"))
        except ValueError:
            raise OSError(f"{path} isn't a notes file Painter can read; it was left as it is")
    data = read_notes(path, rubric_id)
    data["rubric_id"] = data.get("rubric_id") or rubric_id
    change(data)
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    with atomic_write(path, "w", durable=True, encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return read_notes(path, rubric_id)
