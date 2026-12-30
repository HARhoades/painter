"""Model assistance: a conversation with a model beside the screen it is about.

It is the same conversation widget as Ask a model's (gui/chat_pane.py), not another
one: it stands in one place or the other. So a conversation is never open twice, one
save can't undo another, and one answer comes at a time.
"""
from __future__ import annotations

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFrame, QScrollArea, QVBoxLayout, QWidget,
)

from painter.errors import PainterError
from painter.gui.assist import Assist
from painter.gui.chat_side import ChatSide
from painter.gui.chat_text import as_typed
from painter.gui.widgets import FoldButton, button, clear, hbox, label, plain, show_now
from painter.llm import conversation as cv
from painter.services import ai_categories as cats
from painter.services import ai_replies as replies

WIDTH = 400
STUDENT = "Contains student information"
STUDENT_TIP = ("While this is on, the conversation can only go to models marked as approved "
               "for PII. It covers the whole conversation, because every message sends the "
               "earlier ones again.")


class ModelPanel(QFrame):
    def __init__(self, win):
        super().__init__()
        self.setObjectName("modelpanel")
        self.setFixedWidth(WIDTH)
        self.win, self.session = win, win.session
        self.home = win.views["ask_model"]         # where the conversation widget lives
        self.pane = self.home.pane
        self.here = False                          # the widget is in this panel now
        self.assist: Assist | None = None
        self.shown = None
        self.offers: list = []
        self.tabbed = None                         # what the tabs were drawn for
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 14)
        lay.setSpacing(8)
        self.picker = QComboBox()
        self.picker.setAccessibleName("Conversation")
        self.picker.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.picker.setMinimumContentsLength(8)
        self.picker.activated.connect(self._picked)
        self.new_btn = button("New", "link", self.new, "Start a new conversation about this")
        self.full_btn = button("Full window", "link", lambda: win.go("ask_model", same=True),
                               "Carry on with this conversation in Ask a model")
        head = hbox(self.picker, self.new_btn, self.full_btn)
        head.setStretch(0, 1)
        self.head = label("Model assistance", "h2")
        lay.addWidget(self.head)
        self.tabs = QWidget()                      # more than one conversation (Assist.tabs)
        self.tabs_lay = hbox(spacing=8)
        self.tabs.setLayout(self.tabs_lay)
        lay.addWidget(self.tabs)
        lay.addLayout(head)
        self.option = QCheckBox()
        self.option.toggled.connect(lambda on: self.assist.option[2](on))
        lay.addWidget(self.option)
        self.student_btn = button(STUDENT, "chip", lambda on: self.pane.mark(on), STUDENT_TIP)
        self.student_btn.setCheckable(True)
        self.student_why = as_typed("", "muted")
        lay.addLayout(hbox(self.student_btn, None))
        lay.addWidget(self.student_why)
        self.fold = FoldButton("Model and files")
        self.fold.toggled.connect(self._folded)
        lay.addWidget(self.fold, 0, Qt.AlignLeft)
        self.side = ChatSide(self.pane, win.open_settings, None)
        self.side_area = QScrollArea()
        self.side_area.setWidgetResizable(True)
        self.side_area.setFrameShape(QFrame.NoFrame)
        self.side_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.side_area.setWidget(self.side)
        lay.addWidget(self.side_area, 2)
        self.lay = lay
        self.later = QTimer(self)                  # typing in the screen doesn't count each key
        self.later.setSingleShot(True)
        self.later.setInterval(400)
        self.later.timeout.connect(self._catch_up)
        self.pane.changed.connect(self._show_head)
        self.pane.kept.connect(self._list)
        self.pane.fresh.connect(lambda conv: self._open(conv) if self.here else None)
        self.pane.answered.connect(self._answered)
        self._folded(False)

    # ---- the widget comes and goes ----
    def use(self, assist: Assist) -> None:
        """Stand beside a screen, with the newest conversation about what is open."""
        moved = not self.here
        self.assist = self.pane.assist = assist
        self._show_tabs()
        if moved:
            self.home.lend()
            self.here = True
            self.pane.pane = assist.pane
            self.lay.addWidget(self.pane, 3)
            self.pane.show()
        if self.pane.conv.about != assist.about:
            self._open(self._newest() or self._fresh())
        elif moved:
            self._open(self.pane.conv)
        elif self.shown != assist.shown:           # the cards say which one is shown
            self.pane._show_all()
        self.shown = assist.shown
        offers = [(x.role, x.title) for x in assist.more]
        if offers != self.offers:                  # what the screen can add is different now
            self.offers = offers
            self.pane.changed.emit()
        self.later.start()

    def give_back(self, same: bool) -> None:
        """To Ask a model: this conversation, or the one that was open there."""
        if self.here:
            self.later.stop()
            self.pane.keep()
            self.here, self.assist, self.pane.assist, self.shown = False, None, None, None
            self.home.receive(same)

    def put_away(self) -> None:
        """The panel is hidden; its conversation stays in it, saved."""
        if self.here:
            self.later.stop()
            self.pane.keep()

    # ---- which conversation ----
    def _rows(self) -> list:
        return [s for s in self.session.chats.list()
                if self.assist and s.about == self.assist.about and not s.problem]

    def _newest(self) -> cv.Conversation | None:
        for s in sorted(self._rows(), key=lambda s: s.used, reverse=True):
            if not s.to_delete:
                try:
                    return self.session.chats.load(s.id)
                except (PainterError, OSError):
                    continue
        return None

    def _fresh(self) -> cv.Conversation:
        """Not on disk until something is written in it."""
        a = self.assist
        conv = cv.start(about=a.about, student_info=a.student_info,
                        student_why="On because it was started beside a screen with student "
                                    "information."
                        if a.student_info else "")
        cats.choose(conv, a.category)
        conv.whose, conv.place = dict(a.whose), dict(a.place)
        return conv

    def _show_tabs(self) -> None:
        a = self.assist
        now = (a.tabs, a.tab, a.option[:2] if a.option else None)
        if now == self.tabbed:                     # not again for each key typed in the screen
            return
        self.tabbed = now
        clear(self.tabs_lay)
        self.head.setVisible(not a.tabs)
        self.tabs.setVisible(bool(a.tabs))
        for name, title in a.tabs:
            b = button(plain(title), "chip", lambda _=False, name=name: a.set_tab(name))
            b.setCheckable(True)
            b.setChecked(name == a.tab)
            self.tabs_lay.addWidget(b)
        self.tabs_lay.addStretch(1)
        show_now(self.tabs)
        self.option.setVisible(a.option is not None)
        if a.option is not None:
            self.option.blockSignals(True)
            self.option.setText(a.option[0])
            self.option.setChecked(a.option[1])
            self.option.blockSignals(False)

    def _open(self, conv: cv.Conversation) -> None:
        self.pane.open(conv)
        self.pane.catch_up()
        self.fold.setChecked(not conv.exchanges and   # what goes along is settled first
                             (self.assist.settle_first or self.pane.model is None))
        self._list()

    def new(self) -> None:
        self._open(self._fresh())
        self.pane.box.setFocus()

    def _picked(self, index: int) -> None:
        chat_id = self.picker.itemData(index)
        if chat_id and chat_id != self.pane.conv.id:
            self.open_id(chat_id)

    def open_id(self, chat_id: str) -> None:
        try:
            self._open(self.session.chats.load(chat_id))
        except (PainterError, OSError) as exc:
            self._list()
            self.pane.banner.set("error", "That conversation can't be opened", str(exc))

    # ---- what came back ----
    def _answered(self, x: cv.Exchange) -> None:
        """A version of what is open is shown there straight away: nothing changes
        until it is accepted."""
        if not self.here or self.isHidden() or self.assist is None:
            return
        self.fold.setChecked(False)                # room for the conversation now
        if self.assist.note and replies.wanted(x) == cats.NOTE:
            self.assist.note(x, replies.whole(self.pane.conv, x))
            return
        found = [f for f in replies.files_in(self.pane.conv, x) if f.is_version and
                 self.assist.fits(f)]
        if found:
            self.pane.show_changes(x, found[-1])

    def show_answer(self, chat_id: str, exchange_id: str, key: str) -> None:
        """From Ask a model: this conversation, and one of its answers in the screen."""
        if self.pane.conv.id != chat_id:
            self.open_id(chat_id)
        for x in self.pane.conv.exchanges:
            for f in replies.files_in(self.pane.conv, x) if x.id == exchange_id else ():
                if f.key == key:
                    self.pane.show_changes(x, f)

    # ---- showing ----
    def _catch_up(self) -> None:
        if self.here and self.assist is not None:
            self.pane.catch_up()

    def _folded(self, is_open: bool) -> None:
        self.side_area.setVisible(is_open)

    def _list(self) -> None:
        if not self.here:
            return
        rows = self._rows()
        self.picker.clear()
        if not any(s.id == self.pane.conv.id for s in rows):
            self.picker.addItem("New conversation", self.pane.conv.id)
        for s in rows:
            self.picker.addItem(s.name, s.id)
        self.picker.setCurrentIndex(max(self.picker.findData(self.pane.conv.id), 0))
        self.picker.setToolTip(self.picker.currentText())
        self.new_btn.setEnabled(bool(self.pane.conv.exchanges))

    def _show_head(self) -> None:
        if not self.here:
            return
        c = self.pane.conv
        self.student_btn.setChecked(c.student_info)
        self.student_btn.setText(("✓ " if c.student_info else "") + STUDENT)
        self.student_why.setText(c.student_why if c.student_info else "")
        self.student_why.setVisible(bool(self.student_why.text()))
        size, model = self.pane.context(), self.pane.model
        full = f" · {size.share:.0%} full" if size.share is not None else ""
        self.fold.setText(f"Model and files · {model[1].shown if model else 'none chosen'}{full}")
        self.new_btn.setEnabled(bool(c.exchanges))
