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
from PySide6.QtGui import QCursor, QTextCursor
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QFrame, QMessageBox, QScrollArea, QVBoxLayout, QWidget,
)

from painter.errors import PainterError
from painter.gui.chat_exchange import ExchangeCard
from painter.gui.chat_inputs import AssignmentPicker, RubricPicker
from painter.gui.chat_prompts import SavePrompt, VersionsDialog, prompt_menu
from painter.gui.chat_sources import course_menu
from painter.gui.chat_text import MessageBox, ReplyText
from painter.gui.problems import describe
from painter.gui.widgets import Banner, FlowLayout, button, clear, hbox, label, show_now
from painter.gui.worker import TaskRunner
from painter.llm import conversation as cv
from painter.llm import model as m
from painter.services import ai_categories as cats
from painter.services import ai_chat as chat
from painter.services import ai_prompts as prompts
from painter.services import ai_sources as src
from painter.services import model_connections as mc
from painter.services.ai_categories import INSTRUCTIONS
from painter.services.ai_grading import session_for
from painter.services.ai_prompts import to_fill
from painter.services.ai_replies import READY, fix_message
from painter.services.rubric_authoring import add_draft, course_prefix, find_rubric
from painter.storage import promptlib
from painter.storage.atomic import atomic_write

CONTINUE = "Continue exactly where you stopped."
ASKED_HERE = (cats.GENERAL, cats.RUBRIC, cats.GRADES)
ANYTHING = "Ask anything. Files you add go with every message until you untick them."
STARTS = 4                             # prompts offered in an empty conversation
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
    leave = Signal(str, dict)          # open another screen: its name, what it needs
    answered = Signal(object)          # the exchange, when its answer is all there

    def __init__(self, session, pane: str):
        super().__init__()
        self.session, self.pane = session, pane
        self.ask = Ask
        self.assist = None                         # the screen it stands beside (gui/assist.py)
        self.conv = cv.start()
        self.model = None                          # (connection, model) or None
        self.job: Job | None = None
        self.live: ReplyText | None = None
        self.cards: dict[str, QWidget] = {}
        self.editing = ""                          # the message being changed: its id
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
        self.empty = label(ANYTHING, "muted", wrap=True)
        col.addWidget(self.empty)
        self.versions_btn = button("", "link", self.show_versions,
                                   "The conversation as it was before a message was changed")
        col.addWidget(self.versions_btn, 0, Qt.AlignLeft)
        self.starts = QWidget()                    # saved prompts, in an empty conversation
        self.starts_lay = FlowLayout(self.starts)
        col.addWidget(self.starts)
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
        self.prompts_btn = button("Saved prompts ▾", "link", self._prompt_menu,
                                  "Start from a saved prompt, or save this message as one")
        self.send_btn = button("Send", "primary", self.send)
        self.stop_btn = button("Stop", "secondary", self.stop)
        self.category = QComboBox()
        self.category.setAccessibleName("Category of the message")
        self.category.setToolTip("What the message asks for. For a rubric, Painter sends its "
                                 "format along, and can read the answer.")
        self.category.activated.connect(
            lambda i: self.set_category(self.category.itemData(i)))
        why = hbox(self.why, self.prompts_btn)
        why.setStretch(0, 1)
        lay.addLayout(why)
        lay.addLayout(hbox(self.add_btn, self.category, None, self.stop_btn, self.send_btn))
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
        self.conv, self.editing = conv, ""
        self.model = chat.model_for(self.session.settings, self.pane, conv)
        self.banner.clear_actions()
        self.banner.set("info")
        self.box.blockSignals(True)
        self.box.setPlainText(conv.draft)
        self.box.blockSignals(False)
        self._show_category()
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
        """Put on the deletion list, or taken off."""
        self.changed_on_disk(chat_id, to_delete=at)

    def changed_on_disk(self, chat_id: str, **facts) -> None:
        """What the list changed in a conversation's file changes in memory too, or the
        next save would undo it."""
        for conv in (self.conv, self.job.conv if self.job else None):
            if conv is not None and conv.id == chat_id:
                for name, value in facts.items():
                    setattr(conv, name, value)

    def settings_changed(self) -> None:
        """Models may have come, gone or lost their approval; prompts may have changed."""
        self._show_starts()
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

    def set_category(self, name: str) -> None:
        """What the next message asks for. Its format's document joins the files."""
        cats.choose(self.conv, name)
        self._show_category()
        self._show_starts()
        self.keep()
        self.changed.emit()

    def _show_category(self) -> None:
        c = cats.category(self.conv.category)
        names = self.assist.categories if self.assist else ASKED_HERE
        self.category.clear()
        for name in dict.fromkeys((*names, c.name)):
            self.category.addItem(cats.category(name).title, name)
        self.category.setCurrentIndex(self.category.findData(c.name))
        self.box.setPlaceholderText(self.assist.hint if self.assist and c.name not in (
            cats.NOTE, cats.GRADES) else c.hint)
        self.add_btn.setText("Files…" if self.assist else "Add files…")
        self.empty.setText(self.assist.about_it if self.assist else ANYTHING)

    def catch_up(self) -> None:
        """What is open in the screen beside it goes as it is now."""
        a, c = self.assist, self.conv
        if a is None or a.about != c.about:
            return
        moved = [chat.offer(c, i.name, i.text, i.role, i.student_info) for i in a.items(c)]
        seen = c.whose.setdefault("seen", []) if a.subject else []
        if a.subject and a.subject not in seen:
            # Somebody else's work goes along now, whatever was said about the others'
            again = bool(seen) and not c.student_info
            seen.append(a.subject)
            if again and a.student_info:
                chat.mark(c, "On again because another student's grading was added.")
                self._marked()
        if any(moved):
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

    def add_input(self, role: str) -> None:
        """A file from disk for one of the inputs the category expects."""
        self.add_paths(self.ask.files(self), role)

    def add_format(self) -> None:
        self.set_category(self.conv.category)      # choosing it is what adds it

    def pick_assignment(self) -> None:
        """An assignment's instructions, from the open course."""
        self.dialog = d = AssignmentPicker(self, self.session)
        d.accepted.connect(lambda: self._add_instructions(d.got))
        d.open()

    def _add_instructions(self, got) -> None:
        self.conv.place = prompts.place_of(self.session.course, got)
        name = re.sub(r'[\\/:*?"<>|]+', "-", got.name)
        self.conv.waiting.append(cv.Attachment(
            cv.new_id(), f"Instructions - {name}.md", m.FILE_TEXT, got.text,
            role=cats.INSTRUCTIONS))
        self.banner.set("info")
        if got.linked_files:
            self.banner.set("info", "Files the instructions link to aren't included",
                            ", ".join(got.linked_files) + ". Add them with Add files if they "
                            "matter.")
        self.keep()
        self.changed.emit()

    def from_course(self) -> None:
        """A grade file, the class list or submissions of the open course."""
        self.menu = course_menu(self)
        self.menu.popup(QCursor.pos())

    def add_text(self, name: str, text: str, why: str, role: str = "") -> None:
        """Something Painter wrote out itself. why: what makes it student information."""
        marked = self.conv.student_info
        f = cv.Attachment(cv.new_id(), name, m.FILE_TEXT, text, role=role,
                          student_info=bool(why))
        chat.add_file(self.conv, f, why)
        if self.conv.student_info and not marked:
            self._marked()
        self.keep()
        self.changed.emit()

    def pick_rubric(self) -> None:
        """An older rubric, from the rubric folder."""
        self.dialog = d = RubricPicker(self, self.session.settings.rubric_library)
        d.accepted.connect(lambda: self.add_paths([d.path], cats.OLDER))
        d.open()

    def set_newest_only(self, on: bool) -> None:
        self.conv.newest_only = on
        self.keep()
        self.changed.emit()

    def add_paths(self, paths, role: str = "", because: str = "", names=None) -> None:
        """Read files into the conversation; those that can't be used are named.
        because: why they hold student information, where that's known already; names:
        path -> what to call it, where its own name wouldn't say whose it is."""
        bad, marked = [], self.conv.student_info
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            for path in map(Path, paths):
                try:
                    f, why = src.read_file(path, pdf_text, student_folders(self.session))
                except (PainterError, OSError) as exc:
                    bad.append(str(exc))
                    continue
                if because:
                    f.student_info, why = True, because
                f.name = (names or {}).get(path, f.name)
                before = [x for x in self.conv.files if x.source == f.source and x.included]
                same = next((x for x in before if x.stamp == f.stamp), None)
                if same is not None:
                    if role and same.role != role:
                        same.role = role           # it's here; now it's also known what for
                    else:
                        bad.append(f"{f.name} is already in this conversation.")
                    continue
                f.role = role or next((x.role for x in before), "")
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

    def context(self, text: str | None = None) -> cv.Context:
        return chat.context(self.conv, self.model[1] if self.model else None,
                            self.box.toPlainText() if text is None else text)

    def why_not(self, retry: bool = False, text: str | None = None) -> str:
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
        if not retry and self.context(text).over:
            return "This is more than the model can take in."
        return ""

    def refresh(self) -> None:
        """The buttons, for the conversation as it is now."""
        why = self.why_not()
        for card in self.cards.values():
            card.edit.setEnabled(self.job is None)
        nothing = not self.box.toPlainText().strip()
        left = to_fill(self.box.toPlainText())
        gaps = f"Still to fill in: {', '.join(left)}" if left else ""
        self.why.setText("\n".join(t for t in (why, gaps) if t))
        self.send_btn.setEnabled(not why and not nothing and self.job is None)
        self.send_btn.setVisible(not self.busy_here)
        self.stop_btn.setVisible(self.busy_here)

    def _typed(self) -> None:
        self.refresh()
        self.typed.start()

    # ---- sending ----
    def send(self) -> None:
        text = self.box.toPlainText()
        self.catch_up()
        if text.strip() and self.job is None and self._go(chat.next_exchange(self.conv, text), True):
            self.box.blockSignals(True)
            self.box.clear()
            self.box.blockSignals(False)
            self.conv.draft = ""
            self.changed.emit()

    def go_on(self) -> None:
        """Continue an answer that was cut off."""
        if self.job is None:
            x = cv.next_exchange(self.conv, CONTINUE)
            x.files, x.continues = [], True
            x.category, x.read_as = (self.conv.exchanges[-1].category,
                                     self.conv.exchanges[-1].read_as)
            self._go(x, True)

    def try_again(self) -> None:
        """Ask the last message once more; what came before is kept, not sent."""
        if self.job is None and self.conv.exchanges:
            self._go(self.conv.exchanges[-1], False)

    # ---- changing a message ----
    def edit(self, x: cv.Exchange | None) -> None:
        """Open a message to change it (None: close it again)."""
        was, self.editing = self.editing, x.id if x else ""
        for y in [y for y in self.conv.exchanges if y.id in (was, self.editing) and y.id]:
            self._show(y)

    def resend(self, x: cv.Exchange, text: str) -> None:
        """Ask a message differently, from where it stood. It and what came after stay
        readable as an earlier version."""
        if not text.strip() or self.job is not None:
            return
        self.catch_up()
        c = self.conv
        before = {k: list(v) if isinstance(v, list) else v for k, v in vars(c).items()}
        ticks = [(f, f.included) for f in c.files]
        cv.rewind(c, x)
        self.editing = ""
        self._show_all()
        if self._go(chat.next_exchange(c, text), True):
            self._show_category()
            return
        vars(c).update(before)                     # not sent: as it was, still being changed
        for f, on in ticks:
            f.included = on
        self.editing = x.id
        self._show_all()
        self.cards[x.id].editor.setPlainText(text)

    def show_versions(self) -> None:
        self.dialog = d = VersionsDialog(self, self.conv, self.job is None)
        d.accepted.connect(lambda: self.go_back(d.chosen()))
        d.open()

    def go_back(self, v: cv.Version) -> None:
        """Carry on from an earlier version."""
        if self.job is None and v in self.conv.versions:
            cv.go_back(self.conv, v)
            self.editing = ""
            self.catch_up()
            self.keep()
            self._show_all()
            self.changed.emit()

    # ---- saved prompts (gui/chat_prompts.py) ----
    def _prompts(self, say: bool = False) -> list:
        try:
            return promptlib.every(self.session.settings.prompt_folder)
        except (PainterError, OSError) as exc:
            if say:
                self.banner.set("attention", "Your saved prompts can't be listed", str(exc))
            return promptlib.shipped()

    def _prompt_menu(self) -> None:
        self.menu = prompt_menu(self, self._prompts(say=True))
        self.menu.popup(self.prompts_btn.mapToGlobal(self.prompts_btn.rect().bottomLeft()))

    def use_prompt(self, p) -> None:
        """Set the message up from a saved prompt: its category, what it attaches, and
        its text with what is known filled in. Nothing is sent."""
        if self.box.toPlainText().strip() and not self.ask.confirm(
                self, "Replace your message?", "What you've written in the message box will be "
                "replaced by the prompt.", "Replace"):
            return
        self.set_category(p.category)
        s = self.session
        here = s.canvas is not None and s.course is not None
        if not prompts.asks_for_assignment(p) or self.conv.place or not here:
            self._fill_in(p)
            return
        self.dialog = d = AssignmentPicker(self, s, needs_text=False)

        def got():
            if d.got.text and INSTRUCTIONS in p.attach:
                self._add_instructions(d.got)
            else:
                self.conv.place = prompts.place_of(s.course, d.got)
            self._fill_in(p, "" if d.got.text else d.got.name)
        d.accepted.connect(got)
        d.rejected.connect(lambda: self._fill_in(p))
        d.open()

    def _fill_in(self, p, bare: str = "") -> None:
        """bare: an assignment that has no instructions in Canvas."""
        place = dict(self.conv.place)
        if self.session.course is not None:
            place.setdefault("course", self.session.course.name)
        text = prompts.fill(p.text, place)
        self.box.setPlainText(text)
        left = to_fill(text)
        if bare and INSTRUCTIONS in p.attach:
            self.banner.set("attention", f"{bare} has no instructions in Canvas",
                            "They may be in a file or on a page. Add that as a file.")
        elif INSTRUCTIONS in p.attach and not any(
                f.role == INSTRUCTIONS and f.included for f in self.conv.files):
            self.banner.set("info", "This prompt works best with the assignment's instructions",
                            "Choose a course to take them from Canvas, or add them as a file.")
        if left:                                   # the first gap is chosen, to type over
            at = self.box.textCursor()
            at.setPosition(text.index(left[0]))
            at.setPosition(text.index(left[0]) + len(left[0]), QTextCursor.KeepAnchor)
            self.box.setTextCursor(at)
        self.box.setFocus()
        self.keep()
        self._show_starts()
        self.changed.emit()

    def save_prompt(self) -> None:
        """The message in the box, or the last one sent, as a prompt."""
        last = self.conv.exchanges[-1] if self.conv.exchanges else None
        text = self.box.toPlainText().strip()
        category = self.conv.category if text or last is None else last.category
        self.dialog = d = SavePrompt(self, self.session, text or (last.text if last else ""),
                                     category, self.conv)
        d.accepted.connect(lambda: self.banner.set("ok", "Prompt saved", str(d.path)))
        d.accepted.connect(self._show_starts)
        d.open()

    def _show_starts(self) -> None:
        """A few prompts to begin with, in a conversation that hasn't begun."""
        clear(self.starts_lay)
        c = self.conv
        fit = [] if c.exchanges or self.assist or self.box.toPlainText().strip() else \
            [p for p in self._prompts() if not p.problem and
             (not c.category or p.category == c.category)][:STARTS]
        for p in fit:
            self.starts_lay.addWidget(button(p.name, "chip", lambda _=False, p=p:
                                             self.use_prompt(p), "Use this saved prompt"))
        show_now(self.starts)
        self.starts.setVisible(bool(fit))

    def _go(self, x: cv.Exchange, new: bool) -> bool:
        why = self.why_not(retry=not new, text=x.text)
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
        a = self.assist
        if new and a is not None:
            x.subject = a.subject
            if not c.exchanges:                    # it begins: it gets a name and a group
                c.title = c.title or a.title
                if a.whose and not c.group:
                    c.group = prompts.suggested(a.place, {}, prompts.groups(
                        self.session.chats.list()))
            sections = c.whose.get("sections")
            if sections is not None:
                sections += [i for i in a.whose.get("sections", []) if i not in sections]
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
        if job.conv is self.conv:
            self.answered.emit(job.exchange)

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
        self._show_starts()
        n = len(self.conv.versions)
        self.versions_btn.setText(f"{n} earlier version{'s' * (n != 1)}")
        self.versions_btn.setVisible(bool(n))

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
        self.starts.setVisible(False)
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
        self.fresh.emit(chat.fresh(self.conv, text))

    def save_answer(self, a: cv.Answer) -> None:
        slug = re.sub(r"[^\w\- ]+", "", self.conv.name).strip()[:60] or "answer"
        self.save_text(a.text, slug + ".md")

    def save_text(self, text: str, name: str) -> None:
        """Save an answer, or a file in one, where the user says."""
        path = self.ask.save_as(self, name)
        if not path:
            return
        try:
            with atomic_write(Path(path), "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
        except OSError as exc:
            self.banner.set("error", "It wasn't saved", str(exc))
            return
        self.banner.set("ok", "Saved", path)

    # ---- a rubric in an answer (gui/reply_cards.py) ----
    def read_as(self, x: cv.Exchange, name: str) -> None:
        """Give an answer a category after it came."""
        x.read_as = name
        self.keep()
        self._show(x)
        self.changed.emit()

    def saved_at(self, x: cv.Exchange, f) -> Path | None:
        """The rubric file this was saved as, if it's still there."""
        path = x.answer.saved.get(f.key) if x.answer else None
        return Path(path) if isinstance(path, str) and Path(path).is_file() else None

    def keep_rubric(self, x: cv.Exchange, f) -> Path | None:
        """Save it to the rubric folder as a new rubric, once; None if it can't be."""
        path = self.saved_at(x, f)
        if path is not None:
            return path
        c = self.session.course
        prefix = course_prefix(c.code, c.name, c.term) if c else ""
        try:
            path = add_draft(self.session.settings.rubric_library, f.rubric.doc, prefix)
        except (PainterError, OSError) as exc:
            self.banner.set("error", "The rubric wasn't saved", str(exc))
            return None
        x.answer.saved[f.key] = str(path)
        self.keep()
        self._show(x)
        self.banner.set("ok", "Saved to your rubrics", f"{path.name}, as a new rubric with an "
                        "id of its own.")
        return path

    def open_rubric(self, x: cv.Exchange, f) -> None:
        path = self.keep_rubric(x, f)
        if path is not None:
            self.leave.emit("rubric_editor", {"path": path, "back": ("ask_model", {})})

    def show_changes(self, x: cv.Exchange, f) -> None:
        """What it would change in the rubric this conversation is about, in the editor."""
        if self.assist is not None:
            self.assist.show(self.conv, x, f)
            return
        if f.grades:
            self._compare(f.found.text)
            return
        path = find_rubric(self.session.settings.rubric_library,
                           self.conv.about.partition(":")[2])
        if path is None:
            self.banner.set("attention", "That rubric isn't in your rubric folder any more",
                            "Open this version in the rubric editor instead.")
            return
        self.leave.emit("rubric_editor", {"path": path, "back": ("ask_model", {}),
                                          "beside": (self.conv.id, x.id, f.key)})

    def _compare(self, text: str) -> None:
        """A grade file in an answer, against the grading it is about: in the Grade
        screen, which opens it as Grade setup does."""
        pair = session_for(text, self.session.grades_root)
        if pair is None:
            self.banner.set("attention", "Painter can't tell which grading this is about",
                            "It compares a grade file with grading you've begun in Grade "
                            "student submissions, for the same assignment and section.")
            return
        self.leave.emit("grade_setup", {"pick": pair, "start": True, "compare": text})

    def grade_with(self, x: cv.Exchange, f) -> None:
        path = self.keep_rubric(x, f) if f.rubric.state == READY else None
        if path is not None:
            self.leave.emit("grade_setup", {"pick": (None, path)})

    def ask_to_fix(self, reading) -> None:
        """Write the follow-up message; the user reads and sends it."""
        typed = self.box.toPlainText().rstrip()
        self.box.setPlainText((typed + "\n\n" if typed else "") + fix_message(reading))
        self.box.setFocus()
