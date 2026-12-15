"""The access windows in Quiz settings: the quiz open at other times for some
sections (quiz.windows), each a card with its name, sections and dates."""
from __future__ import annotations

from PySide6.QtWidgets import QLineEdit, QVBoxLayout

from painter.gui.quiz_fields import DateTimeField, FieldWidget
from painter.gui.widgets import Card, button, hbox, label
from painter.quiz.document import DATE_KEYS
from painter.quiz.windows import new_window, section_names

DATES = (("unlock_at", "Available from"), ("due_at", "Due"), ("lock_at", "Until"))


class WindowCard(Card):
    """One window. Edits go straight into its dict; `edited` is the field's."""

    def __init__(self, owner: "AccessWindowsField", window: dict, number: int):
        super().__init__()
        self.owner, self.window = owner, window
        self.name = QLineEdit(window.get("name") or "")
        self.name.setAccessibleName(f"Access window {number}: name")
        self.name.setPlaceholderText(f"Window {number}")
        self.name.textEdited.connect(self._named)
        self.sections = QLineEdit(", ".join(window.get("sections") or []))
        self.sections.setAccessibleName(f"Access window {number}: sections")
        self.sections.setPlaceholderText("e.g. A3-8, A4-8")
        self.sections.textEdited.connect(self._sectioned)
        self.remove_btn = button("Remove", "", lambda: owner.remove(self.window),
                                 "Remove this access window")
        row = hbox(label("<b>Window</b>"), self.name, self.remove_btn, spacing=8)
        row.setStretch(1, 1)
        self.body.addLayout(row)
        self.body.addWidget(label("Sections"))
        self.body.addWidget(self.sections)
        self.body.addWidget(label("Section names as Canvas shows them, separated by commas. "
                                  "They are matched in each course when the quiz is pushed.",
                                  "muted", wrap=True))
        self.dates: dict[str, DateTimeField] = {}
        for key, text in DATES:
            f = DateTimeField(text)
            f.set_value(window.get(key))
            f.edited.connect(lambda k=key, w=f: self._dated(k, w))
            self.body.addWidget(f)
            self.dates[key] = f

    def _named(self, text: str) -> None:
        self.window["name"] = text.strip()
        self.owner.changed("name", self.window)

    def _sectioned(self, text: str) -> None:
        self.window["sections"] = section_names(text)
        self.owner.changed("sections", self.window)

    def _dated(self, key: str, field: DateTimeField) -> None:
        self.window[key] = field.value()
        self.owner.changed(key, self.window)


class AccessWindowsField(FieldWidget):
    """The list of windows (the draft's doc["windows"]); value() is that list.
    `where` names the last edit, for undo: typing in one box is one step, and
    adding or removing a window is a step of its own."""

    def __init__(self):
        super().__init__()
        self._windows: list[dict] = []
        self.where, self._steps = "windows", 0
        self.cards: list[WindowCard] = []
        self.col = QVBoxLayout()
        self.col.setContentsMargins(0, 0, 0, 0)
        self.col.setSpacing(10)
        self.add_btn = button("＋ Add an access window", "", self.add,
                              "Open the quiz at other times for some sections")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        lay.addLayout(self.col)
        lay.addLayout(hbox(self.add_btn, None))

    def value(self) -> list[dict]:
        return self._windows

    def changed(self, what: str, window: dict | None = None) -> None:
        if window is None:                    # added or removed: never merged
            self._steps += 1
            self.where = f"windows.{what}.{self._steps}"
        else:
            self.where = f"windows.{window['id']}.{what}"
        self.edited.emit()

    def set_value(self, value) -> None:
        self._windows = value if isinstance(value, list) else []
        self._fill()

    def _fill(self) -> None:
        for c in self.cards:
            c.hide()
            self.col.removeWidget(c)
            c.deleteLater()
        self.cards = [WindowCard(self, w, n) for n, w in enumerate(self._windows, start=1)]
        for c in self.cards:
            self.col.addWidget(c)

    def add(self) -> None:
        w = new_window(len(self._windows) + 2)        # the quiz's own dates are window 1
        last = self._windows[-1] if self._windows else None
        if last:                                      # start from the last one's times
            w.update({k: last.get(k) for k in DATE_KEYS})
        self._windows.append(w)
        self._fill()
        self.changed("added")
        self.cards[-1].sections.setFocus()

    def remove(self, window: dict) -> None:
        self._windows.remove(window)
        self._fill()
        self.changed("removed")
