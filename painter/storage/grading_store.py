"""Grading sessions and grading records on disk (rubric grading G2).

Both hold grades and comments, so both live under the git-ignored grades
folder (config.default_grades_root()), never in the local cache:

    <grades root>/_sessions/<assignment>_<section>_<rubric>.json   work in progress
    <grades root>/_records/<course>_<assignment>_<section>_<posted>.json
    <grades root>/_records/_rubrics/<rubric hash>.json             each rubric once

Records hold Canvas user ids, never names. Reading and writing only; what
the files mean is services/grading_session.py and friends.
"""
from __future__ import annotations

from datetime import datetime
import hashlib
import json
from pathlib import Path

from painter.domain.naming import slug
from painter.errors import GradingDataError
from painter.storage.atomic import atomic_write

SESSIONS, RECORDS, RUBRICS = "_sessions", "_records", "_rubrics"
SESSION_SCHEMA = "painter.grading-session/1"
RECORD_SCHEMA = "painter.grading-record/1"


def sessions_dir(root: Path) -> Path:
    return Path(root) / SESSIONS


def records_dir(root: Path) -> Path:
    return Path(root) / RECORDS


def session_path(root: Path, assignment_id, section_id, rubric_id: str) -> Path:
    name = f"{assignment_id}_{section_id if section_id is not None else 'none'}_{slug(rubric_id, 60)}"
    return sessions_dir(root) / f"{name}.json"


def record_path(root: Path, course_id, assignment_id, section_id, posted_at: datetime) -> Path:
    """A new record's file; never an existing one (a second post in the same
    second gets -2, -3...)."""
    base = (f"{course_id if course_id is not None else 'course'}_{assignment_id}_"
            f"{section_id if section_id is not None else 'none'}_{posted_at:%Y%m%d-%H%M%S}")
    path, n = records_dir(root) / f"{base}.json", 1
    while path.exists():
        n += 1
        path = records_dir(root) / f"{base}-{n}.json"
    return path


def read_json(path: Path, schema: str) -> dict:
    """A session or record file; GradingDataError if it can't be read or isn't one."""
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise GradingDataError(f"{path}: no such file") from None
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise GradingDataError(f"{path}: can't be read ({exc})") from None
    if not isinstance(data, dict) or data.get("schema") != schema:
        raise GradingDataError(f"{path}: not a {schema} file")
    return data


def write_json(path: Path, data: dict, durable: bool = False) -> Path:
    text = json.dumps(data, indent=1, ensure_ascii=False) + "\n"
    with atomic_write(Path(path), "w", durable=durable, encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return Path(path)


def save_rubric_snapshot(root: Path, rubric_hash: str, data: dict) -> Path:
    """The rubric a record was graded with, once per version."""
    path = records_dir(root) / RUBRICS / f"{rubric_hash}.json"
    if not path.exists():
        write_json(path, data, durable=True)
    return path


def load_rubric_snapshot(root: Path, rubric_hash: str) -> dict | None:
    path = records_dir(root) / RUBRICS / f"{rubric_hash}.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ---- safety copies ----------------------------------------------------------------------
# A session that can't be saved where it belongs (the file is in use, the drive is
# gone) is kept in the per-user app data folder until a save works again.
def safety_copy_path(folder: Path, session: Path) -> Path:
    """One copy per session file; the hash keeps two grades folders apart."""
    where = hashlib.sha256(str(Path(session).absolute()).lower().encode("utf-8")).hexdigest()
    return Path(folder) / f"{Path(session).stem}_{where[:10]}.json"


def read_records(root: Path, course=None, assignment=None,
                 section=None) -> tuple[list[dict], list[str]]:
    """Records, newest post first, optionally for one course, assignment or
    section; and a warning for each file that couldn't be read (skipped).
    Each record gets "_path" (where it was read from)."""
    folder = records_dir(root)
    if not folder.is_dir():
        return [], []
    out, warnings = [], []
    for path in sorted(folder.glob("*.json")):
        try:
            data = read_json(path, RECORD_SCHEMA)
        except GradingDataError as exc:
            warnings.append(f"{exc}; skipped")
            continue
        if _matches(data, course, assignment, section):
            data["_path"] = str(path)
            out.append(data)
    out.sort(key=lambda d: str(d.get("posted_at") or ""), reverse=True)
    return out, warnings


def _matches(data: dict, course, assignment, section) -> bool:
    def same(want, got):
        return want is None or str(want) == str(got)
    return (same(course, (data.get("course") or {}).get("id"))
            and same(assignment, (data.get("assignment") or {}).get("id"))
            and same(section, (data.get("section") or {}).get("id")))


def delete_records(root: Path, before: datetime | None = None, course=None) -> int:
    """Delete records (and rubric snapshots no record uses any more); with
    before, only records posted before then. Returns how many records went."""
    records, _ = read_records(root, course=course)
    gone = 0
    for data in records:
        posted = str(data.get("posted_at") or "")
        if before is None or (posted and posted < before.isoformat(timespec="seconds")):
            Path(data["_path"]).unlink(missing_ok=True)
            gone += 1
    used = {(d.get("rubric") or {}).get("hash") for d in read_records(root)[0]}
    for snap in (records_dir(root) / RUBRICS).glob("*.json"):
        if snap.stem not in used:
            snap.unlink(missing_ok=True)
    return gone
