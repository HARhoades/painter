"""One message in a conversation and its answers, as gui/chat_pane.py shows them."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QFrame, QVBoxLayout, QWidget

from painter.gui.chat_text import MessageBox, ReplyText, as_typed, when
from painter.gui.reply_cards import card_for
from painter.gui.widgets import Banner, Pill, button, hbox, label
from painter.llm import conversation as cv
from painter.llm import model as m
from painter.llm.replies import find_files
from painter.services.ai_categories import NOTE, RUBRIC, category
from painter.services.ai_replies import files_in, shown_text, wanted, whole

STOPS = {m.CUT_OFF: "It reached its length limit, so it isn't complete.",
         m.FILTERED: "The service held some of it back.",
         m.DROPPED: "The connection dropped before it was complete.",
         m.STOPPED: "Stopped before it was complete."}


class ExchangeCard(QWidget):
    """One message and its answers."""

    def __init__(self, pane, x: cv.Exchange):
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
        self.edit = button("Edit", "link", lambda: self.pane.edit(x),
                           "Change this message and send it again. What came after it stays "
                           "readable as an earlier version")
        self.edit.setEnabled(self.pane.job is None)
        self.edit.setVisible(not x.continues and self.pane.editing != x.id)
        at = [] if self.pane.assist else [label(when(x.at), "muted")]     # no room in the panel
        lay.addLayout(hbox(label("<b>You</b>"), *at,
                           Pill("cached", category(x.category).title) if x.category else None,
                           None if x.included else Pill("cached", "Left out"), None, self.edit,
                           self.leave))
        if self.pane.editing == x.id:
            self._editor(lay)
        else:
            lay.addWidget(as_typed(x.text))
        if x.files:
            lay.addWidget(as_typed("Files: " + ", ".join(f.name for f in x.files), "muted"))
        return box

    def _editor(self, lay) -> None:
        x, pane = self.x, self.pane
        self.editor = MessageBox(lambda: pane.resend(x, self.editor.toPlainText()))
        self.editor.setAccessibleName("Change the message")
        self.editor.setPlainText(x.text)
        lay.addWidget(self.editor)
        later = len(pane.conv.exchanges) - pane.conv.exchanges.index(x) - 1
        if later:
            what = "The message after it stays" if later == 1 else \
                f"The {later} messages after it stay"
            lay.addWidget(label(f"{what} in an earlier version, and won't be sent with this one.",
                                "muted", wrap=True))
        lay.addLayout(hbox(None, button("Cancel", "", lambda: pane.edit(None)),
                           button("Send again", "primary",
                                  lambda: pane.resend(x, self.editor.toPlainText()))))
        self.editor.setFocus()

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
        if a.text and not old and not self.x.category and \
                (self.x.read_as or any(f.is_json and f.closed for f in find_files(a.text))):
            on = bool(self.x.read_as)
            self.read_btn = button("Don't read it as a rubric" if on else "Read it as a rubric",
                                   "link", lambda: self.pane.read_as(self.x, "" if on else RUBRIC),
                                   "" if on else "The answer has a file in it; if it's a rubric, "
                                   "Painter can check it and open it in the editor")
            lay.addLayout(hbox(self.read_btn, None))
        lay.addWidget(count)
        if old:
            lay.addLayout(hbox(Pill("cached", "Earlier try, not sent again"), None))
        files = [] if old or not a.text else files_in(self.pane.conv, self.x)
        if a.text:
            lay.addWidget(ReplyText(shown_text(self.x, files) if files else a.text))
        assist = self.pane.assist
        if a.text and not old and wanted(self.x) == NOTE and assist and assist.note:
            on = assist.noted(self.x)
            b = button("✓ Beside your note" if on else "Put it beside the note", "secondary",
                       lambda: assist.note(self.x, whole(self.pane.conv, self.x)), "" if on else
                       "To use it, change it, or keep yours")
            b.setEnabled(not on)
            lay.addLayout(hbox(b, None))
        for f in files:
            lay.addWidget(card_for(self.pane, self.x, f, wanted(self.x)))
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
