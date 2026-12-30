"""Grading G11 in the window: late penalty suggestions, applied only when the
instructor confirms them. A mixin for GradeSessionView (views/grade_session.py),
kept apart so that file stays readable.

- Score pane: for a late student, a card with when they submitted, when it was
  due (and whose date that is), how late, and what the policy suggests; Apply,
  Different amount…, No penalty… (a reason is required), Check Canvas, Policy….
- Student list: "late 1 day" under a late student's status.
- "Late (N)…" above the panes: every late student in a table, decided row by row.
- The first time a course is graded: "Does Canvas take off late points in this
  course?" (LateQuestion). If Canvas does, Painter suggests nothing for it.
- Mark done on a late student with no decision asks first. Nothing is ever
  deducted without a click.

The answer is kept in Settings.late_policies[course]["who"]. The facts come from the download's manifest (services/lateness.py), or from
Canvas when "Check Canvas" is used; the policy is per course, with optional
per-assignment overrides, in Settings.late_policies.
"""
from __future__ import annotations

import html

from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
    QFormLayout, QFrame, QHeaderView, QRadioButton, QSpinBox, QTableWidget,
    QTableWidgetItem, QVBoxLayout,
)

from painter.gui.submissions_pane import canvas_id
from painter.gui.problems import short_reason
from painter.gui.widgets import Banner, button, hbox, label
from painter.rubric.late import (
    NONE, PERCENT, POINTS, LatePolicy, default_policy, lateness_text, suggest_late,
)
from painter.services.grading_actions import GROUP, INDIVIDUAL
from painter.services.grading_session import (
    APPLIED, WAIVED, adopt_late_line, decide_late, late_decision,
)
from painter.services.lateness import (
    LateFacts, canvas_late_policy_on, fresh_from_canvas, lateness_for,
)

BY_CANVAS, BY_PAINTER = "canvas", "painter"      # who takes off late points in a course


def short_late(seconds: int) -> str:
    """For the student list: 'late 1 day', 'late 3 h', 'late 20 min'."""
    d, h, m = seconds // 86400, seconds // 3600, max(seconds // 60, 1)
    return (f"late {d} day{'s' * (d != 1)}" if d else f"late {h} h" if h
            else f"late {m} min")


class LateMixin:
    """Needs: self.s, self.key, self.scope, self.session, self.files (its root),
    self.ask, self.choose, self.get_text, self.banner, self.changed(),
    self.refresh_list(). Call open_late() after a session is loaded."""

    # ---- facts and policy ----
    def open_late(self) -> None:
        self.late_facts: dict[int, LateFacts] = lateness_for(self.files.root,
                                                             self.s.assignment_id)
        self.canvas_policy_on: bool | None = None
        for k in self.late_keys():               # already penalized (typed in, or a session
            adopt_late_line(self.s.state(k))     # rebuilt by an earlier version): decided
        self._late_runner_setup()
        self.refresh_late_button()
        self.late_question.ask(self)
        self._ask_canvas_who()

    def _ask_canvas_who(self) -> None:
        """Canvas's own setting for this course, in the background (read only)."""
        if self.can_check_canvas() and not self.who_runner.running:
            self._who_course = self.s.course_id
            self.who_runner.start(canvas_late_policy_on, self.session.task_canvas(),
                                  self.s.course_id, cancellable=False)

    # ---- who takes off late points: Canvas or Painter ----
    def late_who(self) -> str:
        """BY_CANVAS, BY_PAINTER, or "" while the user hasn't said."""
        store = self.session.settings.late_policies.get(str(self.s.course_id or "none")) or {}
        return store.get("who") if store.get("who") in (BY_CANVAS, BY_PAINTER) else ""

    def set_late_who(self, who: str) -> None:
        self._policy_store()["who"] = who
        self.session.save()
        self.late_question.ask(self)
        self.refresh_list()
        self.refresh_late_button()
        self.refresh_late_card()

    def _who_arrived(self, on: bool | None) -> None:
        if self.s is not None and self.s.course_id == self._who_course:
            self._canvas_said(on)
        elif self.s is not None:
            self._ask_canvas_who()               # another course was opened meanwhile

    def _canvas_said(self, on: bool | None) -> None:
        """Canvas's own setting for the course arrived (None: it wouldn't say)."""
        if on is None:
            return
        self.canvas_policy_on = on
        self.late_question.ask(self)
        self.refresh_late_card()

    def late_contradiction(self) -> str:
        """The answer and Canvas's own setting disagree: what that would do."""
        if not self.late_who() or self.canvas_policy_on is None or \
                self.canvas_policy_on == (self.late_who() == BY_CANVAS):
            return ""
        return ("You chose to handle late points in Painter, but Canvas's own late policy is "
                "on for this course: both would take points off."
                if self.canvas_policy_on else
                "You said Canvas takes off late points in this course, but its late policy is "
                "off: nobody would.")

    def contradiction_told(self) -> bool:
        return self._policy_store().get("told") == [self.late_who(), self.canvas_policy_on]

    def tell_contradiction(self) -> None:
        self._policy_store()["told"] = [self.late_who(), self.canvas_policy_on]
        self.session.save()

    def _who_first(self) -> bool:
        """Before a penalty is applied: the question, if it's still open. False: no
        answer, or Canvas does it."""
        if self.late_who():
            return True
        pick = self.choose(self, "Who takes off late points?",
                           "Does Canvas take off late points in this course? If it does and "
                           "Painter does too, students lose them twice.",
                           [("No, I handle it in Painter", BY_PAINTER),
                            ("Yes, Canvas does", BY_CANVAS)])
        if pick in (BY_PAINTER, BY_CANVAS):
            self.set_late_who(pick)
        return pick == BY_PAINTER

    def facts_for(self, key: str | None) -> LateFacts | None:
        return getattr(self, "late_facts", {}).get(canvas_id(key)) if key else None

    def _policy_store(self) -> dict:
        lp = self.session.settings.late_policies
        return lp.setdefault(str(self.s.course_id or "none"), {})

    def late_policy(self) -> tuple[LatePolicy, str]:
        """(the policy, where it's from: 'assignment', 'course' or 'default', Painter's
        own 10% of the total per day late when neither has one)."""
        store = self.session.settings.late_policies.get(str(self.s.course_id or "none")) or {}
        own = (store.get("assignments") or {}).get(str(self.s.assignment_id))
        if own is not None:
            return LatePolicy.from_data(own), "assignment"
        if store.get("default") is not None:
            return LatePolicy.from_data(store["default"]), "course"
        return default_policy(), "default"

    def save_late_policy(self, policy: LatePolicy, for_assignment: bool) -> None:
        store = self._policy_store()
        assignments = store.setdefault("assignments", {})
        if for_assignment:
            assignments[str(self.s.assignment_id)] = policy.to_data()
        else:
            store["default"] = policy.to_data()
            assignments.pop(str(self.s.assignment_id), None)
        self.session.save()

    def suggestion(self, key: str):
        f = self.facts_for(key)
        if f is None or not f.late or self.late_who() == BY_CANVAS:
            return None
        return suggest_late(f.seconds_late, self.late_policy()[0], self.s.rubric.max_c)

    def late_keys(self) -> list[str]:
        return [k for k in self.s.keys if (f := self.facts_for(k)) is not None and f.late]

    def decision_keys(self, key: str) -> list[str]:
        """Who a decision is for: the whole group in group scope (each with their own
        lateness), else the student."""
        g = self.s.group_of(key)
        if g is not None and self.scope == GROUP:
            return [k for k in g.members if k in self.s.keys]
        return [key]

    # ---- deciding ----
    def reason_for(self, key: str, sug) -> str:
        f = self.facts_for(key)
        what = lateness_text(f.seconds_late) if f else "late"
        times = f" (submitted {f.submitted_at}, due {f.due_at})" if f and f.submitted_at \
            and f.due_at else ""
        return f"Late {what}{times}" if not (sug and sug.zero) else f"Late {what}: a zero{times}"

    def apply_late(self, key: str, points: str | None = None, reason: str | None = None) -> bool:
        """Apply the suggestion (or the points given) to the student, or to each member
        of their group in group scope, each with their own lateness."""
        if not self._who_first():
            return False
        done = 0
        for k in self.decision_keys(key):
            f, sug = self.facts_for(k), self.suggestion(k)
            pts = points or (sug.points if sug else None)
            if f is None or not f.late or not pts:
                continue
            adopt_late_line(self.s.state(k))     # a line typed since: replaced, not added to
            decide_late(self.s, k, APPLIED, pts, reason or self.reason_for(k, sug), f.basis())
            done += 1
        if done:
            self.after_late_change()
        return bool(done)

    def apply_other(self, key: str) -> bool:
        sug = self.suggestion(key)
        pts = self.get_text(self, "Late penalty", "Points to take off (e.g. 5 or 2.5)",
                            sug.points.lstrip("-") if sug else "")
        if not pts or not pts.strip().lstrip("-").replace(".", "", 1).isdigit():
            return False
        reason = self.get_text(self, "Late penalty", "Reason (goes in the comment)",
                               self.reason_for(key, sug))
        if not reason or not reason.strip():
            return False
        return self.apply_late(key, "-" + pts.strip().lstrip("-"), reason.strip())

    def waive_late(self, key: str) -> bool:
        reason = self.get_text(self, "No late penalty",
                               "Why not? (kept with the grading record, not in the comment)",
                               "")
        if not reason or not reason.strip():
            return False
        for k in self.decision_keys(key):
            f = self.facts_for(k)
            if f is not None and f.late:
                decide_late(self.s, k, WAIVED, "", reason.strip(), f.basis())
        self.after_late_change()
        return True

    def after_late_change(self) -> None:
        self.show_student()                        # the adjustments and the card
        self.changed()
        self.refresh_list()
        self.refresh_late_button()

    def edit_late_policy(self) -> None:
        policy, where = self.late_policy()
        dlg = LatePolicyDialog(self, policy, where, self.canvas_policy_on, self.late_who())
        if self.run_policy_dialog(dlg):
            if dlg.who():
                self.set_late_who(dlg.who())
            self.save_late_policy(dlg.policy(), dlg.for_assignment.isChecked())
            self.refresh_late_card()
            self.refresh_late_button()

    def review_late(self) -> None:
        self.run_review(LateReview(self))
        self.refresh_list()
        self.refresh_late_button()
        if self.key is not None:
            self.show_student()

    @staticmethod
    def run_policy_dialog(dlg: QDialog) -> bool:      # replaced in tests
        return dlg.exec() == QDialog.Accepted

    @staticmethod
    def run_review(dlg: QDialog) -> None:              # replaced in tests
        dlg.exec()

    def late_ok_to_finish(self, key: str) -> bool:
        """Before Mark done: a late student needs a decision. True to go on."""
        f = self.facts_for(key)
        if f is None or not f.late or late_decision(self.s.state(key)) is not None \
                or self.late_who() == BY_CANVAS:
            return True
        sug = self.suggestion(key)
        options = ([(f"Apply {sug.points}", "apply")] if sug else []) + [
            ("Other amount…", "other"), ("No penalty…", "waive")]
        pick = self.choose(self, "Late, and no penalty decided",
                           f"{self.s.name_of(key)} submitted {f.submitted_at}, due "
                           f"{f.due_at}: {lateness_text(f.seconds_late)} late." +
                           (f" The policy suggests {sug.points}." if sug else ""), options)
        if pick == "apply":
            return self.apply_late(key)
        if pick == "other":
            return self.apply_other(key)
        if pick == "waive":
            return self.waive_late(key)
        return False

    # ---- Canvas ----
    def _late_runner_setup(self) -> None:
        if getattr(self, "late_runner", None) is None:
            from painter.gui.worker import TaskRunner
            self.who_runner = TaskRunner(self)       # Canvas's own late policy, on opening
            self.who_runner.finished.connect(self._who_arrived)
            self.who_runner.failed.connect(short_reason)      # not needed: say nothing
            self.late_runner = TaskRunner(self)
            self.late_runner.finished.connect(self._canvas_checked)
            self.late_runner.failed.connect(
                lambda exc: self.banner.set("error", "Couldn't check Canvas", short_reason(exc)))

    def can_check_canvas(self) -> bool:
        return self.session.canvas is not None and self.s.course_id is not None

    def check_canvas(self) -> None:
        if self.can_check_canvas() and not self.late_runner.running:
            self.banner.set("info", "Checking Canvas…", "Submission times, read only.")
            self.late_runner.start(fresh_from_canvas, self.session.task_canvas(), self.s.course_id,
                                   self.s.assignment_id, cancellable=False)

    def _canvas_checked(self, result) -> None:
        facts, policy_on = result
        self.late_facts.update(facts)
        self._canvas_said(policy_on)
        n = sum(1 for k in self.s.keys if (f := self.facts_for(k)) is not None and f.late)
        self.banner.set("ok", "Submission times from Canvas",
                        f"{n} late. " + ("Canvas's own late policy is on for this course."
                                         if policy_on else ""))
        self.refresh_list()
        self.refresh_late_button()
        self.refresh_late_card()

    # ---- what's shown ----
    def refresh_late_button(self) -> None:
        n = len(self.late_keys())
        undecided = 0 if self.late_who() == BY_CANVAS else \
            sum(1 for k in self.late_keys() if late_decision(self.s.state(k)) is None)
        self.late_btn.setText(f"Late ({n})…" + (f" {undecided} to decide" if undecided else ""))
        self.late_btn.setVisible(bool(n))

    def late_list_text(self, key: str) -> str:
        f = self.facts_for(key)
        if f is None or not f.late:
            return ""
        d = late_decision(self.s.state(key))
        return short_late(f.seconds_late) + (" · penalty applied" if d == APPLIED else
                                             " · no penalty" if d == WAIVED else "")

    def refresh_late_card(self) -> None:
        card = self.late_card
        f = self.facts_for(self.key) if self.s is not None else None
        if f is None or not (f.late or f.excused):
            card.setVisible(False)
            return
        card.setVisible(True)
        card.show_facts(self, f)


class LateQuestion(Banner):
    """Across the top of the Grade screen until the course's question is answered; then
    once more if the answer and Canvas's own setting disagree."""

    def ask(self, view) -> None:
        self.clear_actions()
        if view.s is None:
            self.set("info")
        elif not view.late_who():
            said = {True: " Canvas says its own late policy is on for this course.",
                    False: " Canvas says its own late policy is off for this course."}.get(
                        view.canvas_policy_on, "")
            self.set("attention", "Does Canvas take off late points in this course?",
                     "If it does, Painter won't suggest late penalties, so nobody loses the "
                     f"points twice.{said} You can change this under Policy… later.")
            for text, who in (("Yes, Canvas does", BY_CANVAS),
                              ("No, I handle it in Painter", BY_PAINTER)):
                self.add_action(button(text, "secondary",
                                       lambda _=False, w=who: view.set_late_who(w)))
        elif view.late_contradiction() and not view.contradiction_told():
            self.set("attention", "Check who takes off late points", view.late_contradiction())
            self.add_action(button("Policy…", "link", view.edit_late_policy))
            self.add_action(button("Keep it as it is", "link", lambda: (
                view.tell_contradiction(), self.ask(view))))
        else:
            self.set("info")


class LateCard(QFrame):
    """The score pane's card for a late student."""

    def __init__(self, view):
        super().__init__()
        self.setObjectName("card")
        self.setProperty("accent", "secondary")
        col = QVBoxLayout(self)
        col.setContentsMargins(8, 8, 8, 8)            # fits the narrowest score pane
        col.setSpacing(4)
        self.title = label("Late", "h2")
        col.addWidget(self.title)
        self.values = {}                              # one wrapping line each: fits any pane
        for name in ("Submitted", "Due", "Late by", "Policy"):
            self.values[name] = label("", wrap=True)
            col.addWidget(self.values[name])
        self.note = label("", "muted", wrap=True)
        col.addWidget(self.note)
        self.apply_btn = button("", "primary", lambda: view.apply_late(view.key))
        self.other_btn = button("Other amount…", "link", lambda: view.apply_other(view.key))
        self.waive_btn = button("No penalty…", "link", lambda: view.waive_late(view.key))
        self.canvas_btn = button("Check Canvas", "link", view.check_canvas,
                                 "Submission times from Canvas now (read only)")
        self.policy_btn = button("Policy…", "link", view.edit_late_policy)
        col.addLayout(hbox(self.apply_btn, None))
        col.addLayout(hbox(self.other_btn, self.waive_btn, None, spacing=12))
        col.addLayout(hbox(self.canvas_btn, self.policy_btn, None, spacing=12))

    def _set(self, name: str, text: str) -> None:
        self.values[name].setText(f"<b>{name}</b>&nbsp; {html.escape(text)}")
        self.values[name].setAccessibleName(f"{name}: {text}")
        self.values[name].plain = text

    def show_facts(self, view, f: LateFacts) -> None:
        zone = f" ({f.zone})" if f.zone else ""
        attempt = f" · attempt {f.attempt}" if f.attempt else ""
        self._set("Submitted", (f.submitted_at or "not known") + zone + attempt)
        self._set("Due", (f.due_at or "not known") + zone +
                  (f" · {f.due_source}" if f.due_source else ""))
        self._set("Late by", ("excused in Canvas" if f.excused else
                              lateness_text(f.seconds_late or 0)) + f" · {f.as_of}")
        policy, where = view.late_policy()
        sug = view.suggestion(view.key)
        whose = {"assignment": "this assignment", "course": "course"}.get(where, "default")
        self._set("Policy", "Canvas takes off late points in this course"
                  if view.late_who() == BY_CANVAS else f"{policy.describe()} ({whose})" + (f" → {sug.points}" if sug else ""))
        self.apply_btn.setText(f"Apply {sug.points}" if sug else "Apply")
        self.apply_btn.setVisible(sug is not None and not f.excused)
        for b in (self.other_btn, self.waive_btn):
            b.setVisible(not f.excused)
        self.canvas_btn.setEnabled(view.can_check_canvas())
        self.note.setText(self._note(view, f, sug))

    @staticmethod
    def _note(view, f: LateFacts, sug) -> str:
        st = view.s.state(view.key)
        d, notes = late_decision(st), []
        if d == APPLIED:
            notes.append(f"Applied {st.late.get('points')}: {st.late.get('reason')}")
        elif d == WAIVED:
            notes.append(f"No penalty: {st.late.get('reason')}")
        elif not f.excused and view.late_who() != BY_CANVAS:
            notes.append("No penalty decided yet.")
        basis = (st.late or {}).get("basis") or {}
        if d and basis and (basis.get("attempt"), basis.get("submitted_at")) != (
                f.attempt, f.submitted_at):
            notes.append("Submitted again since you decided: have another look.")
        if d == APPLIED and view.late_who() == BY_CANVAS:
            notes.append("Canvas takes off late points in this course too: this student would "
                         "lose them twice. Remove the adjustment unless you mean both.")
        elif view.canvas_policy_on and view.late_who() != BY_CANVAS:
            notes.append("Canvas's own late policy is on for this course: it may take "
                         "points off again when grades are posted.")
        if sug and sug.zero:
            notes.append(sug.text)
        return " ".join(notes)


class LatePolicyDialog(QDialog):
    """The course's late policy, or this assignment's own."""

    def __init__(self, parent, policy: LatePolicy, where: str, canvas_on: bool | None,
                 who: str = ""):
        super().__init__(parent)
        self.setWindowTitle("Late policy")
        lay = QVBoxLayout(self)
        lay.addWidget(label("<b>Who takes off late points in this course?</b>"))
        self.whos = {w: QRadioButton(t) for w, t in ((BY_PAINTER, "I do, in Painter"),
                                                     (BY_CANVAS, "Canvas does"))}
        one = QButtonGroup(self)                     # apart from the kinds of policy below
        for rb in self.whos.values():
            one.addButton(rb)
        if who:
            self.whos[who].setChecked(True)
        lay.addLayout(hbox(*self.whos.values(), None, spacing=14))
        lay.addWidget(label("<b>What Painter suggests</b>"))
        self.kinds = {k: QRadioButton(t) for k, t in ((NONE, "None"),
                                                      (PERCENT, "Percent of the total"),
                                                      (POINTS, "Points"))}
        lay.addLayout(hbox(*self.kinds.values(), None, spacing=14))
        self.kinds[policy.kind].setChecked(True)
        form = QFormLayout()
        self.amount = self._spin(policy.amount, 1000)
        self.unit = QComboBox()
        self.unit.addItems(["day", "hour"])
        self.unit.setCurrentText(policy.unit)
        form.addRow("Each", hbox(self.amount, label("per"), self.unit, label("late"), None))
        self.capped = QCheckBox("At most")
        self.capped.setChecked(policy.cap is not None)
        self.cap = self._spin(policy.cap if policy.cap is not None else 50, 1000)
        form.addRow("", hbox(self.capped, self.cap, None))
        self.grace = QSpinBox()
        self.grace.setRange(0, 24 * 60)
        self.grace.setValue(policy.grace_minutes)
        form.addRow("Grace (minutes)", self.grace)
        self.round_up = QCheckBox("Count part of a day (or hour) as a whole one")
        self.round_up.setChecked(policy.round_up)
        form.addRow("", self.round_up)
        self.zero = QCheckBox("Suggest a zero after")
        self.zero.setChecked(bool(policy.zero_after_days))
        self.zero_days = QSpinBox()
        self.zero_days.setRange(1, 365)
        self.zero_days.setValue(policy.zero_after_days or 5)
        form.addRow("", hbox(self.zero, self.zero_days, label("days"), None))
        lay.addLayout(form)
        self.for_assignment = QCheckBox("For this assignment only (else for the course)")
        self.for_assignment.setChecked(where == "assignment")
        lay.addWidget(self.for_assignment)
        if canvas_on:
            lay.addWidget(label("Canvas's own late policy is on for this course: it may take "
                                "points off again when grades are posted. Consider None here, "
                                "or turning Canvas's off.", "muted", wrap=True))
        lay.addWidget(label("Painter only suggests: nothing is taken off until you apply it.",
                            "muted", wrap=True))
        box = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

    def who(self) -> str:
        return next((w for w, rb in self.whos.items() if rb.isChecked()), "")

    @staticmethod
    def _spin(value: float, top: float) -> QDoubleSpinBox:
        s = QDoubleSpinBox()
        s.setRange(0, top)
        s.setDecimals(2)
        s.setValue(value)
        return s

    def policy(self) -> LatePolicy:
        kind = next(k for k, b in self.kinds.items() if b.isChecked())
        return LatePolicy(kind, self.amount.value(), self.unit.currentText(),
                          self.cap.value() if self.capped.isChecked() else None,
                          self.grace.value(), self.round_up.isChecked(),
                          self.zero_days.value() if self.zero.isChecked() else None)


class LateReview(QDialog):
    """Every late student, decided row by row (there's no 'apply to all')."""
    COLS = ["Student", "Submitted", "Due", "Late by", "Suggested", "Decision", "", ""]

    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.setWindowTitle("Late submissions")
        lay = QVBoxLayout(self)
        policy, where = view.late_policy()
        lay.addWidget(label(f"Policy: {policy.describe()} ({where})", "muted", wrap=True))
        self.table = QTableWidget(0, len(self.COLS))
        self.table.setHorizontalHeaderLabels(self.COLS)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        lay.addWidget(self.table, 1)
        box = QDialogButtonBox(QDialogButtonBox.Close)
        box.rejected.connect(self.reject)
        lay.addWidget(box)
        self.resize(1000, 480)
        self.fill()

    def fill(self) -> None:
        v = self.view
        keys = v.late_keys()
        self.table.setRowCount(len(keys))
        for r, k in enumerate(keys):
            f, sug, st = v.facts_for(k), v.suggestion(k), v.s.state(k)
            d = late_decision(st)
            cells = [v.s.name_of(k), f.submitted_at, f"{f.due_at} · {f.due_source}",
                     lateness_text(f.seconds_late), sug.points if sug else "—",
                     f"applied {st.late.get('points')}" if d == APPLIED else
                     "no penalty" if d == WAIVED else "to decide"]
            for c, text in enumerate(cells):
                self.table.setItem(r, c, QTableWidgetItem(text))
            apply = button(f"Apply {sug.points}" if sug else "Apply", "link",
                           lambda _=False, k=k: self._do(v.apply_late, k))
            apply.setEnabled(sug is not None)
            self.table.setCellWidget(r, 6, apply)
            self.table.setCellWidget(r, 7, button("No penalty…", "link",
                                                  lambda _=False, k=k: self._do(v.waive_late, k)))

    def _do(self, action, key: str) -> None:
        scope, self.view.scope = self.view.scope, INDIVIDUAL       # one row, one student
        try:
            action(key)
        finally:
            self.view.scope = scope
        self.fill()

