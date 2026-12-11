"""The quiz's own settings: title, instructions, gradebook, timing, attempts, results."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QVBoxLayout, QWidget

from painter.gui.quiz_fields import (
    BoolField, EnumField, NumberField, ProblemLabel, RichField, TextField,
)
from painter.gui.widgets import Card, FoldButton, label
from painter.quiz.document import total_points

GRADING = (("points", "Points"), ("percent", "Percentage"), ("pass_fail", "Complete/incomplete"),
           ("letter_grade", "Letter grade"), ("gpa_scale", "GPA scale"),
           ("not_graded", "Not graded"))
KEEP = (("highest", "Highest score"), ("latest", "Latest score"), ("average", "Average"),
        ("first", "First score"))
ATTEMPTS = (("one", "One attempt"), ("limited", "A set number"), ("unlimited", "Unlimited"))
CALC = (("none", "No calculator"), ("basic", "Basic"), ("scientific", "Scientific"))
RESULTS = (("result_view_restricted", "Limit what students see after submitting"),
           ("display_points_awarded", "Show the points they got"),
           ("display_points_possible", "Show the points possible"),
           ("display_items", "Show the questions"),
           ("display_item_response", "Show their answers"),
           ("display_item_response_correctness", "Show which answers were right"),
           ("display_item_correct_answer", "Show the correct answers"),
           ("display_item_feedback", "Show feedback"))


class SettingsForm(QWidget):
    changed = Signal(str)

    def __init__(self, doc: dict):
        super().__init__()
        self.doc = doc
        self.s = doc.setdefault("settings", {})
        self.inputs: dict[str, object] = {}
        self.holders: dict[str, QWidget] = {}
        self.problems = ProblemLabel()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        self.lay = lay
        lay.addWidget(label("Quiz settings", "h2"))
        lay.addWidget(self.problems)
        self._about()
        self._timing()
        self._attempts()
        self._results()
        lay.addStretch(1)

    def _add(self, key: str, title: str, w, value, write, help_: str = "") -> object:
        """A setting: its heading, help and input in one holder (shown or hidden
        together)."""
        holder = QWidget()
        col = QVBoxLayout(holder)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(4)
        if title:
            col.addWidget(label(f"<b>{title}</b>"))
        if help_:
            col.addWidget(label(help_, "muted", wrap=True))
        w.set_value(value)
        w.edited.connect(lambda: (write(w.value()), self._refresh(), self.changed.emit(key)))
        col.addWidget(w)
        self.lay.addWidget(holder)
        self.inputs[key] = w
        self.holders[key] = holder
        return w

    def _about(self) -> None:
        d, gb = self.doc, self.doc.setdefault("gradebook", {})
        self._add("title", "Title", TextField("Quiz title"), d.get("title"),
                  lambda v: d.__setitem__("title", v))
        self._add("instructions", "Instructions", RichField("Instructions"),
                  d.get("instructions_html"), lambda v: d.__setitem__("instructions_html", v))
        self._add("group", "Gradebook group", TextField("Gradebook group"),
                  gb.get("assignment_group"),
                  lambda v: gb.__setitem__("assignment_group", v.strip() or None),
                  "The assignment group's name (e.g. Quizzes). It's matched in each course "
                  "when the quiz is pushed.")
        self._add("grading", "Graded as", EnumField("Graded as", GRADING),
                  gb.get("grading_type") or "points",
                  lambda v: gb.__setitem__("grading_type", v))
        auto = gb.get("points_possible", "auto") == "auto"
        self._add("points_fixed", "", BoolField("Use a points total other than the "
                                                "questions' sum"), not auto,
                  lambda v: gb.__setitem__("points_possible", total_points(d) if v else "auto"))
        self._add("points", "", NumberField("Points total", lo=0, hi=100000),
                  None if auto else gb.get("points_possible"),
                  lambda v: gb.__setitem__("points_possible", v))
        self.sum_note = label("", "muted")
        self.lay.addWidget(self.sum_note)

    def _timing(self) -> None:
        s = self.s
        self.lay.addWidget(label("<b>Timing and display</b>"))
        limit = s.get("time_limit_minutes")
        self._add("timed", "", BoolField("Time limit"), bool(limit),
                  lambda v: s.__setitem__("time_limit_minutes", 30 if v else None))
        self._add("minutes", "", NumberField("Minutes", whole=True, lo=1, hi=10080,
                                             suffix=" min"), limit or 30,
                  lambda v: s.__setitem__("time_limit_minutes", v))
        for key, text in (("shuffle_questions", "Shuffle the questions"),
                          ("shuffle_answers", "Shuffle the answers")):
            self._add(key, "", BoolField(text), s.get(key), lambda v, k=key: s.__setitem__(k, v))
        self._add("one", "", BoolField("One question at a time"), bool(s.get("one_at_a_time")),
                  lambda v: s.__setitem__("one_at_a_time", "question" if v else None))
        self._add("back", "", BoolField("Students can go back to earlier questions"),
                  s.get("allow_backtracking", True),
                  lambda v: s.__setitem__("allow_backtracking", v))
        self._add("calculator", "Calculator", EnumField("Calculator", CALC),
                  s.get("calculator") or "none", lambda v: s.__setitem__("calculator", v))
        self._add("coded", "", BoolField("Require an access code"), bool(s.get("access_code")),
                  lambda v: s.__setitem__("access_code", "" if v else None))
        self._add("code", "", TextField("Access code"), s.get("access_code"),
                  lambda v: s.__setitem__("access_code", v))
        self._add("ips", "IP filter", TextField("IP filter"), ", ".join(s.get("ip_filter") or []),
                  lambda v: s.__setitem__("ip_filter", [x.strip() for x in v.split(",")
                                                        if x.strip()]),
                  "Addresses or ranges students must be on, separated by commas. "
                  "Leave empty for none.")

    def _attempts(self) -> None:
        a = self.s.setdefault("attempts", {"allowed": 1})
        allowed = a.get("allowed", 1)
        kind = "one" if allowed == 1 else "unlimited" if allowed is None else "limited"
        self.lay.addWidget(label("<b>Attempts</b>"))
        self._add("attempts", "", EnumField("Attempts", ATTEMPTS), kind,
                  lambda v: a.__setitem__("allowed", 1 if v == "one" else None
                                          if v == "unlimited" else 2))
        self._add("max", "", NumberField("Attempts allowed", whole=True, lo=2, hi=100),
                  allowed if isinstance(allowed, int) and allowed > 1 else 2,
                  lambda v: a.__setitem__("allowed", v))
        self._add("keep", "Score to keep", EnumField("Score to keep", KEEP),
                  a.get("score_to_keep") or "highest",
                  lambda v: a.__setitem__("score_to_keep", v))
        self._add("waits", "", BoolField("Students wait between attempts"),
                  bool(a.get("wait_minutes")),
                  lambda v: a.__setitem__("wait_minutes", 60 if v else None))
        self._add("wait", "", NumberField("Minutes between attempts", whole=True, lo=1,
                                          hi=100000, suffix=" min"),
                  a.get("wait_minutes") or 60, lambda v: a.__setitem__("wait_minutes", v))

    def _results(self) -> None:
        r = self.s.setdefault("results", {})
        fold = FoldButton("What students see after submitting")
        box = Card()
        fold.toggled.connect(box.setVisible)
        box.setVisible(False)
        self.lay.addWidget(fold)
        self.lay.addWidget(box)
        outer, self.lay = self.lay, box.body
        for key, text in RESULTS:
            self._add(f"results.{key}", "", BoolField(text), r.get(key),
                      lambda v, k=key: r.__setitem__(k, v))
        self.lay.addWidget(label("Dates for showing and hiding results are kept as they "
                                 "are; set them in Canvas.", "muted", wrap=True))
        self.lay = outer

    def _refresh(self) -> None:
        """Show only the settings that apply, and keep dependent values in step."""
        s, gb, a = self.s, self.doc.get("gradebook") or {}, self.s.get("attempts") or {}
        fixed = gb.get("points_possible", "auto") != "auto"
        if fixed:
            self.inputs["points"].set_value(gb.get("points_possible"))
        self.sum_note.setText(f"The questions add up to {total_points(self.doc):g} points.")
        allowed = a.get("allowed", 1)
        shown = {"points": fixed, "minutes": bool(s.get("time_limit_minutes")),
                 "back": bool(s.get("one_at_a_time")), "code": s.get("access_code") is not None,
                 "max": isinstance(allowed, int) and allowed > 1,
                 "keep": allowed != 1, "waits": allowed != 1,
                 "wait": allowed != 1 and bool(a.get("wait_minutes"))}
        for key, on in shown.items():
            self.holders[key].setVisible(on)

    def showEvent(self, e):                       # noqa: N802 (Qt name)
        self._refresh()
        super().showEvent(e)

    def show_problems(self, problems) -> None:
        self.problems.show_problems(problems)
