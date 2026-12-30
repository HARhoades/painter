"""Ask a model: conversations with the models set up in Settings › Models, about
anything, with any files. Works offline as far as Canvas is concerned.

Three columns: the conversations, the one that's open (gui/chat_pane.py), and what
the model gets (gui/chat_side.py). The second tab is the deletion list
(gui/deletion_list.py).
"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QMenu,
    QScrollArea, QStackedWidget, QVBoxLayout, QWidget,
)

from painter.errors import PainterError
from painter.gui.chat_groups import GroupLine, Heading, arranged
from painter.gui.chat_pane import ChatPane
from painter.gui.chat_side import ChatSide
from painter.gui.chat_text import as_typed, when
from painter.gui.deletion_list import DeletionList
from painter.gui.model_panel import STUDENT, STUDENT_TIP
from painter.gui.style import ICONS
from painter.gui.views import View
from painter.gui.widgets import SearchBox, button, hbox, label
from painter.llm import conversation as cv
from painter.services.ai_prompts import groups

HEADING = Qt.UserRole + 1              # on a list row that is a heading
NAME_WIDTH = 176                       # a name in the list keeps to one line
PIN = ICONS / "pin.svg"

class TitleBox(QLineEdit):
    """The conversation's title, changed where it stands. Enter keeps it, Esc doesn't."""
    done = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("chattitle")
        self.setAccessibleName("Title of the conversation")
        self.setPlaceholderText("Title this conversation")
        self.setToolTip("Click to change the title")
        self.setMaxLength(120)
        self.kept = ""

    def show_title(self, title: str) -> None:
        self.kept = title
        if not self.hasFocus() and self.text() != title:
            self.setText(title)
            self.setCursorPosition(0)              # a long one shows its beginning

    def keyPressEvent(self, ev):                   # noqa: N802 - Qt name
        if ev.key() == Qt.Key_Escape:
            self.setText(self.kept)
            self.done.emit()
        elif ev.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.done.emit()                       # leaving the box is what keeps it
        else:
            super().keyPressEvent(ev)


class AskModelView(View):
    name = "ask_model"
    section = "ask"
    title = "Ask a model"
    needs_canvas = False
    waiting = Signal(int)              # how many are on the deletion list now

    def __init__(self, win):
        super().__init__(win)
        self.page.setContentsMargins(20, 16, 20, 16)
        self.page.setSpacing(12)
        self.pane = ChatPane(self.session, "ask")
        self.side = ChatSide(self.pane, win.open_settings)
        self.page.addLayout(self._tabs())
        work = QWidget()
        body = QHBoxLayout(work)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(14)
        body.addWidget(self._list())
        body.addWidget(self._middle(), 1)
        side = QScrollArea()                       # a long list of files scrolls by itself
        side.setWidgetResizable(True)
        side.setFrameShape(QFrame.NoFrame)
        side.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        side.setWidget(self.side)
        side.setFixedWidth(self.side.width() + 14)
        body.addWidget(side)
        self.deletion = DeletionList(self.session.chats)
        self.deletion.busy = lambda: self.pane.job.conv.id if self.pane.job else ""
        self.deletion.cleared.connect(self.pane.listed)
        self.deletion.deleted.connect(self.pane.forget)
        self.deletion.opened.connect(self._open_listed)
        self.deletion.changed.connect(self.refresh)
        self.stack = QStackedWidget()
        self.stack.addWidget(work)
        self.stack.addWidget(self.deletion)
        self.page.addWidget(self.stack, 1)
        self.pane.changed.connect(self._show_head)
        self.pane.kept.connect(self.refresh)
        self.pane.fresh.connect(lambda conv: self.open(conv) if self.has_pane else None)
        self.pane.leave.connect(lambda name, kw: win.go(name, **kw))
        self.opened = False
        self.folded: set[str] = set()              # headings whose conversations are hidden
        self.unfolded: set[str] = set()            # and of those that start so, the shown
        self.rows = []
        self.has_pane, self.mine = True, ""        # lent to the side panel; what was open then

    def _tabs(self):
        self.chats_tab = button("Conversations", "chip", lambda: self.show_tab(False))
        self.delete_tab = button("Deletion list", "chip", lambda: self.show_tab(True),
                                 "Conversations you mean to delete, until you do")
        for b in (self.chats_tab, self.delete_tab):
            b.setCheckable(True)
        self.chats_tab.setChecked(True)
        return hbox(self.chats_tab, self.delete_tab, None)

    def show_tab(self, deletion: bool) -> None:
        self.pane.keep()
        self.stack.setCurrentIndex(int(deletion))
        self.chats_tab.setChecked(not deletion)
        self.delete_tab.setChecked(deletion)
        self.refresh()
        self._show_head()

    def _list(self) -> QWidget:
        col = QWidget()
        col.setFixedWidth(208)
        lay = QVBoxLayout(col)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        self.new_btn = button("＋ New conversation", "primary", self.new)
        lay.addWidget(self.new_btn)
        self.search = SearchBox("conversations")
        self.search.textChanged.connect(lambda _: self._filter())
        lay.addWidget(self.search)
        self.pinned_btn = button("Pinned", "chip", lambda _: self._filter(),
                                 "Show only pinned conversations")
        self.pinned_btn.setCheckable(True)
        self.pinned_btn.setIcon(QIcon(str(PIN)))
        lay.addWidget(self.pinned_btn, 0, Qt.AlignLeft)
        self.chats = QListWidget()
        self.chats.setObjectName("chats")
        self.chats.setAccessibleName("Conversations")
        self.chats.setWordWrap(True)
        self.chats.setIconSize(QSize(14, 14))
        self.chats.setTextElideMode(Qt.ElideRight)
        self.chats.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.chats.itemClicked.connect(self._clicked)
        self.chats.itemActivated.connect(self._clicked)
        self.chats.setContextMenuPolicy(Qt.CustomContextMenu)
        self.chats.customContextMenuRequested.connect(self._menu)
        lay.addWidget(self.chats, 1)
        self.none = label("No conversations yet.", "muted", wrap=True)
        lay.addWidget(self.none)
        return col

    def _middle(self) -> QWidget:
        col = QWidget()
        col.setMinimumWidth(290)
        lay = QVBoxLayout(col)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.title_box = TitleBox()
        self.title_box.editingFinished.connect(self._titled)
        self.title_box.done.connect(self._title_done)
        self.pin_btn = button("Pin", "link", self._pin_open)
        self.list_btn = button("", "link", self._list_open)
        head = hbox(self.title_box, self.pin_btn, self.list_btn)
        head.setStretch(0, 1)
        lay.addLayout(head)
        self.group_line = GroupLine()
        self.group_line.chosen.connect(self._group_open)
        lay.addWidget(self.group_line)
        self.student_btn = button(STUDENT, "chip", lambda on: self.pane.mark(on), STUDENT_TIP)
        self.student_btn.setCheckable(True)
        self.student_why = as_typed("", "muted")
        lay.addLayout(hbox(self.student_btn, None))
        lay.addWidget(self.student_why)
        lay.addWidget(self.pane, 1)
        self.middle = lay
        return col

    # ---- the conversation widget, lent to the side panel (gui/model_panel.py) ----
    def lend(self) -> None:
        self.pane.keep()
        self.mine = self.pane.conv.id
        self.has_pane = False

    def receive(self, same: bool) -> None:
        """It comes back, with the conversation it has now (same) or the one that was
        open here, read again because it may have been used in the panel."""
        self.has_pane = self.opened = True
        self.pane.pane = "ask"
        self.middle.addWidget(self.pane, 1)
        self.pane.show()
        conv = self.pane.conv
        if not same:
            try:
                conv = self.session.chats.load(self.mine)
            except (PainterError, OSError):        # it was new, or is gone
                conv = cv.start()
        self.pane.open(conv)
        self.title_box.kept = conv.title
        self.title_box.setText(conv.title)
        if same and conv.whose.get("students"):    # or it would be out of sight
            self.unfolded.add(Heading("", under=conv.group.get("name", "")).key)
        self.refresh()

    # ---- the list ----
    def refresh(self) -> None:
        """The conversations on disk, pinned ones first; the open one stays chosen."""
        self.rows = self.session.chats.list()
        self.chats.clear()
        for s in arranged(self.rows):
            if isinstance(s, Heading):
                self.chats.addItem(self._heading(s))
                continue
            facts = ["To delete"] * bool(s.to_delete)
            facts += ["Student info"] * s.student_info + [when(s.used)] * bool(s.used)
            name = self.chats.fontMetrics().elidedText(
                s.name, Qt.ElideRight, NAME_WIDTH - 20 * s.pinned)
            it = QListWidgetItem(f"{name}\n{' · '.join(facts) or s.problem}")
            it.setData(Qt.UserRole, s)
            it.setToolTip(s.problem or s.name)
            if s.pinned:
                it.setIcon(QIcon(str(PIN)))
                it.setData(Qt.AccessibleTextRole, f"Pinned: {it.text()}")
            self.chats.addItem(it)
            if s.id == self.pane.conv.id:
                self.chats.setCurrentItem(it)
        self.deletion.show_rows(self.rows)
        n = sum(bool(s.to_delete) for s in self.rows)
        self.delete_tab.setText(f"Deletion list ({n})" if n else "Deletion list")
        self.waiting.emit(n)
        self.group_line.show_for(self.pane.conv, self.rows)
        self._filter()

    def _heading(self, h: Heading) -> QListWidgetItem:
        """A group's name, with what its conversations have used, sent and received."""
        n = h.sent + h.received
        room = NAME_WIDTH + 8 - self.chats.fontMetrics().horizontalAdvance(f"{n:,}  ▾ ") \
            if n else NAME_WIDTH
        name = self.chats.fontMetrics().elidedText(h.text, Qt.ElideRight, room)
        it = QListWidgetItem(f"{'    ' * bool(h.under)}{'▸' if self.is_folded(h) else '▾'} {name}"
                             + (f"  {n:,}" if n else ""))
        it.setData(HEADING, h)
        font = it.font()
        font.setBold(True)
        it.setFont(font)
        it.setFlags(Qt.ItemIsEnabled)
        it.setToolTip(f"{h.text}\n{h.sent:,} tokens sent, {h.received:,} received" if h.group
                      else h.text)
        return it

    def is_folded(self, h: Heading) -> bool:
        return h.key not in self.unfolded if h.under else h.key in self.folded

    def _filter(self) -> None:
        shown, pinned = 0, self.pinned_btn.isChecked()
        heads = []                                 # the headings over the row, outermost first
        for i in range(self.chats.count()):
            it = self.chats.item(i)
            h = it.data(HEADING)
            if h:
                heads = [*heads[:1], it] if h.under else [it]
                it.setHidden(True)                 # until something under it matches
                continue
            s = it.data(Qt.UserRole)
            ok = self.search.matches(s.name, s.group.get("name", "")) and \
                (s.pinned or not pinned)
            shown += ok
            for head in heads if ok else ():
                head.setHidden(not ok)
                ok = ok and (self.search.active or pinned or
                             not self.is_folded(head.data(HEADING)))
            it.setHidden(not ok)
        self.none.setText("No conversations yet." if not self.rows else
                          "No conversations match." if self.search.active else
                          "None are pinned yet. “Pin” is beside a conversation's title.")
        self.none.setVisible(not shown)

    # ---- pinning ----
    def set_pinned(self, chat_id: str, on: bool) -> None:
        try:
            self.session.chats.pin(chat_id, on)
        except (PainterError, OSError) as exc:
            self.pane.banner.set("error", "It wasn't pinned" if on else "It wasn't unpinned",
                                 str(exc))
            return
        self.pane.changed_on_disk(chat_id, pinned=on)
        self.refresh()
        self._show_head()

    def _pin_open(self) -> None:
        if self.pane.keep():
            self.set_pinned(self.pane.conv.id, not self.pane.conv.pinned)

    # ---- groups ----
    def set_group(self, chat_id: str, group: dict) -> bool:
        try:
            self.session.chats.put_in_group(chat_id, group)
        except (PainterError, OSError) as exc:
            self.pane.banner.set("error", "The group wasn't changed", str(exc))
            return False
        self.pane.changed_on_disk(chat_id, group=dict(group))
        return True

    def _group_open(self, group: dict) -> None:
        if self.pane.keep() and self.set_group(self.pane.conv.id, group):
            self.folded.discard(group.get("name", ""))
            self.refresh()

    def rename_group(self, name: str) -> None:
        """Every conversation in it gets the new name. One that exists: they join it."""
        new = self.group_line.ask_name(self, "Rename the group", name)
        if not new or new == name:
            return
        there = groups(self.rows)
        for s in [s for s in self.rows if s.group.get("name") == name]:
            if not self.set_group(s.id, there.get(new) or {**s.group, "name": new}):
                break                              # the rest stay, under the old name
        self.refresh()

    def ungroup(self, name: str) -> None:
        for s in [s for s in self.rows if s.group.get("name") == name]:
            if not self.set_group(s.id, {}):
                break
        self.refresh()

    def _clicked(self, item) -> None:
        h = item.data(HEADING)
        if h:                                      # fold its conversations away, or open them
            if h.under:
                self.unfolded ^= {h.key}
            else:
                self.folded ^= {h.key}
            self.refresh()
            return
        self.open_id(item.data(Qt.UserRole).id)

    def open_id(self, chat_id: str) -> None:
        if chat_id == self.pane.conv.id:
            return
        try:
            conv = self.session.chats.load(chat_id)
        except (PainterError, OSError) as exc:
            self.refresh()
            self.pane.banner.set("error", "That conversation can't be opened", str(exc))
            return
        self.open(conv)

    def _open_listed(self, chat_id: str) -> None:
        self.show_tab(False)
        self.open_id(chat_id)

    # ---- putting one on the deletion list by hand ----
    def set_listed(self, chat_id: str, on: bool) -> None:
        at = cv.now() if on else ""
        try:
            self.session.chats.mark(chat_id, at)
        except (PainterError, OSError) as exc:
            self.pane.banner.set("error", "The deletion list wasn't changed", str(exc))
            return
        self.pane.listed(chat_id, at)
        self.refresh()
        self._show_head()

    def _list_open(self) -> None:
        if self.pane.keep():
            self.set_listed(self.pane.conv.id, not self.pane.conv.to_delete)

    def _menu(self, at) -> None:
        item = self.chats.itemAt(at)
        if item is None:
            return
        h = item.data(HEADING)
        if h and not h.group:
            return
        menu = QMenu(self)
        if h:
            menu.addAction("Rename the group", lambda: self.rename_group(h.group))
            menu.addAction("Ungroup its conversations", lambda: self.ungroup(h.group))
            menu.popup(self.chats.viewport().mapToGlobal(at))
            return
        s = item.data(Qt.UserRole)
        if not s.problem:
            menu.addAction("Unpin" if s.pinned else "Pin",
                           lambda: self.set_pinned(s.id, not s.pinned))
            menu.addAction("Rename", lambda: self.rename(s.id))
        menu.addAction("Take off the deletion list" if s.to_delete else
                       "Add to the deletion list",
                       lambda: self.set_listed(s.id, not s.to_delete))
        menu.popup(self.chats.viewport().mapToGlobal(at))

    def open(self, conv: cv.Conversation) -> None:
        self._titled()                             # one being typed is kept, not carried over
        self.title_box.clearFocus()
        self.pane.open(conv)
        self.refresh()
        self.pane.box.setFocus()

    def new(self) -> None:
        self.pinned_btn.setChecked(False)          # or the new one wouldn't be listed
        self.open(cv.start())

    # ---- its name and its mark ----
    def _show_head(self) -> None:
        c = self.pane.conv
        self.title_box.show_title(c.title)
        kept = not c.empty
        self.pin_btn.setVisible(kept)
        self.pin_btn.setText("Unpin" if c.pinned else "Pin")
        self.pin_btn.setToolTip("" if c.pinned else "Keep it at the top of the list")
        self.list_btn.setVisible(kept)
        self.list_btn.setText("Don't delete" if c.to_delete else "Delete later")
        self.list_btn.setToolTip("Take it off the deletion list" if c.to_delete else
                                 "Put it on the deletion list. Nothing is deleted until you "
                                 "do it there.")
        self.group_line.setVisible(kept)
        self.group_line.show_for(c, self.rows)
        self.student_btn.setChecked(c.student_info)
        self.student_btn.setText(("✓ " if c.student_info else "") + STUDENT)
        self.student_why.setText(c.student_why if c.student_info else "")
        self.student_why.setVisible(bool(self.student_why.text()))

    def _titled(self) -> None:
        """The title box was left. An emptied one goes back to the first words written."""
        c, typed = self.pane.conv, " ".join(self.title_box.text().split())
        title = typed or (cv.title_from(c.exchanges[0].text) if c.exchanges else "")
        if title != c.title:
            c.title = title
            self.pane.keep()
        self.title_box.kept = title
        self.title_box.setText(title)
        self._show_head()

    def _title_done(self) -> None:
        self._titled()
        self.pane.box.setFocus()

    def rename(self, chat_id: str) -> None:
        """Open it with the cursor in its title."""
        self.open_id(chat_id)
        if self.pane.conv.id == chat_id:
            self.title_box.setFocus()
            self.title_box.selectAll()

    # ---- coming and going ----
    def enter(self, chat: str = "", deletion: bool = False, category: str = "",
              called: str = "", **kw) -> None:
        """category: start a new conversation that asks for that. (same, from the side
        panel's Full window, was seen to by the window: receive().)"""
        if not self.opened:
            self.opened = True
            self.pane.open(self.pane.conv)
        self.pane.settings_changed()
        self.show_tab(deletion)
        if chat:
            self.open_id(chat)
        if category:
            self.open(cv.start(title=called))
            self.pane.set_category(category)

    def settings_closed(self, changed: set[str]) -> None:
        self.pane.settings_changed()

    def unsaved_ok(self, closing: bool = False) -> bool:
        self._titled()
        self.pane.keep()                           # an answer still coming carries on
        return True

    def save_or_recover(self) -> str:
        return "Your conversation is saved." if self.pane.keep() and not self.pane.conv.empty \
            else ""

    def close_ok(self) -> bool:
        """Painter is closing: an answer still coming is stopped, if the user agrees, and
        what has come is kept."""
        if self.pane.job is None:
            return True
        if not self.pane.ask.confirm(self.win, "Close Painter?", "A model is still answering. "
                                     "Stop it and close? What has come so far is kept.",
                                     "Stop and close"):
            return False
        self.pane.finish()
        return True
