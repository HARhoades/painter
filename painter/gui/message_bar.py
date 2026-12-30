"""The message bar under the top bar: news that belongs to no one screen, on
whatever screen is showing.

One message shows at a time, the most important first (work not saved, then
errors, then things to check, then news); the others wait behind a count and a
Next button. A message has a key: setting it again updates it in place, and
clearing the key takes it away, so whoever raised it can keep it current. A
message about unsaved work can't be closed; it goes when the work is saved.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget

from painter.gui.widgets import Banner, button, hbox, label

UNSAVED, ERROR, CHECK, NEWS = range(4)        # priority: the lowest shows first


@dataclass
class Message:
    key: str
    kind: str                                  # a Banner kind
    title: str
    body: str = ""
    priority: int = NEWS
    actions: list[tuple[str, Callable]] = field(default_factory=list)
    closable: bool = True
    on_close: Callable | None = None           # called when the user closes it


class MessageBar(QWidget):
    def __init__(self):
        super().__init__()
        self.messages: dict[str, Message] = {}
        self.current: Message | None = None
        self.banner = Banner()
        self.banner.setAccessibleName("Message")
        self.more = label("", "muted")
        self.next_btn = button("Next", "link", self.show_next, "Show the next message")
        self.close_btn = button("✕", "icon", self.close_current, "Close this message")
        self.close_btn.setAccessibleName("Close this message")
        lay = self.banner.layout()
        for w in (self.more, self.next_btn, self.close_btn):
            lay.addWidget(w, 0, Qt.AlignTop)
        self.setLayout(hbox(margins=(20, 10, 20, 0)))
        self.layout().addWidget(self.banner)
        self.setVisible(False)

    def __contains__(self, key: str) -> bool:
        return key in self.messages

    def order(self) -> list[Message]:
        """Most important first; the same importance: in the order they came."""
        return sorted(self.messages.values(), key=lambda m: m.priority)

    def post(self, message: Message) -> None:
        """Show a message, or update the one with its key. A more important one
        takes the place of what's showing; otherwise it joins the count."""
        self.messages[message.key] = message
        cur = self.current
        if cur is None or cur.key == message.key or message.priority < cur.priority:
            self.current = message
        self._show()

    def clear(self, key: str) -> None:
        """Take a message away (its cause is over)."""
        if self.messages.pop(key, None) is None:
            return
        if self.current is not None and self.current.key == key:
            self.current = next(iter(self.order()), None)
        self._show()

    def close_current(self) -> None:
        """The ✕."""
        m = self.current
        if m is None or not m.closable:
            return
        self.clear(m.key)
        if m.on_close is not None:
            m.on_close()

    def show_next(self) -> None:
        keys = [m.key for m in self.order()]
        if self.current is not None and len(keys) > 1:
            at = keys.index(self.current.key)
            self.current = self.messages[keys[(at + 1) % len(keys)]]
            self._show()

    def _show(self) -> None:
        m, others = self.current, len(self.messages) - 1
        if m is not None:
            self.banner.clear_actions()
            self.banner.set(m.kind, m.title, m.body)
            for text, slot in m.actions:
                self.banner.add_action(button(text, "link", lambda _=False, f=slot: f()))
            self.close_btn.setVisible(m.closable)
            self.more.setText(f"{others} more")
            self.more.setVisible(others > 0)
            self.next_btn.setVisible(others > 0)
        self.setVisible(m is not None)
