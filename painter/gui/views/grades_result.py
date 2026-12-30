"""Screen 9: posting, then what Canvas shows afterwards; post failed rows again.

The post itself runs in the background (painter.gui.grade_jobs): this screen
follows one job, and the user may leave it while Canvas confirms."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QGridLayout, QProgressBar

from painter.gui.views import View
from painter.gui.finished_chats import FinishedChats
from painter.services.grade_check import UNCHECKED
from painter.gui.widgets import (
    Banner, Card, StepBar, button, clear, heading, hbox, label, pill_cell, show_problem,
)


def sent(row: dict) -> bool:
    return bool(row.get("grade_sent") or row.get("comment_sent"))


def sent_text(row: dict) -> str:
    return row.get("grade_sent") or ("comment" if row.get("comment_sent") else "")


class GradesResultView(View):
    name = "grades_result"
    section = "grades"
    title = "Posted and verified"

    def __init__(self, win):
        super().__init__(win)
        head, self.h1, self.sub = heading("Posting…", " ")
        self.page.addWidget(head)
        steps = StepBar()
        steps.set(4)
        self.page.addWidget(steps)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.page.addWidget(self.bar)
        self.banner = Banner()
        self.page.addWidget(self.banner)
        self.records = Banner()             # grading records kept, and the delete offer
        self.page.addWidget(self.records)
        self.chats = FinishedChats(win)     # conversations about grades that are confirmed
        self.page.addWidget(self.chats)
        self.again_all = button("↻  Post again", "primary", lambda: self.post_again(None))
        card = Card()
        card.body.addLayout(hbox(label("Verification", "h2"), None, label("Problems first", "muted")))
        self.status = label("", wrap=True)             # where the pending post is
        self.status.setAccessibleName("Posting status")
        card.body.addWidget(self.status)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(14)
        self.grid.setVerticalSpacing(6)
        card.body.addLayout(self.grid)
        self.page.addWidget(card)
        self.log_text = label("", "muted", wrap=True)
        self.open_log = button("Open log", "", self._open_log)
        self.page.addLayout(hbox(self.log_text, self.open_log,
                                 button("Post more files", "secondary",
                                        lambda: self.win.go("grades_pick"))))
        self.page.addStretch(1)
        self.job = None                     # the PostJob this screen shows
        self.result = None
        jobs = win.grade_jobs
        jobs.changed.connect(self._changed)
        jobs.done.connect(self._done)
        jobs.replanned.connect(self._replanned)
        jobs.recheck_failed.connect(self._recheck_failed)
        self.clock = QTimer(self)           # "next check in 8 s", "1 min 12 s"
        self.clock.setInterval(1000)
        self.clock.timeout.connect(self._tick)
        from painter.gui.views.grades_review import confirm
        self.confirm = confirm

    @property
    def runner(self):
        """The runner of the job shown (tests wait on its signals)."""
        return self.job.runner if self.job else None

    @property
    def _phase(self):
        """What the shown job is doing, or None once it has stopped."""
        return self.job.phase if self.job and self.job.runner.running else None

    # ---- showing a job ----
    def enter(self, plans=None, allow_dup=False, job=None, **kw):
        if plans is not None:
            self._post(plans, allow_dup)
        elif job is not None:
            self.show_job(job)
        elif self.job is None and self.win.grade_jobs.jobs:
            self.show_job(self.win.grade_jobs.jobs[-1])

    def _post(self, plans, allow_dup):
        self.show_job(self.win.grade_jobs.start(plans, allow_dup))

    def show_job(self, job):
        self.job = job
        if job.phase == "done" and job.result is not None:
            self.result = job.result
            self.show_result(job.result)
        elif job.phase == "failed":
            self._show_failed(job.error)
        else:
            self._show_pending()

    def _show_pending(self):
        job = self.job
        self.chats.hide()
        self.result = None
        checking = job.phase == "rechecking"
        self.h1.setText("Checking what Canvas shows" if checking else "Posting…")
        if checking:
            self._show_checking(job)
            return
        self.sub.setText(f"{job.names}. Each file is posted in one request, then read back "
                         "from Canvas.")
        self.banner.clear_actions()
        self.banner.set("info", "You can leave this page",
                        "Canvas finishes the update on its own. Downloads, grade files and "
                        "posting other assignments can go ahead meanwhile; Painter tells you "
                        "when Canvas confirms. Wait for that before posting "
                        f"{job.names} again.")
        clear(self.grid)
        self.bar.setVisible(True)
        self.bar.setRange(0, 0)
        self.log_text.setText("")
        self.open_log.setVisible(False)
        self.status.setVisible(True)
        self._tick()
        self.clock.start()

    def _show_checking(self, job):
        self.sub.setText(f"{job.names}. Reading the grades that weren't confirmed; nothing "
                         "is sent.")
        self.banner.clear_actions()
        self.banner.set("info")
        clear(self.grid)
        self.bar.setVisible(True)
        self.bar.setRange(0, 0)
        self._tick()

    def _tick(self):
        job = self.job
        if job is None or not job.pending or job.phase in ("replanning", "rechecking"):
            self.clock.stop()
            if job is None or job.phase not in ("replanning", "rechecking"):
                self.status.setVisible(False)
            return
        self.status.setText(f"<b>{job.status()}</b><br><span style='color:#5E574C'>"
                            f"Started {job.elapsed()} ago.</span>")

    def _changed(self, job):
        if job is not self.job:
            return
        if job.phase in ("sending", "confirming"):
            self.bar.setRange(0, 0)
        if job.phase == "sending":
            self.h1.setText("Posting…")
        elif job.phase == "confirming":
            self.h1.setText("Waiting for Canvas to confirm")
        elif job.phase == "verifying":
            self.h1.setText("Checking what Canvas shows")
            if job.to_check:
                self.bar.setRange(0, job.to_check)
                self.bar.setValue(job.checked)
        self._tick()

    def _done(self, job):
        if job is not self.job:
            return
        if self.win.current is self:
            job.seen = True
        self.show_job(job)

    def _show_failed(self, exc):
        self.clock.stop()
        self.status.setVisible(False)
        self.bar.setVisible(False)
        self.h1.setText("Posting didn't finish")
        self.sub.setText("Anything posted before the problem is in the log next to the "
                         "grade files.")
        show_problem(self.banner, exc, self.win.open_settings)

    # ---- the result ----
    def show_result(self, res):
        self.clock.stop()
        self.status.setVisible(False)
        self.bar.setVisible(False)
        rows = [r for r in res.rows if sent(r)]
        bad = [r for r in rows if r.get("problems")]
        unknown = [r for r in bad if r["problems"].startswith(UNCHECKED)]
        ok, wrong = len(rows) - len(bad), len(bad) - len(unknown)
        self.h1.setText(f"{ok} of {len(rows)} update{'s' * (len(rows) != 1)} "
                        f"{'is' if len(rows) == 1 else 'are'} on Canvas")
        self.sub.setText("Read back from Canvas after posting." +
                         (f" {wrong} didn't take." if wrong else "") +
                         (f" {len(unknown)} couldn't be checked." if unknown else ""))
        self.banner.clear_actions()
        if bad:
            what = [f"{wrong} update{'s' * (wrong != 1)} failed"] if wrong else []
            what += [f"{len(unknown)} couldn't be checked"] if unknown else []
            self.banner.set("error" if wrong else "attention", ", ".join(what),
                            "Fix the cause in Canvas if needed (for example, enrol the "
                            "student), then post only the failed rows again. Verified rows "
                            "are not re-sent." + (" Rows that couldn't be checked are "
                            "compared with Canvas first." if unknown else ""))
            self.check_btn = button("Check again", "secondary", self.check_again,
                                    "Read these grades from Canvas again; nothing is sent")
            self.banner.add_action(self.check_btn)
            self.again_all = button(f"↻  Post {len(bad)} failed update{'s' * (len(bad) != 1)} "
                                    "again", "secondary" if unknown else "primary",
                                    lambda: self.post_again(None))
            self.banner.add_action(self.again_all)
        else:
            self.banner.set("ok", "Every update is on Canvas")
        clear(self.grid)
        for c, t in enumerate(("Student", "Sent", "Canvas now", "Result", "")):
            self.grid.addWidget(label(t, "muted"), 0, c)
        for i, r in enumerate(bad + [r for r in rows if not r.get("problems")], start=1):
            self.grid.addWidget(label(f"{r['student']} ({r['user_id']})"), i, 0)
            self.grid.addWidget(label(sent_text(r)), i, 1)
            now = str(r.get("canvas_grade_after") or "–")
            self.grid.addWidget(label(f"{now}\n{r['note']}" if r.get("note") else now,
                                      wrap=bool(r.get("note"))), i, 2)
            if r.get("problems"):
                self.grid.addWidget(pill_cell("check" if r in unknown else "bad",
                                              r["problems"][:70]), i, 3)
                again = button("↻ Post again", "secondary",
                               lambda _=False, row=r: self.post_again(row))
                again.setAccessibleName(f"Post again for {r['student']}")
                self.grid.addWidget(again, i, 4)
            else:
                self.grid.addWidget(pill_cell("check", "On Canvas, with points off")
                                    if r.get("note") else pill_cell("ok", "Verified"), i, 3)
        self.grid.setColumnStretch(3, 1)
        if res.log_path:
            self.log_text.setText(f"Log: {res.log_path}")
            self.open_log.setVisible(True)
        self._show_records()
        self.chats.show_for(self.job, res)

    # ---- grading records (Grade student submissions) ----
    def _show_records(self):
        job = self.job
        self.records.clear_actions()
        if job is None or not (job.records or job.record_error):
            self.records.set("info")
            return
        if job.record_error:
            self.records.set("error", "The grading record couldn't be kept",
                             job.record_error)
            return
        kept = [r for r in job.records if r.session.path.exists()]
        names = ", ".join(r.session.grade_file.name for r in job.records)
        if not kept:
            self.records.set("info", "Grading record kept",
                             f"For {names}. The working session was deleted.")
            return
        self.records.set("ok", "Grading record kept",
                         f"What was posted for {names} is recorded, so its grading can be "
                         "rebuilt. Delete the working session? Nothing posted is lost.")
        self.records.add_action(button("Delete the working session", "link",
                                       self.delete_sessions))

    def delete_sessions(self):
        from painter.services.grading_session import delete_session
        for r in self.job.records:
            delete_session(r.session)
        self._show_records()

    def _open_log(self):
        if self.result and self.result.log_path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.result.log_path)))

    # ---- check again: reads only ----
    def check_again(self):
        if self.job is not None and self.win.grade_jobs.recheck(self.job):
            self.banner.clear_actions()
            self.banner.set("info", "Checking again…", "Reading the grades from Canvas. "
                            "Nothing is sent.")

    def _recheck_failed(self, job, exc):
        if job is self.job:
            self.show_result(job.result)
            show_problem(self.banner, exc, self.win.open_settings)
            self.banner.add_action(button("Check again", "secondary", self.check_again))

    # ---- post again ----
    def post_again(self, row: dict | None):
        if self.job is None or self.result is None or self.job.runner.running:
            return
        if self.job.plans is None:              # from an earlier run's log: start from its files
            self.win.go("grades_pick")
            self.win.views["grades_pick"].add([f for f in self.job.files if Path(f).is_file()])
            return
        res = self.result
        if row is not None:      # just this student: the others count as fine
            res = replace(res, rows=[r if r is row else {**r, "problems": ""} for r in res.rows])
        self.banner.clear_actions()
        self.banner.set("info", "Checking the failed rows against Canvas…", "Reading only.")
        self.win.grade_jobs.replan(self.job, res)

    def _replanned(self, job, plans):
        if job is not self.job:
            return
        if isinstance(plans, BaseException):
            show_problem(self.banner, plans, self.win.open_settings)
            return
        if plans.errors:
            self.banner.set("error", "These rows can't be posted again yet",
                            "\n".join(plans.errors))
            return
        if not plans.total:
            self.banner.set("ok", "Nothing left to send",
                            "Canvas already has everything that failed.")
            return
        if self.confirm(self, plans):
            self._post(plans, job.allow_dup)
        else:
            self.show_result(self.result)
