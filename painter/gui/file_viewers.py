"""Rubric grading G5: showing a student's file inside the Grade screen.

PDF (QtPdf), images, audio and video (QtMultimedia), text and code (read-only,
first 5 MB, binary files refused) and CSV (first 5,000 rows). Office files and
anything the pane can't show go to another program only through
open_externally(), which refuses every type not on the allowlist
(services/submission_files.OPEN_EXTERNALLY). Nothing here runs a file;
open_terminal() starts a terminal in the file's folder and types nothing in it.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
import shutil
import subprocess
import sys

from PySide6.QtCore import QEvent, QSize, QUrl, Qt, Signal
from PySide6.QtGui import QDesktopServices, QFontDatabase, QIcon, QImageReader, QPixmap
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


def _folder_of(path: Path) -> Path:
    return Path(path) if Path(path).is_dir() else Path(path).parent


def open_folder(path: Path) -> bool:
    return bool(OPENER(QUrl.fromLocalFile(str(_folder_of(path)))))


LINUX_TERMINALS = ("x-terminal-emulator", "gnome-terminal", "konsole", "xfce4-terminal", "xterm")


def terminal_command(platform: str = sys.platform, which=shutil.which) -> list[str] | None:
    """The command that opens a terminal in its working directory, or None.
    The folder is passed only as the working directory, never on the command
    line, so a folder name (a student's, say) is never read as arguments:
    Windows Terminal's "-d ." means "here", PowerShell starts where it's run."""
    if platform == "win32":
        return ["wt.exe", "-d", "."] if which("wt.exe") else ["powershell.exe", "-NoExit"]
    if platform == "darwin":
        return ["open", "-a", "Terminal", "."]
    return next(([t] for t in LINUX_TERMINALS if which(t)), None)


def _launch(cmd: list[str], cwd: str) -> None:
    flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)     # Windows: a window of its own
    subprocess.Popen(cmd, cwd=cwd, creationflags=flags, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


LAUNCH = _launch                            # replaced in tests


def open_terminal(path: Path) -> bool:
    """A terminal in the folder of path (or path, if it's a folder). False if
    there's no terminal to start or it couldn't be started."""
    folder, cmd = _folder_of(path), terminal_command()
    if cmd is None or not folder.is_dir():
        return False
    try:
        LAUNCH(cmd, str(folder))
    except OSError:
        return False
    return True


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


SKIP_MS = 10_000                    # the back and forward buttons: 10 seconds
TIME_FROM = 260                     # pixels wide: room for the time beside the bar
ICON_DIR = Path(__file__).resolve().parent / "icons"


class MediaView(QWidget):
    """Audio and video. A file the codecs can't play reports `failed`. Under the
    picture, one row: back 10 s, play/pause and forward 10 s (small marigold
    buttons, the bar's height), the progress bar, and the time when there's room
    (always on the bar's tooltip)."""
    failed = Signal(str)

    def __init__(self):
        super().__init__()
        from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
        from PySide6.QtMultimediaWidgets import QVideoWidget
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.video = QVideoWidget()
        self.video.setToolTip("Click to play or pause")
        self.video.setCursor(Qt.PointingHandCursor)
        # The picture is drawn in a child window; a click lands on it or, passed
        # through, on the video widget itself. Either way it plays or pauses.
        for w in (self.video, *self.video.findChildren(QWidget)):
            w.installEventFilter(self)
        lay.addWidget(self.video, 1)
        self.player, self.audio = QMediaPlayer(self), QAudioOutput(self)
        self.player.setAudioOutput(self.audio)
        self.player.setVideoOutput(self.video)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setObjectName("mediabar")         # marigold as it fills (style.py)
        self.slider.setAccessibleName("Position in the recording")
        self.slider.sliderMoved.connect(self.player.setPosition)
        self.time = label("", "muted")
        self.time.setMinimumWidth(1)                  # hidden, not squeezing, when narrow
        self.back_btn = button("−10", "media", lambda: self.skip(-SKIP_MS), "Back 10 seconds")
        self.play_btn = button("", "media", self.toggle_play)
        self.play_btn.setIconSize(QSize(12, 12))
        self.fwd_btn = button("+10", "media", lambda: self.skip(SKIP_MS), "Forward 10 seconds")
        self.back_btn.setAccessibleName("Back 10 seconds")
        self.fwd_btn.setAccessibleName("Forward 10 seconds")
        self._show_playing(False)
        lay.addLayout(hbox(self.back_btn, self.play_btn, self.fwd_btn, self.slider, self.time,
                           spacing=6))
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

    def eventFilter(self, obj, ev):                     # noqa: N802 - Qt name
        if ev.type() == QEvent.MouseButtonRelease and ev.button() == Qt.LeftButton \
                and obj.rect().contains(ev.position().toPoint()):
            self.toggle_play()
            return True
        if ev.type() in (QEvent.MouseButtonPress, QEvent.MouseButtonDblClick) \
                and ev.button() == Qt.LeftButton:
            return True                                  # the release decides
        return False

    def toggle_play(self) -> None:
        from PySide6.QtMultimedia import QMediaPlayer
        if self.player.playbackState() == QMediaPlayer.PlayingState:
            self.player.pause()
        else:
            self.player.play()

    def skip(self, ms: int) -> None:
        """Back or forward by ms, kept within the recording."""
        end = self.player.duration()
        pos = max(0, self.player.position() + ms)
        self.player.setPosition(min(pos, end) if end > 0 else pos)

    def _state(self, state) -> None:
        from PySide6.QtMultimedia import QMediaPlayer
        self._show_playing(state == QMediaPlayer.PlayingState)

    def _show_playing(self, playing: bool) -> None:
        self.play_btn.setIcon(QIcon(str(ICON_DIR / ("media-pause.svg" if playing
                                                    else "media-play.svg"))))
        what = "Pause" if playing else "Play"
        self.play_btn.setToolTip(what)
        self.play_btn.setAccessibleName(what)

    def resizeEvent(self, ev):                          # noqa: N802 - Qt name
        super().resizeEvent(ev)
        self.time.setVisible(ev.size().width() >= TIME_FROM)

    def _moved(self, ms: int) -> None:
        self.slider.setValue(ms)
        self.time.setText(f"{ms // 60000}:{ms // 1000 % 60:02d} / "
                          f"{self.player.duration() // 60000}:"
                          f"{self.player.duration() // 1000 % 60:02d}")
        self.slider.setToolTip(self.time.text())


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
        self.title.setMinimumWidth(32)             # room for both links in the narrowest pane
        self.external_btn = button("Open in default app", "secondary", self._open_external)
        self.folder_btn = button("Open folder", "link", lambda: open_folder(self.path))
        self.terminal_btn = button("Open terminal", "link", self._open_terminal,
                                   "Open a terminal in this file's folder")
        # Two rows, so a narrow pane fits: the name (cut with …), Open folder and
        # Open terminal, then Open in default app.
        self.name_row = hbox(self.title, self.folder_btn, self.terminal_btn, spacing=10)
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
        its own, Open folder and Open terminal beside Open in default app. Narrow: the
        name, then Open folder and Open terminal, on one row."""
        self.title.setAlignment(Qt.AlignCenter if wide else Qt.AlignLeft | Qt.AlignVCenter)
        for b in (self.folder_btn, self.terminal_btn):
            self.name_row.removeWidget(b)
            self.action_row.removeWidget(b)
        if wide:
            self.action_row.insertWidget(1, self.folder_btn)
            self.action_row.insertWidget(2, self.terminal_btn)
        else:
            self.name_row.addWidget(self.folder_btn)
            self.name_row.addWidget(self.terminal_btn)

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
        self.terminal_btn.setVisible(has)

    def _open_terminal(self) -> None:
        if self.path is not None and not open_terminal(self.path):
            self.terminal_btn.setToolTip("Painter couldn't start a terminal on this computer")

    def _open_external(self) -> None:
        if self.path is not None:
            open_externally(self.path)

    def _stop_media(self) -> None:
        if self.media is not None:
            self.media.stop()
