"""Settings › Quizzes: the quiz library folder."""
from __future__ import annotations

from pathlib import Path

from painter.gui.widgets import Banner, Card, FolderPicker, label, show_source_folder

HINT = ("Where quiz drafts are kept: one folder per draft, each holding quiz.json. "
        "Drafts hold no student data, so the folder can be on OneDrive or in git. "
        "If it's missing later, Painter says so; it never uses another folder instead.")


class QuizPrefs(Card):
    """The card; the folder is saved as soon as it's typed or chosen."""

    def __init__(self, session):
        super().__init__(padding=22)
        self.session = session
        self.body.addWidget(label("Quizzes", "h2"))
        self.body.addWidget(label("<b>Quiz library folder</b>"))
        self.folder = FolderPicker("Choose the quiz library folder")
        self.folder.changed.connect(self._save)
        self.body.addWidget(self.folder)
        self.where = Banner()
        self.body.addWidget(self.where)
        self.body.addWidget(label(HINT, "muted", wrap=True))

    def load(self) -> None:
        self.folder.blockSignals(True)
        self.folder.edit.blockSignals(True)
        self.folder.set_path(self.session.settings.quiz_library)
        self.folder.edit.blockSignals(False)
        self.folder.blockSignals(False)
        show_source_folder(self.where, self.session.settings.quiz_library, "quizzes")

    def _save(self, text: str):
        text = text.strip()
        self.session.settings.quiz_library = str(Path(text)) if text else ""
        self.session.save()
        show_source_folder(self.where, text, "quizzes")
