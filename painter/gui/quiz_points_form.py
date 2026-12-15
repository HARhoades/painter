"""The Points section of Quiz settings: the proposed total, categories with
point budgets, splitting a budget among its questions, and every question's
points in one table. Edits the draft in place; `changed` after each edit."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox, QGridLayout, QLineEdit, QSpinBox, QVBoxLayout, QWidget

from painter.gui.quiz_fields import BoolField, NumberField, TrimmedSpin, row_frame
from painter.gui.widgets import button, clear, hbox, label
from painter.qti.builder import strip_html
from painter.quiz import points, types
from painter.quiz.items import read_only
from painter.quiz.validate import card_label

NONE = "(no category)"


def _short(item: dict) -> str:
    mod = None if read_only(item) else types.get(item.get("type") or "")
    stem = " ".join(strip_html(item.get("stem_html") or "").split())
    stem = (stem[:38] + "…") if len(stem) > 39 else stem or "(no text yet)"
    return f"{mod.LABEL if mod else item.get('type')} · {stem}"


class PointsSection(QWidget):
    changed = Signal(str)

    def __init__(self, doc: dict):
        super().__init__()
        self.doc = doc
        self.gb = doc.setdefault("gradebook", {})
        self.plan = doc.setdefault("point_plan", points.default_plan())
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        lay.addWidget(label("<b>Points</b>"))
        target = self.gb.get("target_points")
        self.target_on = BoolField("Propose a total for the quiz")
        self.target_on.set_value(target is not None)
        self.target_on.edited.connect(self._target_toggled)
        self.target = NumberField("Proposed total", lo=0, hi=100000, step=1, suffix=" pts")
        self.target.set_value(target or 100)
        self.target.edited.connect(self._target_set)
        lay.addLayout(hbox(self.target_on, self.target, None, spacing=8))
        lay.addWidget(label("Categories give a group of questions a share of the points.",
                            "muted", wrap=True))
        self.cats_box = QVBoxLayout()
        self.cats_box.setSpacing(6)
        lay.addLayout(self.cats_box)
        self.split = BoolField("Split each category's points evenly among its questions")
        self.split.set_value(self.plan.get("auto_split"))
        self.split.edited.connect(self._split_toggled)
        lay.addLayout(hbox(button("＋ Add category", "secondary", self._add_category), None,
                           self.split, spacing=8))
        lay.addWidget(label("Whole points; when they don't divide evenly the first questions "
                            "get one more.", "muted", wrap=True))
        self.table = QGridLayout()
        self.table.setHorizontalSpacing(10)
        self.table.setVerticalSpacing(4)
        lay.addWidget(label("<b>Each question</b>"))
        lay.addLayout(self.table)
        self.target.setVisible(target is not None)
        self._build()

    # ---- drawing ----
    def _build(self) -> None:
        clear(self.cats_box)
        for n, cat in enumerate(self.plan["categories"]):
            self.cats_box.addWidget(self._category_row(n, cat))
        self._questions()

    def _category_row(self, n: int, cat: dict) -> QWidget:
        frame = row_frame()
        name = QLineEdit(cat.get("name") or "")
        name.setAccessibleName(f"Category {n + 1} name")
        name.setPlaceholderText("Category name, e.g. Part A")
        name.editingFinished.connect(lambda c=cat, e=name: self._rename(c, e.text().strip()))
        pts = QSpinBox()
        pts.setRange(-1, 100000)
        pts.setSpecialValueText("no budget")
        pts.setSuffix(" pts")
        pts.setAccessibleName(f"Category {n + 1} points")
        pts.setValue(-1 if cat.get("points") is None else int(cat["points"]))
        pts.setKeyboardTracking(False)
        pts.valueChanged.connect(lambda v, c=cat: self._budget(c, v))
        count = len(points.members(self.doc, cat.get("name")))
        drop = button("✕", "icon", lambda _=False, i=n: self._drop_category(i),
                      f"Remove category {n + 1}")
        frame.setLayout(hbox(name, pts, label(f"{count} question(s)", "muted"), drop,
                             spacing=6, margins=(10, 6, 10, 6)))
        return frame

    def _questions(self) -> None:
        while self.table.count():
            w = self.table.takeAt(0).widget()
            if w is not None:
                w.hide()
                w.deleteLater()
        self.spins = {}
        names = points.category_names(self.doc)
        for n, item in enumerate(self.doc.get("items") or [], start=1):
            cat = QComboBox()
            cat.setAccessibleName(f"{card_label(n, item)} category")
            cat.addItem(NONE, None)
            for name in names:
                cat.addItem(name, name)
            cat.setCurrentIndex(max(cat.findData(item.get("category")), 0))
            cat.activated.connect(lambda _=0, it=item, c=cat: self._recategorize(
                it, c.currentData()))
            spin = TrimmedSpin()
            spin.setDecimals(2)
            spin.setRange(0, 1000)
            spin.setAccessibleName(f"{card_label(n, item)} points")
            spin.setKeyboardTracking(False)
            spin.valueChanged.connect(lambda v, it=item: self._points(it, v))
            self.spins[item["id"]] = (spin, item)
            self.table.addWidget(label(f"<b>{card_label(n, item)}</b>"), n, 0)
            self.table.addWidget(label(_short(item), "muted"), n, 1)
            self.table.addWidget(cat, n, 2)
            self.table.addWidget(spin, n, 3)
        self.refresh()

    def refresh(self) -> None:
        """The question points as they are now (after a split), and which are set
        by their category."""
        for spin, item in self.spins.values():
            spin.blockSignals(True)
            spin.setValue(item.get("points") or 0)
            spin.blockSignals(False)
            locked = read_only(item) or points.managed(self.doc, item)
            spin.setEnabled(not locked)
            spin.setToolTip("Set by its category's points" if points.managed(self.doc, item)
                            else "Kept as it came from Canvas" if read_only(item) else "")

    # ---- changes ----
    def _done(self, where: str, rebuild: bool = False) -> None:
        points.apply_split(self.doc)
        self._build() if rebuild else self.refresh()
        self.changed.emit(where)

    def _target_toggled(self) -> None:
        on = self.target_on.value()
        self.gb["target_points"] = self.target.value() if on else None
        self.target.setVisible(on)
        self._done("points.target")

    def _target_set(self) -> None:
        if self.target_on.value():
            self.gb["target_points"] = self.target.value()
            self._done("points.target")

    def _split_toggled(self) -> None:
        self.plan["auto_split"] = self.split.value()
        self._done("points.split")

    def _add_category(self) -> None:
        taken = {c.get("name") for c in self.plan["categories"]}
        n = len(self.plan["categories"]) + 1
        while f"Part {chr(64 + n)}" in taken:
            n += 1
        self.plan["categories"].append({"name": f"Part {chr(64 + n)}", "points": None})
        self._done("points.categories", rebuild=True)

    def _drop_category(self, i: int) -> None:
        name = self.plan["categories"].pop(i).get("name")
        for it in self.doc.get("items") or []:
            if it.get("category") == name:
                it["category"] = None
        self._done("points.categories", rebuild=True)

    def _rename(self, cat: dict, new: str) -> None:
        old = cat.get("name")
        if new == old:
            return
        cat["name"] = new
        for it in self.doc.get("items") or []:
            if old and it.get("category") == old:
                it["category"] = new or None
        self._done("points.categories", rebuild=True)

    def _budget(self, cat: dict, value: int) -> None:
        cat["points"] = None if value < 0 else value
        self._done("points.categories")

    def _recategorize(self, item: dict, name) -> None:
        item["category"] = name
        self._done("points.categories", rebuild=True)

    def _points(self, item: dict, value: float) -> None:
        item["points"] = int(value) if float(value).is_integer() else value
        self._done("points.question")
