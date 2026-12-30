"""Compare a quiz draft with the chosen course, then push it, or take changes made
in Canvas into the draft (plan section 3.4). For each thing changed in Canvas the
user says which version wins; nothing is replaced on either side without that."""
from __future__ import annotations

import html
from pathlib import Path

from PySide6.QtWidgets import QButtonGroup, QFrame, QMessageBox, QRadioButton, QVBoxLayout, QWidget

from painter.gui.message_bar import ERROR, NEWS, Message
from painter.gui.views import View
from painter.gui.widgets import (
    Banner, Card, button, clear, heading, hbox, label, plain, show_problem,
)
from painter.quiz.sync import UNCHANGED
from painter.errors import PainterError
from painter.services.quiz_accept import Accepted, accept_changes, undo
from painter.services.quiz_sync import (
    LEAVE, SEND, TAKE, PushRequest, also_lines, answer, choose, execute_push, plan_push,
    plan_sections,
)


def confirm(parent, plan) -> bool:
    where = plan.binding.get("assignment_id")
    published = ("The quiz is published again at the end." if plan.republish else
                 "The quiz stays published." if plan.published else
                 "The quiz isn't published by the push.")
    return QMessageBox.question(
        parent, "Push to Canvas?",
        f"Make {plan.total} change(s) in {'the quiz' if where else 'a new quiz'} in this "
        f"course? {published}",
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
        self.take_btn = button("Update my draft", "secondary", self.take,
                               "Bring the changes you chose from Canvas into the draft. "
                               "Nothing is sent to Canvas.")
        self.take_btn.setVisible(False)
        self.taken: Accepted | None = None       # the last update, for Undo
        self.again_btn = button("Check again", "", self.check)
        self.page.addLayout(hbox(button("← Back to the quiz", "", self.back), None,
                                 self.again_btn, self.take_btn, self.push_btn))
        self.page.addStretch(1)
        self.path: Path | None = None
        self.compare = False
        self.plan = None
        self._busy = None                        # "plan" | "push" while the runner is ours
        self.pushing: Path | None = None         # the draft being pushed now
        self.confirm = confirm
        win.runner.finished.connect(self._finished)
        win.runner.failed.connect(self._failed)
        win.runner.cancelled.connect(self._stopped)

    # ---- checking ----
    def enter(self, path=None, compare: bool = False, **kw):
        if path is not None:
            self.path = Path(path)
            self.compare = compare               # came to look, not to push
            self.taken = None
        self.check()

    def check(self) -> None:
        course = self.session.course
        clear(self.rows)
        self.plan = None
        self.push_btn.setEnabled(False)
        self.take_btn.setVisible(False)
        self.banner.clear_actions()
        self.notes.set("info")
        if course is None or self.path is None:
            self.h1.setText("Push to Canvas")
            self.banner.set("attention", "Choose a course first",
                            "Pick the course on Home, then come back to the quiz.")
            return
        self.h1.setText(f"{'Compare with' if self.compare else 'Push to'} {course.name}")
        self.sub.setText(str(self.path))
        if self.win.runner.running:
            self.banner.set("info", "Painter is busy", "Try again in a moment.")
            return
        self.banner.set("info", "Comparing with Canvas…", "Reading only; nothing is sent.")
        self._busy = "plan"
        self.win.runner.start(plan_push, self.session.task_canvas(), PushRequest(self.path,
                                                                           course.id))

    def _finished(self, value) -> None:
        busy, self._busy, self.pushing = self._busy, None, None
        if busy == "plan":
            self.show_plan(value)
        elif busy == "push":
            self.show_result(value)
            if self.win.current is not self:
                self._say_elsewhere(value)

    def _say_elsewhere(self, result) -> None:
        """The user went on to another screen while it was being pushed."""
        title = result.plan.doc.get("title") or "The quiz"
        text = self.banner.text.text() if result.ok else "; ".join(
            result.failed + result.unverified)
        self.win.messages.post(Message(
            "quiz-push", "ok" if result.ok else "error",
            f"Pushed {title}" if result.ok else f"Pushing {title} had problems", text,
            NEWS if result.ok else ERROR))

    def _failed(self, exc) -> None:
        busy, self._busy, self.pushing = self._busy, None, None
        if busy:
            self.again_btn.setEnabled(True)
            if self.win.current is not self:
                return                           # said in the message bar (error_hub.py)
            show_problem(self.banner, exc, self.win.open_settings)
            if busy == "push":
                self.banner.text.setText(self.banner.text.text() + " What was done before "
                                         "this is recorded: Check again shows what's left.")

    def _stopped(self, _result) -> None:
        busy, self._busy = self._busy, None
        if busy:
            self.again_btn.setEnabled(True)
            self.banner.set("info", "Stopped", "Nothing was sent. Check again when you're "
                            "ready.")

    # ---- the plan ----
    def show_plan(self, plan) -> None:
        self.plan = plan
        clear(self.rows)
        if plan.errors:
            self.banner.set("error", "Fix the draft first",
                            "<br>".join(f"✕ {e}" for e in plan.errors))
        elif self.taken is not None:
            self._say_taken()
        else:
            self.banner.set("info")
        self.notes.set("attention" if plan.notes else "info",
                       "Before you push" if plan.notes else "",
                       "<br>".join(plan.notes))
        sections = plan_sections(plan)
        for sec in sections:
            self.rows.addWidget(self._section(plan, sec))
        if plan.diff.quiz == UNCHANGED:
            self.rows.addWidget(label("The quiz's settings are the same in Canvas.", "muted"))
        also = also_lines(plan)
        if also:
            box = QFrame()
            box.setObjectName("pushsection")
            lay = QVBoxLayout(box)
            lay.setContentsMargins(16, 12, 16, 12)
            lay.addWidget(label("<b>Also</b>", "pushhead"))
            for line in also:
                lay.addWidget(label(line, "", wrap=True))
            self.rows.addWidget(box)
        if not sections and not also:
            self.rows.addWidget(label("Nothing differs from Canvas.", "muted"))
        self._refresh()

    def _section(self, plan, sec) -> QFrame:
        """One kind of change: a heading, what it means, then each question with
        what changed (and a tick where the choice is the user's)."""
        box = QFrame()
        box.setObjectName("pushsection")
        box.setProperty("kind", sec.key)
        lay = QVBoxLayout(box)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(6)
        n = len(sec.entries)
        lay.addWidget(label(f"<b>{sec.title}</b> · {n} item{'s' * (n != 1)}", "pushhead"))
        lay.addWidget(label(sec.explain, "muted", wrap=True))
        for e in sec.entries:
            lay.addWidget(self._entry(plan, sec, e))
            for line in e.lines:
                detail = label(line, "pushdetail", wrap=True)
                detail.setContentsMargins(26, 0, 0, 0)
                lay.addWidget(detail)
        return box

    def _entry(self, plan, sec, e) -> QWidget:
        """One question (or the settings, or the order), with a choice of versions
        when Canvas's differs."""
        if not e.choice and not e.accept:
            mark = {"painter": "~", "new": "+", "other": "·"}.get(sec.key, "~")
            return label(f"{mark} {e.label}", "muted" if sec.key == "other" else "")
        w = QWidget()
        col = QVBoxLayout(w)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(2)
        col.addWidget(label(f"<b>{html.escape(e.label)}</b>", wrap=True))
        group, picks = QButtonGroup(w), []
        options = [(LEAVE, "Leave for now")]
        options += [(TAKE, e.accept[0].upper() + e.accept[1:])] if e.accept else []
        options += [(SEND, e.choice[0].upper() + e.choice[1:])] if e.choice else []
        now = answer(plan, e)
        for value, text in options:
            rb = QRadioButton(plain(text))
            rb.setAccessibleName(f"{e.label}: {text}")
            rb.setProperty("answer", value)
            rb.setChecked(value == now)
            rb.toggled.connect(lambda on, v=value, x=e: on and (choose(plan, x, v),
                                                                self._refresh()))
            group.addButton(rb)
            picks.append(rb)
        col.addLayout(hbox(*picks, None, spacing=18))
        return w

    def _refresh(self) -> None:
        plan = self.plan
        n, m = plan.total, plan.accepting
        words = [f"<b>{n} change(s)</b> to make in Canvas."] if n else []
        words += [f"<b>{m} change(s)</b> from Canvas to bring into your draft."] if m else []
        self.summary.setText(" ".join(words) or (
            "Nothing to push: Canvas already has this draft." if plan.diff.same else
            "Nothing chosen: what changed in Canvas is left as it is."))
        free = not self.win.runner.running
        # One at a time: after an update the draft is compared again, then pushed.
        self.push_btn.setEnabled(bool(n) and not m and not plan.errors and free)
        self.push_btn.setToolTip("Update your draft first; then push the rest." if n and m
                                 else "")
        self.take_btn.setVisible(bool(m))
        self.take_btn.setEnabled(free)
        self.take_btn.setText(f"Update my draft ({m})")

    # ---- Canvas's version into the draft (on this computer only) ----
    def take(self) -> None:
        if self.plan is None or not self.plan.accepting or self.win.runner.running:
            return
        try:
            taken = accept_changes(self.plan)
        except (PainterError, OSError) as exc:
            show_problem(self.banner, exc, self.win.open_settings)
            return
        self._draft_changed()
        self.taken = taken
        self.check()                             # what's left to push, with the new draft

    def _say_taken(self) -> None:
        t = self.taken
        self.banner.set("ok", f"Your draft was updated: {len(t.done)} change"
                        f"{'s' * (len(t.done) != 1)} from Canvas",
                        "; ".join(t.done) + ". Nothing was sent to Canvas."
                        + "".join(f" {n}" for n in t.notes))
        self.banner.add_action(button("Undo", "link", self.undo_take))

    def undo_take(self) -> None:
        taken, self.taken = self.taken, None
        if taken is None:
            return
        try:
            undo(taken)
        except (PainterError, OSError) as exc:
            show_problem(self.banner, exc, self.win.open_settings)
            return
        self._draft_changed()
        self.check()

    def _draft_changed(self) -> None:
        """The editor opens the draft afresh: its own copy is out of date."""
        editor = self.win.views["quiz_editor"]
        if editor.path is not None and editor.path == self.path:
            editor.doc = None

    # ---- pushing ----
    def push(self) -> None:
        if self.plan is None or self.plan.errors or not self.plan.total or \
                self.win.runner.running or not self.confirm(self, self.plan):
            return
        self.push_btn.setEnabled(False)
        self.take_btn.setVisible(False)
        self.taken = None
        self.banner.clear_actions()
        self.again_btn.setEnabled(False)
        self.banner.set("info", "Pushing…", "Each change is recorded as it's made.")
        self._busy, self.pushing = "push", self.path
        self.win.runner.start(execute_push, self.session.task_canvas(), self.plan,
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
