"""The rubric editor's forms (rubric authoring R2): one per kind of item in the
outline (the rubric's settings, a category, a subcategory, a code).

A form shows one item of the document and emits changed(field, value) when the
user changes a field; the editor applies it with painter.rubric.edit.set_field
(None, "" or [] removes the field). Forms never write to the document
themselves. Points are typed as numbers with at most two decimals; an empty
points box means "absent", never text (design 3.3).
"""
from __future__ import annotations

import re

from PySide6.QtCore import QRegularExpression, Signal
from PySide6.QtGui import QRegularExpressionValidator
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFormLayout, QLineEdit, QPlainTextEdit, QVBoxLayout, QWidget,
)

from painter.gui.rubric_rules import ProblemLine, RulesEditor
from painter.gui.widgets import button, hbox, label
from painter.rubric.model import (
    CAPPED, FIXED, INSTRUCTOR, OFF_THE_TOP, PER, Deduction, deduction_text, expand_range,
    parse_points, to_c,
)

POINTS = QRegularExpression(r"^\d{0,5}(\.\d{0,2})?$")
WHOLE = QRegularExpression(r"^\d{0,4}$")
SAFE_ID = QRegularExpression(r"^[A-Za-z0-9._-]*$")
KIND_NAMES = ((FIXED, "Fixed"), (PER, "Per occurrence"), (INSTRUCTOR, "Instructor enters points"))


def points_value(text: str):
    """Typed points -> a JSON number, or None when empty."""
    d = parse_points(text.strip()) if text.strip() not in ("", ".") else None
    if d is None:
        return None
    return int(d) if d == int(d) else float(d)


def points_text(value) -> str:
    """A stored number as it is typed: 1.5, 2, 0.25."""
    d = parse_points(value) if value not in (None, "") else None
    return "" if d is None else format(d.normalize(), "f")



def narrow_combo() -> QComboBox:
    """A drop-down that can shrink to the form's third of the row (a long
    subcategory name ends in … instead of widening the form)."""
    box = QComboBox()
    box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    box.setMinimumContentsLength(8)
    return box

class ItemForm(QWidget):
    """A form: rows of (label, input, problems) and changed(field, value)."""
    changed = Signal(str, object)
    action = Signal(str)                              # "renumber"

    def __init__(self, title: str):
        super().__init__()
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(8)
        self.lay.addWidget(label(title, "h2"))
        self.grid = QFormLayout()
        self.grid.setSpacing(8)
        self.grid.setRowWrapPolicy(QFormLayout.WrapAllRows)      # a narrow pane: labels above
        self.lay.addLayout(self.grid)
        self.lines: dict[str, ProblemLine] = {}
        self.inputs: dict[str, QWidget] = {}
        self.other = ProblemLine()                     # problems not about one field
        self.lay.addWidget(self.other)
        self._loading = False

    # ---- rows ----
    def row(self, field: str, text: str, widget: QWidget) -> QWidget:
        line = ProblemLine()
        box = QWidget()
        col = QVBoxLayout(box)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(2)
        col.addWidget(widget)
        col.addWidget(line)
        self.grid.addRow(text, box)
        self.lines[field] = line
        self.inputs[field] = widget
        return box

    def show_row(self, field: str, on: bool) -> None:
        self.grid.setRowVisible(self.inputs[field].parentWidget(), on)

    def emit(self, field: str, value) -> None:
        if not self._loading:
            self.changed.emit(field, value)

    def text_input(self, field: str, text: str, value: str, name: str,
                   validator=None) -> QLineEdit:
        edit = QLineEdit(value or "")
        edit.setAccessibleName(name)
        if validator is not None:
            edit.setValidator(QRegularExpressionValidator(validator, edit))
        edit.textEdited.connect(lambda t, f=field: self.emit(f, t.strip() or None))
        self.row(field, text, edit)
        return edit

    def points_input(self, field: str, text: str, value, name: str, emit=None) -> QLineEdit:
        edit = QLineEdit(points_text(value))
        edit.setAccessibleName(name)
        edit.setPlaceholderText("none")
        edit.setValidator(QRegularExpressionValidator(POINTS, edit))
        edit.setMaximumWidth(120)
        edit.textEdited.connect(emit or (lambda t, f=field: self.emit(f, points_value(t))))
        self.row(field, text, edit)
        return edit

    def lines_input(self, field: str, text: str, value, name: str, many: bool) -> QPlainTextEdit:
        edit = QPlainTextEdit("\n".join(value) if many else (value or ""))
        edit.setAccessibleName(name)
        edit.setMaximumHeight(90)
        edit.textChanged.connect(lambda f=field, e=edit, m=many: self.emit(
            f, [x for x in e.toPlainText().split("\n") if x.strip()] if m
            else (e.toPlainText().strip() or None)))
        self.row(field, text, edit)
        return edit

    def tags_input(self, value) -> QLineEdit:
        edit = self.text_input("tags", "Tags", ", ".join(value or []), "Tags, separated by commas")
        edit.textEdited.disconnect()
        edit.textEdited.connect(lambda t: self.emit(
            "tags", [x.strip() for x in t.split(",") if x.strip()]))
        return edit

    # ---- problems ----
    def show_problems(self, problems) -> None:
        mine = {f: [] for f in self.lines}
        rest = []
        for p in problems:
            field = p.where[-1] if p.where and p.where[-1] in mine else None
            (mine[field] if field else rest).append(p)
        for f, line in self.lines.items():
            line.show_problems(mine[f])
        self.other.show_problems(rest)


class RubricForm(ItemForm):
    """The rubric's settings: title, id, total, instructor points, notes."""

    def __init__(self, doc: dict, locked: str = ""):
        super().__init__("Rubric settings")
        self.text_input("title", "Title", doc.get("title"), "Title")
        self.id_edit = self.text_input("id", "Id", doc.get("id"), "Rubric id", SAFE_ID)
        if locked:
            self.id_edit.setReadOnly(True)
            self.id_edit.setToolTip(f"Fixed: {locked}")
        self.points_input("total_points", "Total points", doc.get("total_points"),
                          "Total points")
        rules = doc.get("deduction_rules") or {}
        self.min_edit = self.points_input("minimum", "Instructor points: least", rules.get("minimum"),
                                          "Least instructor-entered points", self._rules)
        self.inc_edit = self.points_input("increment", "Instructor points: step",
                                          rules.get("increment"),
                                          "Step for instructor-entered points", self._rules)
        self.lines["deduction_rules"] = self.lines["minimum"]
        self.lines_input("notes", "Notes (one per line)", doc.get("notes") or [], "Notes", True)
        derived = doc.get("derived_from")
        if isinstance(derived, dict):
            when = f" on {derived['copied_on']}" if derived.get("copied_on") else ""
            src = label(f"Copied from <i>{derived.get('title') or derived.get('id')}</i>{when}",
                        "muted", wrap=True)
            src.setToolTip(f"{derived.get('id')} · version {derived.get('hash', '')[:12]}")
            self.grid.addRow("Copied from", src)
        self.renumber_btn = button("Close the gaps in code numbers…", "", lambda: self.action.emit(
            "renumber"), "Number each category's codes 1, 2, 3… in outline order")
        if locked:
            self.renumber_btn.setEnabled(False)
            self.renumber_btn.setToolTip(f"Not while the rubric is in use: {locked}")
        self.lay.addLayout(hbox(self.renumber_btn, None))

    def _rules(self, _=None) -> None:
        rules = {"minimum": points_value(self.min_edit.text()),
                 "increment": points_value(self.inc_edit.text())}
        self.emit("deduction_rules", {k: v for k, v in rules.items() if v is not None})


class CategoryForm(ItemForm):
    """A category: name, how it's scored, its cap, its rules, the retired codes."""

    def __init__(self, cat: dict):
        super().__init__(f"Category {cat['id']}")
        self.text_input("name", "Name", cat.get("name"), "Category name")
        scoring = narrow_combo()
        scoring.setAccessibleName("Scoring")
        scoring.addItem("Within its value (capped)", CAPPED)
        scoring.addItem("Off the top", OFF_THE_TOP)
        scoring.setCurrentIndex(1 if cat.get("scoring") == OFF_THE_TOP else 0)
        scoring.activated.connect(lambda _: self.emit("scoring", scoring.currentData()))
        self.row("scoring", "Scoring", scoring)
        self.points_input("cap", "Worth (cap)", cat.get("cap"), "Category cap")
        self.show_row("cap", cat.get("scoring") != OFF_THE_TOP)
        self.tags_input(cat.get("tags"))
        self.text_input("objective", "Objective", cat.get("objective"), "Objective")
        codes = [c["code"] for c in cat.get("codes", [])]
        self.rules = RulesEditor(codes, cat.get("exclusive") or [], cat.get("limits") or [])
        self.rules.changed.connect(self.emit)
        self.lay.addWidget(label("Rules between codes", "h2"))
        self.lay.addWidget(self.rules)
        self.lines["exclusive"] = self.rules.problems
        self.lines["limits"] = self.rules.problems
        if cat.get("retired"):
            self.lay.addWidget(label("Retired (never handed out again): "
                                     + ", ".join(cat["retired"]), "muted", wrap=True))

    def show_problems(self, problems) -> None:
        rules = [p for p in problems if p.where[:1] == ("rule",)]
        super().show_problems([p for p in problems if p.where[:1] != ("rule",)])
        self.rules.problems.show_problems(rules)


class SubForm(ItemForm):
    """A subcategory: name, and its own cap or the category's."""

    def __init__(self, cid: str, sub: dict):
        super().__init__(f"Subcategory in {cid}")
        self.text_input("name", "Name", sub.get("name"), "Subcategory name")
        self.shares = QCheckBox("Shares the category's cap")
        self.shares.setChecked(sub.get("cap") is None)
        self.row("shares", "", self.shares)
        self.cap = self.points_input("cap", "Cap", sub.get("cap"), "Subcategory cap")
        self.show_row("cap", sub.get("cap") is not None)
        self.shares.clicked.connect(self._shares)

    def _shares(self, on: bool) -> None:
        self.show_row("cap", not on)
        self.emit("cap", None if on else (points_value(self.cap.text()) or 1))


class CodeForm(ItemForm):
    """A code: name, subcategory, deduction, covers, flags and its texts."""

    def __init__(self, code: dict, cat: dict, saved_notes: list[str] = ()):
        super().__init__(f"Code {code['code']}")
        self.text_input("name", "Name", code.get("name"), "Code name")
        subs = cat.get("subcategories") or []
        sub = narrow_combo()
        sub.setAccessibleName("Subcategory")
        sub.addItem("None (straight in the category)", None)
        for s in subs:
            sub.addItem(s.get("name") or s["id"], s["id"])
        sub.setCurrentIndex(max(0, sub.findData(code.get("sub"))))
        sub.activated.connect(lambda _: self.emit("sub", sub.currentData()))
        self.row("sub", "Subcategory", sub)
        self.show_row("sub", bool(subs))
        self._deduction_rows(code.get("deduction") or {"kind": FIXED})
        self.covers = self.text_input("covers", "Covers", ", ".join(code.get("covers") or []),
                                      "Codes this one covers, e.g. B2-B10, B12")
        self.covers.textEdited.disconnect()
        self.covers.textEdited.connect(self._covers)
        self.known = [c["code"] for c in cat.get("codes", [])]
        self.preview = label("", "muted", wrap=True)
        self.lay.addWidget(self.preview)
        self._covers(self.covers.text(), emit=False)
        self._flags(code)
        for field, text in (("desc", "Description"), ("example", "Example"),
                            ("note", "Note for graders")):
            self.lines_input(field, text, code.get(field), text, many=False)
        if code.get("aliases"):
            self.grid.addRow("Formerly", label(", ".join(code["aliases"]), "muted"))
        self.tags_input(code.get("tags"))
        self.text_input("objective", "Objective", code.get("objective"), "Objective")
        if saved_notes:
            self.lay.addWidget(label("Saved notes (Grade screen ★): " + "; ".join(saved_notes),
                                     "muted", wrap=True))

    def _flags(self, code: dict) -> None:
        box = QWidget()
        for field, text in (("zeroes_category", "Zeroes the category"),
                            ("review_flag", "Flags the student for review")):
            tick = QCheckBox(text)
            tick.setChecked(bool(code.get(field)))
            tick.clicked.connect(lambda on, f=field: self.emit(f, bool(on) or None))
            self.inputs[field] = tick
        col = QVBoxLayout(box)
        col.setContentsMargins(0, 0, 0, 0)
        col.addWidget(self.inputs["zeroes_category"])
        col.addWidget(self.inputs["review_flag"])
        self.grid.addRow("When chosen", box)

    # ---- the deduction ----
    def _deduction_rows(self, d: dict) -> None:
        self.kind = narrow_combo()
        self.kind.setAccessibleName("Deduction kind")
        for value, text in KIND_NAMES:
            self.kind.addItem(text, value)
        self.kind.setCurrentIndex(max(0, self.kind.findData(d.get("kind"))))
        self.kind.activated.connect(lambda _: self._deduction())
        self.row("deduction", "Deduction", self.kind)
        self.summary = label("", "muted", wrap=True)
        self.summary.setAccessibleName("What the deduction does")
        self.grid.addRow("", self.summary)
        emit = lambda _=None: self._deduction()      # noqa: E731
        self.ded = {
            "points": self.points_input("points", "Points", d.get("points"), "Points", emit),
            "max_count": self._count_input(d.get("max_count")),
            "max_points": self.points_input("max_points", "At most (points)",
                                            d.get("max_points"), "At most points", emit),
            "min": self.points_input("min", "Least", d.get("min"), "Least points", emit),
            "max": self.points_input("max", "Most", d.get("max"), "Most points", emit),
            "default": self.points_input("default", "Suggested", d.get("default"),
                                         "Suggested points", emit)}
        self.note_req = QCheckBox("A note is required")
        self.note_req.setChecked(d.get("comment_required") is not False)
        self.note_req.clicked.connect(emit)
        self.row("comment_required", "", self.note_req)
        self._show_kind()

    def _count_input(self, value) -> QLineEdit:
        edit = QLineEdit("" if value is None else str(value))
        edit.setAccessibleName("At most times")
        edit.setPlaceholderText("no limit")
        edit.setValidator(QRegularExpressionValidator(WHOLE, edit))
        edit.setMaximumWidth(120)
        edit.textEdited.connect(lambda _: self._deduction())
        self.row("max_count", "At most (times)", edit)
        return edit

    def deduction(self) -> dict:
        kind = self.kind.currentData()
        keep = {FIXED: ("points",), PER: ("points", "max_count", "max_points"),
                INSTRUCTOR: ("min", "max", "default")}[kind]
        out = {"kind": kind}
        for key in keep:
            text = self.ded[key].text()
            value = (int(text) if text.strip() else None) if key == "max_count" \
                else points_value(text)
            if value is not None:
                out[key] = value
        if kind == INSTRUCTOR and not self.note_req.isChecked():
            out["comment_required"] = False
        return out

    def _show_kind(self) -> None:
        kind = self.kind.currentData()
        shown = {FIXED: {"points"}, PER: {"points", "max_count", "max_points"},
                 INSTRUCTOR: {"min", "max", "default", "comment_required"}}[kind]
        for key in ("points", "max_count", "max_points", "min", "max", "default",
                    "comment_required"):
            self.show_row(key, key in shown)
        self.summary.setText(deduction_text(_deduction_model(self.deduction())))

    def _deduction(self) -> None:
        self._show_kind()
        self.emit("deduction", self.deduction())

    # ---- covers ----
    def _covers(self, text: str, emit: bool = True) -> None:
        tokens = [t.strip() for t in re.split(r"[,\s]+", text) if t.strip()]
        expanded = [x for t in tokens for x in expand_range(t, set(self.known))]
        self.preview.setText(("Covers " + ", ".join(expanded)) if expanded and expanded != tokens
                             else "")
        if emit:
            self.emit("covers", tokens or None)


def _deduction_model(d: dict) -> Deduction:
    """The deduction as the engine reads it, for its one-line summary."""
    def c(key):
        v = d.get(key)
        return None if v is None else to_c(v)
    return Deduction(d["kind"], c("points"), d.get("max_count"), c("max_points"), c("min"),
                     c("max"), c("default"), d.get("comment_required") is not False)

