"""Saved prompts beside the message box: the menu, saving one, and the list of a
conversation's earlier versions."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QLineEdit, QListWidget, QListWidgetItem, QMenu, QPlainTextEdit,
    QVBoxLayout,
)

from painter.errors import PainterError
from painter.gui.chat_text import when
from painter.gui.file_viewers import open_folder
from painter.gui.widgets import Banner, FolderPicker, button, hbox, label, plain
from painter.llm import conversation as cv
from painter.services.ai_categories import INSTRUCTIONS, category
from painter.services.ai_prompts import FILL_INS
from painter.storage import promptlib


def prompt_menu(pane, prompts) -> QMenu:
    """The saved prompts; then saving this message as one, and their folder."""
    menu = QMenu(pane)
    menu.setToolTipsVisible(True)
    for p in prompts:
        act = menu.addAction(plain(p.name), lambda p=p: pane.use_prompt(p))
        act.setToolTip(p.problem or p.text[:300])
        act.setEnabled(not p.problem)
        if p.problem:
            act.setText(plain(f"{p.name} (can't be used)"))
    menu.addSeparator()
    save = menu.addAction("Save this message as a prompt…", pane.save_prompt)
    save.setEnabled(bool(pane.box.toPlainText().strip() or pane.conv.exchanges))
    folder = pane.session.settings.prompt_folder
    if folder and Path(folder).is_dir():
        menu.addAction("Open the prompt folder", lambda: open_folder(Path(folder)))
    return menu


def suggested_folder(settings) -> str:
    """A Prompts folder beside the rubrics or the quizzes, if either has one."""
    beside = settings.rubric_library or settings.quiz_library
    return str(Path(beside).parent / "Prompts") if beside else ""


class SavePrompt(QDialog):
    """A message as a prompt: its name, its text with fill-ins, and what it asks for."""

    def __init__(self, parent, session, text: str, category_name: str, conv: cv.Conversation):
        super().__init__(parent)
        self.session, self.category = session, category_name
        self.path: Path | None = None
        self.sure = ""                             # the name it was asked to replace
        self.setWindowTitle("Save as a prompt")
        self.resize(620, 520)
        lay = QVBoxLayout(self)
        lay.addWidget(label("Prompts are text files that can be shared. Leave out anything about "
                            "a student.", "muted", wrap=True))
        self.banner = Banner()
        for part in (self.banner.title, self.banner.text):
            part.setTextFormat(Qt.PlainText)
        lay.addWidget(self.banner)
        if conv.student_info:
            self.banner.set("attention", "This conversation contains student information",
                            "Check that the message has none before you save it.")
        lay.addWidget(label("<b>Name</b>"))
        self.name = QLineEdit()
        self.name.setAccessibleName("Name of the prompt")
        self.name.setMaxLength(promptlib.LONGEST_NAME)
        lay.addWidget(self.name)
        lay.addWidget(label("<b>Message</b>"))
        self.text = QPlainTextEdit(text)
        self.text.setObjectName("message")
        self.text.setAccessibleName("Message of the prompt")
        self.text.setTabChangesFocus(True)
        lay.addWidget(self.text, 1)
        lay.addLayout(hbox(label("Fill in each time:", "muted"), *[
            button("{" + k + "}", "link", lambda _=False, k=k: self._put(k), f"Puts in {what}")
            for k, what in FILL_INS.items()], None))
        self.instructions = QCheckBox("Ask for the assignment and add its instructions")
        self.instructions.setChecked(any(f.role == INSTRUCTIONS for f in conv.files))
        lay.addWidget(self.instructions)
        cat = category(category_name)
        if cat.format is not None:
            lay.addWidget(label(f"Its category, {cat.title}, and that format's document go with "
                                "it.", "muted", wrap=True))
        self.folder = None
        if not session.settings.prompt_folder:
            lay.addWidget(label("<b>Folder for your prompts</b>"))
            self.folder = FolderPicker("Choose the prompt folder")
            self.folder.set_path(suggested_folder(session.settings))
            lay.addWidget(self.folder)
        self.save_btn = button("Save", "primary", self.save)
        lay.addLayout(hbox(None, button("Cancel", "", self.reject), self.save_btn))
        self.name.setFocus()

    def _put(self, name: str) -> None:
        self.text.textCursor().insertText("{" + name + "}")
        self.text.setFocus()

    def save(self) -> None:
        folder = self.session.settings.prompt_folder or (self.folder.path() if self.folder else "")
        if not folder.strip():
            self.banner.set("attention", "Choose a folder for your prompts first")
            return
        name = " ".join(self.name.text().split())
        p = promptlib.Prompt(name, self.text.toPlainText(), self.category,
                             (INSTRUCTIONS,) if self.instructions.isChecked() else ())
        try:
            if self.folder is not None:
                Path(folder).mkdir(parents=True, exist_ok=True)
            self.path = promptlib.save(folder, p, replace=bool(name) and self.sure == name)
        except promptlib.PromptExists as exc:
            self.sure = name
            self.banner.set("attention", str(exc), "Press Replace to save over it, or change "
                            "the name.")
            self.save_btn.setText("Replace")
            self.name.textChanged.connect(self._renamed)
            return
        except (PainterError, OSError) as exc:
            self.banner.set("error", "The prompt wasn't saved", str(exc))
            return
        if self.folder is not None:
            self.session.settings.prompt_folder = str(Path(folder))
            self.session.save()
        self.accept()

    def _renamed(self, _text: str) -> None:
        self.sure = ""
        self.save_btn.setText("Save")
        self.banner.set("info")


class VersionsDialog(QDialog):
    """The conversation as it was before each change, newest first, to read or to go
    back to."""

    def __init__(self, parent, conv: cv.Conversation, can_go_back: bool):
        super().__init__(parent)
        self.conv = conv
        self.setWindowTitle("Earlier versions")
        self.resize(760, 640)
        lay = QVBoxLayout(self)
        lay.addWidget(label("Each is the conversation as it was before you changed a message.",
                            "muted", wrap=True))
        self.list = QListWidget()
        self.list.setAccessibleName("Earlier versions")
        self.list.setMaximumHeight(150)
        for v in reversed(conv.versions):
            asked = cv.version_of(conv, v)
            n = len(asked)
            last = cv.title_from(asked[-1].text) if asked else ""
            it = QListWidgetItem(f"Until {when(v.at)} · {n} message{'s' * (n != 1)} · “{last}”")
            it.setData(Qt.UserRole, v)
            self.list.addItem(it)
        lay.addWidget(self.list)
        self.text = QPlainTextEdit()
        self.text.setObjectName("filetext")
        self.text.setReadOnly(True)
        lay.addWidget(self.text, 1)
        self.back_btn = button("Go back to this version", "secondary", self.accept,
                               "Carries on from it. The conversation as it is now becomes an "
                               "earlier version")
        self.back_btn.setEnabled(can_go_back)
        lay.addLayout(hbox(self.back_btn, None, button("Close", "primary", self.reject)))
        self.list.currentItemChanged.connect(lambda *_: self._read())
        self.list.setCurrentRow(0)

    def chosen(self) -> cv.Version:
        return self.list.currentItem().data(Qt.UserRole)

    def _read(self) -> None:
        self.text.setPlainText(cv.as_read(cv.version_of(self.conv, self.chosen())))
