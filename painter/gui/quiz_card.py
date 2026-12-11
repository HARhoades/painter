"""One question card's form, generated from its type's FIELDS."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QTextBrowser, QVBoxLayout, QWidget

from painter.gui.quiz_fields import (
    BoolField, EnumField, NumberField, ProblemLabel, RichField, TextField, WordLimitField,
)
from painter.gui.quiz_lists import ChoiceListField, NumericAnswersField
from painter.gui.widgets import Banner, Card, FoldButton, label
from painter.quiz import types
from painter.quiz.items import FEEDBACK, read_only

CALCULATOR = ((None, "No calculator"), ("basic", "Basic calculator"),
              ("scientific", "Scientific calculator"))
FEEDBACK_LABELS = {"correct": "When the answer is right", "incorrect": "When it's wrong",
                   "neutral": "Either way"}


def body_widget(field, slug: str):
    """The input for one of a type's FIELDS."""
    k, name = field.kind, field.label
    if k == "text":
        return TextField(name)
    if k == "html":
        return RichField(name)
    if k == "bool":
        return BoolField(name)
    if k == "enum":
        return EnumField(name, field.options)
    if k in ("int", "number"):
        return NumberField(name, whole=k == "int")
    if k == "choice_list":
        return ChoiceListField(name, single=slug == "choice", with_feedback=slug == "choice")
    if k == "numeric_answers":
        return NumericAnswersField(name)
    if k == "word_limit":
        return WordLimitField(name)
    raise ValueError(f"no input for field kind {k!r}")


class CardForm(QWidget):
    """Edits one item in place; `changed(where)` after each edit by the user."""
    changed = Signal(str)

    def __init__(self, item: dict, number: int):
        super().__init__()
        self.item = item
        self.problems: dict[str, ProblemLabel] = {}
        self.inputs: dict[str, object] = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)
        self.lay = lay
        self.top_problems = self._problem_slot("")
        if read_only(item):
            self._read_only(number)
        else:
            self._editable(number)
        lay.addStretch(1)

    # ---- layout helpers ----
    def _problem_slot(self, where: str) -> ProblemLabel:
        p = ProblemLabel()
        self.problems[where] = p
        self.lay.addWidget(p)
        return p

    def _add(self, where: str, title: str, widget, help_: str = "", value=None,
             write=None) -> None:
        if title:
            self.lay.addWidget(label(f"<b>{title}</b>"))
        after = isinstance(widget, BoolField)        # a tick box's help reads below it
        if help_ and not after:
            self.lay.addWidget(label(help_, "muted", wrap=True))
        widget.set_value(value)
        widget.edited.connect(lambda w=widget, f=write, k=where: self._edited(k, f, w))
        self.lay.addWidget(widget)
        if help_ and after:
            h = label(help_, "muted", wrap=True)
            h.setContentsMargins(30, 0, 0, 0)
            self.lay.addWidget(h)
        self.inputs[where] = widget
        self._problem_slot(where)

    def _edited(self, where: str, write, widget) -> None:
        write(widget.value())
        if where == "vary_points_by_answer" and "choices" in self.inputs:
            self.inputs["choices"].set_vary(bool(widget.value()))
        self.changed.emit(where)

    # ---- an editable card ----
    def _editable(self, number: int) -> None:
        it, mod = self.item, types.get(self.item["type"])
        self.lay.addWidget(label(f"Question {number} · {mod.LABEL}", "h2"))
        self.lay.addWidget(label(mod.DESCRIPTION, "muted", wrap=True))
        self._add("stem_html", "Question", RichField("Question text"), "",
                  it.get("stem_html"), lambda v: it.__setitem__("stem_html", v))
        self._add("points", "Points", NumberField("Points", lo=0, hi=1000), "",
                  it.get("points"), lambda v: it.__setitem__("points", v))
        body = it.setdefault("body", {})
        for f in mod.FIELDS:
            w = body_widget(f, it["type"])
            self._add(f.name, f.label if f.kind != "bool" else "", w, f.help,
                      body.get(f.name), lambda v, k=f.name: body.__setitem__(k, v))
        if "choices" in self.inputs:
            self.inputs["choices"].set_vary(bool(body.get("vary_points_by_answer")))
        self._extras()

    def _extras(self) -> None:
        it = self.item
        fold = FoldButton("Feedback, title and calculator")
        box = Card()
        fold.toggled.connect(box.setVisible)
        self.lay.addWidget(fold)
        self.lay.addWidget(box)
        outer, self.lay = self.lay, box.body
        fb = it.setdefault("feedback", {k: None for k in FEEDBACK})
        for key in FEEDBACK:
            self._add(f"feedback.{key}", f"Feedback: {FEEDBACK_LABELS[key].lower()}",
                      RichField(f"Feedback {key}", compact=True), "", fb.get(key),
                      lambda v, k=key: fb.__setitem__(k, v or None))
        self._add("title", "Title", TextField("Question title"),
                  "Only you see it: Canvas shows it in the quiz's build view.",
                  it.get("title"), lambda v: it.__setitem__("title", v))
        self._add("calculator", "Calculator", EnumField("Calculator", CALCULATOR), "",
                  it.get("calculator"), lambda v: it.__setitem__("calculator", v))
        self.lay = outer
        opened = any(fb.get(k) for k in FEEDBACK) or bool(it.get("calculator"))
        fold.setChecked(opened)
        box.setVisible(opened)

    # ---- a card Painter keeps as is ----
    def _read_only(self, number: int) -> None:
        it = self.item
        self.lay.addWidget(label(f"Question {number} · {it.get('type')}", "h2"))
        self.lay.addWidget(Banner(
            "info", "Kept as it came from Canvas",
            f"Painter can't edit {it.get('type')} questions yet. This card goes back to "
            "Canvas unchanged; you can move it or delete it here."))
        view = QTextBrowser()
        view.setOpenLinks(False)
        view.setHtml(it.get("stem_html") or "<i>(no text)</i>")
        view.setAccessibleName("Question text (read only)")
        view.setMaximumHeight(240)
        self.lay.addWidget(view)
        pts = it.get("points")
        self.lay.addWidget(label(f"Points: {pts:g}" if isinstance(pts, (int, float))
                                 else "No points", "muted"))

    # ---- checks ----
    def show_problems(self, problems) -> None:
        by: dict[str, list] = {}
        for p in problems:
            key = p.where if p.where in self.problems else ""
            by.setdefault(key, []).append(p)
        for where, slot in self.problems.items():
            slot.show_problems(by.get(where, []))
