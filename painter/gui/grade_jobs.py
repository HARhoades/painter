"""Grade posts that keep running while the user does something else.

Posting a file is one POST to Canvas, then a wait for Canvas's background
job to finish, then a read-back of every grade. The wait can take minutes.
None of it needs the window, so each post runs on its own TaskRunner with
its own Canvas client (Canvas.clone): the window's runner stays free for
downloads and checks, and the user can go anywhere.

What is safe while a post is pending:
  - downloads, grade-file making, quiz drafts: yes. They read files and
    submissions, not the grades being written, and use another client.
  - posting grades for a different assignment: yes. Canvas runs each
    update_grades job on its own.
  - checking or posting the same assignment: no. The check reads the grades
    and comments now on Canvas to decide what to send; until the pending job
    is confirmed it would see the old values and could send a comment
    twice, or race the job. GradePostJobs.conflicts() says which.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from painter.events import ItemDone, Stage, Waiting
from painter.gui.worker import TaskRunner
from painter.services.grade_recheck import (
    OpenPost, begin_post, recheck_log, recheck_post, settled,
)
from painter.services.grading import post_grade_plans, post_log_path, replan_failed
from painter.services.grading_records import record_posts
from painter.storage import pending_posts

KEEP_DONE = 5          # finished jobs kept, so "Show results" still works


def plan_keys(plans) -> dict[tuple[int, int], str]:
    """(course id, assignment id) -> assignment name, for every plan."""
    return {(p.course_id, p.assignment["id"]): p.assignment.get("name", "") for p in plans.plans}


@dataclass(eq=False)
class PostJob:
    """One confirmed post: its files, where it is, and how it ended."""
    number: int
    plans: object                       # GradePlanSet; None: an earlier run's post, from its log
    allow_dup: bool
    runner: TaskRunner
    canvas: object                      # this job's own Canvas client
    keys: dict = field(default_factory=dict)
    phase: str = "sending"              # sending | confirming | verifying | replanning
                                        # | rechecking | done | failed
    file: str = ""                      # the file being posted now
    canvas_state: str = ""              # Canvas's word for its job: queued, running, ...
    percent: float | None = None
    next_check: float | None = None     # monotonic time of the next poll
    checked: int = 0                    # students read back so far ...
    to_check: int = 0                   # ... of how many
    started: float = field(default_factory=time.monotonic)
    result: object = None               # PostResult once done
    error: BaseException | None = None
    seen: bool = False                  # the user has looked at the outcome
    records: list = field(default_factory=list)   # grading records kept (grading_records.Recorded)
    record_error: str = ""              # why keeping them failed, if it did
    marker: Path | None = None          # the note that it's not confirmed yet
    files: list[str] = field(default_factory=list)     # its grade files, when plans is None

    @property
    def pending(self) -> bool:
        return self.phase not in ("done", "failed")

    @property
    def names(self) -> str:
        return ", ".join(sorted({n for n in self.keys.values() if n})) or "these grades"

    def status(self) -> str:
        """One line for the window: where this post is right now."""
        if self.phase == "sending":
            return f"Sending {self.file or 'the grade file'} to Canvas…"
        if self.phase == "confirming":
            state = f" (Canvas says: {self.canvas_state}" + (
                f", {self.percent:.0f}%" if self.percent is not None else "") + ")" \
                if self.canvas_state else ""
            wait = ""
            if self.next_check is not None:
                left = max(0, round(self.next_check - time.monotonic()))
                wait = f" Next check in {left} s." if left else " Checking now."
            return f"Sent. Waiting for Canvas to confirm the update{state}.{wait}"
        if self.phase == "verifying":
            of = f" ({self.checked} of {self.to_check})" if self.to_check else ""
            return f"Canvas confirmed the job. Reading every grade back{of}…"
        if self.phase == "replanning":
            return "Checking the failed rows against Canvas…"
        if self.phase == "rechecking":
            return "Reading the grades from Canvas. Nothing is sent."
        return ""

    def elapsed(self) -> str:
        s = int(time.monotonic() - self.started)
        return f"{s // 60} min {s % 60:02d} s" if s >= 60 else f"{s} s"


class GradePostJobs(QObject):
    """Every grade post this window started. Signals carry the PostJob."""
    changed = Signal(object)            # status moved on
    done = Signal(object)               # a post finished: result or error set
    replanned = Signal(object, object)  # job, GradePlanSet (or an exception)
    recheck_failed = Signal(object, object)    # job, the exception; its result stands

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.jobs: list[PostJob] = []
        self._count = 0

    # ---- asking ----
    @property
    def running(self) -> bool:
        return any(j.runner.running for j in self.jobs)

    def pending(self) -> list[PostJob]:
        return [j for j in self.jobs if j.pending]

    def conflicts(self, plans) -> list[str]:
        """Names of assignments in `plans` that a pending post is still writing."""
        busy = {k for j in self.pending() for k in j.keys}
        return sorted({name for k, name in plan_keys(plans).items() if k in busy})

    def busy_keys(self) -> set:
        return {k for j in self.pending() for k in j.keys}

    # ---- doing ----
    def start(self, plans, allow_dup: bool) -> PostJob:
        if self.conflicts(plans):
            raise RuntimeError("an assignment in these files is still being posted")
        self._count += 1
        job = self._add(plans, allow_dup, plan_keys(plans))
        log_dir, started = Path(plans.plans[0].source.path).parent, datetime.now()
        session = self.win.session
        job.marker = begin_post(session.pending_dir, session.host(), plans,
                                post_log_path(log_dir, started), started)
        job.runner.start(post_grade_plans, job.canvas, plans, log_dir, started,
                         cancellable=False)
        self.changed.emit(job)
        return job

    def _add(self, plans, allow_dup: bool, keys: dict) -> PostJob:
        runner = TaskRunner(self)
        job = PostJob(self._count, plans, allow_dup, runner,
                      self.win.session.task_canvas(), keys)
        runner.event.connect(lambda e, j=job: self._event(j, e))
        runner.progress.connect(lambda d, t, _l, j=job: self._progress(j, d, t))
        runner.finished.connect(lambda v, j=job: self._finished(j, v))
        runner.cancelled.connect(lambda v, j=job: self._finished(j, v))
        runner.failed.connect(lambda e, j=job: self._failed(j, e))
        self.jobs.append(job)
        self._trim()
        return job

    def recheck(self, job: PostJob) -> bool:
        """Compare what wasn't confirmed with Canvas as it is now (reads only)."""
        if job.runner.running or job.pending or job.result is None:
            return False
        job.phase = "rechecking"
        self.changed.emit(job)
        job.runner.start(recheck_post, job.canvas, job.result)
        return True

    def reopen(self, post: OpenPost) -> PostJob:
        """A post an earlier run never saw confirmed: check it from its log."""
        self._count += 1
        name = ", ".join(post.names)
        job = self._add(None, False, {k: name for k in post.keys})
        job.marker, job.files, job.phase = post.marker, post.files, "rechecking"
        job.runner.start(recheck_log, job.canvas, post.log)
        self.changed.emit(job)
        return job

    def replan(self, job: PostJob, result) -> bool:
        """Re-check the failed rows of a finished job (reads only)."""
        if job.runner.running or job.pending:
            return False
        job.phase = "replanning"
        self.changed.emit(job)
        job.runner.start(replan_failed, job.canvas, job.plans, result, job.allow_dup)
        return True

    def wait_all(self, timeout: float) -> None:
        for j in self.jobs:
            j.runner.wait(timeout)

    # ---- runner signals ----
    def _event(self, job, e):
        if job.phase == "rechecking":
            return
        if isinstance(e, Stage):
            job.phase, job.file = "sending", e.name.removeprefix("Posting ")
            job.canvas_state, job.percent, job.next_check = "", None, None
        elif isinstance(e, Waiting) and "finish the job" in e.reason:
            job.phase = "confirming"
            job.canvas_state = e.reason.rsplit("(", 1)[-1].rstrip(")") if "(" in e.reason else ""
            job.percent = e.percent
            job.next_check = time.monotonic() + (e.seconds or 0)
        elif isinstance(e, ItemDone):
            job.phase = "verifying"
        else:
            return
        self.changed.emit(job)

    def _progress(self, job, done, total):
        if job.phase in ("replanning", "rechecking"):
            return
        job.phase = "verifying"          # read-back has started
        job.checked, job.to_check = done, total
        self.changed.emit(job)

    def _finished(self, job, value):
        if job.phase == "replanning":
            job.phase = "done"
            self.replanned.emit(job, value)
            return
        if value is None:                    # a recheck that was stopped
            job.phase = "done"
            self.done.emit(job)
            return
        job.phase, job.result, job.seen, job.error = "done", value, False, None
        if settled(value):
            pending_posts.remove(job.marker)
            job.marker = None
        self._keep_records(job)
        self.done.emit(job)

    def _failed(self, job, exc):
        if job.phase == "replanning":
            job.phase = "done"
            self.replanned.emit(job, exc)
            return
        if job.phase == "rechecking" and job.result is not None:
            job.phase = "done"               # the earlier result still stands
            self.recheck_failed.emit(job, exc)
            return
        job.phase, job.error, job.seen = "failed", exc, False
        self.done.emit(job)

    def _keep_records(self, job) -> None:
        """A grading record for each file graded with a rubric and posted cleanly.
        Never stops the result from showing."""
        if job.result is None or job.plans is None:
            return
        try:
            job.records = record_posts(self.win.session.grades_root, job.plans, job.result,
                                       datetime.now())
        except Exception as exc:             # noqa: BLE001 - shown, never fatal
            job.record_error = str(exc)

    def _trim(self):
        finished = [j for j in self.jobs if not j.pending]
        for j in finished[:-KEEP_DONE]:
            self.jobs.remove(j)
