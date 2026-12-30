"""Grading with a rubric: the session behind one grade file (rubric grading G2).

A session is one grade file (one assignment, one section) graded with one
rubric: each student's codes, adjustments, notes and whether they're done,
plus groups that share their codes. It is saved after every change, under
the git-ignored grades folder (storage/grading_store.py), holds a copy of
the rubric it was started with, and writes grades and comments into the
grade file only through grade_edits.save_edits, so what is posted is what
is saved. No Qt; the window drives it.

Records (services/grading_records.py) keep what was posted; a session can
be rebuilt from a record or the grade file (services/grading_rebuild.py).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
import re
import time

from painter.config import default_grades_root
from painter.errors import GradingDataError, InvalidInput
from painter.rubric import (
    ENGINE_VERSION, GROUP_LABEL, SINGLE_LABEL, Result, Rubric, fmt_grade, format_comment,
    load_rubric, rubric_hash, rubric_to_data, score_member,
)
from painter.services.grade_edits import Edit, Stamp, refusal, save_edits
from painter.services.grade_files import GradeEntry, GradeFileError, parse_grade_file
import painter.storage.grading_store as store
from painter.storage.rubricfile import read_rubric_file


def now_text() -> str:
    return datetime.now().isoformat(timespec="seconds")


# ---- the data ---------------------------------------------------------------------
@dataclass
class StudentState:
    sel: dict = field(default_factory=dict)          # codes, when graded on their own
    individual: dict = field(default_factory=dict)   # own codes, as a group member
    adjustments: list = field(default_factory=list)  # [{"points": "-0.5", "reason": ...}]
    note: str = ""                                   # on their own: the comment's note
    own_note: str = ""                               # as a group member: their own note
    done: bool = False                               # on their own (a group has its own)
    done_at: str | None = None
    active_seconds: float | None = None              # time in the Grade screen
    late: dict = field(default_factory=dict)         # G11: the late-penalty decision, if any

    def has_work(self) -> bool:
        return bool(self.done or self.sel or self.individual or self.note.strip() or self.late
                    or self.own_note.strip()
                    or any(str(a.get("points") or "").strip() or a.get("reason")
                           for a in self.adjustments))


@dataclass
class Group:
    id: str
    name: str
    members: list[str]                               # student keys
    sel: dict = field(default_factory=dict)          # shared codes
    note: str = ""                                   # the group's comment
    done: bool = False
    done_at: str | None = None


@dataclass
class Session:
    path: Path                                       # the session file
    root: Path                                       # the grades root (_sessions, _records)
    grade_file: Path
    rubric: Rubric
    rubric_file: str
    rubric_hash: str
    assignment_id: int
    assignment_title: str
    section_id: int | None
    section_title: str
    instructor: str
    course_id: int | None = None
    course_name: str = ""
    host: str = ""
    term: str = ""
    entries: list[GradeEntry] = field(default_factory=list)   # the file's students, read fresh
    students: dict[str, StudentState] = field(default_factory=dict)
    groups: dict[str, Group] = field(default_factory=dict)
    current: str | None = None
    stamp: Stamp | None = None                       # the grade file as last read or written
    updated: str = ""

    @property
    def keys(self) -> list[str]:
        return [e.key for e in self.entries]

    def entry(self, key: str) -> GradeEntry | None:
        return next((e for e in self.entries if e.key == key), None)

    def state(self, key: str) -> StudentState:
        return self.students.setdefault(key, StudentState())

    def group_of(self, key: str) -> Group | None:
        return next((g for g in self.groups.values() if key in g.members), None)

    def name_of(self, key: str) -> str:
        e = self.entry(key)
        return (e.name if e else "") or key.split(":", 1)[-1]


# ---- saving and loading -------------------------------------------------------------
def _drop_empty(d: dict) -> dict:
    return {k: v for k, v in d.items() if v not in (None, False, "", [], {})}


def _state_data(s: StudentState) -> dict:
    return _drop_empty({"sel": s.sel, "individual": s.individual,
                        "adjustments": s.adjustments, "note": s.note, "own_note": s.own_note,
                        "done": s.done, "done_at": s.done_at,
                        "active_seconds": None if s.active_seconds is None
                        else round(s.active_seconds, 1), "late": s.late})


def session_to_data(s: Session) -> dict:
    return {"schema": store.SESSION_SCHEMA, "engine": ENGINE_VERSION, "updated": s.updated,
            "grade_file": str(s.grade_file),
            "assignment": {"id": s.assignment_id, "title": s.assignment_title},
            "section": {"id": s.section_id, "title": s.section_title,
                        "instructor": s.instructor},
            "course": {"id": s.course_id, "name": s.course_name, "host": s.host,
                       "term": s.term},
            "rubric": {"file": s.rubric_file, "hash": s.rubric_hash,
                       "data": rubric_to_data(s.rubric)},
            "students": {k: _state_data(v) for k, v in s.students.items() if v.has_work()
                         or v.active_seconds},
            "groups": {gid: _drop_empty({"name": g.name, "members": g.members, "sel": g.sel,
                                         "note": g.note, "done": g.done,
                                         "done_at": g.done_at})
                       for gid, g in s.groups.items()},
            "current": s.current}


def _apply_data(s: Session, data: dict) -> None:
    for key, v in (data.get("students") or {}).items():
        s.students[key] = StudentState(
            v.get("sel") or {}, v.get("individual") or {}, v.get("adjustments") or [],
            v.get("note") or "", v.get("own_note") or "", bool(v.get("done")),
            v.get("done_at"), v.get("active_seconds"), v.get("late") or {})
    for gid, g in (data.get("groups") or {}).items():
        s.groups[gid] = Group(gid, g.get("name") or gid, list(g.get("members") or []),
                              g.get("sel") or {}, g.get("note") or "", bool(g.get("done")),
                              g.get("done_at"))
    s.current = data.get("current")
    s.updated = data.get("updated") or ""


def save_session(s: Session) -> Path:
    """Write the session (atomically; called after every change)."""
    s.updated = now_text()
    return store.write_json(s.path, session_to_data(s))


# ---- when it can't be saved ---------------------------------------------------------
def save_safety_copy(s: Session, folder: Path) -> Path:
    """Keep the session in `folder` (outside the grades folder) until a save works."""
    data = {**session_to_data(s), "updated": now_text()}
    return store.write_json(store.safety_copy_path(folder, s.path), data)


def save_copy_as(s: Session, path: Path) -> Path:
    """A copy where the user chose; it opens as a session if put in _sessions."""
    return store.write_json(Path(path), {**session_to_data(s), "updated": now_text()})


def drop_safety_copy(s: Session, folder: Path) -> None:
    try:
        store.safety_copy_path(folder, s.path).unlink(missing_ok=True)
    except OSError:
        pass                               # an old copy is offered only if it's newer


def newer_safety_copy(s: Session, folder: Path) -> dict | None:
    """The safety copy's data, if it's newer than the session as saved."""
    path = store.safety_copy_path(folder, s.path)
    if not path.is_file():
        return None
    try:
        data = store.read_json(path, store.SESSION_SCHEMA)
    except GradingDataError:
        return None
    return data if str(data.get("updated") or "") > (s.updated or "") else None


def set_safety_copy_aside(s: Session, folder: Path) -> None:
    """The user chose the saved session: keep the copy, but don't offer it again."""
    path = store.safety_copy_path(folder, s.path)
    try:
        path.replace(path.with_suffix(".old"))
    except OSError:
        pass


def delete_session(s: Session) -> None:
    """Forget the work in progress (offered after a clean post: the record stays)."""
    s.path.unlink(missing_ok=True)


# ---- opening ------------------------------------------------------------------------
@dataclass
class SessionRequest:
    grade_file: Path
    rubric_file: Path
    course_id: int | None = None      # the course open in the window, if any
    course_name: str = ""
    host: str = ""                    # the Canvas host
    term: str = ""                    # the course's term name
    root: Path | None = None          # the grades root; default config.default_grades_root()


@dataclass
class RubricChange:
    """The rubric file differs from the session's copy."""
    rubric: Rubric
    hash: str
    removed: list[str]                # codes the session uses that the new rubric lacks


@dataclass
class OpenedSession:
    session: Session
    resumed: bool                     # an earlier session was found and loaded
    can_rebuild: bool                 # new, and the file already has grades or comments
    rubric_change: RubricChange | None = None
    missing: list[str] = field(default_factory=list)   # session students not in the file


def _read_grade_file(path: Path):
    try:
        return parse_grade_file(Path(path))
    except GradeFileError as exc:
        raise InvalidInput(str(exc)) from None
    except OSError as exc:
        raise InvalidInput(f"{path}: can't be read ({exc})") from None


def _read_rubric(path: Path) -> Rubric:
    check = read_rubric_file(Path(path))
    if check.errors:
        raise InvalidInput(f"{path} can't be graded with: " + "; ".join(check.errors))
    return check.rubric


def _course(req: SessionRequest, gf) -> int | None:
    if req.course_id is not None and gf.course_id is not None and req.course_id != gf.course_id:
        raise InvalidInput(f"{Path(req.grade_file).name} is for course {gf.course_id}, not "
                           f"the course open in Painter ({req.course_id}).")
    return gf.course_id if gf.course_id is not None else req.course_id


def open_session(req: SessionRequest, copy: dict | None = None) -> OpenedSession:
    """The session for this grade file and rubric: the saved one if there is
    one, else a new one. Reads only; nothing is written until a change.
    copy: open this data (newer_safety_copy) in place of the saved session."""
    gf = _read_grade_file(req.grade_file)
    rubric = _read_rubric(req.rubric_file)
    root = Path(req.root) if req.root else default_grades_root()
    path = store.session_path(root, gf.assignment_id, gf.section_id, rubric.id)
    course = _course(req, gf)
    if copy is None and not path.exists():
        s = Session(path, root, Path(req.grade_file), rubric, str(req.rubric_file),
                    rubric_hash(rubric), gf.assignment_id, gf.assignment_title, gf.section_id,
                    gf.section_title, gf.instructor, course, req.course_name, req.host,
                    req.term, entries=gf.students, stamp=Stamp.of(Path(req.grade_file)))
        return OpenedSession(s, False, any(e.grade or e.comments for e in gf.students))
    s = _saved_session(path, root, Path(req.grade_file), gf, copy)
    if course is not None and s.course_id not in (None, course):
        raise InvalidInput(f"The saved session for {s.grade_file.name} is for course "
                           f"{s.course_id}, not {course}.")
    s.course_id = course if course is not None else s.course_id
    s.course_name, s.host = req.course_name or s.course_name, req.host or s.host
    s.term, s.rubric_file = req.term or s.term, str(req.rubric_file)
    change = None
    if rubric_hash(rubric) != s.rubric_hash:
        change = RubricChange(rubric, rubric_hash(rubric), _removed_codes(s, rubric))
    missing = [k for k, v in s.students.items() if k not in s.keys and v.has_work()]
    return OpenedSession(s, True, False, change, missing)


def _saved_session(path: Path, root: Path, grade_file: Path, gf,
                   data: dict | None = None) -> Session:
    """A saved session, with the grade file as it is now."""
    data = store.read_json(path, store.SESSION_SCHEMA) if data is None else data
    saved = data.get("rubric") or {}
    check = load_rubric(saved.get("data") or {})
    if not check.ok:
        raise InvalidInput(f"The saved session's rubric can't be read: {'; '.join(check.errors)}")
    course = data.get("course") or {}
    s = Session(path, root, grade_file, check.rubric, saved.get("file") or "",
                rubric_hash(check.rubric), gf.assignment_id, gf.assignment_title,
                gf.section_id, gf.section_title, gf.instructor, course.get("id"),
                course.get("name") or "", course.get("host") or "", course.get("term") or "",
                entries=gf.students, stamp=Stamp.of(grade_file))
    _apply_data(s, data)
    return s


def find_session(root: Path, grade_file: Path) -> Session | None:
    """The saved session for a grade file, if there is one (Post grades uses
    it to keep a record). Prefers the session saved for this very file; else
    the only one for its assignment and section."""
    gf = _read_grade_file(grade_file)
    prefix = f"{gf.assignment_id}_{gf.section_id if gf.section_id is not None else 'none'}_"
    found = []
    for path in sorted(store.sessions_dir(root).glob(f"{prefix}*.json")):
        try:
            data = store.read_json(path, store.SESSION_SCHEMA)
        except InvalidInput:
            continue
        same = Path(data.get("grade_file") or "").resolve() == Path(grade_file).resolve()
        found.append((same, path))
    exact = [p for same, p in found if same]
    pick = exact[0] if exact else (found[0][1] if len(found) == 1 else None)
    return _saved_session(pick, Path(root), Path(grade_file), gf) if pick else None


def _used_codes(s: Session) -> set[str]:
    used = {c for st in s.students.values() for c in list(st.sel) + list(st.individual)}
    return used | {c for g in s.groups.values() for c in g.sel}


def _removed_codes(s: Session, rubric: Rubric) -> list[str]:
    return sorted(c for c in _used_codes(s) if c not in rubric.codes)


def use_new_rubric(s: Session, change: RubricChange) -> list[str]:
    """Grade with the rubric file as it is now; codes it no longer has are
    dropped from every student. Returns "Name: code" for each one dropped."""
    dropped = []
    for key, st in s.students.items():
        for sel in (st.sel, st.individual):
            for code in [c for c in sel if c not in change.rubric.codes]:
                del sel[code]
                dropped.append(f"{s.name_of(key)}: {code}")
    for g in s.groups.values():
        for code in [c for c in g.sel if c not in change.rubric.codes]:
            del g.sel[code]
            dropped.append(f"{g.name}: {code}")
    s.rubric, s.rubric_hash = change.rubric, change.hash
    return dropped


# ---- scoring one student --------------------------------------------------------------
def _score(s: Session, key: str) -> Result:
    st, g = s.state(key), s.group_of(key)
    if g:
        return score_member(s.rubric, g.sel, st.individual, st.adjustments)
    return score_member(s.rubric, st.sel, None, st.adjustments)


def comment_for(s: Session, key: str, res: Result | None = None) -> str:
    res = res or _score(s, key)
    st, g = s.state(key), s.group_of(key)
    if g:
        return format_comment(res, [g.note, st.own_note], GROUP_LABEL)
    return format_comment(res, st.note, SINGLE_LABEL)


def result_for(s: Session, key: str) -> Result:
    """The student's score; its errors include a comment line the grade file
    would misread, so such a student can't be marked done or exported."""
    res = _score(s, key)
    why = refusal(fmt_grade(res.total_c), comment_for(s, key, res))
    if why:
        res.errors.append(why)
    return res


# ---- late penalties (G11) ------------------------------------------------------------
APPLIED, WAIVED = "applied", "waived"


def late_adjustment(st: StudentState) -> dict | None:
    """The adjustment a late decision added, if it's still there."""
    return next((a for a in st.adjustments if a.get("late")), None)


def late_decision(st: StudentState) -> str | None:
    """applied, waived, or None (undecided, or its adjustment was removed since)."""
    d = (st.late or {}).get("decision")
    if d == APPLIED and late_adjustment(st) is None:
        return None
    return d if d in (APPLIED, WAIVED) else None


_LATE_LINE = re.compile(r"late\b", re.I)   # "Late 23 h 59 min (submitted ...)", "late, 2 days"


def _same_points(a, b) -> bool:
    try:
        return abs(float(a) - float(b)) < 1e-9
    except (TypeError, ValueError):
        return False


def adopt_late_line(st: StudentState, recorded: dict | None = None) -> bool:
    """Mark a late penalty that is already among the adjustments as the one
    applied, so it can't be taken off a second time. True if something changed.

    A session rebuilt from a grade file has the penalty's line but not the
    decision, and so has one typed in by hand. recorded: the decision in the
    latest grading record, if any; it finds a penalty given another reason, and
    keeps a "no penalty". Otherwise: a line taking points off whose reason
    starts with "Late"."""
    if late_decision(st) is not None or late_adjustment(st) is not None:
        return False
    recorded = recorded or {}
    off = [a for a in st.adjustments if str(a.get("points") or "").strip().startswith("-")]
    known = [a for a in off if recorded.get("decision") == APPLIED
             and a.get("reason") == recorded.get("reason")
             and _same_points(a.get("points"), recorded.get("points"))]
    mine = known or [a for a in off if _LATE_LINE.match(str(a.get("reason") or "").strip())]
    if mine:
        for a in mine:
            a["late"] = True
        st.late = dict(recorded) if known else {
            "decision": APPLIED, "points": mine[0]["points"], "reason": mine[0]["reason"],
            "basis": {}, "decided_at": None}
    elif recorded.get("decision") == WAIVED:
        st.late = dict(recorded)
    return bool(st.late)


def decide_late(s: Session, key: str, decision: str, points: str, reason: str,
                basis: dict) -> None:
    """Record the instructor's decision for one student: Apply puts the penalty in
    as an adjustment (replacing an earlier late one), No penalty keeps the reason.
    Either way the facts it was based on are kept, for the record."""
    st = s.state(key)
    st.adjustments[:] = [a for a in st.adjustments if not a.get("late")]
    if decision == APPLIED:
        st.adjustments.append({"points": points, "reason": reason, "late": True})
    st.late = {"decision": decision, "points": points if decision == APPLIED else "",
               "reason": reason, "basis": basis, "decided_at": now_text()}


def grading_units(s: Session) -> tuple[list[float], int]:
    """(the active time of each unit marked done, how many units are left). A unit
    is graded at once: a student on their own, or a group (its members' time,
    which the TimeKeeper splits evenly among them, added up)."""
    done, left, seen = [], 0, set()
    for key in s.keys:
        g = s.group_of(key)
        if g is not None:
            if g.id in seen:
                continue
            seen.add(g.id)
            secs = sum(s.state(k).active_seconds or 0.0 for k in g.members if k in s.keys)
            finished = g.done
        else:
            secs, finished = s.state(key).active_seconds or 0.0, s.state(key).done
        if finished:
            done.append(secs)
        else:
            left += 1
    return done, left


def is_done(s: Session, key: str) -> bool:
    g = s.group_of(key)
    return g.done if g else s.state(key).done


def mark_done(s: Session, key: str, done: bool = True) -> list[str]:
    """Mark a student (or their whole group) done. Returns the problems that
    stop it, as "Name: problem"; nothing changes then."""
    g = s.group_of(key)
    keys = g.members if g else [key]
    if done:
        problems = [f"{s.name_of(k)}: {e}" for k in keys for e in result_for(s, k).errors]
        if problems:
            return problems
    stamp = now_text() if done else None
    if g:
        g.done, g.done_at = done, stamp
    else:
        s.state(key).done, s.state(key).done_at = done, stamp
    return []


# ---- writing the grade file -----------------------------------------------------------
@dataclass
class ExportResult:
    written: list[str]                 # keys of the students written
    left: int                          # students not done, left as they are in the file
    problems: list[str] = field(default_factory=list)   # "Name: problem"; nothing written


def export_grades(s: Session, overwrite: bool = False) -> ExportResult:
    """Write the done students' grades and comments into the grade file; the
    rest are left exactly as they are. Nothing is written if any done
    student has a problem. FileChanged (from save_edits) if the file changed
    since it was read, unless overwrite."""
    edits, problems, left = [], [], 0
    for key in s.keys:
        if not is_done(s, key):
            left += 1
            continue
        res = result_for(s, key)
        if res.errors:
            problems += [f"{s.name_of(key)}: {e}" for e in res.errors]
            continue
        edits.append(Edit(key, fmt_grade(res.total_c), comment_for(s, key, res)))
    if problems or not edits:
        return ExportResult([], left, problems)
    gf = save_edits(s.grade_file, edits, None if overwrite else s.stamp)
    s.entries, s.stamp = gf.students, Stamp.of(s.grade_file)
    save_session(s)
    return ExportResult([e.key for e in edits], left)


def reload_grade_file(s: Session) -> list[str]:
    """Read the grade file again (after it changed elsewhere). Returns the
    keys of students with work in the session who are no longer in it."""
    gf = _read_grade_file(s.grade_file)
    s.entries, s.stamp = gf.students, Stamp.of(s.grade_file)
    return [k for k, v in s.students.items() if k not in s.keys and v.has_work()]


# ---- time spent ----------------------------------------------------------------------
class TimeKeeper:
    """Counts time in the Grade screen per student (active_seconds).

    Time runs while someone is the current student (or a group's members,
    who share it evenly) and the window is active, and stops 2 minutes after
    the last key press or click. The window calls focus() when the current
    student or view changes, activity() on input, window_active() when the
    window gains or loses focus (or a dialog unrelated to grading opens), and
    flush() before saving. clock is for tests.
    """
    IDLE = 120.0

    def __init__(self, session: Session, clock=time.monotonic):
        self.session, self.clock = session, clock
        self.keys: list[str] = []
        self.active = True
        self.last_input: float | None = None
        self.mark = clock()

    def _credit(self) -> None:
        now = self.clock()
        if self.keys and self.active and self.last_input is not None:
            span = min(now, self.last_input + self.IDLE) - self.mark
            if span > 0:
                for k in self.keys:
                    st = self.session.state(k)
                    st.active_seconds = (st.active_seconds or 0.0) + span / len(self.keys)
        self.mark = now

    def focus(self, keys: list[str]) -> None:
        self._credit()
        self.keys = list(keys)
        self.last_input = self.clock()

    def activity(self) -> None:
        self._credit()
        self.last_input = self.clock()

    def window_active(self, on: bool) -> None:
        self._credit()
        self.active = on
        if on:
            self.last_input = self.clock()

    def flush(self) -> None:
        self._credit()
