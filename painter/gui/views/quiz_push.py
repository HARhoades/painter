"""Push a quiz draft to the chosen course: the plan (read from Canvas), ticks
for what to replace, then the push and what it did (plan section 3.4)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QCheckBox, QMessageBox, QVBoxLayout

from painter.gui.views import View
from painter.gui.widgets import Banner, Card, button, clear, heading, hbox, label, show_problem
from painter.quiz.sync import (
    ADD, CANT_CREATE, CANVAS_CHANGED, CANVAS_ONLY, CONFLICT, DELETE, DELETED_IN_CANVAS,
    UNCHANGED,
)
from painter.quiz.windows import describe
from painter.services.quiz_sync import STATE_TEXT, PushRequest, execute_push, plan_push

# Rows the user can tick, and what ticking does.
CHOICE_TEXT = {CONFLICT: "replace Canvas's version with the draft's",
               CANVAS_CHANGED: "replace Canvas's version with the draft's",
               DELETE: "remove it from Canvas", DELETED_IN_CANVAS: "add it again"}


def confirm(parent, plan) -> bool:
    where = plan.binding.get("assignment_id")
    return QMessageBox.question(
        parent, "Push to Canvas?",
        f"Make {plan.total} change(s) in {'the quiz' if where else 'a new quiz'} in this "
        "course? The quiz isn't published by the push.",
        QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel) == QMessageBox.Yes


class QuizPushView(View):
    name = "quiz_push"
    section = "quizzes"
    title = "Push to Canvas"

    def __init__(self, win):
        super().__init__(win)
        head, self.h1, self.sub = heading("Push to Canvas", " ")
        self.page.addWidget(head)
        self.banner = Banner()
        self.page.addWidget(self.banner)
        self.notes = Banner()
        self.page.addWidget(self.notes)
        card = Card()
        self.summary = label("", wrap=True)
        card.body.addWidget(self.summary)
        self.rows = QVBoxLayout()
        self.rows.setSpacing(6)
        card.body.addLayout(self.rows)
        self.page.addWidget(card)
        self.push_btn = button("Push to Canvas", "primary", self.push)
        self.again_btn = button("Check again", "", self.check)
        self.page.addLayout(hbox(button("← Back to the quiz", "", self.back), None,
                                 self.again_btn, self.push_btn))
        self.page.addStretch(1)
        self.path: Path | None = None
        self.plan = None
        self._busy = None                        # "plan" | "push" while the runner is ours
        self.confirm = confirm
        win.runner.finished.connect(self._finished)
        win.runner.failed.connect(self._failed)

    # ---- checking ----
    def enter(self, path=None, **kw):
        if path is not None:
            self.path = Path(path)
        self.check()

    def check(self) -> None:
        course = self.session.course
        clear(self.rows)
        self.plan = None
        self.push_btn.setEnabled(False)
        self.notes.set("info")
        if course is None or self.path is None:
            self.h1.setText("Push to Canvas")
            self.banner.set("attention", "Choose a course first",
                            "Pick the course on Home, then come back to the quiz.")
            return
        self.h1.setText(f"Push to {course.name}")
        self.sub.setText(str(self.path))
        if self.win.runner.running:
            self.banner.set("info", "Painter is busy", "Try again in a moment.")
            return
        self.banner.set("info", "Comparing with Canvas…", "Reading only; nothing is sent.")
        self._busy = "plan"
        self.win.runner.start(plan_push, self.session.canvas, PushRequest(self.path,
                                                                           course.id))

    def _finished(self, value) -> None:
        busy, self._busy = self._busy, None
        if busy == "plan":
            self.show_plan(value)
        elif busy == "push":
            self.show_result(value)

    def _failed(self, exc) -> None:
        if self._busy:
            self._busy = None
            show_problem(self.banner, exc, self.win.open_settings)

    # ---- the plan ----
    def show_plan(self, plan) -> None:
        self.plan = plan
        clear(self.rows)
        if plan.errors:
            self.banner.set("error", "Fix the draft first",
                            "<br>".join(f"✕ {e}" for e in plan.errors))
        else:
            self.banner.set("info")
        self.notes.set("attention" if plan.notes else "info",
                       "Before you push" if plan.notes else "",
                       "<br>".join(plan.notes))
        self._quiz_row(plan)
        for d in plan.diff.items:
            if d.state != UNCHANGED:
                self.rows.addWidget(self._item_row(d))
        if plan.diff.moved:
            self.rows.addWidget(label("~ The questions are put in the draft's order.", ""))
        for p in plan.uploads + plan.hot_uploads:
            self.rows.addWidget(label(f"+ Upload image {p}", ""))
        for a in plan.windows.actions:
            line = describe(a)
            self.rows.addWidget(label(line[0] + " " + line[2].upper() + line[3:], ""))
        self._refresh()

    def _quiz_row(self, plan) -> None:
        d = plan.diff
        if d.quiz == ADD:
            text = "+ Make the quiz in this course (unpublished)"
        elif d.quiz == UNCHANGED:
            text = "The quiz's settings are the same in Canvas"
        else:
            text = f"~ Quiz settings: {STATE_TEXT.get(d.quiz, d.quiz)}"
        if plan.group_to_create:
            text += f"; make gradebook group {plan.group_to_create!r}"
        if d.quiz in (CONFLICT, CANVAS_CHANGED):
            box = QCheckBox(text + " — replace with the draft's")
            box.setChecked(plan.replace_quiz)
            box.toggled.connect(lambda on: (setattr(plan, "replace_quiz", on), self._refresh()))
            self.rows.addWidget(box)
        else:
            self.rows.addWidget(label(text + (f" ({', '.join(d.quiz_fields)})"
                                              if d.quiz_fields else ""), ""))

    def _item_row(self, d):
        what = STATE_TEXT.get(d.state, d.state)
        detail = f" ({', '.join(d.fields[:4])})" if d.fields else ""
        if d.state in CHOICE_TEXT:
            box = QCheckBox(f"{d.label}: {what}{detail} — {CHOICE_TEXT[d.state]}")
            box.setChecked(d.selected)
            box.toggled.connect(lambda on, x=d: (setattr(x, "selected", on), self._refresh()))
            return box
        mark = "+" if d.state == ADD else "·" if d.state in (CANVAS_ONLY, CANT_CREATE) else "~"
        return label(f"{mark} {d.label}: {what}{detail}", "muted" if mark == "·" else "")

    def _refresh(self) -> None:
        plan = self.plan
        n = plan.total
        self.summary.setText(f"<b>{n} change(s)</b> to make in Canvas." if n else
                             "Nothing to push: Canvas already has this draft.")
        self.push_btn.setEnabled(bool(n) and not plan.errors and not self.win.runner.running)

    # ---- pushing ----
    def push(self) -> None:
        if self.plan is None or self.plan.errors or not self.plan.total or \
                self.win.runner.running or not self.confirm(self, self.plan):
            return
        self.push_btn.setEnabled(False)
        self.again_btn.setEnabled(False)
        self.banner.set("info", "Pushing…", "Each change is recorded as it's made.")
        self._busy = "push"
        self.win.runner.start(execute_push, self.session.canvas, self.plan,
                              cancellable=False)

    def show_result(self, result) -> None:
        self.again_btn.setEnabled(True)
        clear(self.rows)
        for text in result.done:
            self.rows.addWidget(label(f"✓ {text}", ""))
        for text in result.failed:
            self.rows.addWidget(label(f"✕ {text}", ""))
        for text in result.unverified:
            self.rows.addWidget(label(f"? not as sent: {text}", ""))
        ok = result.ok
        self.summary.setText(f"Assignment {result.assignment_id} in this course.")
        self.banner.set("ok" if ok else "error",
                        "Pushed and checked" if ok else "Pushed with problems",
                        "Everything sent was read back from Canvas and matches." if ok else
                        "Some changes failed or Canvas holds something different from what "
                        "was sent; see below. Pushing again retries what failed.")
        self.notes.set("attention" if result.notes else "info",
                       "Also" if result.notes else "", "<br>".join(result.notes))

    def back(self) -> None:
        self.win.go("quiz_editor", path=self.path)
