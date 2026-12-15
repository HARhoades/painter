"""Which file opens first (G9): the list of rules, edited for one assignment (from
the submissions pane) or as the default for all (Settings › Rubrics)."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QLineEdit, QListWidget, QListWidgetItem,
    QVBoxLayout, QWidget,
)

from painter.gui.widgets import button, hbox, label
from painter.services.submission_files import RULE_KINDS, OpenRule

ANY = "Any type"


class OpenRulesEditor(QWidget):
    """Rules in order (the first that matches one of the student's files wins), with
    ↑ ↓ and Remove, and a row to add one: a type, a name pattern, or both."""
    changed = Signal()

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.list = QListWidget()
        self.list.setAccessibleName("Open first: rules, tried in order")
        self.list.setMaximumHeight(120)
        self.list.currentRowChanged.connect(self._buttons)
        lay.addWidget(self.list)
        self.up_btn = button("↑", "icon", lambda: self._move(-1), "Try this rule earlier")
        self.down_btn = button("↓", "icon", lambda: self._move(1), "Try this rule later")
        self.remove_btn = button("Remove", "link", self._remove)
        lay.addLayout(hbox(self.up_btn, self.down_btn, self.remove_btn, None, spacing=8))
        self.kind = QComboBox()
        self.kind.setAccessibleName("File type")
        self.kind.addItem(ANY, None)
        for key, text in RULE_KINDS.items():
            self.kind.addItem(text, key)
        self.pattern = QLineEdit()
        self.pattern.setPlaceholderText("Named like, e.g. *report* (optional)")
        self.pattern.setAccessibleName("File name pattern")
        self.pattern.returnPressed.connect(self._add)
        self.add_btn = button("Add", "secondary", self._add)
        lay.addLayout(hbox(self.kind, self.pattern, self.add_btn, spacing=8))
        self._rules: list[OpenRule] = []
        self._buttons()

    def rules(self) -> list[OpenRule]:
        return list(self._rules)

    def set_rules(self, rules: list[OpenRule]) -> None:
        self._rules = list(rules)
        self._fill(0 if rules else -1)

    def _fill(self, row: int) -> None:
        self.list.clear()
        for r in self._rules:
            self.list.addItem(QListWidgetItem(r.describe()))
        if not self._rules:
            self.list.addItem(QListWidgetItem("No rules: the first file in the list opens."))
        self.list.setCurrentRow(row if self._rules else -1)
        self._buttons()

    def _buttons(self, *_):
        row = self.list.currentRow() if self._rules else -1
        self.up_btn.setEnabled(row > 0)
        self.down_btn.setEnabled(0 <= row < len(self._rules) - 1)
        self.remove_btn.setEnabled(row >= 0)

    def _move(self, step: int) -> None:
        row = self.list.currentRow()
        to = row + step
        if 0 <= row < len(self._rules) and 0 <= to < len(self._rules):
            self._rules[row], self._rules[to] = self._rules[to], self._rules[row]
            self._fill(to)
            self.changed.emit()

    def _remove(self) -> None:
        row = self.list.currentRow()
        if 0 <= row < len(self._rules):
            del self._rules[row]
            self._fill(min(row, len(self._rules) - 1))
            self.changed.emit()

    def _add(self) -> None:
        rule = OpenRule.from_data({"kind": self.kind.currentData(),
                                   "pattern": self.pattern.text()})
        if rule is None or rule in self._rules:
            return
        self._rules.append(rule)
        self.pattern.clear()
        self.kind.setCurrentIndex(0)
        self._fill(len(self._rules) - 1)
        self.changed.emit()


class OpenRulesDialog(QDialog):
    """This assignment's rules, from the submissions pane."""

    def __init__(self, parent, title: str, rules: list[OpenRule], default: list[OpenRule]):
        super().__init__(parent)
        self.setWindowTitle(f"Open first · {title}")
        lay = QVBoxLayout(self)
        lay.addWidget(label("For this assignment, open first:", "h2"))
        self.editor = OpenRulesEditor()
        self.editor.set_rules(rules)
        lay.addWidget(self.editor)
        after = "; ".join(r.describe() for r in default) or "none"
        lay.addWidget(label(f"Then the default rules (Settings › Rubrics): {after}.",
                            "muted", wrap=True))
        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)
        self.resize(520, 320)
