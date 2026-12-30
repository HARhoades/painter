"""Settings › Prompts: the folder saved prompts are kept in."""
from __future__ import annotations

from pathlib import Path

from painter.gui.chat_prompts import suggested_folder
from painter.gui.widgets import (
    Banner, Card, FolderPicker, button, hbox, label, show_source_folder,
)

HINT = ("Where prompts you save for models are kept, a text file each. They hold no student "
        "information and no keys, so the folder can be on OneDrive or shared.")


class PromptPrefs(Card):
    """The card; the folder is saved as soon as it's typed or chosen."""

    def __init__(self, session):
        super().__init__(padding=22)
        self.session = session
        self.body.addWidget(label("Prompts", "h2"))
        self.body.addWidget(label("<b>Prompt folder</b>"))
        self.folder = FolderPicker("Choose the prompt folder")
        self.folder.changed.connect(self._save)
        self.body.addWidget(self.folder)
        self.where = Banner()
        self.body.addWidget(self.where)
        self.suggest = button("", "link", self._use_suggestion)
        self.body.addLayout(hbox(self.suggest, None))
        self.body.addWidget(label(HINT, "muted", wrap=True))

    def load(self) -> None:
        self.folder.blockSignals(True)
        self.folder.edit.blockSignals(True)
        self.folder.set_path(self.session.settings.prompt_folder)
        self.folder.edit.blockSignals(False)
        self.folder.blockSignals(False)
        self._show()

    def _show(self) -> None:
        now, s = self.session.settings.prompt_folder, suggested_folder(self.session.settings)
        show_source_folder(self.where, now, "prompts")
        self.suggest.setText(f"Use {s}")
        self.suggest.setVisible(bool(s) and not now)

    def _use_suggestion(self) -> None:
        path = Path(suggested_folder(self.session.settings))
        path.mkdir(parents=True, exist_ok=True)
        self.folder.set_path(str(path))

    def _save(self, text: str) -> None:
        text = text.strip()
        self.session.settings.prompt_folder = str(Path(text)) if text else ""
        self.session.save()
        self._show()
