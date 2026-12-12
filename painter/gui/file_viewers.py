"""Rubric grading G5: showing a student's file inside the Grade screen.

PDF (QtPdf), images, audio and video (QtMultimedia), text and code (read-only,
first 5 MB, binary files refused) and CSV (first 5,000 rows). Office files and
anything the pane can't show go to another program only through
open_externally(), which refuses every type not on the allowlist
(services/submission_files.OPEN_EXTERNALLY). Nothing here runs a file.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

from PySide6.QtCore import QUrl, Qt, Signal
from PySide6.QtGui import QDesktopServices, QFontDatabase, QImageReader, QPixmap
from PySide6.QtWidgets import (
    QLabel, QPlainTextEdit, QScrollArea, QSlider, QStackedWidget, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from painter.gui.grade_summary import Elided
from painter.gui.widgets import button, hbox, label
from painter.services.submission_files import kind_of, may_open_externally
from painter.storage.tabular import preview_rows

TEXT_LIMIT = 5 * 1024 * 1024
TABLE_ROWS = 5000


def _desktop_open(url: QUrl) -> bool:
    return QDesktopServices.openUrl(url)


OPENER = _desktop_open                      # replaced in tests


def open_externally(path: Path) -> bool:
    """Open in the program Windows picks, for allowlisted types only. False if refused."""
    path = Path(path)
    if not path.is_file() or path.is_symlink() or not may_open_externally(path):
        return False
    return bool(OPENER(QUrl.fromLocalFile(str(path))))


def open_folder(path: Path) -> bool:
    folder = Path(path) if Path(path).is_dir() else Path(path).parent
    return bool(OPENER(QUrl.fromLocalFile(str(folder))))


def read_text(path: Path) -> tuple[str | None, bool]:
    """(text, cut short) or (None, False) for a binary file."""
    with open(path, "rb") as f:
        data = f.read(TEXT_LIMIT + 1)
    if b"\x00" in data[:8192]:
        return None, False
    cut = len(data) > TEXT_LIMIT
    data = data[:TEXT_LIMIT]
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc), cut
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1"), cut


def read_table(path: Path) -> tuple[list[list[str]], bool]:
    """The first TABLE_ROWS rows (after the header) and whether there were more."""
    text, _ = read_text(path)
    if text is None:
        raise ValueError("not a text file")
    return preview_rows(text, path.suffix.lower() == ".tsv", TABLE_ROWS)


class ImageView(QWidget):
    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.fit_btn = button("Actual size", "link", self.toggle_fit)
        lay.addLayout(hbox(None, self.fit_btn))
        self.area = QScrollArea()
        self.area.setAlignment(Qt.AlignCenter)
        self.picture = QLabel()
        self.picture.setAlignment(Qt.AlignCenter)
        self.area.setWidget(self.picture)
        lay.addWidget(self.area, 1)
        self.pixmap, self.fit = QPixmap(), True

    def load(self, path: Path) -> bool:
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        image = reader.read()
        if image.isNull():
            return False
        self.pixmap = QPixmap.fromImage(image)
        self._show()
        return True

    def toggle_fit(self) -> None:
        self.fit = not self.fit
        self.fit_btn.setText("Actual size" if self.fit else "Fit to pane")
        self._show()

    def _show(self) -> None:
        self.area.setWidgetResizable(self.fit)
        pm = self.pixmap
        if self.fit and not pm.isNull():
            room = self.area.viewport().size()
            if pm.width() > room.width() or pm.height() > room.height():
                pm = pm.scaled(room, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.picture.setPixmap(pm)
        self.picture.adjustSize()

    def resizeEvent(self, ev):                           # noqa: N802 - Qt name
        super().resizeEvent(ev)
        if self.fit:
            self._show()


class MediaView(QWidget):
    """Audio and video. A file the codecs can't play reports `failed`."""
    failed = Signal(str)

    def __init__(self):
        super().__init__()
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
        from PySide6.QtMultimediaWidgets import QVideoWidget
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.video = QVideoWidget()
        lay.addWidget(self.video, 1)
        self.player, self.audio = QMediaPlayer(self), QAudioOutput(self)
        self.player.setAudioOutput(self.audio)
        self.player.setVideoOutput(self.video)
        self.play_btn = button("Play", "secondary", self.toggle_play)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.sliderMoved.connect(self.player.setPosition)
        self.time = label("", "muted")
        lay.addLayout(hbox(self.play_btn, self.slider, self.time, spacing=10))
        self.player.durationChanged.connect(lambda d: self.slider.setRange(0, d))
        self.player.positionChanged.connect(self._moved)
        self.player.errorOccurred.connect(lambda _e, text: self.failed.emit(text or "error"))
        self.player.playbackStateChanged.connect(self._state)

    def load(self, path: Path, video: bool) -> None:
        self.video.setVisible(video)
        self.player.setSource(QUrl.fromLocalFile(str(path)))

    def stop(self) -> None:
        self.player.stop()
        self.player.setSource(QUrl())

    def toggle_play(self) -> None:
        from PySide6.QtMultimedia import QMediaPlayer
        if self.player.playbackState() == QMediaPlayer.PlayingState:
            self.player.pause()
        else:
            self.player.play()

    def _state(self, state) -> None:
        from PySide6.QtMultimedia import QMediaPlayer
        self.play_btn.setText("Pause" if state == QMediaPlayer.PlayingState else "Play")

    def _moved(self, ms: int) -> None:
        self.slider.setValue(ms)
        self.time.setText(f"{ms // 60000}:{ms // 1000 % 60:02d} / "
                          f"{self.player.duration() // 60000}:"
                          f"{self.player.duration() // 1000 % 60:02d}")


def make_pdf_view() -> tuple[QWidget, object] | None:
    """(view, document), or None if this PySide6 has no QtPdf."""
    try:
        from PySide6.QtPdf import QPdfDocument
        from PySide6.QtPdfWidgets import QPdfView
    except ImportError:
        return None
    view = QPdfView()
    doc = QPdfDocument(view)
    view.setDocument(doc)
    view.setPageMode(QPdfView.PageMode.MultiPage)
    view.setZoomMode(QPdfView.ZoomMode.FitToWidth)
    return view, doc


def has_multimedia() -> bool:
    return all(importlib.util.find_spec(m) is not None
               for m in ("PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets"))


class FileViewer(QWidget):
    """A file's name and actions above whichever view fits it."""

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.title = Elided("", "h2", 2000)         # a long file name ends in … (full on hover)
        self.external_btn = button("Open in default app", "secondary", self._open_external)
        self.folder_btn = button("Open folder", "link", lambda: open_folder(self.path))
        # Two rows, so a narrow pane fits: the name (cut with …) and Open folder,
        # then Open in default app.
        self.name_row = hbox(self.title, self.folder_btn, spacing=10)
        self.action_row = hbox(self.external_btn, None)
        lay.addLayout(self.name_row)
        lay.addLayout(self.action_row)
        self.stack = QStackedWidget()
        lay.addWidget(self.stack, 1)
        self.message = label("", "muted", wrap=True)
        self.message.setAlignment(Qt.AlignCenter)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setObjectName("filetext")
        self.text.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self.text.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.table = QTableWidget()
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.image = ImageView()
        for w in (self.message, self.text, self.table, self.image):
            self.stack.addWidget(w)
        self.pdf, self.media = None, None
        self.path: Path | None = None
        self.show_message("Choose a file to see it here.")

    def set_wide(self, wide: bool) -> None:
        """Full width (the stacked layout): the name centred over the file on a row of
        its own, Open folder beside Open in default app. Narrow: the name, then Open
        folder, on one row."""
        self.title.setAlignment(Qt.AlignCenter if wide else Qt.AlignLeft | Qt.AlignVCenter)
        self.name_row.removeWidget(self.folder_btn)
        self.action_row.removeWidget(self.folder_btn)
        if wide:
            self.action_row.insertWidget(1, self.folder_btn)
        else:
            self.name_row.addWidget(self.folder_btn)

    # ---- what is shown -------------------------------------------------------------
    def show_message(self, text: str, path: Path | None = None) -> None:
        self._stop_media()
        self.path = path
        self.title.set_full(path.name if path else "")
        self.message.setText(text)
        self.stack.setCurrentWidget(self.message)
        self._actions()

    def show_file(self, path: Path, name: str | None = None) -> str:
        """Show path; returns what was used (pdf, image, media, text, table, message)."""
        self._stop_media()
        self.path = Path(path)
        self.title.set_full(name or self.path.name)
        self._actions()
        kind = kind_of(self.path)
        try:
            shown = self._show_kind(kind)
        except (OSError, ValueError) as exc:
            shown = self._say(f"Painter couldn't read this file: {exc}")
        return shown

    def _show_kind(self, kind: str) -> str:
        if kind == "pdf":
            return self._show_pdf()
        if kind == "image":
            if self.image.load(self.path):
                self.stack.setCurrentWidget(self.image)
                return "image"
            return self._say("This image couldn't be read.")
        if kind in ("audio", "video"):
            return self._show_media(kind == "video")
        if kind == "table":
            return self._show_table()
        if kind == "office":
            return self._say("Word, Excel and PowerPoint files open in their own program. "
                             "Use Open in default app: the file opens in Protected View, "
                             "with macros blocked.")
        return self._show_text(kind == "text")

    def _say(self, text: str) -> str:
        self.message.setText(text)
        self.stack.setCurrentWidget(self.message)
        return "message"

    def _show_pdf(self) -> str:
        if self.pdf is None:
            made = make_pdf_view()
            if made is None:
                return self._say("This copy of Painter can't show PDFs (QtPdf is missing). "
                                 "Use Open in default app.")
            self.pdf = made
            self.stack.addWidget(self.pdf[0])
        view, doc = self.pdf
        doc.load(str(self.path))
        if doc.pageCount() == 0:
            return self._say("This PDF couldn't be read. Use Open in default app.")
        self.stack.setCurrentWidget(view)
        return "pdf"

    def _show_media(self, video: bool) -> str:
        if not has_multimedia():
            return self._say("This copy of Painter can't play audio or video "
                             "(QtMultimedia is missing). Use Open in default app.")
        if self.media is None:
            self.media = MediaView()
            self.media.failed.connect(self._media_failed)
            self.stack.addWidget(self.media)
        self.media.load(self.path, video)
        self.stack.setCurrentWidget(self.media)
        return "media"

    def _media_failed(self, why: str) -> None:
        self._say(f"Painter can't play this file ({why}). Use Open in default app.")

    def _show_text(self, known: bool) -> str:
        text, cut = read_text(self.path)
        if text is None:
            return self._say("This file isn't text, and Painter doesn't open it. "
                             "Use Open folder to see it where it was downloaded.")
        if cut:
            text += "\n\n[Painter shows the first 5 MB of this file.]"
        self.text.setPlainText(text)
        self.stack.setCurrentWidget(self.text)
        return "text"

    def _show_table(self) -> str:
        rows, more = read_table(self.path)
        head, body = (rows[0], rows[1:]) if rows else ([], [])
        width = max([len(head)] + [len(r) for r in body]) if rows else 0
        self.table.clear()
        self.table.setColumnCount(width)
        self.table.setRowCount(len(body))
        self.table.setHorizontalHeaderLabels(head + [""] * (width - len(head)))
        for r, row in enumerate(body):
            for c, value in enumerate(row):
                self.table.setItem(r, c, QTableWidgetItem(value))
        self.table.setToolTip(f"The first {TABLE_ROWS:,} rows" if more else "")
        self.stack.setCurrentWidget(self.table)
        return "table"

    # ---- actions -------------------------------------------------------------------
    def _actions(self) -> None:
        has = self.path is not None
        self.external_btn.setVisible(has and may_open_externally(self.path))
        self.folder_btn.setVisible(has)

    def _open_external(self) -> None:
        if self.path is not None:
            open_externally(self.path)

    def _stop_media(self) -> None:
        if self.media is not None:
            self.media.stop()
