"""Rubric grading G6: what grading keeps on disk, for Settings › Saved grading.

Working sessions (_sessions/) are grading in progress; grading records
(_records/, with one copy of each rubric version in _records/_rubrics/) are
kept after each clean post and are enough to rebuild a session. Both sit in
the git-ignored grades folder. This lists them and deletes them on request:
- sessions already posted (a record for the same assignment and section was
  posted at or after the session's last change), or all sessions;
- records posted before a date, or all records (rubric copies no record uses
  any more go with them).
No Qt; never the cache.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from painter.errors import GradingDataError
import painter.storage.grading_store as store


@dataclass
class FolderUse:
    path: Path
    files: int = 0
    bytes: int = 0


@dataclass
class SavedSession:
    path: Path
    assignment: str
    section: str
    course: str
    updated: str
    posted: bool                     # a record covers everything in it


@dataclass
class SavedGrading:
    root: Path
    sessions: FolderUse
    records: FolderUse               # record files only
    rubrics: FolderUse               # the rubric copies records point to
    saved: list[SavedSession] = field(default_factory=list)
    oldest_record: str = ""          # posted_at of the oldest record
    warnings: list[str] = field(default_factory=list)

    @property
    def posted_sessions(self) -> list[SavedSession]:
        return [x for x in self.saved if x.posted]


def _use(folder: Path) -> FolderUse:
    files = [p for p in folder.glob("*.json") if p.is_file()] if folder.is_dir() else []
    return FolderUse(folder, len(files), sum(p.stat().st_size for p in files))


def saved_grading(root: Path) -> SavedGrading:
    root = Path(root)
    records, warnings = store.read_records(root)
    posted = {}
    for r in records:
        key = (str((r.get("assignment") or {}).get("id")), str((r.get("section") or {}).get("id")))
        posted[key] = max(posted.get(key, ""), str(r.get("posted_at") or ""))
    out = SavedGrading(root, _use(store.sessions_dir(root)), _use(store.records_dir(root)),
                       _use(store.records_dir(root) / store.RUBRICS),
                       oldest_record=min((str(r.get("posted_at") or "") for r in records),
                                         default=""),
                       warnings=list(warnings))
    for path in sorted(store.sessions_dir(root).glob("*.json")) if out.sessions.files else []:
        try:
            data = store.read_json(path, store.SESSION_SCHEMA)
        except GradingDataError as exc:
            out.warnings.append(f"{exc}; skipped")
            continue
        a, sec = data.get("assignment") or {}, data.get("section") or {}
        updated = str(data.get("updated") or "")
        last_post = posted.get((str(a.get("id")), str(sec.get("id"))), "")
        out.saved.append(SavedSession(path, a.get("title") or str(a.get("id")),
                                      sec.get("title") or "", (data.get("course") or {})
                                      .get("name") or "", updated,
                                      bool(last_post and updated and last_post >= updated)))
    return out


def delete_sessions(root: Path, posted_only: bool = True) -> int:
    """Delete working sessions: those already posted, or all. Returns how many."""
    gone = 0
    for x in saved_grading(root).saved:
        if x.posted or not posted_only:
            x.path.unlink(missing_ok=True)
            gone += 1
    return gone


def delete_records_older_than(root: Path, days: int | None,
                              now: datetime | None = None) -> int:
    """Delete records posted more than `days` ago, or all of them (None)."""
    before = None if days is None else (now or datetime.now()) - timedelta(days=days)
    return store.delete_records(Path(root), before=before)


def size_text(n: int) -> str:
    if n < 1024:
        return f"{n} bytes"
    if n < 1024 * 1024:
        return f"{n / 1024:.0f} KB"
    return f"{n / 1024 / 1024:.1f} MB"
