"""Choosing something Painter has for a model: an assignment's instructions from Canvas,
or a rubric from the rubric folder."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QListWidget, QListWidgetItem, QVBoxLayout

from painter.errors import PainterError
from painter.gui.widgets import Banner, SearchBox, button, hbox, label, show_problem
from painter.gui.worker import TaskRunner
from painter.services.assignment_text import Instructions, instructions
from painter.services.snapshots import assignments_from_data, assignments_to_data
from painter.services.submissions import assignment_listing
from painter.storage.rubriclib import RubricLibrary


class Picker(QDialog):
    """A list to choose one thing from, with a search."""

    def __init__(self, parent, title: str, hint: str, what: str, yes: str):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(560, 520)
        self.lay = QVBoxLayout(self)
        self.lay.addWidget(label(hint, "muted", wrap=True))
        self.banner = Banner()
        for part in (self.banner.title, self.banner.text):
            part.setTextFormat(Qt.PlainText)
        self.lay.addWidget(self.banner)
        self.search = SearchBox(what)
        self.search.textChanged.connect(lambda _: self._filter())
        self.lay.addWidget(self.search)
        self.list = QListWidget()
        self.list.setAccessibleName(title)
        self.list.currentItemChanged.connect(lambda *_: self._buttons())
        self.list.itemDoubleClicked.connect(lambda _: self.choose())
        self.lay.addWidget(self.list, 1)
        self.yes = button(yes, "primary", self.choose)
        self.no = button("Cancel", "", self.reject)
        self.foot = hbox(None, self.no, self.yes)
        self.lay.addLayout(self.foot)
        self.busy = False
        self._buttons()

    def fill(self, rows) -> None:
        """rows: (text, value)."""
        self.list.clear()
        for text, value in rows:
            it = QListWidgetItem(text)
            it.setData(Qt.UserRole, value)
            self.list.addItem(it)
        self._filter()
        self._buttons()

    def _filter(self) -> None:
        for i in range(self.list.count()):
            self.list.item(i).setHidden(not self.search.matches(self.list.item(i).text()))

    def _buttons(self) -> None:
        it = self.list.currentItem()
        self.yes.setEnabled(not self.busy and it is not None and not it.isHidden())

    def value(self):
        it = self.list.currentItem()
        return it.data(Qt.UserRole) if it is not None else None

    def choose(self) -> None:
        raise NotImplementedError


class AssignmentPicker(Picker):
    """The open course's assignments; .got is the instructions of the one chosen."""

    def __init__(self, parent, session, needs_text: bool = True):
        """needs_text False: one without instructions will do, for its name and points."""
        super().__init__(parent, "Instructions from Canvas" if needs_text else
                         "Which assignment is it for?",
                         f"{session.course.name}. Painter reads the assignment's instructions "
                         "and points: no dates, students or grades.", "assignments",
                         "Add the instructions" if needs_text else "Use this assignment")
        self.needs_text = needs_text
        self.session, self.course = session, session.course
        self.got: Instructions | None = None
        self.refresh_btn = button("Refresh the list", "link", self.refresh)
        self.foot.insertWidget(0, self.refresh_btn)
        self.runner = TaskRunner(self)
        self.runner.finished.connect(self._done)
        self.runner.failed.connect(self._failed)
        entry = session.cached("assignments", self.course.id)
        try:
            self._show(assignments_from_data(entry.data))
        except (KeyError, TypeError, ValueError, AttributeError):    # none kept, or damaged
            self.refresh()

    def _show(self, items) -> None:
        self.fill([(a.name, a.id) for a in items])

    def _start(self, words: str, fn, *args) -> None:
        self.busy = True
        self.refresh_btn.setEnabled(False)
        self.banner.clear_actions()
        self.banner.set("info", words)
        self._buttons()
        self.runner.start(fn, self.session.task_canvas(), self.course.id, *args)

    def refresh(self) -> None:
        if not self.runner.running:
            self.tz = (self.session.settings.options or {}).get("tz") or None
            self._start("Asking Canvas for the assignments…", assignment_listing, self.tz)

    def choose(self) -> None:
        if self.value() is not None and not self.runner.running:
            self._start("Reading the instructions…", instructions, self.value())

    def _idle(self) -> None:
        self.busy = False
        self.refresh_btn.setEnabled(True)
        self._buttons()

    def _done(self, result) -> None:
        self._idle()
        self.banner.set("info")
        if isinstance(result, list):
            self.session.remember("assignments", self.course.id,
                                  assignments_to_data(result, self.tz))
            self._show(result)
        elif not result.text and self.needs_text:
            self.banner.set("attention", f"{result.name} has no instructions in Canvas",
                            "They may be in a file or on a page. Add that as a file instead.")
        else:
            self.got = result
            self.accept()

    def _failed(self, exc) -> None:
        self._idle()
        show_problem(self.banner, exc)

    def reject(self) -> None:
        self.runner.cancel()
        super().reject()


class RubricPicker(Picker):
    """The rubric folder's rubrics; .path is the one chosen."""

    def __init__(self, parent, folder: str):
        super().__init__(parent, "An older rubric", "The model gets the file as it is. A rubric "
                         "holds no student information.", "rubrics", "Add the rubric")
        self.path: Path | None = None
        try:
            found = [r for r in RubricLibrary(folder).rubrics() if not r.problem]
        except (PainterError, OSError) as exc:
            self.banner.set("attention", "Your rubrics can't be listed", str(exc))
            return
        self.fill([(f"{r.title}  ({r.path.name})", str(r.path)) for r in found])
        if not found:
            self.banner.set("info", "There are no rubrics in your rubric folder yet")

    def choose(self) -> None:
        if self.value() is not None:
            self.path = Path(self.value())
            self.accept()
