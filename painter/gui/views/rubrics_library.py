"""Rubrics (rubric authoring R2): the rubric folder, its rubrics, and making a new
one. Offline. Opening a rubric goes to the rubric editor.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox, QDoubleSpinBox, QFileDialog, QFrame, QInputDialog, QLineEdit, QMessageBox,
    QVBoxLayout,
)

from painter.errors import InvalidInput, LibraryUnavailable, RubricFileError
from painter.gui.rubric_prefs import suggested_folder
from painter.gui.views import View
from painter.gui.widgets import (
    Banner, Card, Pill, SearchBox, button, clear, heading, hbox, label,
    source_folder_banner,
)
from painter.services.rubric_authoring import (
    CODES, EMPTY, INSTRUCTOR_SCORED, NewRubric, delete_rubric, duplicate_rubric, new_rubric,
    course_prefix, rename_rubric, suggest_id,
)
from painter.services.rubric_usage import grades_roots, scan_usage
from painter.storage.rubriclib import RubricLibrary, next_term_id

STARTS = ((CODES, "Deduction codes in capped categories"),
          (INSTRUCTOR_SCORED, "Instructor-scored categories, with an off-the-top "
                              "Administrative category"),
          (EMPTY, "Empty: no categories yet"))


class Ask:
    """The dialogs this screen opens; tests replace them."""

    @staticmethod
    def folder(parent, start: str) -> str | None:
        return QFileDialog.getExistingDirectory(parent, "Choose the rubric folder",
                                                start or str(Path.home())) or None

    @staticmethod
    def text(parent, title: str, prompt: str, value: str) -> str | None:
        text, ok = QInputDialog.getText(parent, title, prompt, QLineEdit.Normal, value)
        return text.strip() if ok and text.strip() else None

    @staticmethod
    def confirm(parent, title: str, text: str, yes: str) -> bool:
        box = QMessageBox(QMessageBox.Question, title, text, parent=parent)
        y = box.addButton(yes, QMessageBox.AcceptRole)
        box.addButton(QMessageBox.Cancel)
        box.exec()
        return box.clickedButton() is y


def status_of(row) -> tuple[str, str]:
    """(pill kind, words) for one rubric's row."""
    if row.problem:
        return "bad", "Can't be read"
    if row.errors:
        return "bad", f"{row.errors} problem{'s' * (row.errors != 1)}"
    if row.warnings:
        return "check", f"Ready · {row.warnings} to look at"
    return "ok", "Ready"


class RubricsLibraryView(View):
    name = "rubrics_library"
    section = "rubrics"
    title = "Rubrics"
    needs_canvas = False

    def __init__(self, win):
        super().__init__(win)
        self.page.addWidget(heading(
            "Rubrics", "Write the rubrics you grade with: categories, codes and the rules "
            "between them, checked as you go. Rubrics hold no student data.")[0])
        self.banner = Banner()
        self.page.addWidget(self.banner)
        self.folder_card = Card("secondary")
        self.page.addWidget(self.folder_card)
        self.new_card = self._new_card()
        self.page.addWidget(self.new_card)
        self.search = SearchBox("rubrics (title, id, file)")
        self.search.textChanged.connect(lambda _: self._filter())
        self.page.addWidget(self.search)
        self.list = QVBoxLayout()
        self.list.setSpacing(10)
        self.page.addLayout(self.list)
        self.empty = label("", "muted", wrap=True)
        self.page.addWidget(self.empty)
        self.page.addStretch(1)
        self.ask = Ask
        self.rows: list[tuple[QFrame, object]] = []
        self._id_typed = False

    # ---- new ----
    def _new_card(self) -> Card:
        card = Card()
        card.body.addWidget(label("New rubric", "h2"))
        self.new_title = QLineEdit()
        self.new_title.setPlaceholderText("Title, e.g. SI105 Lab 4")
        self.new_title.setAccessibleName("Title of the new rubric")
        self.new_title.textEdited.connect(self._suggest_id)
        self.new_id = QLineEdit()
        self.new_id.setPlaceholderText("Id, e.g. SI105-AY27-1-lab-4")
        self.new_id.setAccessibleName("Id of the new rubric")
        self.new_id.setToolTip("Grading sessions, records and saved notes are kept by it, "
                               "so it is fixed once the rubric is used.")
        self.new_id.textEdited.connect(lambda _: setattr(self, "_id_typed", True))
        self.new_points = QDoubleSpinBox()
        self.new_points.setRange(1, 10000)
        self.new_points.setDecimals(2)
        self.new_points.setValue(100)
        self.new_points.setAccessibleName("Total points")
        self.new_start = QComboBox()
        self.new_start.setAccessibleName("Start from")
        for value, text in STARTS:
            self.new_start.addItem(text, value)
        self.new_btn = button("＋ New rubric", "primary", self.make_new)
        self.draft_btn = button("Draft with a model…", "", self.draft,
                                "Ask a model you have set up to write a first version. It "
                                "opens in Ask a model.")
        row = hbox(self.new_title, self.new_id, label("Points"), self.new_points)
        row.setStretch(0, 2)
        row.setStretch(1, 2)
        card.body.addLayout(row)
        card.body.addLayout(hbox(label("Start with"), self.new_start, None, self.draft_btn,
                                   self.new_btn))
        return card

    def _suggest_id(self, title: str) -> None:
        """Until an id is typed: the course number, academic year and semester of the
        course open in the window, then the title (AI105-AY27-1-lab-4)."""
        if self._id_typed:
            return
        c = self.session.course
        prefix = course_prefix(getattr(c, "code", ""), getattr(c, "name", ""),
                               getattr(c, "term", "")) if c else ""
        self.new_id.setText(suggest_id(prefix, title) if title.strip() else "")

    def draft(self) -> None:
        """A conversation that asks for a rubric, with the title typed, if any."""
        title = self.new_title.text().strip()
        self.win.go("ask_model", category="rubric",
                    called=f"Rubric: {title}" if title else "Rubric draft")

    def make_new(self) -> None:
        title = self.new_title.text().strip()
        if not title:
            self.banner.set("info", "Give the rubric a title first", "")
            self.new_title.setFocus()
            return
        try:
            path = new_rubric(NewRubric(Path(self.root), title, self.new_id.text().strip(),
                                        self.new_points.value(), self.new_start.currentData()))
        except (InvalidInput, RubricFileError, LibraryUnavailable, OSError) as exc:
            self.banner.set("error", "The rubric wasn't made", str(exc))
            return
        self.new_title.clear()
        self.new_id.clear()
        self._id_typed = False
        self.banner.set("info")
        self.open(path)

    # ---- the folder ----
    @property
    def root(self) -> str:
        return self.session.settings.rubric_library or ""

    def _folder(self) -> bool:
        """Show the folder card; True when the folder is usable."""
        clear(self.folder_card.body)
        b = self.folder_card.body
        if not self.root:
            b.addWidget(label("Choose a rubric folder", "h2"))
            b.addWidget(label("One file per rubric. Keep it beside the quiz library, not in "
                              "it; it can be on OneDrive or in git.", "muted", wrap=True))
            suggestion = suggested_folder(self.session.settings)
            use = button(f"Use {suggestion}", "secondary", self._use_suggested) \
                if suggestion else None
            b.addLayout(hbox(button("Choose a folder…", "primary", self.choose_folder), use,
                             None))
            return False
        here = Path(self.root).is_dir()
        b.addLayout(hbox(label(f"<b>Rubric folder</b><br>{self.root}", wrap=True),
                         button("Open folder", "", self._open_folder) if here else None,
                         button("Change folder…", "", self.choose_folder)))
        b.addWidget(source_folder_banner(self.root, "rubrics"))
        if not here:
            b.addWidget(Banner("error", "The folder isn't there",
                               "If it's on a removable drive or OneDrive, make it available "
                               "and come back, or choose the folder again. Painter doesn't "
                               "use another folder instead."))
        return here

    def _set_folder(self, path: Path) -> None:
        self.session.settings.rubric_library = str(path)
        self.session.save()
        self.banner.set("info")
        self.refresh()

    def choose_folder(self) -> None:
        path = self.ask.folder(self, self.root)
        if path:
            self._set_folder(Path(path))

    def _use_suggested(self) -> None:
        path = Path(suggested_folder(self.session.settings))
        path.mkdir(parents=True, exist_ok=True)
        self._set_folder(path)

    def _open_folder(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(self.root))

    # ---- the list ----
    def settings_closed(self, changed: set[str]) -> None:
        if "rubric_library" in changed:
            self.refresh()

    def enter(self, message: tuple | None = None, **kw):
        self.refresh()
        if message:
            self.banner.set(*message)

    def refresh(self) -> None:
        usable = self._folder()
        self.new_card.setVisible(usable)
        self.search.setVisible(usable)
        clear(self.list)
        self.rows = []
        if not usable:
            self.empty.setText("")
            return
        try:
            found = RubricLibrary(self.root).rubrics()
        except (LibraryUnavailable, OSError) as exc:
            self.banner.set("error", "Can't read the rubric folder", str(exc))
            return
        s = self.session.settings
        index = scan_usage(s, grades_roots(s, self.session.grades_root))
        for r in found:
            row = self._row(r, index.of(r.path, r.id) if not r.problem else None, found)
            self.rows.append((row, r))
            self.list.addWidget(row)
        self.empty.setText("" if found else "No rubrics yet. Make one above.")
        self._filter()

    def _row(self, r, usage, everyone) -> QFrame:
        f = QFrame()
        f.setObjectName("row")
        kind, words = status_of(r)
        meta = (f"{r.points:g} points · {r.categories} categor{'ies' if r.categories != 1 else 'y'}"
                f" · {r.codes} codes · {r.path.name}" if not r.problem else r.path.name)
        info = (f"<b style='font-size:15px'>{r.title}</b><br><span style='color:#5E574C'>"
                f"{meta}{' · ' + r.id if r.id else ''}</span>")
        if r.problem:
            info += f"<br><span style='color:#5E574C'>{r.problem}</span>"
        pills = [Pill(kind, words)]
        if usage is not None and usage.in_use:
            pills.append(Pill("cached", "In use"))
            pills[-1].setToolTip(usage.text())
        if not r.problem and not r.painter_format:
            pills.append(Pill("cached", "Browser grader file"))
        twins = [o for o in everyone if o is not r and o.id and o.id == r.id and not o.problem]
        if any(o.hash != r.hash for o in twins):
            pills.append(Pill("check", "Same id as another rubric"))
            pills[-1].setToolTip("They would share grading sessions and saved notes: "
                                 + ", ".join(o.path.name for o in twins))
        elif twins:
            pills.append(Pill("cached", "Copy of " + twins[0].path.name))
        buttons = [button("Open", "secondary", lambda _=False, p=r.path: self.open(p)),
                   button("Duplicate…", "", lambda _=False, x=r: self.duplicate(x)),
                   button("Rename…", "", lambda _=False, x=r: self.rename(x)),
                   button("Delete", "", lambda _=False, x=r, u=usage: self.delete(x, u))]
        for b in buttons:
            b.setAccessibleName(f"{b.text().rstrip('…')} {r.title}")
            b.setEnabled(not r.problem or b.text() == "Delete")
        f.setLayout(hbox(label(info, wrap=True), *pills, *buttons, margins=(16, 10, 16, 10)))
        f.layout().setStretch(0, 1)
        return f

    def _filter(self) -> None:
        shown = 0
        for row, r in self.rows:
            ok = self.search.matches(r.title, r.id, r.path.name)
            row.setVisible(ok)
            shown += ok
        if self.rows and not shown:
            self.empty.setText("No rubrics match the search.")
        elif self.rows:
            self.empty.setText("")

    # ---- actions ----
    def open(self, path: Path) -> None:
        self.win.go("rubric_editor", path=Path(path), back=("rubrics_library", {}))

    def duplicate(self, r) -> None:
        title = self.ask.text(self, "Duplicate", "Title of the copy:", f"{r.title} (copy)")
        if not title:
            return
        rid = self.ask.text(self, "Duplicate", "Id of the copy:", next_term_id(r.id))
        if not rid:
            return
        try:
            path = duplicate_rubric(r.path, Path(self.root), title, rid)
        except (InvalidInput, RubricFileError, LibraryUnavailable, OSError) as exc:
            self.banner.set("error", "Not copied", str(exc))
            return
        self.refresh()
        self.banner.set("ok", f"Copied to {path.name}", "It names the original as its source; "
                        "its saved notes were copied too.")

    def rename(self, r) -> None:
        title = self.ask.text(self, "Rename", "New title:", r.title)
        if not title or title == r.title:
            return
        try:
            path = rename_rubric(self.session.settings, r.path, Path(self.root), title)
        except (InvalidInput, RubricFileError, LibraryUnavailable, OSError) as exc:
            self.banner.set("error", "Not renamed", str(exc))
            return
        self.session.save()
        self.refresh()
        self.banner.set("ok", f"Renamed to {path.name}", "The id stays, so grading sessions, "
                        "records and saved notes still match.")

    def delete(self, r, usage) -> None:
        used = f" It is in use ({usage.text().lower()}); " \
               "grading already done keeps its own copy." if usage and usage.in_use else ""
        if not self.ask.confirm(self, "Delete the rubric?",
                                f"Move {r.path.name} to the _deleted folder inside the rubric "
                                f"folder?{used} Nothing is removed.", "Move to _deleted"):
            return
        try:
            gone = delete_rubric(r.path, Path(self.root))
        except (LibraryUnavailable, OSError) as exc:
            self.banner.set("error", "Not deleted", str(exc))
            return
        self.refresh()
        self.banner.set("ok", f"Moved to {gone.parent.name}/{gone.name}")
