"""Grading with a model beside you: whose conversation it is, what the model gets, and
putting wording it suggests into the session's notes. No Qt.

A model never sets a code, points or a grade. What it writes is only ever offered as
the wording of a note, and goes in as if it had been typed: into the session, so that
the comment, the grading record and a rebuild all still agree. A grade file it returns
is compared, never saved.

Nothing about one student goes in another's conversation. A group graded together has
one of its own, known by who is in it: if that changes, it is another conversation.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
from pathlib import Path
import re

from painter.errors import InvalidInput
from painter.rubric.comment import ParsedComment, parse_comment
from painter.rubric.model import INSTRUCTOR, Rubric, deduction_text, fmt_grade
from painter.services.grade_edits import normalize_comments
from painter.services.grade_files import (
    GradeEntry, GradeFileError, parse_grade_file, read_blocks_text,
)
from painter.services.grading_session import Session, comment_for, is_done, result_for
import painter.storage.grading_store as store

GROUP_NOTE, OWN_NOTE, NOTE = "group", "own", "note"


# ---- whose conversation -----------------------------------------------------------------
def members(s: Session, key: str) -> list[str]:
    g = s.group_of(key)
    return [k for k in s.keys if k in g.members] if g else [key]


def subject(s: Session, key: str) -> str:
    """The student, or exactly the students graded together."""
    who = members(s, key)
    if s.group_of(key) is None:
        return f"student:{key}"
    return "group:" + hashlib.sha256("\n".join(sorted(who)).encode()).hexdigest()[:16]


def assignment_of(s: Session) -> str:
    return f"{s.course_id or 0}:{s.assignment_id}"


def about_student(s: Session, key: str) -> str:
    return f"grading:{assignment_of(s)}:{subject(s, key)}"


def about_section(s: Session, shared: bool) -> str:
    where = "all" if shared else f"section:{s.section_id if s.section_id is not None else 'none'}"
    return f"grading:{assignment_of(s)}:{where}"


def whose(s: Session, key: str | None = None) -> dict:
    """What the deletion list's offer needs to know: the students, or the section."""
    base = {"course_id": s.course_id, "assignment_id": s.assignment_id}
    return {**base, "students": members(s, key)} if key else {**base, "sections": [s.section_id]}


def place_of(s: Session) -> dict:
    return {"course_id": s.course_id, "course": s.course_name, "assignment_id": s.assignment_id,
            "assignment": s.assignment_title, "points": s.rubric.max_c / 100}


def titled(s: Session, key: str) -> str:
    g = s.group_of(key)
    return f"{g.name}: {', '.join(map(s.name_of, members(s, key)))}" if g else s.name_of(key)


# ---- what the model gets ------------------------------------------------------------------
def student_text(s: Session, key: str) -> str:
    """The open student's grading, or their group's: score, comment and note."""
    g, out = s.group_of(key), []
    if g:
        out += [f"{g.name}, graded together: {', '.join(map(s.name_of, members(s, key)))}",
                f"The group's note:\n{g.note.strip() or '(none yet)'}"]
    for k in members(s, key):
        res, st = result_for(s, k), s.state(k)
        note = st.own_note if g else st.note
        out.append("\n".join((
            f"Student: {s.name_of(k)}",
            f"Score so far: {fmt_grade(res.total_c)} of {fmt_grade(res.max_c)}"
            + (", marked done" if is_done(s, k) else ", still being graded"),
            f"The comment as it will be sent:\n{comment_for(s, k, res)}",
            f"The grader's note{' to this student alone' if g else ''} (the end of that "
            f"comment):\n{note.strip() or '(none yet)'}")))
    return "\n\n".join(out)


def rubric_text(r: Rubric) -> str:
    """The rubric to read: each code with what it costs and when it is used."""
    out = [f"{r.title}, {fmt_grade(r.max_c)} points"]
    for cat in r.categories:
        worth = "off the top" if cat.off_the_top else f"{fmt_grade(cat.cap_c or 0)} points"
        out.append(f"\n{cat.id} {cat.name} ({worth})")
        for c in cat.codes:
            more = " ".join(x for x in (c.desc, f"Grader: {c.note}" if c.note else "") if x)
            out.append(f"{c.code} {c.name}: {deduction_text(c.deduction)}"
                       + (f". {more}" if more else ""))
    return "\n".join(out)


def done_text(s: Session) -> str:
    """Everyone marked done, as a grade file: what exporting now would write for them."""
    out = ["[ASSIGNMENT]", f"title={s.assignment_title}", f"id={s.assignment_id}", "",
           "[SECTION]", f"title={s.section_title}"]
    if s.section_id is not None:
        out.append(f"id={s.section_id}")
    for e in s.entries:
        res = result_for(s, e.key)
        if is_done(s, e.key) and not res.errors:
            out += ["", "[STUDENT]", f"name={e.name}", f"id={e.id}",
                    f"grade={fmt_grade(res.total_c)}",
                    "comments=" + "\n    ".join(comment_for(s, e.key, res).splitlines())]
    return "\n".join(out) + "\n"


# ---- a wording for one note ------------------------------------------------------------------
_FENCED = re.compile(r"^\s*(`{3,}|~{3,})[^\n]*\n(.*?)\n\s*\1\s*$", re.S | re.M)


def note_from(answer: str) -> str:
    """The note in an answer: its one fenced block if it has one, else all of it, as
    the plain text Canvas shows."""
    blocks = _FENCED.findall(answer)
    text = blocks[0][1] if len(blocks) == 1 else answer
    text = re.sub(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", r"\1", text)
    text = re.sub(r"^#{1,6}\s+", "", text, flags=re.M)
    text = re.sub(r"\n{3,}", "\n\n", "\n".join(x.strip() for x in text.strip().splitlines()))
    if len(text) > 1 and (text[0], text[-1]) in (('"', '"'), ("“", "”")) and \
            not set(text[1:-1]) & {'"', "“", "”"}:
        text = text[1:-1].strip()
    return text


def note_of(s: Session, key: str, target: str) -> str:
    g, st = s.group_of(key), s.state(key)
    return g.note if target == GROUP_NOTE and g else st.own_note if target == OWN_NOTE else st.note


def set_note(s: Session, key: str, target: str, text: str) -> None:
    g, st = s.group_of(key), s.state(key)
    if target == GROUP_NOTE and g:
        g.note = text
    elif target == OWN_NOTE:
        st.own_note = text
    else:
        st.note = text


# ---- a whole grade file, compared --------------------------------------------------------------
@dataclass
class Reworded:
    """What a returned grade file says differently about one student (or, for a group's
    note, about the group). codes: new wording for the note inside a code's line."""
    key: str
    name: str
    target: str = NOTE
    was: str = ""
    now: str = ""
    codes: dict[str, tuple[str, str]] = field(default_factory=dict)    # code -> (was, now)
    differs: list[str] = field(default_factory=list)   # shown, never applied
    why: str = ""                      # why it can't be put in, if it can't

    @property
    def can(self) -> bool:
        return not self.why and (self.was != self.now or bool(self.codes))


@dataclass
class Compared:
    rows: list[Reworded]
    same: int = 0                      # students it says the same about
    unknown: list[str] = field(default_factory=list)   # in it, but not in this grade file


def _parsed_students(text: str) -> list[GradeEntry]:
    try:
        blocks = [b for b in read_blocks_text(Path("answer.txt"), text) if b["_kind"] == "STUDENT"]
    except GradeFileError as exc:
        raise InvalidInput(f"The answer can't be read as a grade file: "
                           f"{str(exc).split(': ', 1)[-1]}") from None
    return [GradeEntry(b["_line"], (b.get("name") or "").strip(), (b.get("id") or "").strip(),
                       (b.get("grade") or "").strip(), normalize_comments(b.get("comments") or ""))
            for b in blocks]


def compare_grades(s: Session, text: str) -> Compared:
    """A grade file a model returned, against the session. InvalidInput if it isn't one."""
    found = _parsed_students(text)
    if not found:
        raise InvalidInput("The answer has no students in it.")
    out, groups = Compared([]), {}
    for e in found:
        if e.key not in s.keys:
            out.unknown.append(e.name or e.id)
            continue
        r = _compare_one(s, e)
        if r is None:
            out.same += 1
        elif r.target == GROUP_NOTE and r.can:
            first = groups.setdefault(s.group_of(r.key).id, r)
            if first is r:
                r.name = s.group_of(r.key).name
                out.rows.append(r)
            elif r.now != first.now:
                first.differs.append(f"It words the group's note differently for "
                                     f"{s.name_of(r.key)}. This is the first wording.")
        else:
            out.rows.append(r)
    return out


def _compare_one(s: Session, e: GradeEntry) -> Reworded | None:
    res = result_for(s, e.key)
    ours, grade = normalize_comments(comment_for(s, e.key, res)), fmt_grade(res.total_c)
    if e.comments == ours and e.grade in ("", grade):
        return None
    r = Reworded(e.key, s.name_of(e.key))
    if e.grade not in ("", grade):
        r.differs.append(f"It has a grade of {e.grade}; yours stays {grade}.")
    theirs, mine = parse_comment(s.rubric, e.comments), parse_comment(s.rubric, ours)
    if theirs is None or mine is None:
        r.differs.append("It left out the score and code lines; yours stay.")
        theirs = ParsedComment(0, 0, notes=e.comments)
    else:
        _compare_lines(s, r, mine, theirs, ours, e.comments)
    _place_note(s, r, normalize_comments(theirs.notes))
    return r if r.can or r.differs or r.why else None


def _head(text: str, notes: str) -> list[str]:
    return text[:len(text) - len(notes)].splitlines() if notes else text.splitlines()


def _compare_lines(s: Session, r: Reworded, mine: ParsedComment, theirs: ParsedComment,
                   ours: str, comments: str) -> None:
    """The code lines: a new note inside one can be taken in; anything else can't."""
    reworded = set()
    for a, b in ((mine.shared, theirs.shared), (mine.individual, theirs.individual)):
        for code in set(a) & set(b):
            if s.rubric.codes[code].deduction.kind == INSTRUCTOR and \
                    a[code]["points"] == b[code]["points"] and a[code]["note"] != b[code]["note"]:
                r.codes[code] = (a[code]["note"], b[code]["note"])
                reworded.add(code)

    def lines(text: str, notes: str) -> list[str]:
        return [x for x in _head(text, notes)[1:] if x.split(" ", 1)[0] not in reworded]
    was, now = lines(ours, mine.notes), lines(comments, theirs.notes)
    r.differs += [f"It added “{x}”." for x in now if x not in was]
    r.differs += [f"It left out “{x}”." for x in was if x not in now]


def _place_note(s: Session, r: Reworded, now: str) -> None:
    """Which note the new wording is for. A group member's comment ends with the group's
    note and then their own."""
    g, st = s.group_of(r.key), s.state(r.key)
    if g is None:
        r.was, r.now = st.note.strip(), now
        if normalize_comments(r.was) == now:
            r.now = r.was
        return
    group, own = normalize_comments(g.note), normalize_comments(st.own_note)
    if now == "\n".join(x for x in (group, own) if x):
        r.target, r.was, r.now = OWN_NOTE, own, own
    elif not own:
        r.target, r.was, r.now = GROUP_NOTE, group, now
    elif not group or now.startswith(group + "\n"):
        r.target, r.was, r.now = OWN_NOTE, own, now[len(group):].strip() if group else now
    elif now.endswith("\n" + own):
        r.target, r.was, r.now = GROUP_NOTE, group, now[:-len(own)].strip()
    else:
        r.target, r.was, r.now = OWN_NOTE, f"{group}\n{own}", now
        r.why = "Both the group's note and the student's own were reworded, and Painter can't " \
                "tell where one ends. Copy what you want into each."


def take_in(s: Session, rows: list[Reworded]) -> list[tuple]:
    """Put the new wording into the session's notes. Returns what undo() needs. Codes,
    points and grades aren't touched."""
    before = []
    for r in rows:
        if not r.can:
            continue
        if r.was != r.now:
            before.append((r.key, r.target, note_of(s, r.key, r.target)))
            set_note(s, r.key, r.target, r.now)
        g, st = s.group_of(r.key), s.state(r.key)
        for code, (_, now) in r.codes.items():
            for sel in ((g.sel, st.individual) if g else (st.sel,)):
                if isinstance(sel.get(code), dict):
                    before.append((sel, code, dict(sel[code])))
                    sel[code] = {**sel[code], "note": now}
    return before


def undo(s: Session, before: list[tuple]) -> None:
    for a, b, was in reversed(before):
        if isinstance(a, dict):
            if isinstance(a.get(b), dict):
                a[b] = was
        else:
            set_note(s, a, b, was)


def session_for(text: str, root: Path) -> tuple[str, str] | None:
    """(grade file, rubric file) of the saved session a returned grade file is about, if
    there is just one."""
    try:
        blocks = read_blocks_text(Path("answer.txt"), text)
    except GradeFileError:
        return None
    ids = {b["_kind"]: (b.get("id") or "").strip() for b in blocks if b["_kind"] != "STUDENT"}
    if not ids.get("ASSIGNMENT", "").isdigit():
        return None
    found = set()
    for path in store.sessions_dir(Path(root)).glob(
            f"{ids['ASSIGNMENT']}_{ids.get('SECTION') or 'none'}_*.json"):
        try:
            data = store.read_json(path, store.SESSION_SCHEMA)
        except InvalidInput:
            continue
        pair = (str(data.get("grade_file") or ""),
                str((data.get("rubric") or {}).get("file") or ""))
        if all(p and Path(p).is_file() for p in pair):
            found.add(pair)
    return found.pop() if len(found) == 1 else None


# ---- after posting: which conversations may go -------------------------------------------------
@dataclass
class Finished:
    """Conversations about grades Canvas has confirmed."""
    students: list[str] = field(default_factory=list)       # ids of conversations
    sections: list[tuple[str, str, bool]] = field(default_factory=list)   # (id, name, all done)

    def __bool__(self) -> bool:
        return bool(self.students or self.sections)


def _ids(keys) -> set[str]:
    return {str(k).removeprefix("id:") for k in keys if str(k).startswith("id:")}


def finished(summaries, rows: list[dict], files: list[Path], there: set, root: Path) -> Finished:
    """rows: a post's rows; files: its grade files; there: (assignment, user) Canvas
    already had as they are. A student's conversation is offered once everyone it is
    about is confirmed; a section's always, all done only when its whole grade file is;
    one shared by sections only when they all are."""
    ok = {(int(r["assignment_id"]), str(r["user_id"])) for r in rows
          if (r.get("grade_sent") or r.get("comment_sent")) and not r.get("problems")}
    touched = {a for a, _ in ok}
    ok |= {(int(a), str(u)) for a, u in there}
    bad = {(int(r["assignment_id"]), str(r["user_id"])) for r in rows if r.get("problems")}
    posted, out = _grade_files(files), Finished()
    for c in summaries:
        aid, w = c.whose.get("assignment_id"), c.whose
        if c.to_delete or c.problem or aid not in touched:
            continue
        who = w.get("students") or []
        if who:
            if len(_ids(who)) == len(who) and all((aid, u) in ok for u in _ids(who)):
                out.students.append(c.id)
            continue
        parts = w.get("sections") or []
        whole = bool(parts) and all(
            _whole(aid, sid, ok - bad, bad, posted, Path(root)) for sid in parts)
        shared = c.about.endswith(":all")
        if (shared and whole) or (not shared and any((aid, sid) in posted for sid in parts)):
            out.sections.append((c.id, c.name, whole))
    return out


def _grade_files(files) -> dict[tuple, set[str]]:
    """(assignment, section) -> the ids of everyone in its grade file ("" for one
    without an id: they can't be confirmed)."""
    out: dict[tuple, set[str]] = {}
    for f in files:
        try:
            gf = parse_grade_file(Path(f))
        except (GradeFileError, OSError, UnicodeDecodeError):
            continue
        out.setdefault((gf.assignment_id, gf.section_id), set()).update(e.id for e in gf.students)
    return out


def _whole(aid: int, sid, ok: set, bad: set, posted: dict, root: Path) -> bool:
    """Everyone in the section's grade file is on Canvas: in this post, as Canvas had
    them already, or in an earlier post's grading record."""
    everyone = posted.get((aid, sid))
    if everyone is None:                           # another section: its session knows its file
        files = set()
        for path in store.sessions_dir(root).glob(
                f"{aid}_{sid if sid is not None else 'none'}_*.json"):
            try:
                files.add(store.read_json(path, store.SESSION_SCHEMA).get("grade_file") or "")
            except InvalidInput:
                continue
        everyone = _grade_files(f for f in files if f).get((aid, sid))
    if not everyone:
        return False
    records, _ = store.read_records(root, assignment=aid, section=sid)
    before = {str(p.get("user_id")) for r in records for p in r.get("students") or []}
    return all((aid, u) in ok or (u in before and (aid, u) not in bad) for u in everyone)
