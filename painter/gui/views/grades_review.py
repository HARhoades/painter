"""Screen 7: review every planned change, one card per grade file; then confirm."""
from __future__ import annotations

from PySide6.QtWidgets import QDialog, QGridLayout, QVBoxLayout, QWidget

from painter.gui.grade_text import (
    comment_text, manual_posting, other_notes, plan_meta, sent_grade, summary, warnings,
)
from painter.gui.views import View
from painter.gui.widgets import (
    Banner, Card, StepBar, badge, button, clear, heading, hbox, label,
)

SHOWN = 6           # rows per card before "+ N more"


class PlanCard(Card):
    def __init__(self, plan):
        super().__init__("secondary")
        items = plan.items
        w = sum(len(it.warnings) for it in plan.to_send)
        head = QWidget()
        head.setLayout(hbox(
            label(f"<b style='font-size:16px'>{plan.source.path.name}</b><br>"
                  f"<span style='color:#5E574C'>{plan_meta(plan)}</span>", wrap=True),
            badge(f"{len(plan.to_send)} update{'s' * (len(plan.to_send) != 1)}", "count"),
            badge(f"⚠ {w} warning{'s' * (w != 1)}", "warn") if w else badge("✓ No warnings", "plain")))
        self.body.addWidget(head)
        if manual_posting(plan):
            self.body.addWidget(Banner("attention", "", "Grades are posted manually for this "
                                       "assignment: students won't see these until you post "
                                       "them in Canvas."))
        for n in other_notes(plan):
            self.body.addWidget(label(f"ⓘ {n}", "muted", wrap=True))
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(18)
        self.grid.setVerticalSpacing(6)
        for c, t in enumerate(("Student", "Grade", "Comment")):
            self.grid.addWidget(label(t, "muted"), 0, c)
        self.grid.setColumnStretch(2, 1)
        self.body.addLayout(self.grid)
        self.rows = [self._row(it) for it in items]
        for i, widgets in enumerate(self.rows):
            for c, wdg in enumerate(widgets):
                self.grid.addWidget(wdg, i + 1, c)
                wdg.setVisible(i < SHOWN)
        self.more = button(f"+ {len(items) - SHOWN} more rows", "link", self._show_all)
        self.more.setVisible(len(items) > SHOWN)
        self.body.addLayout(hbox(self.more, None))

    @staticmethod
    def _row(it):
        warn = "".join(f"<br><b>⚠ {w}</b>" for w in it.warnings)
        who = label(f"{it.student} ({it.user_id}){warn}", wrap=True)
        if it.fields:
            before = it.grade_before or "–"
            g = sent_grade(it) or "—"
            grade = label(f"<span style='color:#5E574C'>{before}</span> → <b>{g}</b>")
        else:
            grade = label("nothing to send", "muted")
        c = comment_text(it)
        comment = label(c, "muted" if c.startswith("Already on Canvas") else "", wrap=True)
        return who, grade, comment

    def _show_all(self):
        for widgets in self.rows:
            for w in widgets:
                w.setVisible(True)
        self.more.setVisible(False)


class ConfirmDialog(QDialog):
    """Screen 8: the last look before anything is sent."""

    def __init__(self, parent, plans):
        super().__init__(parent)
        self.setWindowTitle("Post to Canvas?")
        self.setModal(True)
        s = summary(plans)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 24, 28, 22)
        lay.setSpacing(12)
        lay.addWidget(label(f"Post {s['updates']} update{'s' * (s['updates'] != 1)} to Canvas?", "h1"))
        lay.addWidget(label(", ".join(s["assignments"]) + (
            f" · section{'s' * (len(s['sections']) != 1)} {', '.join(s['sections'])}"
            if s["sections"] else ""), "muted", wrap=True))
        lines = [f"✓  {s['grades']} grade{'s' * (s['grades'] != 1)}"
                 + (f" ({s['excused']} excused)" if s["excused"] else "")
                 + f", {s['comments']} comment{'s' * (s['comments'] != 1)}"]
        for who, before, after in s["changes"]:
            lines.append(f"<b>⚠  {who}: existing grade will change ({before} → {after})</b>")
        if s["manual"]:
            lines.append("ⓘ  Students won't see these until you post grades in Canvas "
                         "(manual posting is on)")
        for ln in lines:
            lay.addWidget(label(ln, wrap=True))
        lay.addWidget(label("One request per file. Afterwards Painter reads every grade back "
                            "from Canvas and shows anything that didn't take. A log is saved "
                            "next to the grade files. Once a file is being posted it can't be "
                            "stopped halfway.", "muted", wrap=True))
        self.ok = button(f"Post {s['updates']} update{'s' * (s['updates'] != 1)}", "primary", self.accept)
        cancel = button("Cancel", "", self.reject)
        lay.addLayout(hbox(None, cancel, self.ok))
        self.ok.setDefault(True)
        self.resize(600, self.sizeHint().height())


def confirm(parent, plans) -> bool:
    return ConfirmDialog(parent, plans).exec() == QDialog.Accepted


class GradesReviewView(View):
    name = "grades_review"
    section = "grades"
    title = "Review before posting"

    def __init__(self, win):
        super().__init__(win)
        self.page.addWidget(heading("Review before posting",
                                    "Checked against Canvas just now. Nothing has been sent.")[0])
        steps = StepBar()
        steps.set(3)
        self.page.addWidget(steps)
        self.errors = Banner()
        self.page.addWidget(self.errors)
        self.cards = QVBoxLayout()
        self.cards.setSpacing(16)
        self.page.addLayout(self.cards)
        foot = Card("primary")
        foot.setObjectName("summary")
        self.foot_text = label("", wrap=True)
        self.post_btn = button("Post…", "primary", self.post)
        self.blocked = label("", "muted", wrap=True)
        foot.body.addLayout(hbox(self.foot_text,
                                 button("Back", "", lambda: self.win.go("grades_preview")),
                                 self.post_btn))
        foot.body.addWidget(self.blocked)
        self.page.addWidget(foot)
        self.page.addStretch(1)
        self.confirm = confirm             # replaced in tests
        self.plans = None
        self.stale: list[str] = []         # checked while a post of these was pending
        win.grade_jobs.done.connect(lambda _job: self._gate())

    def enter(self, plans=None, allow_dup=False, **kw):
        if plans is None:
            return
        self.plans, self.allow_dup = plans, allow_dup
        clear(self.cards)
        if plans.errors:
            self.errors.set("error", f"{len(plans.errors)} error{'s' * (len(plans.errors) != 1)} "
                            "to fix: nothing can be posted until they're gone",
                            "\n".join(plans.errors))
        else:
            self.errors.set("info")
        for plan in plans.plans:
            self.cards.addWidget(PlanCard(plan))
        n, w = plans.total, warnings(plans)
        files = len(plans.plans)
        self.foot_text.setText(f"<b>{n} update{'s' * (n != 1)}</b> in {files} file"
                               f"{'s' * (files != 1)}" + (f" · <b>⚠ {w} warning"
                               f"{'s' * (w != 1)}</b> to look at" if w else ""))
        self.post_btn.setText(f"Post {n} update{'s' * (n != 1)}…")
        # Planned while Canvas was still applying an earlier post of the same
        # assignment: the grades and comments it compared against may be the
        # old ones, so it must be checked again once Canvas confirms.
        self.stale = self.win.grade_jobs.conflicts(plans)
        self._gate()

    def _waiting_on(self) -> list[str]:
        return self.win.grade_jobs.conflicts(self.plans) if self.plans else []

    def _gate(self):
        """Show Post, or say why not: errors, nothing to send, or a post of the
        same assignment that Canvas hasn't confirmed yet."""
        plans = self.plans
        if plans is None:
            return
        n = plans.total
        waiting = self._waiting_on()
        if plans.errors:
            why = "Fix the errors above, then go back and check again."
        elif not n:
            why = "Nothing to post: every grade and comment is already on Canvas."
        elif waiting:
            why = (f"<b>Canvas is still confirming an earlier post of {', '.join(waiting)}.</b> "
                   "Wait for it to be confirmed (Painter says so at the top of the window), "
                   "then go Back and check again, so nothing is sent twice.")
        elif self.stale:
            why = (f"<b>Canvas has confirmed the earlier post of {', '.join(self.stale)}.</b> "
                   "This review was checked before that, so go Back and check again to "
                   "compare against what's on Canvas now.")
        else:
            why = ""
        self.post_btn.setVisible(not why)
        self.blocked.setText(why)
        self.blocked.setVisible(bool(why))

    def post(self):
        if self.plans.errors or not self.plans.total or self.stale or self._waiting_on():
            self._gate()
            return
        if self.confirm(self, self.plans):
            self.win.go("grades_result", plans=self.plans, allow_dup=self.allow_dup)
