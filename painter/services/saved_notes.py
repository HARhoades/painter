"""Saved notes for instructor-entered codes and adjustment reasons (grading G10).

Stored by rubric and code (storage/notebank.py), not by session, so a note saved
while grading one section is offered in every other section, and in any other
assignment graded with the same rubric. Scoring and sessions don't change: a
chosen note is copied into the student's selection as if typed.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
import re

from painter.storage.notebank import notes_path, read_notes, update_notes

ADJUSTMENTS = ""          # the "code" under which adjustment reasons are kept


@dataclass(frozen=True)
class SavedNote:
    text: str
    points: str = ""      # as typed ("1.5", "-0.50"); a suggestion, optional
    uses: int = 0


class NoteBank:
    """One rubric's saved notes. Reads fresh from disk each time it's asked, so
    notes saved from another window or computer show up."""

    def __init__(self, rubric_file: Path | str, rubric_id: str):
        self.rubric_id = rubric_id
        self.path = notes_path(Path(rubric_file), rubric_id)

    # ---- reading ----
    def notes_for(self, code: str) -> list[SavedNote]:
        """Most used first, then by text."""
        data = read_notes(self.path, self.rubric_id)
        raw = data["adjustments"] if code == ADJUSTMENTS else data["codes"].get(code) or []
        notes = [SavedNote(str(n.get("text") or ""), str(n.get("points") or ""),
                           int(n.get("uses") or 0))
                 for n in raw if isinstance(n, dict) and str(n.get("text") or "").strip()]
        return sorted(notes, key=lambda n: (-n.uses, n.text.casefold()))

    def has(self, code: str, text: str) -> bool:
        return any(n.text == text.strip() for n in self.notes_for(code))

    # ---- writing (each merges with what's on disk) ----
    def _write(self, code: str, change) -> None:
        def apply(data: dict) -> None:
            if code == ADJUSTMENTS:
                data["adjustments"] = change(list(data["adjustments"]))
            else:
                data["codes"][code] = change(list(data["codes"].get(code) or []))
                if not data["codes"][code]:
                    del data["codes"][code]
        update_notes(self.path, self.rubric_id, apply)

    def save_note(self, code: str, text: str, points: str = "") -> None:
        text, points = text.strip(), str(points or "").strip()
        if not text:
            return

        def change(notes):
            for n in notes:
                if n.get("text") == text:
                    n["points"] = points
                    return notes
            return notes + [{"text": text, "points": points, "uses": 0,
                             "last_used": date.today().isoformat()}]
        self._write(code, change)

    def use_note(self, code: str, text: str) -> None:
        def change(notes):
            for n in notes:
                if n.get("text") == text:
                    n["uses"] = int(n.get("uses") or 0) + 1
                    n["last_used"] = date.today().isoformat()
            return notes
        self._write(code, change)

    def edit_note(self, code: str, old: str, text: str, points: str = "") -> None:
        text = text.strip()

        def change(notes):
            for n in notes:
                if n.get("text") == old:
                    n["text"], n["points"] = text, str(points or "").strip()
            return [n for n in notes if str(n.get("text") or "").strip()]
        self._write(code, change)

    def delete_note(self, code: str, text: str) -> None:
        self._write(code, lambda notes: [n for n in notes if n.get("text") != text])


def names_in(text: str, people: list[tuple[str, str]]) -> list[str]:
    """Which students (name, Canvas id) a note mentions, as whole words: a saved note
    is shared with every section, so it shouldn't name anyone. Parts of a name
    shorter than 3 letters are ignored (they'd match ordinary words)."""
    words = {w.casefold() for w in re.findall(r"[^\W\d_]+|\d+", text)}
    found = []
    for name, cid in people:
        parts = [p for p in re.findall(r"[^\W\d_]+", name) if len(p) >= 3]
        hit = next((p for p in parts if p.casefold() in words), None)
        if hit is None and cid and str(cid) in words:
            hit = str(cid)
        if hit is not None and hit not in found:
            found.append(hit)
    return found
