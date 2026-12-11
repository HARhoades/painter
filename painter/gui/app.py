"""The main window: top bar, task sidebar, one screen at a time."""
from __future__ import annotations

import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QMainWindow, QMessageBox, QStackedWidget, QVBoxLayout, QWidget,
)

from painter.gui.grade_jobs import GradePostJobs
from painter.gui.session import Session
from painter.gui.style import build_qss, load_fonts
from painter.gui.widgets import Banner, Logo, button, hbox, label
from painter.gui.worker import TaskRunner

LATER = ["Roster CSV", "Organize by section", "Quiz export", "Quiz uploads"]
TASKS = (("download", "Download submissions", "download_setup", "Downloading…"),
         ("gradefiles", "Make grade files", "grade_files_make", "Making grade files…"),
         ("grading", "Grade with a rubric", "grade_setup", "Grading…"),
         ("grades", "Post grades", "grades_pick", "Working on grades…"),
         ("quizzes", "Quiz drafts", "quizzes_library", "Working on quizzes…"))


class MainWindow(QMainWindow):
    """Owns the session, the one task runner, and navigation between views."""

    def __init__(self, session: Session | None = None):
        super().__init__()
        self.session = session or Session()
        self.runner = TaskRunner(self)          # downloads, checks, posting: one at a time
        self.runner.busy.connect(self._busy)
        # Grade posts run beside it, each on its own runner and Canvas client,
        # so Canvas confirming a post never holds the window (grade_jobs.py).
        self.grade_jobs = GradePostJobs(self)
        self.grade_jobs.changed.connect(self._grade_job_changed)
        self.grade_jobs.done.connect(self._grade_job_done)
        self._close_when_done = False
        self.setWindowTitle("Painter")
        self.resize(1240, 860)

        root = QWidget()
        root.setObjectName("page")
        col = QVBoxLayout(root)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        col.addWidget(self._topbar())
        col.addWidget(self._notice_bar())
        body = QWidget()
        body.setLayout(hbox(self._sidebar(), spacing=0))
        self.stack = QStackedWidget()
        body.layout().addWidget(self.stack, 1)
        col.addWidget(body, 1)
        self.setCentralWidget(root)

        self.views = {}
        from painter.gui.views import all_views
        for cls in all_views():
            v = cls(self)
            self.views[v.name] = v
            self.stack.addWidget(v)
        self.session.course_changed.connect(self._course_label)
        self.session.connected.connect(lambda _: self._course_label(self.session.course))
        self._course_label(None)
        self.current = None
        self.go("connect", auto=True)

    # ---- chrome ----
    def _topbar(self) -> QWidget:
        bar = QWidget()
        bar.setObjectName("topbar")
        bar.setFixedHeight(56)
        brand = label("Painter", "brand")
        self.course_btn = button("", "", lambda: self.go("home"), "Change course")
        self.host = label("", "muted")
        self.settings_btn = button("⚙  Settings", "", self.open_settings, "Open settings")
        self.settings_btn.setObjectName("settings")
        self.settings_btn.setCheckable(True)
        self.settings_btn.setAccessibleName("Settings")
        bar.setLayout(hbox(Logo(), brand, self.course_btn, None, self.host, self.settings_btn,
                           spacing=14, margins=(20, 0, 20, 0)))
        return bar

    def _notice_bar(self) -> QWidget:
        """A banner under the top bar for news from a background grade post,
        on whatever screen is showing. The user closes it with ✕."""
        wrap = QWidget()
        wrap.setLayout(hbox(margins=(20, 10, 20, 0)))
        self.notice = Banner()
        self.notice.setAccessibleName("Grade posting")
        self.notice_close = button("✕", "icon", lambda: self.close_notice(), "Close this message")
        self.notice_close.setAccessibleName("Close this message")
        self.notice.layout().addWidget(self.notice_close, 0, Qt.AlignTop)
        wrap.layout().addWidget(self.notice)
        self.notice_wrap = wrap
        self.notice_job = None
        self._dismissed = set()          # pending posts whose line the user closed
        wrap.setVisible(False)
        return wrap

    def close_notice(self, by_user: bool = True):
        """by_user: the ✕ (a pending post's line stays closed; its result
        is still announced). Otherwise the window hides it itself."""
        job = self.notice_job
        if job is not None:
            if not job.pending:
                job.seen = True
            elif by_user:
                self._dismissed.add(job.number)
        self.notice_job = None
        self.notice_wrap.setVisible(False)

    def _showing_job(self, job) -> bool:
        res = self.views.get("grades_result")
        return self.current is res and res.job is job

    def _grade_job_changed(self, job):
        """While a post is pending, keep its line current, away from its screen."""
        if self._showing_job(job) or not job.pending or job.number in self._dismissed:
            return
        shown = self.notice_job if self.notice_wrap.isVisible() else None
        if shown is not None and shown is not job:
            return                       # another post's news stays until it's closed
        self._notice_pending(job)

    def _notice_pending(self, job):
        self.notice_job = job
        self.notice.clear_actions()
        body = job.status()
        if self._close_when_done:
            body += " Painter will close once this is confirmed."
        self.notice.set("info", f"Posting grades for {job.names}", body)
        self.notice.add_action(button("View progress", "link",
                                      lambda _=False, j=job: self.show_grade_job(j)))
        self.notice_wrap.setVisible(True)

    def _grade_job_done(self, job):
        if self._showing_job(job):
            job.seen = True
            if self.notice_job is job:
                self.close_notice(by_user=False)
        else:
            self.notice_job = job
            self.notice.clear_actions()
            if job.error is not None:
                from painter.gui.problems import describe
                self.notice.set("error", f"Posting grades for {job.names} didn't finish",
                                describe(job.error).title)
            else:
                rows = [r for r in job.result.rows
                        if r.get("grade_sent") or r.get("comment_sent")]
                bad = sum(1 for r in rows if r.get("problems"))
                self.notice.set("error" if bad else "ok",
                                f"Canvas confirmed the grades for {job.names}",
                                f"{len(rows) - bad} of {len(rows)} update"
                                f"{'s' * (len(rows) != 1)} on Canvas"
                                + (f"; {bad} didn't take." if bad else "."))
            self.notice.add_action(button("Show results", "link",
                                          lambda _=False, j=job: self.show_grade_job(j)))
            self.notice_wrap.setVisible(True)
        if self._close_when_done and not self.grade_jobs.running:
            self.close()

    def show_grade_job(self, job):
        self.close_notice(by_user=False)
        self.go("grades_result", job=job)

    def _sidebar(self) -> QWidget:
        side = QWidget()
        side.setObjectName("sidebar")
        side.setFixedWidth(240)
        lay = QVBoxLayout(side)
        lay.setContentsMargins(12, 18, 12, 18)
        lay.setSpacing(4)
        lay.addWidget(label("TASKS", "navhead"))
        self.nav = {}
        group = QButtonGroup(self)
        group.setExclusive(True)
        for key, text, view, _busy in TASKS:
            b = button(text, "", lambda _=False, v=view: self._nav(v))
            b.setObjectName("nav")
            b.setCheckable(True)
            group.addButton(b)
            self.nav[key] = b
            lay.addWidget(b)
        self.nav_group = group
        lay.addSpacing(14)
        lay.addWidget(label("LATER · COMMAND LINE FOR NOW", "navhead"))
        for t in LATER:
            lab = label(t, "later")
            lab.setToolTip("Not in the window yet; use the painter command. See docs/manual.md.")
            lay.addWidget(lab)
        lay.addStretch(1)
        return side

    def _course_label(self, course):
        s = self.session
        self.course_btn.setText(f"{course.name} · {course.term}  ▾" if course else "Choose a course  ▾")
        self.course_btn.setVisible(s.canvas is not None)
        self.host.setText(s.canvas.base.split("//", 1)[-1] if s.canvas else "")

    def _busy(self, on: bool):
        cur = self.current.section if self.current else None
        for key, b in self.nav.items():
            b.setEnabled(not on or key == cur)
            base, busy = next((t[1], t[3]) for t in TASKS if t[0] == key)
            b.setText(busy if on and key == cur else f"{base} (later)" if on else base)
            b.setToolTip("Available after the current task finishes" if on and key != cur else "")
        self.course_btn.setEnabled(not on)
        self.settings_btn.setEnabled(not on)

    # ---- navigation ----
    def _nav(self, view: str):
        if self.views[view].needs_canvas and not self.session.course:
            self.go("home")
            self.views["home"].banner.set("attention", "Choose a course first",
                                          "Click a course in the list above.")
            return
        self.go(view)

    def go(self, name: str, **kw):
        view = self.views[name]
        if self.current is not None and self.current is not view \
                and not self.current.unsaved_ok():
            self._mark_nav(self.current)               # stay: undo the sidebar's tick
            return
        if name not in ("connect",) and view.needs_canvas and self.session.canvas is None:
            view = self.views["connect"]
        self.current = view
        view.enter(**kw)
        if self.notice_job is not None and self._showing_job(self.notice_job):
            self.close_notice(by_user=False)   # its own screen says it all
        else:
            for job in self.grade_jobs.pending():
                if not self._showing_job(job) and not self.notice_wrap.isVisible() \
                        and job.number not in self._dismissed:
                    self._notice_pending(job)   # left the screen while it's pending
        self.stack.setCurrentWidget(view)
        self.setWindowTitle(f"Painter · {view.title}")
        self._mark_nav(view)

    def _mark_nav(self, view):
        self.nav_group.setExclusive(False)
        for key, b in self.nav.items():
            b.setChecked(key == view.section)
        self.nav_group.setExclusive(True)
        self._settings_state(view.name == "connect")

    def _settings_state(self, on: bool):
        """The Settings button reads as pressed while Settings is showing."""
        self.settings_btn.setChecked(on)
        back = on and self.session.canvas is not None
        self.settings_btn.setText("✕  Close settings" if back else "⚙  Settings")
        self.settings_btn.setToolTip("Back to your courses" if back else
                                     "You're in Settings" if on else "Open settings")

    def open_settings(self):
        if self.runner.running:
            pass
        elif self.current is self.views["connect"]:
            if self.session.canvas is not None:
                self.go("home")                  # the button closes Settings
        else:
            self.go("connect")
        self._settings_state(self.current is self.views["connect"])

    # ---- closing during a run ----
    def closeEvent(self, ev):
        if self.grade_jobs.running:
            names = ", ".join(j.names for j in self.grade_jobs.pending())
            ans = QMessageBox.question(
                self, "Close Painter?",
                f"Grades for {names} are being posted, and Canvas hasn't confirmed them "
                "yet. Painter will close once Canvas confirms and the log is saved. "
                "Close when it's done?", QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if ans == QMessageBox.Yes:
                self._close_when_done = True
                job = self.grade_jobs.pending()[0]
                if not self._showing_job(job):
                    self._notice_pending(job)
            ev.ignore()
            return
        if not self.runner.running:
            if self.current is not None and not self.current.unsaved_ok(closing=True):
                ev.ignore()                     # grade file edits kept; nothing closes
                return
            ev.accept()
            return
        if self.runner.cancellable:
            msg = ("A task is running. Stop it and close? Painter finishes the current file, "
                   "saves the manifest and log, and a rerun picks up where it left off.")
        else:
            msg = ("Grades are being posted. Painter will finish posting this file, then "
                   "close. Close when it's done?")
        ans = QMessageBox.question(self, "Close Painter?", msg,
                                   QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if ans != QMessageBox.Yes:
            ev.ignore()
            return
        self.runner.cancel()
        self.runner.wait(120)
        ev.accept()


def main(argv=None) -> int:
    app = QApplication.instance() or QApplication(sys.argv if argv is None else argv)
    app.setApplicationName("Painter")
    load_fonts()
    app.setStyleSheet(build_qss())
    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":       # pragma: no cover
    sys.exit(main())
