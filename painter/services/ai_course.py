"""What a conversation can take from the open course: the class list, and what students
submitted. All of it is student information. No Qt."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re

from painter.domain.roster import Roster
from painter.services.roster_export import ROSTER_CSV_COLUMNS, roster_rows
from painter.services.submission_files import Node, SubmissionIndex, extract_member, openable
from painter.storage.tabular import csv_text

WHY = "it is about your students"


def class_list(roster: Roster, section_id: int | None = None) -> str:
    """The class list Painter saves for its other tools (formats/class-list.md), of one
    section or the whole course."""
    keep = None if section_id is None else roster.users_of_section.get(section_id, set())
    rows = roster_rows(roster, roster.instructors, keep,
                       {section_id} if section_id is not None else None)
    return csv_text(ROSTER_CSV_COLUMNS, rows)


@dataclass(frozen=True)
class Submitted:
    who: str
    node: Node

    @property
    def name(self) -> str:
        """Told apart from another student's file of the same name."""
        return f"{self.who} - {self.node.name}"


_STUDENT = re.compile(r"_\d+(__.*)?$")


def submitted(index: SubmissionIndex, people: dict[int, str] | None = None) -> list[Submitted]:
    """The files the Grade screen would list: these students' (Canvas id -> name), or
    everyone's, named as their folders are."""
    out = []
    for uid in people if people is not None else index.students:
        files = index.for_student(uid)
        for node, _ in openable(files.nodes):
            who = people[uid] if people is not None else _who(node, uid)
            out.append(Submitted(who, node))
    return out if people is not None else sorted(out, key=lambda x: x.name.casefold())


def _who(node: Node, uid: int) -> str:
    for part in reversed(node.path.parts):
        if re.search(rf"_{uid}(__|$)", part):
            return _STUDENT.sub("", part).replace("-", ", ", 1).replace("-", " ")
    return str(uid)


def on_disk(x: Submitted) -> Path:
    """The file to read; one still in an archive is taken out first, as the Grade
    screen does."""
    return x.node.path if x.node.member is None else extract_member(x.node.path, x.node.member)
