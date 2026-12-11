"""Settings › Rubrics: the rubric folder (beside the quiz library, not in it)."""
from __future__ import annotations

from pathlib import Path

from painter.gui.widgets import Card, FolderPicker, button, hbox, label

HINT = ("Where your rubric files are kept (.json, Painter's format or the browser "
        "grader's). Rubrics hold no student data, so the folder can be on OneDrive or in "
        "git. It's a folder of its own: keep it beside the quiz library, not inside it.")


def suggested_folder(settings) -> str:
    """A Rubrics folder beside the quiz library, if a library is set."""
    lib = (settings.quiz_library or "").strip()
    return str(Path(lib).parent / "Rubrics") if lib else ""


class RubricPrefs(Card):
    """The card; the folder is saved as soon as it's typed or chosen."""

    def __init__(self, session):
        super().__init__(padding=22)
        self.session = session
        self.body.addWidget(label("Rubrics", "h2"))
        self.body.addWidget(label("<b>Rubric folder</b>"))
        self.folder = FolderPicker("Choose the rubric folder")
        self.folder.changed.connect(self._save)
        self.body.addWidget(self.folder)
        self.suggest = button("", "link", self._use_suggestion)
        self.body.addLayout(hbox(self.suggest, None))
        self.body.addWidget(label(HINT, "muted", wrap=True))

    def load(self) -> None:
        self.folder.blockSignals(True)
        self.folder.edit.blockSignals(True)
        self.folder.set_path(self.session.settings.rubric_library)
        self.folder.edit.blockSignals(False)
        self.folder.blockSignals(False)
        self._show_suggestion()

    def _show_suggestion(self):
        s = suggested_folder(self.session.settings)
        self.suggest.setText(f"Use {s}")
        self.suggest.setVisible(bool(s) and not self.session.settings.rubric_library)

    def _use_suggestion(self):
        path = Path(suggested_folder(self.session.settings))
        path.mkdir(parents=True, exist_ok=True)
        self.folder.set_path(str(path))

    def _save(self, text: str):
        text = text.strip()
        self.session.settings.rubric_library = str(Path(text)) if text else ""
        self.session.save()
        self._show_suggestion()
