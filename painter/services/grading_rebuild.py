"""Rebuilding a grading session (rubric grading G2).

rebuild_session() fills a new session from what is already known: first the
latest grading record (exact: groups, notes and time included), then each
remaining student's comment in the grade file, read back with
parse_comment(). Either way a student is restored only when re-scoring
gives back exactly the grade and comment in the file; anyone else is left
not started, with the reason. Group membership isn't in a grade file: a
group member whose comment has codes or adjustments of their own becomes a
one-member group (which keeps the comment exact), one without reads as a
student on their own, and students whose codes are identical are listed as
likely groups, for regrouping in the window.

A late penalty that was already decided stays decided. The record keeps the
decision; a grade file keeps only the penalty's line in the comment, so that
line is recognized and marked again. Otherwise the student would read as "to
decide", and applying the policy would take the points off a second time.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import re

from painter.rubric import GROUP_LABEL, fmt_grade, load_rubric, parse_comment, rubric_hash
from painter.services.grade_edits import normalize_comments
from painter.services.grade_files import GradeEntry
from painter.services.grading_records import latest_record
from painter.services.grading_session import (
    Group, Session, StudentState, adopt_late_line, comment_for, result_for,
)
import painter.storage.grading_store as store


@dataclass
class NotRebuilt:
    key: str
    name: str
    reason: str


@dataclass
class RebuildReport:
    from_record: list[str] = field(default_factory=list)
    from_file: list[str] = field(default_factory=list)
    not_rebuilt: list[NotRebuilt] = field(default_factory=list)
    likely_groups: list[list[str]] = field(default_factory=list)
    record: str | None = None          # the record file used, if any
    warnings: list[str] = field(default_factory=list)


# ---- checking a restored student against the file ----------------------------------------
def _first_difference(file_text: str, ours: str) -> str:
    a, b = file_text.split("\n"), ours.split("\n")
    for n, (x, y) in enumerate(zip(a, b), start=1):
        if x != y:
            return f"comment line {n}: the file has “{x}”, the codes give “{y}”"
    n = min(len(a), len(b)) + 1
    extra = a[n - 1] if len(a) > len(b) else b[n - 1]
    who = "the file" if len(a) > len(b) else "the codes"
    return f"comment line {n}: only {who} has “{extra}”"


def mismatch(s: Session, e: GradeEntry) -> str | None:
    """Why the session doesn't give this student exactly what the file has, or None."""
    res = result_for(s, e.key)
    if res.errors:
        return "the rubric reports a problem: " + "; ".join(res.errors)
    grade = fmt_grade(res.total_c)
    if e.grade != grade:
        return f"the file's grade is {e.grade or 'blank'}, the codes give {grade}"
    ours = normalize_comments(comment_for(s, e.key, res))
    if e.comments != ours:
        return _first_difference(e.comments, ours)
    return None


def _undo(s: Session, key: str) -> None:
    s.students.pop(key, None)
    for gid, g in list(s.groups.items()):
        if key in g.members:
            g.members.remove(key)
            if not g.members:
                del s.groups[gid]


# ---- from a record ------------------------------------------------------------------------
def _restore_from_record(s: Session, e: GradeEntry, rs: dict) -> bool:
    grp = rs.get("group")
    if grp:
        g = s.groups.setdefault(grp["id"], Group(grp["id"], grp.get("name") or grp["id"], [],
                                                 dict(rs.get("shared") or {}),
                                                 rs.get("group_note") or ""))
        g.members.append(e.key)
    s.students[e.key] = StudentState(
        sel={} if grp else dict(rs.get("shared") or {}),
        individual=dict(rs.get("individual") or {}) if grp else {},
        adjustments=list(rs.get("adjustments") or []),
        note="" if grp else (rs.get("note") or ""),
        own_note=(rs.get("note") or "") if grp else "",
        done=not grp, done_at=None if grp else rs.get("done_at"),
        active_seconds=rs.get("active_seconds"), late=dict(rs.get("late") or {}))
    if mismatch(s, e):
        _undo(s, e.key)
        return False
    if grp:
        g.done, g.done_at = True, g.done_at or rs.get("done_at")
    return True


def record_version(s: Session, record: dict) -> str | None:
    """The rubric version a record was graded with, by today's rule: its rubric
    copy (_records/_rubrics/<stored hash>.json) hashed again. Hashes stored
    before rubric authoring R1a covered the whole file, so the stored string
    alone would no longer match. Without the copy, the stored hash."""
    stored = (record.get("rubric") or {}).get("hash")
    if not isinstance(stored, str) or not re.fullmatch(r"[0-9a-f]{64}", stored):
        return stored
    snapshot = store.load_rubric_snapshot(s.root, stored)
    check = load_rubric(snapshot) if snapshot is not None else None
    return rubric_hash(check.rubric) if check and check.rubric else stored


def _from_record(s: Session, record: dict, entries: list[GradeEntry],
                 report: RebuildReport) -> set[str]:
    if record_version(s, record) != s.rubric_hash:
        report.warnings.append("The latest record was graded with another version of the "
                               "rubric, so it wasn't used; rebuilding from the grade file.")
        return set()
    by_id = {str(r.get("user_id")): r for r in record.get("students") or []}
    done = set()
    for e in entries:
        rs = by_id.get(e.id)
        if rs and _restore_from_record(s, e, rs):
            done.add(e.key)
    report.record = record.get("_path")
    report.from_record = [e.key for e in entries if e.key in done]
    return done


# ---- from the grade file ----------------------------------------------------------------------
def _restore_from_comment(s: Session, e: GradeEntry) -> str | None:
    """Restore one student from their comment; the reason it can't be, or None."""
    p = parse_comment(s.rubric, e.comments)
    if p is None:
        return "the comment isn't one Painter writes for this rubric"
    if p.label == GROUP_LABEL:
        gid = f"rebuilt-{e.id or e.name}"
        s.groups[gid] = Group(gid, f"{e.name or e.id} (rebuilt)", [e.key], dict(p.shared),
                              "", done=True)
        s.students[e.key] = StudentState(individual=dict(p.individual),
                                         adjustments=list(p.adjustments), own_note=p.notes)
    else:
        s.students[e.key] = StudentState(sel=dict(p.shared), adjustments=list(p.adjustments),
                                         note=p.notes, done=True)
    why = mismatch(s, e)
    if why:
        _undo(s, e.key)
    return why


def _likely_groups(s: Session, keys: list[str]) -> list[list[str]]:
    """Students restored from the file whose codes (a one-member group's
    shared ones, or their own) are identical and not empty."""
    clusters: dict[str, list[str]] = {}
    for key in keys:
        g = s.group_of(key)
        sel = g.sel if g else s.state(key).sel
        if sel:
            clusters.setdefault(json.dumps(sel, sort_keys=True), []).append(key)
    return [c for c in clusters.values() if len(c) > 1]


def rebuild_session(s: Session) -> RebuildReport:
    """Fill a new session from the latest record, then from the grade file.
    The caller saves the session."""
    report = RebuildReport()
    entries = [e for e in s.entries if e.grade or e.comments]
    record, report.warnings = latest_record(s)
    restored = _from_record(s, record, entries, report) if record else set()
    decided = {str(r.get("user_id")): r.get("late") for r in (record or {}).get("students") or []}
    for e in entries:
        if e.key in restored:
            continue
        why = _restore_from_comment(s, e)
        if why:
            report.not_rebuilt.append(NotRebuilt(e.key, e.name or e.id, why))
        else:
            adopt_late_line(s.state(e.key), decided.get(e.id))
            report.from_file.append(e.key)
    report.likely_groups = _likely_groups(s, report.from_file)
    return report
