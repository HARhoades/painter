"""Quizzes: the library folder, its drafts, and making a new one. Offline."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFileDialog, QFrame, QInputDialog, QLineEdit, QMessageBox, QPushButton, QVBoxLayout,
)

from painter.errors import InvalidInput, LibraryUnavailable, QuizFileError
from painter.gui.views import View
from painter.gui.widgets import (
    Banner, Card, Pill, SearchBox, button, clear, heading, hbox, label, restyle, source_folder_banner,
)
from painter.services.quiz_authoring import (
    check_drafts, create_draft, delete_draft, duplicate_draft, pushed_to,
)
from painter.storage.quizlib import QuizLibrary


class Ask:
    """The file dialogs this screen opens; tests replace them."""

    @staticmethod
    def folder(parent, start: str) -> str | None:
        return QFileDialog.getExistingDirectory(parent, "Choose the quiz library folder",
                                                start or str(Path.home())) or None

    @staticmethod
    def export_file(parent, start: str) -> str | None:
        path, _ = QFileDialog.getOpenFileName(
            parent, "Make a draft from a quiz export", start or str(Path.home()),
            "New Quiz exports (*_new-quiz.json);;JSON files (*.json)")
        return path or None


    @staticmethod
    def copy_title(parent, title: str) -> str | None:
        """The copy's title, or None if cancelled."""
        text, ok = QInputDialog.getText(
            parent, "Duplicate the quiz",
            f"A copy of “{title}”, with every question, setting and image.\n"
            "It is a new quiz in Canvas when pushed, not linked to the original.\n\n"
            "Title of the copy:", QLineEdit.Normal, f"{title} (copy)")
        return text if ok else None


    @staticmethod
    def delete_first(parent, title: str, courses: list[str]) -> bool:
        """Step 1 of 2: what deleting does. True to go on to step 2."""
        canvas = ("\n\nIt was pushed to " + "; ".join(courses) + ". The quiz in Canvas "
                  "is not deleted; Painter just won't know it any more."
                  if courses else "")
        box = QMessageBox(QMessageBox.Warning, "Delete the quiz",
                          f"Delete “{title}”?\n\nThis permanently removes the draft: every "
                          "question, setting and image, and its records of what was pushed "
                          f"to Canvas. It can't be undone.{canvas}", parent=parent)
        go = box.addButton("Continue…", QMessageBox.AcceptRole)
        box.setDefaultButton(box.addButton(QMessageBox.Cancel))
        box.exec()
        return box.clickedButton() is go

    @staticmethod
    def delete_final(parent, title: str) -> bool:
        """Step 2 of 2: the last chance. True deletes."""
        box = QMessageBox(QMessageBox.Critical, "Delete permanently?",
                          f"“{title}” will be deleted permanently. This is your last chance "
                          "to keep it.", parent=parent)
        go = box.addButton("Delete permanently", QMessageBox.DestructiveRole)
        if isinstance(go, QPushButton):
            restyle(go, role="danger")
        box.setDefaultButton(box.addButton("Keep it", QMessageBox.RejectRole))
        box.exec()
        return box.clickedButton() is go


def status_of(check) -> tuple[str, str]:
    """(pill kind, words) for one draft's row."""
    if check.error:
        return "bad", "Can't be read"
    n = len(check.blocking)
    if n:
        return "run", f"{n} to fix"
    if not check.doc["items"]:
        return "cached", "No questions yet"
    return "ok", "Ready"


class QuizzesLibraryView(View):
    name = "quizzes_library"
    section = "quizzes"
    title = "Quizzes"
    needs_canvas = False

    def __init__(self, win):
        super().__init__(win)
        self.page.addWidget(heading(
            "Quizzes", "Write New Quizzes here and check every question before it goes "
            "to Canvas. Nothing is sent until you choose Push to Canvas and confirm it.")[0])
        self.banner = Banner()
        self.page.addWidget(self.banner)
        self.folder_card = Card("secondary")
        self.page.addWidget(self.folder_card)
        self.new_card = self._new_card()
        self.page.addWidget(self.new_card)
        self.search = SearchBox("drafts")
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

    def _new_card(self) -> Card:
        card = Card()
        card.body.addWidget(label("New quiz", "h2"))
        self.new_title = QLineEdit()
        self.new_title.setPlaceholderText("Title, e.g. Hamlet Act 3 quiz")
        self.new_title.setAccessibleName("Title of the new quiz")
        self.new_title.returnPressed.connect(self.make_new)
        self.new_btn = button("＋ New quiz", "primary", self.make_new)
        self.export_btn = button("From an export file…", "", self.from_export,
                                 "Start from a quiz saved by `painter quiz export`")
        row = hbox(self.new_title, self.new_btn, self.export_btn)
        row.setStretch(0, 1)
        card.body.addLayout(row)
        return card

    # ---- the folder ----
    @property
    def root(self) -> str:
        return self.session.settings.quiz_library or ""

    def _folder(self) -> bool:
        """Show the folder card; True when the library is usable."""
        clear(self.folder_card.body)
        b = self.folder_card.body
        if not self.root:
            b.addWidget(label("Choose a quiz library folder", "h2"))
            b.addWidget(label("Each draft is a folder in it, holding quiz.json. Drafts hold "
                              "no student data, so the folder can be on OneDrive or in git.",
                              "muted", wrap=True))
            b.addLayout(hbox(button("Choose a folder…", "primary", self.choose_folder), None))
            return False
        here = Path(self.root).is_dir()
        b.addLayout(hbox(label(f"<b>Library folder</b><br>{self.root}", wrap=True),
                         button("Open folder", "", self._open_folder) if here else None,
                         button("Change folder…", "", self.choose_folder)))
        b.addWidget(source_folder_banner(self.root, "quizzes"))
        if not here:
            b.addWidget(Banner("attention", "The folder isn't there",
                               "If it's on a removable drive or OneDrive, make it available "
                               "and come back, or choose the folder again. Painter doesn't "
                               "use another folder instead."))
        return here

    def choose_folder(self):
        path = self.ask.folder(self, self.root)
        if path:
            self.session.settings.quiz_library = str(Path(path))
            self.session.save()
            self.banner.set("info")
            self.refresh()

    def _open_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(self.root))

    # ---- drafts ----
    def settings_closed(self, changed: set[str]) -> None:
        if "quiz_library" in changed:
            self.refresh()

    def enter(self, message: tuple | None = None, **kw):
        self.refresh()
        if message:
            self.banner.set(*message)

    def refresh(self):
        usable = self._folder()
        self.new_card.setVisible(usable)
        self.search.setVisible(usable)
        clear(self.list)
        self.rows = []
        if not usable:
            self.empty.setText("")
            return
        try:
            drafts = QuizLibrary(self.root).drafts()
        except (LibraryUnavailable, OSError) as exc:
            self.banner.set("error", "Can't read the library folder", str(exc))
            return
        checks = check_drafts([d.folder for d in drafts])
        for d, c in zip(drafts, checks):
            row = self._row(d, c)
            self.rows.append((row, d))
            self.list.addWidget(row)
        self.empty.setText("" if drafts else "No drafts yet. Make one above.")
        self._filter()

    def _row(self, d, check) -> QFrame:
        f = QFrame()
        f.setObjectName("row")
        kind, words = status_of(check)
        info = (f"<b style='font-size:15px'>{d.title}</b><br><span style='color:#5E574C'>"
                f"{d.items} question{'s' * (d.items != 1)} · {d.points:g} points · "
                f"{d.folder.name}</span>")
        if check.error:
            info += f"<br><span style='color:#5E574C'>{check.error}</span>"
        open_btn = button("Open", "secondary", lambda _=False, p=d.folder: self.open(p))
        open_btn.setAccessibleName(f"Open {d.title}")
        open_btn.setEnabled(not check.error)
        dup_btn = button("Duplicate…", "", lambda _=False, x=d: self.duplicate(x),
                         "Make a whole copy of this quiz under a new title")
        dup_btn.setAccessibleName(f"Duplicate {d.title}")
        dup_btn.setEnabled(not check.error)
        del_btn = button("Delete…", "danger", lambda _=False, x=d: self.delete(x),
                         "Delete this quiz permanently (asks twice)")
        del_btn.setAccessibleName(f"Delete {d.title}")
        f.setLayout(hbox(label(info, wrap=True), Pill(kind, words), del_btn, dup_btn, open_btn,
                         margins=(16, 10, 16, 10)))
        return f

    def _filter(self):
        shown = 0
        for row, d in self.rows:
            ok = self.search.matches(d.title, d.folder.name)
            row.setVisible(ok)
            shown += ok
        if self.rows and not shown:
            self.empty.setText("No drafts match the search.")
        elif self.rows:
            self.empty.setText("")

    def duplicate(self, draft) -> None:
        """Ask for the copy's title, then make the copy and show it in the list."""
        title = self.ask.copy_title(self, draft.title)
        if title is None:
            return
        if not title.strip():
            self.banner.set("attention", "The copy needs a title",
                            "Nothing was made. Choose Duplicate… again and give it a title.")
            return
        try:
            folder = duplicate_draft(self.root, draft.folder, title)
        except (InvalidInput, QuizFileError, LibraryUnavailable, OSError) as exc:
            self.banner.set("error", "The copy wasn't made", str(exc))
            return
        self.refresh()
        self.banner.set("ok", f"Made “{title.strip()}”",
                        f"A copy of “{draft.title}” in {folder.name}. Open it from the list "
                        "to edit it; it isn't linked to the original or to any course yet.")

    def _being_pushed(self, folder: Path) -> bool:
        """A push reads the draft's images and records what it did beside it, so
        the draft stays as it is until the push ends."""
        if self.win.views["quiz_push"].pushing != Path(folder):
            return False
        self.banner.set("attention", "This quiz is being pushed to Canvas",
                        "Wait for the push to finish, then try again.")
        return True

    def delete(self, draft) -> None:
        """Two confirmations, then the draft's folder is removed for good."""
        if self._being_pushed(draft.folder):
            return
        if not self.ask.delete_first(self, draft.title, pushed_to(draft.folder)):
            return
        if not self.ask.delete_final(self, draft.title):
            return
        try:
            delete_draft(self.root, draft.folder)
        except (QuizFileError, LibraryUnavailable, OSError) as exc:
            self.refresh()
            self.banner.set("error", "The quiz wasn't deleted", str(exc))
            return
        self.refresh()
        self.banner.set("info", f"Deleted “{draft.title}”",
                        "The draft and its images are gone from the library folder. Nothing "
                        "in Canvas was changed.")

    def open(self, folder: Path):
        if self._being_pushed(folder):
            return
        self.win.go("quiz_editor", path=Path(folder))

    def make_new(self):
        title = self.new_title.text().strip()
        if not title:
            self.banner.set("attention", "Give the quiz a title first", "")
            self.new_title.setFocus()
            return
        self._create(title=title)

    def from_export(self):
        path = self.ask.export_file(self, self.root)
        if path:
            self._create(export=Path(path))

    def _create(self, title: str | None = None, export: Path | None = None):
        try:
            folder = create_draft(self.root, title, export)
        except (InvalidInput, QuizFileError, LibraryUnavailable, OSError) as exc:
            self.banner.set("error", "The draft wasn't made", str(exc))
            return
        self.new_title.clear()
        self.banner.set("info")
        self.open(folder)
