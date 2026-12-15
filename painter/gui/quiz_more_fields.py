"""Inputs for matching, ordering, categorization and formula cards.

Each is a FieldWidget editing its value in place: value() / set_value(v), and
`edited` after a change by the user. Rows are rebuilt from the data when
their number or order changes.
"""
from __future__ import annotations

from PySide6.QtWidgets import (
    QLabel, QLineEdit, QPlainTextEdit, QSpinBox, QVBoxLayout,
)

from painter.gui.quiz_fields import FieldWidget, RichField, row_frame
from painter.gui.widgets import button, clear, hbox, label
from painter.quiz.types import formula as fm
from painter.quiz.types._shared import new_id, relist


def _lines(text: str) -> list[str]:
    return [x.strip() for x in text.splitlines() if x.strip()]


class TextLinesField(FieldWidget):
    """A list of short texts, one per line (matching's wrong answers)."""

    def __init__(self, name: str):
        super().__init__()
        self.edit = QPlainTextEdit()
        self.edit.setAccessibleName(f"{name}, one per line")
        self.edit.setMaximumHeight(90)
        self.edit.textChanged.connect(self._changed)
        self._loading = False
        self.setLayout(hbox(self.edit))

    def _changed(self):
        if not self._loading:
            self.edited.emit()

    def value(self):
        return _lines(self.edit.toPlainText())

    def set_value(self, value):
        self._loading = True
        self.edit.setPlainText("\n".join(str(v) for v in value or []))
        self._loading = False


class TextRowsField(TextLinesField):
    """Rows {"id", "text"} edited as lines; ids are kept where the text (else the
    place) matches (categorization's wrong answers, a category's answers)."""

    def __init__(self, name: str):
        self.rows: list[dict] = []
        super().__init__(name)

    def value(self):
        self.rows = relist(self.rows, _lines(self.edit.toPlainText()))
        return self.rows

    def set_value(self, value):
        self.rows = list(value or [])
        super().set_value([r.get("text") or "" for r in self.rows])


class _RowList(FieldWidget):
    """Rows with up, down and remove, and an add button; subclasses draw a row."""
    ADD = "＋ Add"

    def __init__(self, name: str):
        super().__init__()
        self.name = name
        self.rows: list[dict] = []
        self.box = QVBoxLayout()
        self.box.setSpacing(8)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(self.box)
        lay.addLayout(hbox(button(self.ADD, "secondary", self._add), None))

    def _build(self):
        clear(self.box)
        for n, row in enumerate(self.rows, start=1):
            frame = row_frame()
            lay = QVBoxLayout(frame)
            lay.setContentsMargins(10, 8, 10, 8)
            self._row(n, row, lay)
            self.box.addWidget(frame)

    def _controls(self, n: int, what: str) -> list:
        up = button("↑", "icon", lambda _=False, i=n - 1: self._move(i, i - 1),
                    f"Move {what} {n} up")
        down = button("↓", "icon", lambda _=False, i=n - 1: self._move(i, i + 1),
                      f"Move {what} {n} down")
        drop = button("✕", "icon", lambda _=False, i=n - 1: self._remove(i),
                      f"Remove {what} {n}")
        up.setEnabled(n > 1)
        down.setEnabled(n < len(self.rows))
        return [up, down, drop]

    def _row(self, n: int, row: dict, lay) -> None:      # pragma: no cover - overridden
        raise NotImplementedError

    def _new(self) -> dict:                                 # pragma: no cover - overridden
        raise NotImplementedError

    def _set(self, row: dict, key: str, value) -> None:
        row[key] = value
        self.edited.emit()

    def _add(self):
        self.rows.append(self._new())
        self._build()
        self.edited.emit()

    def _move(self, i: int, j: int):
        if 0 <= j < len(self.rows):
            self.rows[i], self.rows[j] = self.rows[j], self.rows[i]
            self._build()
            self.edited.emit()

    def _remove(self, i: int):
        del self.rows[i]
        self._build()
        self.edited.emit()

    def value(self):
        return self.rows

    def set_value(self, value):
        self.rows = value if isinstance(value, list) else []
        self._build()


class PairListField(_RowList):
    """Matching: an item on the left (rich text) and its answer (plain text)."""
    ADD = "＋ Add pair"

    def _new(self):
        return {"id": new_id(), "question_html": "", "answer": ""}

    def _row(self, n, row, lay):
        q = RichField(f"Item {n} on the left", compact=True)
        q.set_value(row.get("question_html") or "")
        q.edited.connect(lambda r=row, w=q: self._set(r, "question_html", w.value()))
        a = QLineEdit(row.get("answer") or "")
        a.setAccessibleName(f"Answer for item {n}")
        a.setPlaceholderText("Its answer")
        a.textEdited.connect(lambda t, r=row: self._set(r, "answer", t))
        lay.addLayout(hbox(label(f"<b>{n}</b>"), None, *self._controls(n, "pair"), spacing=6))
        lay.addWidget(q)
        lay.addLayout(hbox(label("matches", "muted"), a, spacing=6))


class OrderListField(_RowList):
    """Ordering: the items, top to bottom in the right order."""
    ADD = "＋ Add item"

    def _new(self):
        return {"id": new_id(), "html": ""}

    def _row(self, n, row, lay):
        t = RichField(f"Item {n}", compact=True)
        t.set_value(row.get("html") or "")
        t.edited.connect(lambda r=row, w=t: self._set(r, "html", w.value()))
        lay.addLayout(hbox(label(f"<b>{n}</b>"), None, *self._controls(n, "item"), spacing=6))
        lay.addWidget(t)


class CategoryListField(_RowList):
    """Categorization: each category's name and its answers (one per line)."""
    ADD = "＋ Add category"

    def _new(self):
        return {"id": new_id(), "text": "", "members": []}

    def _row(self, n, row, lay):
        name = QLineEdit(row.get("text") or "")
        name.setAccessibleName(f"Category {n} name")
        name.setPlaceholderText("Category name")
        name.textEdited.connect(lambda t, r=row: self._set(r, "text", t))
        members = TextRowsField(f"Category {n} answers")
        members.set_value(row.get("members"))
        members.edited.connect(lambda r=row, m=members: self._set(r, "members", m.value()))
        lay.addLayout(hbox(label(f"<b>{n}</b>"), name, *self._controls(n, "category"),
                           spacing=6))
        lay.addWidget(label("Its answers, one per line", "muted"))
        lay.addWidget(members)


class VariableListField(_RowList):
    """Formula: each variable's name, range and decimal places."""
    ADD = "＋ Add variable"

    def _new(self):
        taken = {r.get("name") for r in self.rows}
        name = next(c for c in "xyzabcdfghkmnpqrstuvw" if c not in taken)
        return {"name": name, "min": "1", "max": "10", "precision": 0}

    def _row(self, n, row, lay):
        items: list = [label(f"<b>{n}</b>")]
        for key, words, width in (("name", "name", 80), ("min", "from", 90), ("max", "to", 90)):
            e = QLineEdit(str(row.get(key, "")))
            e.setAccessibleName(f"Variable {n}: {words}")
            e.setMaximumWidth(width)
            e.textEdited.connect(lambda t, r=row, k=key: self._set(r, k, t.strip()))
            items += [label(words, "muted"), e]
        p = QSpinBox()
        p.setRange(0, 10)
        p.setAccessibleName(f"Variable {n}: decimal places")
        p.setValue(int(row.get("precision") or 0))
        p.valueChanged.connect(lambda v, r=row: self._set(r, "precision", v))
        drop = button("✕", "icon", lambda _=False, i=n - 1: self._remove(i),
                      f"Remove variable {n}")
        lay.addLayout(hbox(*items, label("decimals", "muted"), p, None, drop, spacing=6))


class FormulaSolutionsField(FieldWidget):
    """Formula: the generated solutions, and the button that makes them. Bound
    to the card's body (it reads the formula, variables and count)."""

    def __init__(self, name: str):
        super().__init__()
        self.body: dict = {}
        self.status = label("", "muted", wrap=True)
        self.table = QLabel()
        self.table.setWordWrap(True)
        self.table.setAccessibleName(name)
        self.go = button("Generate solutions", "secondary", self.generate)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(hbox(self.go, None))
        lay.addWidget(self.status)
        lay.addWidget(self.table)

    def bind(self, body: dict) -> None:
        self.body = body
        self.refresh()

    def generate(self) -> None:
        try:
            fm.regenerate(self.body)
        except (ValueError, KeyError, TypeError) as e:
            self.status.setText(f"Can't generate them: {e}" if str(e) else
                                "Can't generate them: check the formula and variables.")
            return
        self.refresh()
        self.edited.emit()

    def refresh(self) -> None:
        sols = self.body.get("solutions") or []
        stale = sols and self.body.get("solutions_for") != fm.fingerprint(self.body)
        self.status.setText("None yet." if not sols else
                            f"{len(sols)} solutions — out of date: generate them again."
                            if stale else f"{len(sols)} solutions.")
        rows = "".join("<tr>" + "".join(f"<td>{i['name']} = {i['value']}</td>"
                                         for i in s.get("inputs") or [])
                       + f"<td>→ <b>{s.get('output')}</b></td></tr>" for s in sols[:8])
        more = f"<p>…and {len(sols) - 8} more</p>" if len(sols) > 8 else ""
        self.table.setText(f"<table cellspacing='6'>{rows}</table>{more}" if sols else "")

    def value(self):
        return self.body.get("solutions") or []

    def set_value(self, value):
        pass                                    # shown from the bound body
