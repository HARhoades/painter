"""Rubric grading G4: making and changing groups in a grading session.

The rules are the browser grader's, so a team graded here comments exactly as
it did there:
- Making a group from picked students: if one of them is already in a group, the
  others join it; otherwise a new "Group N" starts blank or from one student's
  codes and note (asked for when more than one has grading). Point adjustments
  always stay with each student.
- A member taken out of a group (removed, or the group ungrouped) keeps the
  group's codes merged with their own and the two notes joined, and is graded
  on their own from then on, not done. A group left with one member is
  ungrouped.
- Regroup: students the rebuild found with identical codes become a group again,
  only if each member's comment still comes out exactly as it is in the file.

No Qt here; the caller saves the session.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime

from painter.rubric import merge_selections
from painter.services.grading_rebuild import mismatch
from painter.services.grading_session import Group, Session

NAME_MAX = 60


class GroupError(ValueError):
    """A change that can't be made; the message is for the user."""


@dataclass
class GroupChange:
    group: Group | None                     # the group made, joined or left behind
    message: str                            # one line for the user
    added: list[str] = field(default_factory=list)


def next_group_name(s: Session) -> str:
    used = {g.name for g in s.groups.values()}
    k = 1
    while f"Group {k}" in used:
        k += 1
    return f"Group {k}"


def with_work(s: Session, keys: list[str]) -> list[str]:
    """Those of keys with grading of their own (codes, a note, or done), in order."""
    out = []
    for k in keys:
        st = s.students.get(k)
        if st and (st.done or st.note.strip() or st.sel):
            out.append(k)
    return out


def _new_id(s: Session) -> str:
    base = "g" + format(int(datetime.now().timestamp() * 1000), "x")
    gid, n = base, 1
    while gid in s.groups:
        gid, n = f"{base}-{n}", n + 1
    return gid


def create_group(s: Session, keys: list[str], start: str | None = None) -> GroupChange:
    """Group the picked students. `start` is the student whose codes and note the
    new group begins with (one of `with_work`), or None for blank."""
    keys = [k for k in s.keys if k in set(keys)]                  # the file's order
    groups = {g.id: g for k in keys if (g := s.group_of(k))}
    if len(groups) > 1:
        raise GroupError("Choose students from at most one existing group.")
    if groups:
        g = next(iter(groups.values()))
        add = [k for k in keys if s.group_of(k) is None]
        if not add:
            raise GroupError("Those students are already in this group.")
        g.members += add
        g.done, g.done_at = False, None
        names = ", ".join(s.name_of(k) for k in add)
        return GroupChange(g, f"Added {names} to {g.name}. They now share its grade.", add)
    if len(keys) < 2:
        raise GroupError("Pick at least two students to make a group.")
    if start is not None and start not in keys:
        raise GroupError("The group can only start from one of the students in it.")
    src = s.students.get(start) if start else None
    g = Group(_new_id(s), next_group_name(s), list(keys),
              dict(src.sel) if src else {}, src.note if src else "")
    s.groups[g.id] = g
    tail = f", starting from {s.name_of(start)}'s grading" if start else ""
    return GroupChange(g, f"Made {g.name} with {len(keys)} students{tail}.", list(keys))


def _detach(s: Session, key: str, g: Group) -> None:
    """A member back on their own, keeping everything they had."""
    st = s.state(key)
    st.sel = merge_selections(s.rubric, dict(g.sel), dict(st.individual)).sel
    st.note = "\n".join(x.strip() for x in (g.note, st.own_note) if x and x.strip())
    st.done, st.done_at = False, None
    st.individual, st.own_note = {}, ""
    g.members = [k for k in g.members if k != key]


def remove_member(s: Session, key: str) -> GroupChange:
    g = s.group_of(key)
    if g is None:
        raise GroupError(f"{s.name_of(key)} isn't in a group.")
    _detach(s, key, g)
    if len(g.members) <= 1:
        for k in list(g.members):
            _detach(s, k, g)
        del s.groups[g.id]
        return GroupChange(None, f"{s.name_of(key)} removed from {g.name}; "
                                 f"{g.name} had one student left, so it was ungrouped.")
    return GroupChange(g, f"{s.name_of(key)} removed from {g.name}.")


def ungroup(s: Session, group_id: str) -> GroupChange:
    g = s.groups.get(group_id)
    if g is None:
        raise GroupError("That group no longer exists.")
    for k in list(g.members):
        _detach(s, k, g)
    del s.groups[group_id]
    return GroupChange(None, f"{g.name} ungrouped. Each student keeps the group's codes "
                             "and comment, and needs marking done again.")


def rename_group(s: Session, group_id: str, name: str) -> GroupChange:
    g = s.groups.get(group_id)
    name = " ".join((name or "").split())[:NAME_MAX]
    if g is None or not name:
        raise GroupError("A group needs a name.")
    g.name = name
    return GroupChange(g, f"Renamed to {name}.")


def regroup(s: Session, keys: list[str]) -> GroupChange:
    """Students restored from the file with identical codes, as one group again.
    Each member keeps their own codes, adjustments and note; the group's note is
    the note they all share. Undone, and refused, if any comment would change."""
    keys = [k for k in s.keys if k in set(keys)]
    if len(keys) < 2:
        raise GroupError("A group needs at least two students.")
    groups, states = dict(s.groups), {k: deepcopy(s.state(k)) for k in keys}
    try:
        return _regroup(s, keys)
    except GroupError:
        s.groups = groups
        s.students.update(states)
        raise


def _regroup(s: Session, keys: list[str]) -> GroupChange:
    parts = [_as_member(s, k) for k in keys]                   # (sel, individual, note)
    shared = parts[0][0]
    if any(p[0] != shared for p in parts):
        raise GroupError("Those students don't have the same codes.")
    notes = {p[2] for p in parts}
    common = notes.pop() if len(notes) == 1 else ""
    for k, (_, individual, note) in zip(keys, parts):
        st = s.state(k)
        st.sel, st.note = {}, ""
        st.individual = individual
        st.own_note = "" if common else note
    g = Group(_new_id(s), next_group_name(s), keys, dict(shared), common, done=True,
              done_at=datetime.now().isoformat(timespec="seconds"))
    s.groups[g.id] = g
    changed = [s.name_of(k) for k in keys if mismatch(s, s.entry(k))]
    if changed:
        raise GroupError("Grouping them would change the comment for "
                         + ", ".join(changed) + ", so they were left as they are.")
    return GroupChange(g, f"Regrouped {len(keys)} students as {g.name}.", keys)


def _as_member(s: Session, key: str) -> tuple[dict, dict, str]:
    """(shared codes, own codes, note) for a student about to join a group, taking
    them out of any one-member group the rebuild made."""
    g = s.group_of(key)
    st = s.state(key)
    if g is None:
        return dict(st.sel), {}, st.note
    if len(g.members) > 1:
        raise GroupError(f"{s.name_of(key)} is already in {g.name}.")
    del s.groups[g.id]
    note = "\n".join(x.strip() for x in (g.note, st.own_note) if x and x.strip())
    return dict(g.sel), dict(st.individual), note
