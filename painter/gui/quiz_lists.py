"""The list inputs of a question card: choices, and numeric answers."""
from __future__ import annotations

from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox, QLineEdit, QRadioButton, QVBoxLayout,
    QWidget,
)

from painter.gui.quiz_fields import FieldWidget, RichField, row_frame
from painter.gui.widgets import FoldButton, button, clear, hbox, label
from painter.quiz.types._shared import (
    choice_letter as _letter, locks_after_move, locks_after_remove, new_id,
)


def _row_controls(n: int, total: int) -> list:
    up = button("↑", "icon", None, f"Move choice {_letter(n)} up")
    down = button("↓", "icon", None, f"Move choice {_letter(n)} down")
    drop = button("✕", "icon", None, f"Remove choice {_letter(n)}")
    up.setEnabled(n > 1)
    down.setEnabled(n < total)
    return [up, down, drop]


class ChoiceListField(FieldWidget):
    """Choices with a correct mark: one (radio) or several (tick boxes),
    optional per-choice feedback (multiple choice) and points per choice, and
    "Stay in place" while shuffling (the card's body["locked"], via bind())."""

    def __init__(self, name: str, single: bool, with_feedback: bool):
        super().__init__()
        self.name, self.single, self.with_feedback = name, single, with_feedback
        self.rows: list[dict] = []
        self.vary = False
        self.shuffle = False
        self.body: dict = {}
        self.group = QButtonGroup(self)
        self.group.setExclusive(single)
        self.box = QVBoxLayout()
        self.box.setSpacing(8)
        self.add_btn = button("＋ Add choice", "secondary", self._add)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(self.box)
        lay.addLayout(hbox(self.add_btn, None))

    # the rows are rebuilt from the data whenever their number or order changes
    def _build(self):
        clear(self.box)
        for b in self.group.buttons():
            self.group.removeButton(b)
        self.widgets = []
        for n, row in enumerate(self.rows, start=1):
            self.widgets.append(self._row(n, row))

    def _row(self, n: int, row: dict) -> dict:
        frame = row_frame()
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(10, 8, 10, 8)
        mark = QRadioButton("Correct") if self.single else QCheckBox("Correct")
        mark.setAccessibleName(f"Choice {_letter(n)} is correct")
        mark.setChecked(bool(row.get("correct")))
        self.group.addButton(mark)
        mark.clicked.connect(self._marks_changed)
        text = RichField(f"Choice {_letter(n)}", compact=True)
        text.set_value(row.get("html") or "")
        text.edited.connect(lambda r=row, t=text: self._set(r, "html", t.value()))
        pts = QDoubleSpinBox()
        pts.setRange(0, 1000)
        pts.setDecimals(2)
        pts.setAccessibleName(f"Points for choice {_letter(n)}")
        pts.setValue(row.get("points") or 0)
        pts.setVisible(self.vary)
        pts.valueChanged.connect(lambda v, r=row: self._set(r, "points", v))
        keep = QCheckBox("Stay in place")
        keep.setAccessibleName(f"Choice {_letter(n)} stays in place when shuffled")
        keep.setChecked(n - 1 in self._locked())
        keep.setVisible(self.shuffle)
        keep.clicked.connect(lambda on, i=n - 1: self._lock(i, on))
        up, down, drop = _row_controls(n, len(self.rows))
        up.clicked.connect(lambda _=False, i=n - 1: self._move(i, i - 1))
        down.clicked.connect(lambda _=False, i=n - 1: self._move(i, i + 1))
        drop.clicked.connect(lambda _=False, i=n - 1: self._remove(i))
        head = hbox(label(f"<b>{_letter(n)}</b>"), mark, keep, None,
                    label("points") if self.vary else None, pts, up, down, drop, spacing=6)
        lay.addLayout(head)
        lay.addWidget(text)
        fb = None
        if self.with_feedback:
            fb = self._feedback(n, row, lay)
        self.box.addWidget(frame)
        return {"mark": mark, "text": text, "points": pts, "feedback": fb, "keep": keep}

    def _feedback(self, n: int, row: dict, lay) -> RichField:
        fold = FoldButton(f"Feedback for choice {_letter(n)}")
        fb = RichField(f"Feedback for choice {_letter(n)}", compact=True)
        fb.set_value(row.get("feedback_html") or "")
        fb.edited.connect(lambda r=row, f=fb: self._set(r, "feedback_html", f.value() or None))
        fold.toggled.connect(fb.setVisible)
        fold.setChecked(bool(row.get("feedback_html")))
        fb.setVisible(fold.isChecked())
        lay.addWidget(fold)
        lay.addWidget(fb)
        return fb

    # changes
    def _set(self, row: dict, key: str, value) -> None:
        row[key] = int(value) if key == "points" and float(value).is_integer() else value
        self.edited.emit()

    def _marks_changed(self):
        for row, w in zip(self.rows, self.widgets):
            row["correct"] = w["mark"].isChecked()
        self.edited.emit()

    def _add(self):
        row = {"id": new_id(), "html": "", "correct": False}
        if self.with_feedback:
            row.update(feedback_html=None, points=None)
        self.rows.append(row)
        self._build()
        self.widgets[-1]["text"].rich.setFocus()
        self.edited.emit()

    def _locked(self) -> list[int]:
        return list(self.body.get("locked") or [])

    def _lock(self, i: int, on: bool) -> None:
        locked = set(self._locked()) - {i}
        self.body["locked"] = sorted(locked | ({i} if on else set()))
        self.edited.emit()

    def _move(self, i: int, j: int):
        if 0 <= j < len(self.rows):
            self.rows[i], self.rows[j] = self.rows[j], self.rows[i]
            if self.body.get("locked"):
                self.body["locked"] = locks_after_move(self._locked(), i, j)
            self._build()
            self.edited.emit()

    def _remove(self, i: int):
        del self.rows[i]
        if self.body.get("locked"):
            self.body["locked"] = locks_after_remove(self._locked(), i)
        self._build()
        self.edited.emit()

    def bind(self, body: dict) -> None:
        """The card's body, for the choices kept in place (body["locked"])."""
        self.body = body
        self.shuffle = bool(body.get("shuffle"))
        self._build()

    def set_shuffle(self, on: bool) -> None:
        """"Stay in place" shown (only while the choices are shuffled)."""
        self.shuffle = on
        for w in getattr(self, "widgets", []):
            w["keep"].setVisible(on)

    def set_vary(self, on: bool) -> None:
        """Points per choice shown (multiple choice with 'different points')."""
        if on != self.vary:
            self.vary = on
            self._build()

    def value(self) -> list[dict]:
        return self.rows

    def set_value(self, value) -> None:
        self.rows = value if isinstance(value, list) else []
        self._build()


NUMERIC_KINDS = (("exact", "Exactly"), ("margin", "Within a margin of"),
                 ("range", "Anywhere in a range"), ("precise", "To a precision"))
KIND_FIELDS = {"exact": (("value", "answer"),),
               "margin": (("value", "answer"), ("margin", "give or take")),
               "range": (("start", "from"), ("end", "to")),
               "precise": (("value", "answer"), ("precision", "digits"))}


class NumericAnswersField(FieldWidget):
    """Accepted numeric answers. Numbers stay the text the author typed."""

    def __init__(self, name: str):
        super().__init__()
        self.rows: list[dict] = []
        self.box = QVBoxLayout()
        self.box.setSpacing(8)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(self.box)
        lay.addLayout(hbox(button("＋ Add an accepted answer", "secondary", self._add), None))

    def _build(self):
        clear(self.box)
        for n, row in enumerate(self.rows, start=1):
            self.box.addWidget(self._row(n, row))

    def _row(self, n: int, row: dict) -> QWidget:
        frame = row_frame()
        kind = QComboBox()
        kind.setAccessibleName(f"Answer {n}: kind")
        for val, text in NUMERIC_KINDS:
            kind.addItem(text, val)
        kind.setCurrentIndex(max(kind.findData(row.get("kind")), 0))
        kind.activated.connect(lambda _=0, r=row, k=kind: self._kind(r, k.currentData()))
        items: list = [label(f"<b>{n}</b>"), kind]
        for key, words in KIND_FIELDS.get(row.get("kind"), ()):
            items += [label(words, "muted"), self._number(n, row, key)]
        items += self._units(n, row)
        drop = button("✕", "icon", lambda _=False, i=n - 1: self._remove(i), f"Remove answer {n}")
        frame.setLayout(hbox(*items, None, drop, spacing=6, margins=(10, 6, 10, 6)))
        return frame

    def _number(self, n: int, row: dict, key: str) -> QLineEdit:
        e = QLineEdit(str(row.get(key, "") or ""))
        e.setAccessibleName(f"Answer {n}: {key}")
        e.setMaximumWidth(120)
        e.textEdited.connect(lambda t, r=row, k=key: self._set(r, k, t.strip()))
        return e

    def _units(self, n: int, row: dict) -> list:
        kind = row.get("kind")
        opts = (("margin_type", (("absolute", "exactly"), ("percent", "percent"))),) \
            if kind == "margin" else (("precision_type", (("decimals", "decimal places"),
                                       ("significant_digits", "significant digits"))),) \
            if kind == "precise" else ()
        out = []
        for key, choices in opts:
            c = QComboBox()
            c.setAccessibleName(f"Answer {n}: {key.replace('_', ' ')}")
            for val, text in choices:
                c.addItem(text, val)
            c.setCurrentIndex(max(c.findData(row.get(key)), 0))
            row.setdefault(key, c.currentData())
            c.activated.connect(lambda _=0, r=row, k=key, w=c: self._set(r, k, w.currentData()))
            out.append(c)
        return out

    def _set(self, row: dict, key: str, value) -> None:
        row[key] = value
        self.edited.emit()

    def _kind(self, row: dict, kind: str) -> None:
        keep = {"id": row.get("id") or new_id(), "kind": kind}
        if "value" in dict(KIND_FIELDS[kind]):
            keep["value"] = row.get("value", "")
        row.clear()
        row.update(keep)
        self._build()
        self.edited.emit()

    def _add(self):
        self.rows.append({"id": new_id(), "kind": "exact", "value": ""})
        self._build()
        self.edited.emit()

    def _remove(self, i: int):
        del self.rows[i]
        self._build()
        self.edited.emit()

    def value(self) -> list[dict]:
        return self.rows

    def set_value(self, value) -> None:
        self.rows = value if isinstance(value, list) else []
        self._build()
