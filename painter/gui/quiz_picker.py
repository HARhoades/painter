"""The editor's small helpers: the type picker, and undo history."""
from __future__ import annotations

import json
import time

from PySide6.QtWidgets import QDialog, QGridLayout, QSpinBox, QVBoxLayout

from painter.gui.widgets import button, hbox, label
from painter.quiz import types


class TypePicker(QDialog):
    """"＋ Question": pick a type and where the card goes."""

    def __init__(self, parent, position: int, last: int):
        super().__init__(parent)
        self.setWindowTitle("Add a question")
        self.setModal(True)
        self.choice: str | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 18)
        lay.setSpacing(12)
        lay.addWidget(label("What kind of question?", "h2"))
        grid = QGridLayout()
        grid.setSpacing(10)
        for n, slug in enumerate(types.PICKER):
            mod = types.get(slug)
            b = button(f"{mod.LABEL}\n{mod.DESCRIPTION}", "chip",
                       lambda _=False, s=slug: self._pick(s))
            b.setAccessibleName(mod.LABEL)
            b.setMinimumHeight(64)
            b.setStyleSheet("text-align: left; padding: 8px 14px;")
            grid.addWidget(b, n // 2, n % 2)
        lay.addLayout(grid)
        self.position = QSpinBox()
        self.position.setRange(1, max(last, 1))
        self.position.setValue(max(1, min(position, last)))
        self.position.setAccessibleName("Insert as question number")
        lay.addLayout(hbox(label("Insert as question"), self.position, None))
        lay.addWidget(label("Other kinds (matching, ordering, fill in the blank…) come "
                            "later; questions of those kinds pulled from Canvas are kept "
                            "as they are.", "muted", wrap=True))
        lay.addLayout(hbox(None, button("Cancel", "", self.reject)))

    def _pick(self, slug: str):
        self.choice = slug
        self.accept()

    @staticmethod
    def ask(parent, position: int, last: int) -> tuple[str, int] | None:
        d = TypePicker(parent, position, last)
        if d.exec() == QDialog.Accepted and d.choice:
            return d.choice, d.position.value()
        return None


class History:
    """Undo and redo by whole-document snapshots. Typing in one field is
    one step: edits to the same field within `window` seconds merge."""

    def __init__(self, doc: dict, window: float = 1.5, clock=time.monotonic):
        self.states = [json.dumps(doc, sort_keys=True)]
        self.at = 0
        self.window, self.clock = window, clock
        self._last: tuple[str, float] | None = None

    def record(self, doc: dict, key: str = "") -> None:
        state = json.dumps(doc, sort_keys=True)
        if state == self.states[self.at]:
            return
        now = self.clock()
        merge = (key and self._last and self._last[0] == key
                 and now - self._last[1] <= self.window and self.at > 0)
        del self.states[self.at + 1:]
        if merge:
            self.states[self.at] = state
        else:
            self.states.append(state)
            self.at += 1
        self._last = (key, now) if key else None

    def can_undo(self) -> bool:
        return self.at > 0

    def can_redo(self) -> bool:
        return self.at < len(self.states) - 1

    def undo(self) -> dict:
        self.at = max(0, self.at - 1)
        self._last = None
        return json.loads(self.states[self.at])

    def redo(self) -> dict:
        self.at = min(len(self.states) - 1, self.at + 1)
        self._last = None
        return json.loads(self.states[self.at])
