"""Showing what a model wrote. A reply is somebody else's text: it is formatted from
its Markdown, but nothing in it is fetched, opened or run."""
from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QByteArray, QEvent, Qt
from PySide6.QtGui import QTextCursor, QTextDocument
from PySide6.QtWidgets import QDialog, QFrame, QLabel, QPlainTextEdit, QTextBrowser, QVBoxLayout

from painter.gui.widgets import button, hbox, label

MARKDOWN = QTextDocument.MarkdownFeatures(
    QTextDocument.MarkdownFeature.MarkdownDialectGitHub
    | QTextDocument.MarkdownFeature.MarkdownNoHTML)


def when(at: str) -> str:
    """An ISO time as "29 Dec 14:02", on this computer's clock."""
    try:
        t = datetime.fromisoformat(at).astimezone()
    except (TypeError, ValueError):
        return ""
    year = f" {t.year}" if t.year != datetime.now().year else ""
    return f"{t.day} {t:%b}{year} {t:%H:%M}"


def as_typed(text: str, name: str = "") -> QLabel:
    """Words shown letter for letter, never read as formatting."""
    out = label("", name, wrap=True)
    out.setTextFormat(Qt.PlainText)
    out.setText(text)
    return out


class ReplyText(QTextBrowser):
    """One answer, as tall as its text, so the conversation scrolls and it doesn't."""

    def __init__(self, text: str = ""):
        super().__init__()
        self.setObjectName("reply")
        self.setFrameShape(QFrame.NoFrame)
        self.setOpenLinks(False)                   # a link is text: hover shows where to
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setAccessibleName("Answer")
        self.document().setDocumentMargin(2)
        self.highlighted.connect(lambda url: self.setToolTip(url.toString()))
        self.document().documentLayout().documentSizeChanged.connect(lambda _: self._fit())
        self.raw = text
        if text:
            self.document().setMarkdown(text, MARKDOWN)
        self._fit()

    def loadResource(self, kind, url):             # noqa: N802 - Qt name
        """Never a picture from the web or from a file or network path."""
        return QByteArray()

    def add(self, text: str) -> None:
        """More of an answer that is still coming: as it is, until it's whole."""
        self.raw += text
        at = QTextCursor(self.document())
        at.movePosition(QTextCursor.End)
        at.insertText(text)

    def _fit(self) -> None:
        bar = self.horizontalScrollBar()
        extra = bar.sizeHint().height() if bar.maximum() > 0 else 0
        self.setFixedHeight(int(self.document().size().height()) + 14 + extra)

    def resizeEvent(self, ev):                     # noqa: N802
        super().resizeEvent(ev)
        self._fit()

    def wheelEvent(self, ev):                      # noqa: N802
        if ev.angleDelta().x():
            super().wheelEvent(ev)
        else:
            ev.ignore()                            # the conversation scrolls


class MessageBox(QPlainTextEdit):
    """Where the message is written. The keys are Claude's and ChatGPT's: Enter sends,
    Shift+Enter starts a new line. Enter never adds a line by itself: when nothing can
    be sent (an answer is coming, say), the text stays as it is."""

    def __init__(self, send):
        super().__init__()
        self.send = send
        self.setObjectName("message")
        self.setPlaceholderText("Write a message")
        self.setAccessibleName("Message")
        self.setTabChangesFocus(True)
        self.setFixedHeight(104)

    def event(self, ev):
        if ev.type() == QEvent.KeyPress and ev.key() in (Qt.Key_Return, Qt.Key_Enter) and \
                not ev.modifiers() & (Qt.ShiftModifier | Qt.AltModifier):
            if not ev.isAutoRepeat():              # a key held down sends once
                self.send()
            return True
        return super().event(ev)


class SentDialog(QDialog):
    """"See what will be sent": the whole request, to read."""

    def __init__(self, parent, text: str, size: str):
        super().__init__(parent)
        self.setWindowTitle("What will be sent")
        self.resize(760, 620)
        lay = QVBoxLayout(self)
        lay.addWidget(label(f"{size}. Everything goes again with each message, because the "
                            "service doesn't remember earlier ones.", "muted", wrap=True))
        self.text = QPlainTextEdit(text)
        self.text.setObjectName("filetext")
        self.text.setReadOnly(True)
        lay.addWidget(self.text, 1)
        lay.addLayout(hbox(None, button("Close", "primary", self.accept)))
