"""Where a rubric is used (rubric authoring R1b), so the editor knows when it is
pinned: its id locked, Renumber and Move to category refused.

- A choice: an assignment's rubric in Grade setup (Settings.rubric_choices),
  stored as the rubric's file path and written when Start is pressed.
- A grading session (<grades root>/_sessions/) whose rubric copy has its id.
- A grading record (<grades root>/_records/) naming its id.

scan_usage() reads every session and record once; the library asks the index
about each of its rubrics. A pin held only by choices ends when the choice
moves to another rubric and no session or record uses the one replaced.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path

from painter.config import Settings
from painter.errors import GradingDataError
import painter.storage.grading_store as store


def same_file(a, b) -> bool:
    """Two paths to one file, as Windows compares them (case and separators)."""
    def norm(p):
        return os.path.normcase(os.path.abspath(str(p)))
    return bool(a) and bool(b) and norm(a) == norm(b)


@dataclass
class Usage:
    choices: list[str] = field(default_factory=list)    # assignment ids
    sessions: list[Path] = field(default_factory=list)
    records: list[Path] = field(default_factory=list)

    @property
    def in_use(self) -> bool:
        return bool(self.choices or self.sessions or self.records)

    @property
    def graded(self) -> bool:
        """Used by grading itself (a session or record), not only chosen."""
        return bool(self.sessions or self.records)

    def text(self) -> str:
        """"Chosen for 1 assignment; used by 2 grading sessions and 1 record"."""
        parts = []
        if self.choices:
            n = len(self.choices)
            parts.append(f"chosen for {n} assignment{'s' * (n != 1)}")
        used = []
        if self.sessions:
            n = len(self.sessions)
            used.append(f"{n} grading session{'s' * (n != 1)}")
        if self.records:
            n = len(self.records)
            used.append(f"{n} record{'s' * (n != 1)}")
        if used:
            parts.append("used by " + " and ".join(used))
        return "; ".join(parts).capitalize() if parts else "Not used yet"


@dataclass
class UsageIndex:
    choices: dict[str, str] = field(default_factory=dict)          # assignment -> file
    sessions: dict[str, list[Path]] = field(default_factory=dict)  # rubric id -> files
    records: dict[str, list[Path]] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def of(self, rubric_file, rubric_id: str) -> Usage:
        return Usage(sorted(a for a, f in self.choices.items() if same_file(f, rubric_file)),
                     list(self.sessions.get(rubric_id, [])) if rubric_id else [],
                     list(self.records.get(rubric_id, [])) if rubric_id else [])

    def pinned_after_choice_moves(self, rubric_file, rubric_id: str, assignment) -> bool:
        """Whether the rubric stays pinned once `assignment` chooses another one."""
        u = self.of(rubric_file, rubric_id)
        return bool(u.graded or [a for a in u.choices if a != str(assignment)])


def grades_roots(settings: Settings, *roots) -> list[Path]:
    """Where sessions and records may be: the roots given, then the grades folder
    in Settings, once each."""
    out: list[Path] = []
    for r in [*roots, settings.grades_folder]:
        if r and not any(same_file(r, o) for o in out):
            out.append(Path(r))
    return out


def scan_usage(settings: Settings, roots) -> UsageIndex:
    """Read every choice, session and record once. Files that can't be read are
    reported and skipped."""
    idx = UsageIndex(choices={str(a): str(f) for a, f in (settings.rubric_choices or {}).items()
                              if f})
    for root in roots:
        _scan_sessions(Path(root), idx)
        records, warnings = store.read_records(Path(root))
        idx.warnings += warnings
        for r in records:
            rid = str((r.get("rubric") or {}).get("id") or "")
            if rid:
                idx.records.setdefault(rid, []).append(Path(r["_path"]))
    return idx


def _scan_sessions(root: Path, idx: UsageIndex) -> None:
    folder = store.sessions_dir(root)
    for path in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            data = store.read_json(path, store.SESSION_SCHEMA)
        except GradingDataError as exc:
            idx.warnings.append(f"{exc}; skipped")
            continue
        rid = str(((data.get("rubric") or {}).get("data") or {}).get("id") or "")
        if rid:
            idx.sessions.setdefault(rid, []).append(path)


def repoint_choices(settings: Settings, old_file, new_file) -> int:
    """Choices (and the last grading) that name old_file now name new_file. Returns
    how many changed; the caller saves Settings."""
    n = 0
    for a, f in list((settings.rubric_choices or {}).items()):
        if same_file(f, old_file):
            settings.rubric_choices[a] = str(new_file)
            n += 1
    last = settings.last_grading or {}
    if same_file(last.get("rubric"), old_file):
        settings.last_grading = {**last, "rubric": str(new_file)}
        n += 1
    return n
