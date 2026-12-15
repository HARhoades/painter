"""Grading records: what was posted, kept after the session is deleted
(rubric grading G2).

A record is written after every clean post of a grade file graded in a
session, whether or not the session is then deleted; a repost writes a new
one, and the latest is current. It holds, per student posted, the Canvas
user id (no name), their codes split into shared and individual, the
adjustments, the notes, the total and each category's score, review flags,
when they were marked done and the time spent. The rubric is stored once
per version beside the records. With it, a session can be rebuilt exactly
(services/grading_rebuild.py), and later analytics can read every grade.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import hashlib
from pathlib import Path

from painter.errors import InvalidInput

from painter.rubric import ENGINE_VERSION, fmt_grade, rubric_to_data
from painter.services.grade_edits import normalize_comments
from painter.services.grade_files import parse_grade_file, parse_term_name
from painter.services.grading_session import (
    Session, comment_for, find_session, is_done, result_for,
)
import painter.storage.grading_store as store


def _sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _user_id(key: str):
    value = key.split(":", 1)[-1]
    return int(value) if value.isdigit() else value


def posted_students(s: Session) -> list[str]:
    """Keys of the done students whose grade and comment in the grade file are
    exactly what the session gives them now (so what was posted is theirs)."""
    gf = parse_grade_file(s.grade_file)
    out = []
    for e in gf.students:
        if not is_done(s, e.key):
            continue
        res = result_for(s, e.key)
        if res.errors:
            continue
        ours = normalize_comments(comment_for(s, e.key, res))
        if e.grade == fmt_grade(res.total_c) and e.comments == ours:
            out.append(e.key)
    return out


def student_record(s: Session, key: str) -> dict:
    st, g = s.state(key), s.group_of(key)
    res = result_for(s, key)
    return {
        "user_id": _user_id(key),
        "group": {"id": g.id, "name": g.name} if g else None,
        "shared": g.sel if g else st.sel,
        "individual": st.individual if g else {},
        "adjustments": st.adjustments,
        "group_note": g.note if g else "",
        "note": st.own_note if g else st.note,
        "total_c": res.total_c,
        "categories": {c.id: {"score_c": c.score_c, "deducted_c": c.ded_c}
                       for c in res.categories},
        "flags": [code for code, _ in res.flags],
        "done_at": g.done_at if g else st.done_at,
        "active_seconds": None if st.active_seconds is None else round(st.active_seconds, 1),
        "late": st.late or None,                     # the late-penalty decision (G11)
    }


def record_data(s: Session, keys: list[str], posted_at: datetime, log_name: str = "") -> dict:
    ay_sem = parse_term_name(s.term) if s.term else None
    return {
        "schema": store.RECORD_SCHEMA,
        "posted_at": posted_at.isoformat(timespec="seconds"),
        "host": s.host,
        "course": {"id": s.course_id, "name": s.course_name},
        "term": {"name": s.term, "ay": ay_sem[0] if ay_sem else None,
                 "semester": ay_sem[1] if ay_sem else None},
        "assignment": {"id": s.assignment_id, "title": s.assignment_title},
        "section": {"id": s.section_id, "title": s.section_title, "instructor": s.instructor},
        "grade_file": {"path": str(s.grade_file), "sha256": _sha256(s.grade_file)},
        "post_log": log_name,
        "rubric": {"id": s.rubric.id, "title": s.rubric.title, "hash": s.rubric_hash,
                   "engine": ENGINE_VERSION},
        "students": [student_record(s, k) for k in keys],
    }


def write_record(s: Session, rows: list[dict], posted_at: datetime,
                 log_path: Path | None = None) -> Path | None:
    """Keep a record of this grade file's post. rows: the post's log rows
    (PostResult.rows). Nothing is written (None) when any row for this file
    has a problem, or when no done student's grade and comment are in the
    file as the session gives them."""
    mine = [r for r in rows if r.get("file") == s.grade_file.name]
    if any(r.get("problems") for r in mine):
        return None
    keys = posted_students(s)
    if not keys:
        return None
    store.save_rubric_snapshot(s.root, s.rubric_hash, rubric_to_data(s.rubric))
    data = record_data(s, keys, posted_at, Path(log_path).name if log_path else "")
    path = store.record_path(s.root, s.course_id, s.assignment_id, s.section_id, posted_at)
    return store.write_json(path, data, durable=True)


def latest_record(s: Session) -> tuple[dict | None, list[str]]:
    """The newest record for this assignment and section, and warnings about
    record files that couldn't be read."""
    records, warnings = store.read_records(s.root, assignment=s.assignment_id,
                                           section=s.section_id)
    return (records[0] if records else None), warnings


@dataclass
class Recorded:
    """A record kept after a post, and the session it came from."""
    session: Session
    path: Path


def record_posts(root: Path, plans, result, posted_at: datetime) -> list[Recorded]:
    """After a post (PostResult): a record for each posted grade file that was
    graded in a saved session and posted cleanly. Files without a session,
    and files with a row that didn't take, get none."""
    out = []
    for plan in plans.plans:
        try:
            s = find_session(root, plan.source.path)
        except (InvalidInput, OSError):
            continue
        if s is None:
            continue
        path = write_record(s, result.rows, posted_at, result.log_path)
        if path:
            out.append(Recorded(s, path))
    return out
