"""A conversation with a model: the messages, the box to write in, and one answer at a
time coming in. Which screen it sits in, and what stands beside it, is the screen's
business (views/ask_model.py); everything about one conversation is here.

Sending, reading the key and the rule about student information are the services'
(ai_chat, model_connections); this shows what they say.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QFrame, QMessageBox, QScrollArea, QVBoxLayout, QWidget,
)

from painter.errors import PainterError
from painter.gui.chat_text import MessageBox, ReplyText, as_typed, when
from painter.gui.problems import describe
from painter.gui.widgets import Banner, Pill, button, clear, hbox, label, show_now
from painter.gui.worker import TaskRunner
from painter.llm import conversation as cv
from painter.llm import model as m
from painter.services import ai_chat as chat
from painter.services import ai_sources as src
from painter.services import model_connections as mc
from painter.storage.atomic import atomic_write

CONTINUE = "Continue exactly where you stopped."
STOPS = {m.CUT_OFF: "It reached its length limit, so it isn't complete.",
         m.FILTERED: "The service held some of it back.",
         m.DROPPED: "The connection dropped before it was complete.",
         m.STOPPED: "Stopped before it was complete."}
FILES = ("Files a model can read (*.txt *.md *.csv *.tsv *.json *.docx *.xlsx *.pptx *.pdf "
         "*.png *.jpg *.jpeg *.gif *.webp *.py *.html *.xml);;All files (*)")


def pdf_text(path: Path) -> str:
    """A PDF's text; "" for a scan, or if this PySide6 has no PDF reader."""
    try:
        from PySide6.QtPdf import QPdfDocument
    except ImportError:
        return ""
    doc = QPdfDocument()
    if doc.load(str(path)) != QPdfDocument.Error.None_:
        doc.close()
        return ""
    pages = [doc.getAllText(i).text().replace("\r\n", "\n").strip()
             for i in range(doc.pageCount())]
    doc.close()
    return "\n\n".join(p for p in pages if p)


def student_folders(session) -> list[Path]:
    """Where Painter keeps students' work and grades."""
    s = session.settings
    found = [s.download_folder, s.grades_folder, *s.course_folders.values(),
             *s.submission_roots.values(), *s.submission_folders.values(),
             session.grades_root, session.recovery_dir, session.pending_dir]
    return [Path(f) for f in found if f and isinstance(f, (str, Path))]


class Ask:
    """The dialogs this opens; tests replace them."""

    @staticmethod
    def files(parent) -> list[str]:
        return QFileDialog.getOpenFileNames(parent, "Add files", str(Path.home()), FILES)[0]

    @staticmethod
    def save_as(parent, name: str) -> str:
        return QFileDialog.getSaveFileName(parent, "Save the answer", str(Path.home() / name),
                                           "Markdown (*.md);;Text (*.txt);;All files (*)")[0]

    @staticmethod
    def confirm(parent, title: str, text: str, yes: str) -> bool:
        box = QMessageBox(QMessageBox.Question, title, text, parent=parent)
        y = box.addButton(yes, QMessageBox.AcceptRole)
        box.addButton(QMessageBox.Cancel)
        box.exec()
        return box.clickedButton() is y


@dataclass
class Job:
    """The answer being waited for."""
    conv: cv.Conversation
    exchange: cv.Exchange
    shown: str                         # the model
    approved: bool
    text: str = ""


class ChatPane(QWidget):
    changed = Signal()                 # the conversation, its files or its model
    kept = Signal()                    # it was written to disk
    fresh = Signal(object)             # a new conversation made from this one

    def __init__(self, session, pane: str):
        super().__init__()
        self.session, self.pane = session, pane
        self.ask = Ask
        self.conv = cv.start()
        self.model = None                          # (connection, model) or None
        self.job: Job | None = None
        self.live: ReplyText | None = None
        self.cards: dict[str, QWidget] = {}
        self.runner = TaskRunner(self)
        self.runner.event.connect(self._event)
        self.runner.finished.connect(self._answered)
        self.runner.cancelled.connect(lambda _: self._broke(None))
        self.runner.failed.connect(self._broke)
        self._build()

    def _build(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        self.banner = Banner()
        for part in (self.banner.title, self.banner.text):
            part.setTextFormat(Qt.PlainText)       # may hold a service's words
        lay.addWidget(self.banner)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setFrameShape(QFrame.NoFrame)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        inner.setObjectName("page")
        self.list = QVBoxLayout()
        self.list.setSpacing(14)
        col = QVBoxLayout(inner)
        col.setContentsMargins(0, 0, 10, 0)
        self.empty = label("Ask anything. Files you add go with every message until you "
                           "untick them.", "muted", wrap=True)
        col.addWidget(self.empty)
        col.addLayout(self.list)
        col.addStretch(1)
        self.area.setWidget(inner)
        self.area.verticalScrollBar().rangeChanged.connect(self._stay_down)
        self._down = True
        self.area.verticalScrollBar().valueChanged.connect(self._scrolled)
        lay.addWidget(self.area, 1)
        self.box = MessageBox(self.send)
        self.box.textChanged.connect(self._typed)
        lay.addWidget(self.box)
        self.add_btn = button("Add files…", "", self.add_files)
        self.why = label("", "muted", wrap=True)
        self.send_btn = button("Send", "primary", self.send)
        self.stop_btn = button("Stop", "secondary", self.stop)
        lay.addLayout(hbox(self.add_btn, self.why, self.stop_btn, self.send_btn))
        self.typed = QTimer(self)                  # counting waits for a pause in typing
        self.typed.setSingleShot(True)
        self.typed.setInterval(250)
        self.typed.timeout.connect(self.changed)

    # ---- the conversation open here ----
    def open(self, conv: cv.Conversation) -> None:
        """Show a conversation; the one before is kept first. One whose answer is
        still coming is the same object, so the answer lands in it."""
        self.keep()
        if self.job is not None and self.job.conv.id == conv.id:
            conv = self.job.conv
        self.conv = conv
        self.model = chat.model_for(self.session.settings, self.pane, conv)
        self.banner.clear_actions()
        self.banner.set("info")
        self.box.blockSignals(True)
        self.box.setPlainText(conv.draft)
        self.box.blockSignals(False)
        self._show_all()
        if not conv.empty and not self.session.chats.has(conv.id):
            self._save(conv)                       # one started fresh, with its files
        self.changed.emit()

    def forget(self, gone) -> None:
        """Conversations deleted from disk: the open one isn't kept again."""
        if self.conv.id in gone:
            self.conv = cv.start()
            self.box.clear()
            self.open(self.conv)

    def listed(self, chat_id: str, at: str) -> None:
        """Put on the deletion list, or taken off: so in memory too, or the next save
        would undo it."""
        for conv in (self.conv, self.job.conv if self.job else None):
            if conv is not None and conv.id == chat_id:
                conv.to_delete = at

    def settings_changed(self) -> None:
        """Models may have come, gone or lost their approval."""
        self.model = chat.model_for(self.session.settings, self.pane, self.conv)
        self.changed.emit()

    def keep(self) -> bool:
        """Write it to disk, unless there is nothing in it yet. False: it couldn't be."""
        self.conv.draft = self.box.toPlainText()
        return self._save(self.conv)

    def _save(self, conv) -> bool:
        if conv.empty and not self.session.chats.has(conv.id):
            return True
        try:
            self.session.chats.save(conv)
        except (OSError, PainterError) as exc:
            self.banner.set("error", "This conversation couldn't be saved", str(exc))
            return False
        self.kept.emit()
        return True

    def choose(self, pair) -> None:
        """The model for the next message."""
        self.model = pair
        if pair:
            self.conv.connection, self.conv.model = pair[0].id, pair[1].name
        self.changed.emit()

    # ---- student information ----
    def mark(self, on: bool) -> bool:
        """The button. Turning it off asks. True if it's now as asked."""
        if on == self.conv.student_info:
            return True
        if not on:
            if not self.ask.confirm(
                    self, "No student information?", "Everything in this conversation, earlier "
                    "messages and files included, will go to whichever model you use next, "
                    "approved for PII or not.", "Turn it off"):
                self.changed.emit()
                return False
            self.conv.student_info, self.conv.student_why = False, ""
        else:
            chat.mark(self.conv)
        self._marked()
        return True

    def _marked(self) -> None:
        """The mark changed: is the model still allowed, and who has it already?"""
        c = self.conv
        if c.student_info and self.model and not chat.may_send(*self.model, True):
            self.model = chat.model_for(self.session.settings, self.pane, c)
        had = c.unapproved() if c.student_info else []
        if c.student_info and self.job and self.job.conv is c and not self.job.approved:
            had = list(dict.fromkeys([*had, self.job.shown]))
        if had:
            self.banner.set("attention", f"{' and '.join(had)} already received some of this "
                            "conversation", "It isn't approved for PII. Painter can't take back "
                            "what was sent; from now on only approved models can be used.")
        self.keep()
        self.changed.emit()

    # ---- files ----
    def add_files(self) -> None:
        self.add_paths(self.ask.files(self))

    def add_paths(self, paths) -> None:
        """Read files into the conversation; those that can't be used are named."""
        bad, marked = [], self.conv.student_info
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            for path in map(Path, paths):
                try:
                    f, why = src.read_file(path, pdf_text, student_folders(self.session))
                except (PainterError, OSError) as exc:
                    bad.append(str(exc))
                    continue
                before = [x for x in self.conv.files if x.source == f.source and x.included]
                if any(x.stamp == f.stamp for x in before):
                    bad.append(f"{f.name} is already in this conversation.")
                    continue
                for x in before:                   # its older copy
                    x.included = False
                self.conv.waiting = [x for x in self.conv.waiting if x not in before]
                chat.add_file(self.conv, f, why)
        finally:
            QApplication.restoreOverrideCursor()
        self.banner.set("info")
        if self.conv.student_info and not marked:
            self._marked()
        if bad:
            self.banner.set("attention", f"{len(bad)} file{'s' * (len(bad) != 1)} not added",
                            "\n".join(bad))
        self.keep()
        self.changed.emit()

    def renew(self, f: cv.Attachment) -> None:
        """Take in the file as it is on disk now."""
        self.add_paths([f.source])

    def drop_file(self, f: cv.Attachment) -> None:
        """Take away a file that hasn't been sent."""
        self.conv.waiting = [x for x in self.conv.waiting if x is not f]
        self.keep()
        self.changed.emit()

    def tick(self, f: cv.Attachment, on: bool) -> None:
        f.included = on and bool(f.text or f.data)
        self.keep()
        self.changed.emit()

    # ---- may it be sent ----
    @property
    def busy_here(self) -> bool:
        return self.job is not None and self.job.conv is self.conv

    def context(self) -> cv.Context:
        return cv.context(self.conv, self.model[1] if self.model else None,
                          self.box.toPlainText())

    def why_not(self, retry: bool = False) -> str:
        """Why the next message can't go, or "" (an empty box isn't a reason)."""
        if self.job is not None:
            return "" if self.busy_here else "A model is still answering in another conversation."
        if self.model is None:
            if not chat.choices(self.session.settings):
                return "Add a model in Settings › Models first."
            if self.conv.student_info:
                fit = any(chat.may_send(*x, True) for x in chat.choices(self.session.settings))
                return "Choose a model approved for PII." if fit else \
                    "No model is approved for PII, so this can't be sent. Settings › Models."
            return "Choose a model."
        conn, model = self.model
        if not chat.may_send(conn, model, self.conv.student_info):
            return chat.NOT_APPROVED
        bad = cv.unreadable(self.conv, model)
        if bad:
            return chat.cant_read(bad, model)
        if self.context().over and not retry:
            return "This is more than the model can take in."
        return ""

    def refresh(self) -> None:
        """The buttons, for the conversation as it is now."""
        why = self.why_not()
        nothing = not self.box.toPlainText().strip()
        self.why.setText(why)
        self.send_btn.setEnabled(not why and not nothing and self.job is None)
        self.send_btn.setVisible(not self.busy_here)
        self.stop_btn.setVisible(self.busy_here)

    def _typed(self) -> None:
        self.refresh()
        self.typed.start()

    # ---- sending ----
    def send(self) -> None:
        text = self.box.toPlainText()
        if text.strip() and self.job is None and self._go(cv.next_exchange(self.conv, text), True):
            self.box.blockSignals(True)
            self.box.clear()
            self.box.blockSignals(False)
            self.conv.draft = ""
            self.changed.emit()

    def go_on(self) -> None:
        """Continue an answer that was cut off."""
        if self.job is None:
            x = cv.next_exchange(self.conv, CONTINUE)
            x.files = []
            self._go(x, True)

    def try_again(self) -> None:
        """Ask the last message once more; what came before is kept, not sent."""
        if self.job is None and self.conv.exchanges:
            self._go(self.conv.exchanges[-1], False)

    def _go(self, x: cv.Exchange, new: bool) -> bool:
        why = self.why_not(retry=not new)
        if why:
            self.banner.set("attention", "Not sent", why)
            return False
        conn, model = self.model
        try:
            ready = chat.prepare(self.conv, conn, model, x)
            key = mc.key_for(conn, self.session.store, self.session.env)
        except PainterError as exc:
            self._problem(exc)
            return False
        if not self._write_down(x, new):
            return False
        chat.remember_model(self.session.settings, self.pane, conn, model)
        self.session.save()
        self.banner.clear_actions()
        self.banner.set("info")
        self.job = Job(self.conv, x, model.shown, conn.approved(model))
        self._down = True
        self._show(x)
        self.runner.start(chat.ask, ready, key)
        self.changed.emit()
        return True

    def _write_down(self, x: cv.Exchange, new: bool) -> bool:
        """The message is on disk before it is sent; if it can't be, it isn't sent."""
        c = self.conv
        before = (c.waiting, c.title, c.used, c.draft)
        if new:
            x.id = cv.new_id()
            c.exchanges.append(x)
            c.waiting = [f for f in c.waiting if f not in x.files]
            c.title = c.title or cv.title_from(x.text)
            c.draft = "" if x.text == self.box.toPlainText() else c.draft
        c.used = cv.now()
        c.connection, c.model = self.model[0].id, self.model[1].name
        if self._save(c):
            return True
        if new:
            c.exchanges.remove(x)
        c.waiting, c.title, c.used, c.draft = before
        return False

    def _problem(self, exc) -> None:
        pr = describe(exc)
        self.banner.set(pr.kind, pr.title, pr.body)

    # ---- the answer ----
    def _event(self, ev) -> None:
        if self.job is None:
            return
        if isinstance(ev, chat.ReplyText):
            self.job.text += ev.text
            if self.live is not None:
                self.live.add(ev.text)
                self.wait_note.setVisible(False)
        elif getattr(ev, "seconds", None) and self.live is not None:
            self.wait_note.setText(f"The service is busy. Trying again in {ev.seconds:.0f} "
                                   "seconds.")

    def _answered(self, answer: cv.Answer) -> None:
        job, self.job, self.live = self.job, None, None
        job.exchange.answers.append(answer)
        job.conv.used = answer.at
        self._save(job.conv)
        if job.conv is self.conv:
            self._show(job.exchange)
        self.changed.emit()

    def _broke(self, exc) -> None:
        """A fault in Painter: the message is kept, without an answer."""
        job, self.job, self.live = self.job, None, None
        if exc is not None:
            self._problem(exc)
        if job is not None and job.conv is self.conv:
            self._show(job.exchange)
        self.changed.emit()

    def stop(self) -> None:
        self.runner.cancel()

    def finish(self) -> None:
        """Stop, and keep what has come (Painter is closing)."""
        if self.runner.running:
            self.runner.cancel()
            self.runner.wait(10)

    # ---- showing it ----
    def _scrolled(self, value: int) -> None:
        self._down = value >= self.area.verticalScrollBar().maximum() - 24

    def _stay_down(self, _least: int, most: int) -> None:
        """Follow an answer as it comes, unless the user has scrolled up to read."""
        if self._down:
            self.area.verticalScrollBar().setValue(most)

    def _show_all(self) -> None:
        clear(self.list)
        self.cards.clear()
        self.live = None
        self._down = True
        for x in self.conv.exchanges:
            self._show(x)
        self.empty.setVisible(not self.conv.exchanges)

    def _show(self, x: cv.Exchange) -> None:
        """Draw a message and its answer, in place of how it was."""
        old = self.cards.get(x.id)
        card = ExchangeCard(self, x)
        if old is None:
            before = self.conv.exchanges[-2:-1]    # its Continue and Try again go
            self.list.addWidget(card)
            self.cards[x.id] = card
            if x is self.conv.exchanges[-1] and before and before[0].id in self.cards:
                self._show(before[0])
        else:
            self.list.insertWidget(self.list.indexOf(old), card)
            self.list.removeWidget(old)
            old.hide()
            old.deleteLater()
            self.cards[x.id] = card
        self.empty.setVisible(False)
        show_now(card)
        card.show()

    def leave_out(self, x: cv.Exchange, out: bool) -> None:
        x.included = not out
        self.keep()
        self._show(x)
        self.changed.emit()

    def start_fresh(self) -> None:
        """A new conversation with the ticked files and what's typed; this one stays."""
        text = self.box.toPlainText()
        self.box.clear()
        self.keep()
        self.fresh.emit(cv.fresh(self.conv, text))

    def save_answer(self, a: cv.Answer) -> None:
        slug = re.sub(r"[^\w\- ]+", "", self.conv.name).strip()[:60] or "answer"
        path = self.ask.save_as(self, slug + ".md")
        if not path:
            return
        try:
            with atomic_write(Path(path), "w", encoding="utf-8", newline="\n") as f:
                f.write(a.text)
        except OSError as exc:
            self.banner.set("error", "The answer wasn't saved", str(exc))
            return
        self.banner.set("ok", "Answer saved", path)


class ExchangeCard(QWidget):
    """One message and its answers."""

    def __init__(self, pane: ChatPane, x: cv.Exchange):
        super().__init__()
        self.pane, self.x = pane, x
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        waiting = pane.busy_here and pane.job.exchange is x
        lay.addWidget(self._question(waiting))
        for a in x.answers:
            old = a is not x.answer and not (a is x.last and not a.text)
            if a.text or a is x.last and not waiting:
                lay.addWidget(self._answer(a, old))
        if waiting:
            lay.addWidget(self._coming())
        elif x.last is None:
            lay.addWidget(label("No answer yet.", "muted"))
        if x is pane.conv.exchanges[-1] and x.needs_answer and not waiting:
            more = button("Continue", "secondary", pane.go_on,
                          "Ask for the rest of the answer") if x.answer is x.last and x.last \
                else None
            self.again = button("Try again", "", pane.try_again, "Send the same message again")
            lay.addLayout(hbox(more, self.again, None) if more else hbox(self.again, None))

    def _question(self, waiting: bool) -> QFrame:
        x = self.x
        box = QFrame()
        box.setObjectName("asked")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(14, 10, 14, 12)
        lay.setSpacing(6)
        self.leave = button("Leave out" if x.included else "Include again", "link",
                            lambda: self.pane.leave_out(x, x.included),
                            "Keeps it here, but stops sending this message and its answer "
                            "from now on" if x.included else
                            "Sends this message and its answer again from now on")
        self.leave.setEnabled(not waiting)
        lay.addLayout(hbox(label("<b>You</b>"), label(when(x.at), "muted"),
                           None if x.included else Pill("cached", "Left out"), None, self.leave))
        lay.addWidget(as_typed(x.text))
        if x.files:
            lay.addWidget(as_typed("Files: " + ", ".join(f.name for f in x.files), "muted"))
        return box

    def _answer(self, a: cv.Answer, old: bool) -> QFrame:
        box = QFrame()
        box.setObjectName("answered")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(14, 4, 14, 6)
        lay.setSpacing(4)
        name = as_typed(a.shown, "h2")
        name.setWordWrap(False)
        about = "" if a.usage.reported else "about "
        count = label(f"{when(a.at)} · {about}{a.usage.sent:,} sent · {a.usage.received:,} "
                      "received" if a.usage.sent else when(a.at), "muted", wrap=True)
        count.setToolTip("Tokens. Sent is the whole conversation, which goes again with each "
                         "message." + ("" if a.usage.reported else
                                       " The service doesn't report them, so Painter estimates."))
        tools = [button("Copy", "link", lambda: QApplication.clipboard().setText(a.text)),
                 button("Save…", "link", lambda: self.pane.save_answer(a))] if a.text else []
        lay.addLayout(hbox(name, None, *tools))
        lay.addWidget(count)
        if old:
            lay.addLayout(hbox(Pill("cached", "Earlier try, not sent again"), None))
        if a.text:
            lay.addWidget(ReplyText(a.text))
        note = Banner()
        for part in (note.title, note.text):
            part.setTextFormat(Qt.PlainText)
        if a.error:
            note.set("error", "No answer" if not a.text else "Not the whole answer", a.error)
        elif not a.complete:
            note.set("attention", "Not the whole answer", STOPS[a.stop])
        elif not a.text.strip():
            note.set("attention", "The model answered without any text", "")
        elif a.cut_input and not old:
            note.set("attention", "Some of what was sent was probably dropped",
                     f"Painter sent about {a.estimate:,} tokens, and the service counted "
                     f"{a.usage.sent:,}. A model on a local server can have a smaller context "
                     "window than the model allows; check the server's setting.")
        if note.title.text():
            lay.addWidget(note)
        return box

    def _coming(self) -> QFrame:
        pane = self.pane
        box = QFrame()
        box.setObjectName("answered")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(14, 4, 14, 6)
        name = as_typed(pane.job.shown, "h2")
        lay.addWidget(name)
        pane.wait_note = label("Waiting for the answer… A model on this computer can take a "
                               "while to start.", "muted", wrap=True)
        lay.addWidget(pane.wait_note)
        pane.live = ReplyText()
        if pane.job.text:
            pane.live.add(pane.job.text)
            pane.wait_note.setVisible(False)
        lay.addWidget(pane.live)
        return box
