"""Rules between a category's codes, in the rubric editor's category form
(rubric authoring R2): exclusive groups (one of these codes) and shared limits
(at most N of these codes together), each a row of code chips.

The editor emits changed("exclusive", groups) or changed("limits", limits) with
the whole new list; the editor applies it to the document.
"""
from __future__ import annotations

from PySide6.QtCore import QRegularExpression, Signal
from PySide6.QtGui import QRegularExpressionValidator
from PySide6.QtWidgets import QComboBox, QFrame, QLineEdit, QVBoxLayout, QWidget

from painter.gui.widgets import FlowLayout, button, clear, hbox, label, restyle

WHOLE = QRegularExpression(r"^\d{0,3}$")


class ProblemLine(QWidget):
    """The rubric problems about one field: ✕ stops grading, ⓘ worth a look."""

    def __init__(self):
        super().__init__()
        self.text = label("", "", wrap=True)
        self.text.setObjectName("fieldproblem")
        self.setLayout(hbox(self.text))
        self.setVisible(False)

    def show_problems(self, problems) -> None:
        lines = [("✕ " if p.level == "error" else "ⓘ ") + p.text for p in problems]
        self.text.setText("<br>".join(lines))
        restyle(self.text, kind="fix" if any(p.level == "error" for p in problems) else "note")
        self.setVisible(bool(lines))


class RulesEditor(QWidget):
    changed = Signal(str, object)

    def __init__(self, codes: list[str], exclusive: list[list[str]], limits: list[dict]):
        super().__init__()
        self.codes = list(codes)
        self.exclusive = [list(g) for g in exclusive]
        self.limits = [dict(lim, codes=list(lim.get("codes") or [])) for lim in limits]
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        lay.addWidget(label("<b>One of</b> (choosing one clears the others)", "muted"))
        self.groups_box = QVBoxLayout()
        lay.addLayout(self.groups_box)
        self.add_group_btn = button("＋ Group", "", self.add_group,
                                    "A group of codes of which only one can be chosen")
        lay.addLayout(hbox(self.add_group_btn, None))
        lay.addWidget(label("<b>At most, together</b> (e.g. one per item)", "muted"))
        self.limits_box = QVBoxLayout()
        lay.addLayout(self.limits_box)
        self.add_limit_btn = button("＋ Limit", "", self.add_limit,
                                    "Codes whose counts together may not go over a number")
        lay.addLayout(hbox(self.add_limit_btn, None))
        self.problems = ProblemLine()
        lay.addWidget(self.problems)
        self.fill()

    # ---- rows ----
    def fill(self) -> None:
        clear(self.groups_box)
        clear(self.limits_box)
        for i, group in enumerate(self.exclusive):
            self.groups_box.addWidget(self._row(group, lambda c, i=i: self._drop_code("g", i, c),
                                                lambda c, i=i: self._add_code("g", i, c),
                                                lambda i=i: self.remove("g", i), f"group {i + 1}"))
        for i, lim in enumerate(self.limits):
            row = self._row(lim["codes"], lambda c, i=i: self._drop_code("l", i, c),
                            lambda c, i=i: self._add_code("l", i, c),
                            lambda i=i: self.remove("l", i), f"limit {i + 1}")
            row.layout().addLayout(self._limit_fields(i, lim))
            self.limits_box.addWidget(row)

    def _row(self, codes, drop, add, remove, name: str) -> QFrame:
        f = QFrame()
        f.setObjectName("row")
        col = QVBoxLayout(f)
        col.setContentsMargins(10, 6, 10, 6)
        holder = QWidget()
        chips = FlowLayout(holder)
        for c in codes:
            chip = button(f"{c}  ×", "chip", lambda _=False, c=c: drop(c), f"Take {c} out")
            chip.setAccessibleName(f"Take {c} out of {name}")
            chips.addWidget(chip)
        pick = QComboBox()
        pick.setAccessibleName(f"Add a code to {name}")
        pick.addItem("＋ code…", None)
        for c in self.codes:
            if c not in codes:
                pick.addItem(c, c)
        pick.activated.connect(lambda _: pick.currentData() and add(pick.currentData()))
        chips.addWidget(pick)
        col.addWidget(holder)
        rm = button("Remove", "link", lambda _=False: remove(), f"Remove {name}")
        rm.setAccessibleName(f"Remove {name}")
        col.addLayout(hbox(None, rm))
        return f

    def _limit_fields(self, i: int, lim: dict):
        most = QLineEdit(str(lim.get("max") or ""))
        most.setAccessibleName(f"At most, limit {i + 1}")
        most.setValidator(QRegularExpressionValidator(WHOLE, most))
        most.setMaximumWidth(70)
        most.textEdited.connect(lambda t, i=i: self._set_limit(i, "max", int(t) if t else 0))
        note = QLineEdit(lim.get("note") or "")
        note.setAccessibleName(f"Note, limit {i + 1}")
        note.setPlaceholderText("Note shown with the codes, e.g. one per research item")
        note.textEdited.connect(lambda t, i=i: self._set_limit(i, "note", t.strip()))
        row = hbox(label("At most"), most, label("in total"), note)
        row.setStretch(3, 1)
        return row

    # ---- changes ----
    def _list(self, which: str) -> list:
        return [g for g in self.exclusive] if which == "g" else [x["codes"] for x in self.limits]

    def _add_code(self, which: str, i: int, code: str) -> None:
        self._list(which)[i].append(code)
        self._changed(which)

    def _drop_code(self, which: str, i: int, code: str) -> None:
        self._list(which)[i].remove(code)
        self._changed(which)

    def add_group(self) -> None:
        self.exclusive.append([])
        self._changed("g")

    def add_limit(self) -> None:
        self.limits.append({"codes": [], "max": 1, "note": ""})
        self._changed("l")

    def remove(self, which: str, i: int) -> None:
        (self.exclusive if which == "g" else self.limits).pop(i)
        self._changed(which)

    def _set_limit(self, i: int, key: str, value) -> None:
        self.limits[i][key] = value
        self._emit("l")                                  # typing: no rebuild, keep focus

    def _changed(self, which: str) -> None:
        self.fill()
        self._emit(which)

    def _emit(self, which: str) -> None:
        if which == "g":
            self.changed.emit("exclusive", [list(g) for g in self.exclusive] or None)
        else:
            self.changed.emit("limits", [{k: v for k, v in lim.items() if v not in ("", None)}
                                         for lim in self.limits] or None)
