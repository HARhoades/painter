"""The quiz's own settings: title, instructions, gradebook, timing, attempts, results,
and the settings Canvas's API can't take (kept in the draft, set in Canvas by hand)."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QVBoxLayout, QWidget

from painter.gui.quiz_fields import (
    BoolField, DateTimeField, EnumField, NumberField, ProblemLabel, RichField, TextField,
)
from painter.gui.quiz_points_form import PointsSection
from painter.gui.quiz_windows import AccessWindowsField
from painter.gui.widgets import Card, FoldButton, label
from painter.quiz.document import (
    DATE_KEYS, default_set_in_canvas, ip_range, ip_range_text, total_points,
)

GRADING = (("points", "Points"), ("percent", "Percentage"), ("pass_fail", "Complete/incomplete"),
           ("letter_grade", "Letter grade"), ("gpa_scale", "GPA scale"))
DATES = (("unlock_at", "Available from"), ("due_at", "Due"), ("lock_at", "Until"))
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
# Which attempts show responses / right and wrong, and when (shown under the
# setting they qualify).
QUALIFIERS = {
    "display_item_response": ("display_item_response_qualifier", (
        ("always", "After every attempt"), ("once_per_attempt", "Once after each attempt"),
        ("after_last_attempt", "After their last attempt"),
        ("once_after_last_attempt", "Once after their last attempt")),
        "show_item_responses_at", "hide_item_responses_at"),
    "display_item_response_correctness": ("display_item_response_correctness_qualifier", (
        ("always", "After every attempt"), ("after_last_attempt", "After their last attempt")),
        "show_item_response_correctness_at", "hide_item_response_correctness_at")}


class SettingsForm(QWidget):
    changed = Signal(str)

    def __init__(self, doc: dict, folder=None):
        super().__init__()
        self.doc = doc
        self.media_folder = folder           # where the instructions keep images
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
        self.points = PointsSection(doc)
        self.points.changed.connect(lambda k: (self._refresh(), self.changed.emit(k)))
        lay.addWidget(self.points)
        self._dates()
        self._timing()
        self._by_hand()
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
        w.edited.connect(lambda: (write(w.value()), self._refresh(),
                                  self.changed.emit(getattr(w, "where", key))))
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

    def _dates(self) -> None:
        d = self.doc.setdefault("dates", {k: None for k in DATE_KEYS})
        self.lay.addWidget(label("<b>Dates and access windows</b>"))
        self.dates_help = label("", "muted", wrap=True)
        self.lay.addWidget(self.dates_help)
        for key, text in DATES:
            self._add(f"dates.{key}", "", DateTimeField(text), d.get(key),
                      lambda v, k=key: d.__setitem__(k, v))
        doc = self.doc
        self._add("windows", "", AccessWindowsField(), doc.get("windows") or [],
                  lambda v: doc.__setitem__("windows", v) if v else doc.pop("windows", None))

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
        self._add("ips", "IP filter", TextField("IP filter"),
                  ", ".join(ip_range_text(r) for r in s.get("ip_filter") or []),
                  lambda v: s.__setitem__("ip_filter", [ip_range(x) for x in v.split(",")
                                                        if x.strip()]),
                  "Where students must be to take the quiz, separated by commas: a range "
                  "(10.0.0.0-10.10.0.0), a network (10.0.0.0/8) or one address. Leave empty "
                  "for none.")

    def _by_hand(self) -> None:
        """Delivery settings Canvas's API doesn't take: saved in the draft and
        listed by the checks as steps to do in Canvas's Settings tab."""
        h = self.s.setdefault("set_in_canvas", default_set_in_canvas())
        box = Card()
        self.lay.addWidget(box)
        outer, self.lay = self.lay, box.body
        self.lay.addWidget(label("<b>Set in Canvas by hand</b>"))
        self.lay.addWidget(label("Canvas's API can't set these. Painter keeps them with the "
                                 "draft and, after a push, lists the ones turned on for you "
                                 "to switch on in the quiz's Settings tab.", "muted", wrap=True))
        for key, text in (("detect_multiple_sessions", "Detect multiple sessions"),
                          ("allow_clear_choice", "Allow clearing selection (multiple choice)")):
            self._add(key, "", BoolField(text), h.get(key),
                      lambda v, k=key: h.__setitem__(k, v))
        self._add("feedback_on", "", BoolField("Show custom feedback with results"),
                  h.get("results_feedback_html") is not None,
                  lambda v: h.__setitem__("results_feedback_html",
                                          self.inputs["feedback"].value() if v else None))
        self._add("feedback", "", RichField("Feedback shown with results", compact=True),
                  h.get("results_feedback_html"),
                  lambda v: h.__setitem__("results_feedback_html", v))
        font = h.get("default_font") or {}
        self._add("font_on", "", BoolField("Editor default font"), bool(h.get("default_font")),
                  lambda v: h.__setitem__("default_font", {
                      "family": self.inputs["font"].value().strip(),
                      "size_pt": self.inputs["font_size"].value()} if v else None))
        self._add("font", "", TextField("Font"), font.get("family"),
                  lambda v: h.setdefault("default_font", {}).__setitem__("family", v.strip()),
                  "The font's name as Canvas lists it.")
        self._add("font_size", "", NumberField("Font size", whole=True, lo=6, hi=72,
                                               suffix=" pt"), font.get("size_pt") or 12,
                  lambda v: h.setdefault("default_font", {}).__setitem__("size_pt", v))
        self._add("disable_document_uploads", "", BoolField("Disable document uploads"),
                  h.get("disable_document_uploads"),
                  lambda v: h.__setitem__("disable_document_uploads", v),
                  "Students can't upload files into the editor in essay questions.")
        self.lay = outer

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
            if key in QUALIFIERS:
                self._qualifier(r, key)
        self.lay = outer

    def _qualifier(self, r: dict, key: str) -> None:
        """Which attempts show it, and from when until when."""
        qkey, options, show, hide = QUALIFIERS[key]
        self._add(f"results.{qkey}", "", EnumField("Which attempts", options),
                  r.get(qkey) or "always", lambda v: r.__setitem__(qkey, v))
        for dkey, text in ((show, "Only from"), (hide, "Only until")):
            self._add(f"results.{dkey}", "", DateTimeField(text), r.get(dkey),
                      lambda v, k=dkey: r.__setitem__(k, v))

    def _refresh(self) -> None:
        """Show only the settings that apply, and keep dependent values in step."""
        s, gb, a = self.s, self.doc.get("gradebook") or {}, self.s.get("attempts") or {}
        fixed = gb.get("points_possible", "auto") != "auto"
        if fixed:
            self.inputs["points"].set_value(gb.get("points_possible"))
        self.sum_note.setText(f"The questions add up to {total_points(self.doc):g} points.")
        self.dates_help.setText(
            "For everyone not in an access window below. Add a window to open the quiz "
            "at other times for some sections, such as a second test window."
            if self.doc.get("windows") else
            "For everyone the quiz is assigned to. Add an access window to open the quiz "
            "at other times for some sections, such as a second test window.")
        allowed = a.get("allowed", 1)
        h = s.get("set_in_canvas") or {}
        r = s.get("results") or {}
        restricted = bool(r.get("result_view_restricted"))
        for key, (qkey, _, show, hide) in QUALIFIERS.items():
            for sub in (qkey, show, hide):
                self.holders[f"results.{sub}"].setVisible(restricted and bool(r.get(key)))
        for key, _ in RESULTS[1:]:
            self.holders[f"results.{key}"].setVisible(restricted)
        shown = {"feedback": h.get("results_feedback_html") is not None,
                 "font": bool(h.get("default_font")), "font_size": bool(h.get("default_font")),
                 "points": fixed, "minutes": bool(s.get("time_limit_minutes")),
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
