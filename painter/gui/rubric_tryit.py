"""Try it, in the rubric editor (rubric authoring R3): grade a pretend student with the
rubric as it is now, saved or not, and keep what was tried as test cases.

Built from the Grade screen's own panes and rules (gui/grade_panes.py,
grading_actions.Editor on a scratch session), so what it shows is what grading
does. Nothing here is ever written: test cases go through the editor's document,
so Save and Undo cover them.
"""
from __future__ import annotations

import json

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import QInputDialog, QLineEdit, QVBoxLayout, QWidget

from painter.gui.grade_panes import CodeRows, ScoreView
from painter.gui.grade_widgets import AdjustmentsBox
from painter.gui.widgets import Banner, Card, Pill, button, clear, hbox, label
from painter.rubric import fmt_grade
from painter.rubric.cases import BROKEN, CHANGED, PASSED, run_cases
from painter.rubric.load import rubric_to_data
from painter.services.grading_session import comment_for, result_for
from painter.services.rubric_tryit import STUDENT, carry_over, scratch_session
from painter.services.grading_actions import Editor

WAIT_MS = 150                 # after an edit, before trying it
CODES_HEIGHT = 300


def ask_name(parent, suggested: str) -> str | None:
    text, ok = QInputDialog.getText(
        parent, "Save as a test case",
        "Name this case, e.g. “Missing one item”. It keeps what is ticked and what it "
        "scores now; every save checks it still scores the same.", text=suggested)
    return text.strip() if ok else None


class TryIt(QWidget):
    scored = Signal(str)                      # "66.75 / 75", for the tab ("" if it can't)
    save_case = Signal(str, dict, list)       # name, selections, adjustments
    accept_case = Signal(str)
    delete_case = Signal(str)

    def __init__(self):
        super().__init__()
        self.ask_name = ask_name              # replaced in tests
        self.rubric, self.ready = None, False
        self.s = None
        self.sel: dict = {}
        self.adjustments: list[dict] = []
        self._built = None                    # what the rows were built from
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(WAIT_MS)
        self.timer.timeout.connect(self.refresh)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        self.blocked = Banner()
        lay.addWidget(self.blocked)
        self.student = Card("secondary", padding=14)
        lay.addWidget(self.student)
        body = self.student.body
        self.clear_btn = button("Clear", "link", self.clear, "Take everything off")
        body.addLayout(hbox(label("Pretend student", "h2"), None, self.clear_btn))
        self.quick = QLineEdit()
        self.quick.setPlaceholderText("Type codes, e.g. A4x2 B5 -F6")
        self.quick.setAccessibleName("Codes to try")
        self.quick.returnPressed.connect(self._quick)
        body.addWidget(self.quick)
        self.said = Banner()
        body.addWidget(self.said)
        self.codes = CodeRows()
        self.codes.area.setMinimumHeight(CODES_HEIGHT)
        self.codes.toggled.connect(lambda c, on: self._do(lambda ed: ed.set_on(c, on)))
        self.codes.counted.connect(lambda c, n: self._do(lambda ed: ed.set_count(c, max(0, n))))
        self.codes.entered.connect(lambda c, p, n: self._do(
            lambda ed: ed.set_instructor(c, p, n)))
        body.addWidget(self.codes)
        self.score = ScoreView()
        body.addWidget(self.score)
        self.adjust = AdjustmentsBox()
        self.adjust.changed.connect(self._show)
        body.addWidget(self.adjust)
        lay.addWidget(self._cases_card())
        lay.addStretch(1)

    def _cases_card(self) -> Card:
        card = Card("secondary", padding=14)
        self.save_btn = button("Save as case…", "secondary", self._save_case,
                               "Keep this pretend student as a test case")
        card.body.addLayout(hbox(label("Test cases", "h2"), None, self.save_btn))
        self.cases_note = label("", "muted", wrap=True)
        card.body.addWidget(self.cases_note)
        self.cases = QVBoxLayout()
        self.cases.setSpacing(6)
        card.body.addLayout(self.cases)
        return card

    # ---- the rubric, as it is being edited ----
    def reset(self) -> None:
        """Another rubric was opened: a fresh pretend student."""
        self.sel, self.adjustments, self._built, self.s = {}, [], None, None
        self.said.set("info")
        self.quick.clear()

    def set_rubric(self, rubric, ready: bool) -> None:
        """After every edit. The rows follow a moment later, so typing stays quick."""
        self.rubric, self.ready = rubric, ready and rubric is not None
        self.timer.start()

    def refresh(self) -> None:
        self.timer.stop()
        if not self.ready:
            self.blocked.set("error", "Fix the problems first",
                             "The rubric can't score anyone until nothing stops grading "
                             "(see Problems below). What's ticked here is kept.")
            self.student.setEnabled(False)
            self.save_btn.setEnabled(False)
            self._show_cases()
            self.scored.emit("")
            return
        self.blocked.set("info")
        self.student.setEnabled(True)
        self.save_btn.setEnabled(True)
        self.s = scratch_session(self.rubric)
        self.sel, dropped = carry_over(self.s, self.sel)
        self.s.state(STUDENT).adjustments = self.adjustments
        if dropped:
            self.said.set("attention", "Taken off the pretend student", "\n".join(dropped))
        self._show()
        self._show_cases()

    def showEvent(self, ev):                       # noqa: N802 - Qt name
        super().showEvent(ev)
        if self.rubric is not None:
            self.refresh()

    # ---- showing ----
    def _rows_need(self) -> str:
        """What the rows are made from; unchanged: they only show new scores."""
        data = {k: v for k, v in rubric_to_data(self.rubric).items() if k != "tests"}
        return json.dumps(data, sort_keys=True)

    def _show(self) -> None:
        if self.s is None or not self.ready:
            return
        res = result_for(self.s, STUDENT)
        self.scored.emit(f"{fmt_grade(res.total_c)} / {fmt_grade(res.max_c)}")
        if not self.isVisible():
            return                                 # built when the tab is opened
        need = self._rows_need()
        if need != self._built:
            top = self.codes.area.verticalScrollBar().value()
            self.codes.build(self.s)
            self._built = need
            QTimer.singleShot(0, lambda: self.codes.area.verticalScrollBar().setValue(top))
        if self.adjust.items is not self.adjustments:
            self.adjust.show_items("the pretend student", self.adjustments)
        self.codes.show_result(Editor(self.s, STUDENT), res, "the pretend student")
        self.score.show_result(res, comment_for(self.s, STUDENT, res), list(res.warnings),
                               bool(res.warnings), "Would have to be fixed before marking done")

    def _say(self, messages) -> None:
        self.said.set("attention" if any(m.bad for m in messages) else "info", "",
                      " · ".join(m.text for m in messages))

    # ---- changing the pretend student ----
    def _do(self, change) -> None:
        if self.s is None or not self.ready:
            return
        ed = Editor(self.s, STUDENT)
        change(ed)
        self._say(ed.messages)
        self._changed()

    def _changed(self) -> None:
        self.sel = dict(self.s.state(STUDENT).sel)
        self._show()

    def _quick(self) -> None:
        if self.s is None or not self.ready:
            return
        r = Editor(self.s, STUDENT).quick_entry(self.quick.text())
        self.quick.clear()
        parts = [m.text for m in r.messages]
        if r.unknown:
            parts.append(f"Not a code in this rubric: {', '.join(r.unknown)}")
        self.said.set("attention" if r.unknown or any(m.bad for m in r.messages) else "info",
                      "", " · ".join(parts))
        self._changed()
        row = self.codes.rows.get(r.focus) if r.focus else None
        if row is not None and row.fields is not None:
            row.p_edit.setFocus()

    def clear(self) -> None:
        self.load({}, [])
        self.said.set("info")

    def load(self, sel: dict, adjustments: list) -> None:
        """Tick what a case holds (or nothing)."""
        self.sel = json.loads(json.dumps(sel))
        self.adjustments = [{**a, "points": str(a.get("points") or "")} for a in adjustments]
        self.refresh()

    # ---- test cases ----
    def _show_cases(self) -> None:
        if not self.isVisible():
            return                                 # checked when the tab is opened
        clear(self.cases)
        tests = self.rubric.tests if self.rubric is not None else []
        results = run_cases(self.rubric, ready=self.ready) if tests else []
        moved = sum(1 for r in results if r.state == CHANGED)
        self.cases_note.setText(
            "None yet. Tick a typical paper above and save it: Painter then tells you when an "
            "edit changes what it scores." if not tests else
            f"{moved} score differently now. Accept a new score if you meant the change."
            if moved else "Checked with every edit. Click one to load it above.")
        for case, res in zip(tests, results):
            self.cases.addWidget(self._case_row(case, res))

    def _case_row(self, case, res) -> QWidget:
        w = QWidget()
        col = QVBoxLayout(w)
        col.setContentsMargins(0, 2, 0, 2)
        col.setSpacing(2)
        total = "" if res.expected_c is None else fmt_grade(res.expected_c)
        kind, text = {PASSED: ("ok", total), CHANGED: ("check", "Changed"),
                      BROKEN: ("check", "Broken")}.get(res.state, ("cached", "Not checked"))
        name = case.name or "(no name)"
        # Names wrap rather than widen the pane; the buttons keep to their own row.
        col.addLayout(hbox(label(name, wrap=True), None, Pill(kind, text)))
        if res.reason:
            col.addWidget(label(res.reason, "muted", wrap=True))
        load = button("Load", "link", lambda: self.load(case.sel, case.adjustments))
        load.setAccessibleName(f"Load {name}")
        load.setEnabled(self.ready)
        accept = button("Accept", "link", lambda: self.accept_case.emit(case.name),
                        "Take what it scores now as right")
        accept.setAccessibleName(f"Accept {name}")
        accept.setVisible(res.state == CHANGED)
        delete = button("Delete", "link", lambda: self.delete_case.emit(case.name))
        delete.setAccessibleName(f"Delete {name}")
        col.addLayout(hbox(load, accept, delete, None, spacing=12))
        w.setProperty("state", res.state)
        return w

    def _save_case(self) -> None:
        if not self.ready:
            return
        name = self.ask_name(self, "")
        if name:
            self.save_case.emit(name, dict(self.sel), [dict(a) for a in self.adjustments])
