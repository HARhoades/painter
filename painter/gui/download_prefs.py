"""Settings › Downloads: how many files a download fetches at once, and (Windows)
marking files downloaded before Painter marked them. Folded away under
"Advanced": most people never need to change it."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QFileDialog, QSpinBox, QVBoxLayout, QWidget

from painter.config import DEFAULT_WORKERS, MAX_WORKERS, clamp_workers
from painter.gui.widgets import Card, FoldButton, button, hbox, label
from painter.services.submission_files import mark_earlier_downloads
from painter.storage.files import IS_WINDOWS

HINT = (f"{DEFAULT_WORKERS} suits most connections. Lower it if Canvas reports rate "
        "limiting or your network is slow; 1 downloads one file at a time, in order. "
        "Applies from the next download.")
MARK_HINT = ("Painter marks every file it downloads as coming from the internet, so Word, "
             "Excel and PowerPoint open students' files in Protected View with macros "
             "blocked. Files downloaded before this version aren't marked: choose their "
             "folder to mark them once.")


class DownloadPrefs(Card):
    """The card; a change is saved at once and used by the next download."""

    def __init__(self, session):
        super().__init__(padding=22)
        self.session = session
        self.pick_folder = _pick_folder            # replaced in tests
        self.body.addWidget(label("Downloads", "h2"))
        self.fold = FoldButton("Advanced")
        self.fold.toggled.connect(lambda on: self.box.setVisible(on))
        self.body.addWidget(self.fold)
        self.box = QWidget()
        lay = QVBoxLayout(self.box)
        lay.setContentsMargins(18, 0, 0, 0)
        self.workers = QSpinBox()
        self.workers.setRange(1, MAX_WORKERS)
        self.workers.setAccessibleName("Files to download at once")
        self.workers.valueChanged.connect(self._save)
        lay.addLayout(hbox(label("Files to download at once"), self.workers, None))
        lay.addWidget(label(HINT, "muted", wrap=True))
        self.mark_btn = button("Mark files downloaded earlier…", "secondary", self.mark_earlier)
        self.mark_result = label("", "muted", wrap=True)
        self.mark_hint = label(MARK_HINT, "muted", wrap=True)
        for w in (self.mark_btn, self.mark_hint, self.mark_result):
            w.setVisible(IS_WINDOWS)
        lay.addLayout(hbox(self.mark_btn, None))
        lay.addWidget(self.mark_hint)
        lay.addWidget(self.mark_result)
        self.box.setVisible(False)
        self.body.addWidget(self.box)

    def load(self) -> None:
        self.workers.blockSignals(True)
        self.workers.setValue(clamp_workers(self.session.settings.download_workers))
        self.workers.blockSignals(False)

    def _save(self, *_):
        self.session.settings.download_workers = self.workers.value()
        self.session.save()

    def mark_earlier(self) -> None:
        folder = self.pick_folder(self, self.session.settings.download_folder)
        if not folder:
            return
        result = mark_earlier_downloads(Path(folder), self.session.settings.base_url)
        text = f"Marked {result.marked} file{'s' * (result.marked != 1)} in {folder}."
        if result.problems:
            text += f" {len(result.problems)} couldn't be marked: {result.problems[0].strip()}"
        self.mark_result.setText(text)
        self.mark_result.setVisible(True)


def _pick_folder(parent, start: str) -> str:
    return QFileDialog.getExistingDirectory(parent, "Choose a folder of downloaded files", start)
