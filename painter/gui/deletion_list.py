"""The deletion list: conversations the user means to delete, until they do.

Being on it is a mark in the conversation's own file (storage/chats.py). Delete
removes the files; Clear only takes the mark off."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QHeaderView, QMessageBox, QTableWidget, QTableWidgetItem, QVBoxLayout,
    QWidget,
)

from painter.errors import PainterError
from painter.gui.chat_text import when
from painter.gui.widgets import Banner, button, hbox, label
from painter.services.chat_deletion import delete

COLUMNS = ("Conversation", "Last used", "Added", "")


def confirm(parent, n: int) -> bool:
    box = QMessageBox(QMessageBox.Warning, "Delete for good?",
                      f"Delete {n} conversation{'s' * (n != 1)} from this computer? Their "
                      "messages and the text of their files will be gone, and can't be brought "
                      "back.\n\nAnything you saved from them stays. Copies a model's service may "
                      "keep aren't affected.", parent=parent)
    yes = box.addButton(f"Delete {n}", QMessageBox.DestructiveRole)
    box.setDefaultButton(box.addButton(QMessageBox.Cancel))
    box.exec()
    return box.clickedButton() is yes


class DeletionList(QWidget):
    changed = Signal()                 # something was deleted or taken off
    deleted = Signal(object)           # the ids that are gone
    cleared = Signal(str, str)         # (id, "") for one taken off
    opened = Signal(str)               # open this conversation

    def __init__(self, store):
        super().__init__()
        self.store = store
        self.confirm = confirm                     # tests replace it
        self.busy = lambda: ""                     # the conversation being answered
        self.rows = []
        self.why: dict[str, str] = {}              # id -> why it couldn't be deleted
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        lay.addWidget(label("Conversations you mean to delete. Nothing is deleted until you do "
                            "it here.", "muted", wrap=True))
        self.banner = Banner()
        for part in (self.banner.title, self.banner.text):
            part.setTextFormat(Qt.PlainText)
        lay.addWidget(self.banner)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.setAccessibleName("Conversations to delete")
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.verticalHeader().setDefaultSectionSize(40)
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(QHeaderView.ResizeToContents)
        head.setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.itemChanged.connect(lambda _: self._buttons())
        self.table.itemDoubleClicked.connect(
            lambda it: self.opened.emit(self.rows[it.row()].id))
        lay.addWidget(self.table, 1)
        self.empty = label("The list is empty. “Delete later” beside a conversation's name "
                           "adds it.", "muted", wrap=True)
        lay.addWidget(self.empty)
        lay.addStretch(0)
        self.delete_some = button("Delete selected", "danger", lambda: self.remove(self.ticked()))
        self.delete_all = button("Delete all", "danger", lambda: self.remove(self.ids()))
        self.clear_some = button("Clear selected", "", lambda: self.clear(self.ticked()),
                                 "Take them off the list and keep the conversations")
        self.clear_all = button("Clear all", "", lambda: self.clear(self.ids()),
                                "Empty the list and keep the conversations")
        lay.addLayout(hbox(self.delete_some, self.delete_all, None, self.clear_some,
                           self.clear_all))

    # ---- showing ----
    def show_rows(self, summaries) -> None:
        """The marked ones among these, the last added first; ticks are kept."""
        ticked = set(self.ticked())
        self.rows = sorted((s for s in summaries if s.to_delete), key=lambda s: s.to_delete,
                           reverse=True)
        t = self.table
        t.blockSignals(True)
        t.setRowCount(len(self.rows))
        for r, s in enumerate(self.rows):
            name = QTableWidgetItem(s.name)
            name.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
            name.setCheckState(Qt.Checked if s.id in ticked else Qt.Unchecked)
            name.setToolTip(s.name)
            note = f"Not deleted: {self.why[s.id]}" if s.id in self.why else s.problem or (
                "Pinned" if s.pinned else
                "Used since it was added" if s.used > s.to_delete else "")
            for c, it in enumerate((name, QTableWidgetItem(when(s.used)),
                                    QTableWidgetItem(when(s.to_delete)),
                                    QTableWidgetItem(note))):
                t.setItem(r, c, it)
        t.blockSignals(False)
        t.setVisible(bool(self.rows))
        self.empty.setVisible(not self.rows)
        self._buttons()

    def ids(self) -> list[str]:
        return [s.id for s in self.rows]

    def ticked(self) -> list[str]:
        return [s.id for r, s in enumerate(self.rows)
                if self.table.item(r, 0) is not None and
                self.table.item(r, 0).checkState() == Qt.Checked]

    def _buttons(self) -> None:
        some = bool(self.ticked())
        for b, on in ((self.delete_some, some), (self.clear_some, some),
                      (self.delete_all, bool(self.rows)), (self.clear_all, bool(self.rows))):
            b.setEnabled(on)

    # ---- the four buttons ----
    def remove(self, ids: list[str]) -> None:
        """Delete, once the user has agreed to the number."""
        if not ids or not self.confirm(self, len(ids)):
            return
        done = delete(self.store, ids, self.busy())
        self.why = dict(done.kept)
        self.deleted.emit(done.gone)
        n, left = len(done.gone), len(done.kept)
        if left:
            self.banner.set("error" if not n else "attention",
                            f"{n} deleted, {left} couldn't be",
                            "Still on the list, with the reason. If a file is open somewhere, "
                            "close it and try again.")
        else:
            self.banner.set("ok", f"{n} conversation{'s' * (n != 1)} deleted")
        self.changed.emit()

    def clear(self, ids: list[str]) -> None:
        """Off the list; the conversations stay as they are."""
        bad = []
        for i in ids:
            try:
                self.store.mark(i, "")
                self.cleared.emit(i, "")
                self.why.pop(i, None)
            except (PainterError, OSError) as exc:
                bad.append(str(exc))
        n = len(ids) - len(bad)
        if bad:
            self.banner.set("error", f"{len(bad)} couldn't be taken off the list",
                            "\n".join(bad))
        else:
            self.banner.set("info", f"{n} taken off the list", "The conversations are kept.")
        self.changed.emit()
