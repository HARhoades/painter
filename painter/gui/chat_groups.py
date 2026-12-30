"""Groups of conversations in Ask a model: the headings in the list, and the line that
says which group the open conversation is in.

A group is only a name (with an assignment, if it was made for one) in each of its
conversations' own files. It is there while a conversation is in it.
"""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QInputDialog, QMenu, QWidget

from painter.gui.widgets import button, hbox, plain
from painter.services import ai_prompts as groups

PINNED, REST, STUDENTS = "Pinned", "Not in a group", "Students"
LONGEST = 80
SHOWN = 26                             # letters of a name on the line under the title


def ask_name(parent, title: str, name: str) -> str:
    """The name typed, or "" if none was."""
    text, ok = QInputDialog.getText(parent, title, "Name of the group", text=name)
    return " ".join(text.split())[:LONGEST] if ok else ""


def short(name: str) -> str:
    return plain(name if len(name) <= SHOWN else name[:SHOWN - 1] + "…")


@dataclass(frozen=True)
class Heading:
    """A line over some conversations. group: its name, or "" for the other two."""
    text: str
    group: str = ""
    sent: int = 0
    received: int = 0
    under: str = ""                    # the group it is a part of; starts folded

    @property
    def key(self) -> str:
        return f"{self.under}\n{STUDENTS}" if self.under else self.text


def _students_last(name: str, rows: list) -> list:
    """A group's conversations; those about one student or group under a line of their
    own, because grading makes many."""
    some = [s for s in rows if s.whose.get("students")]
    return [s for s in rows if s not in some] + (
        [Heading(f"{STUDENTS} ({len(some)})", under=name), *some] if some else [])


def arranged(rows) -> list:
    """The conversations under headings: pinned ones, each group (the last used first),
    then the rest. Without groups there are no headings."""
    there = groups.groups(rows)
    if not there:
        return list(rows)
    parts = [(Heading(PINNED), [s for s in rows if s.pinned])]
    for name in there:
        parts.append((Heading(name, name, *groups.totals(rows, name)),
                      _students_last(name, [s for s in rows if s.group.get("name") == name
                                            and not s.pinned])))
    parts.append((Heading(REST), [s for s in rows if not s.group and not s.pinned]))
    return [x for head, some in parts if some or head.group for x in (head, *some)]


class GroupLine(QWidget):
    """Which group the open conversation is in, and a suggestion if it could join its
    assignment's."""
    chosen = Signal(dict)              # the group to be in; {}: none

    def __init__(self):
        super().__init__()
        self.ask_name = ask_name                   # tests replace it
        self.there: dict[str, dict] = {}
        self.place: dict = {}
        self.group: dict = {}
        self.menu = None
        self.btn = button("", "link", self._open)
        self.join = button("", "link", lambda: self.chosen.emit(self.offered))
        self.offered: dict = {}
        self.setLayout(hbox(self.btn, self.join, None, spacing=14))

    def show_for(self, conv, rows) -> None:
        self.there, self.place, self.group = groups.groups(rows), conv.place, conv.group
        name = self.group.get("name", "")
        self.btn.setText(f"Group: {short(name) if name else 'none'} ▾")
        self.btn.setToolTip(f"{name}\n" + (f"For {self.group['assignment']}, "
                                          f"{self.group.get('course', '')}"
                                          if self.group.get("assignment") else "")
                            if name else "Keep conversations about one thing together")
        self.offered = groups.suggested(self.place, self.group, self.there)
        offer = self.offered.get("name", "")
        self.join.setText(f"Add to “{short(offer)}”")
        self.join.setToolTip("" if offer in self.there else "Makes a group for the assignment "
                             "its instructions are from")
        self.join.setVisible(bool(offer))

    def _open(self) -> None:
        self.menu = self.choices()
        self.menu.popup(self.btn.mapToGlobal(self.btn.rect().bottomLeft()))

    def choices(self) -> QMenu:
        menu = QMenu(self)
        for name, g in self.there.items():
            act = menu.addAction(plain(name), lambda g=g: self.chosen.emit(g))
            act.setCheckable(True)
            act.setChecked(name == self.group.get("name"))
        if self.there:
            menu.addSeparator()
        menu.addAction("New group…", self.new)
        if self.group:
            menu.addAction("Take it out of the group", lambda: self.chosen.emit({}))
        return menu

    def new(self) -> None:
        """A new group, for the assignment this conversation is about if it has one. A
        name that's there already means that group."""
        name = self.ask_name(self, "New group", self.offered.get("name", ""))
        if name:
            self.chosen.emit(self.there.get(name) or groups.new_group(name, self.place))
