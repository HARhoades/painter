"""The main window: top bar, task sidebar (full or folded to icons), one screen
at a time, and Settings in a window of its own over the task in progress."""
from __future__ import annotations

from dataclasses import asdict
import copy
import sys

from PySide6.QtCore import QByteArray, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QCursor, QGuiApplication, QIcon
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QDialog, QHBoxLayout, QMainWindow, QMessageBox, QPushButton,
    QStackedWidget, QToolButton, QVBoxLayout, QWidget,
)

from painter.gui.grade_jobs import GradePostJobs
from painter.gui.session import Session
from painter.gui.style import ICONS, build_qss, load_fonts
from painter.gui.widgets import Banner, Logo, WheelGuard, button, hbox, label, restyle
from painter.gui.worker import TaskRunner

LATER = ["Roster CSV", "Organize by section", "Quiz export", "Quiz uploads"]
TASKS = (("download", "Download submissions", "download_setup", "Downloading…"),
         ("gradefiles", "Make grade files", "grade_files_make", "Making grade files…"),
         ("rubrics", "Rubrics", "rubrics_library", "Working on rubrics…"),
         ("grading", "Grade with a rubric", "grade_setup", "Grading…"),
         ("grades", "Post grades", "grades_pick", "Working on grades…"),
         ("quizzes", "Quiz drafts", "quizzes_library", "Working on quizzes…"))
DEFAULT_SIZE = QSize(1240, 860)            # logical pixels; never more than FIT of the screen
FIT = 0.9                                  # of the screen's free space, on a first launch
TITLE_SEEN = QSize(120, 30)                # how much of the title bar must be on a screen

SIDEBAR_WIDE, SIDEBAR_NARROW = 240, 64     # narrow: 40-pixel square buttons, 12 each side
NAV_ICON = 40
QWIDGETSIZE_MAX = (1 << 24) - 1


class SettingsDialog(QDialog):
    """The Settings screen, lent to a window of its own while a task is open, so
    the task stays exactly where it was. The window gives it back when it closes."""

    def __init__(self, win: "MainWindow", view: QWidget):
        super().__init__(win)
        self.setObjectName("settingsdialog")
        self.setWindowTitle("Painter · Settings")
        self.setWindowModality(Qt.WindowModal)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(view)
        view.show()
        self.resize(min(920, max(640, win.width() - 120)), max(520, win.height() - 100))


class MainWindow(QMainWindow):
    """Owns the session, the one task runner, and navigation between views."""

    def __init__(self, session: Session | None = None):
        super().__init__()
        self.wheel_guard = WheelGuard(self)
        QApplication.instance().installEventFilter(self.wheel_guard)
        self.session = session or Session()
        self.runner = TaskRunner(self)          # downloads, checks, posting: one at a time
        self.runner.busy.connect(self._busy)
        # Grade posts run beside it, each on its own runner and Canvas client,
        # so Canvas confirming a post never holds the window (grade_jobs.py).
        self.grade_jobs = GradePostJobs(self)
        self.grade_jobs.changed.connect(self._grade_job_changed)
        self.grade_jobs.done.connect(self._grade_job_done)
        self._close_when_done = False
        self.settings_dialog: SettingsDialog | None = None
        self.setWindowTitle("Painter")
        self.resize(DEFAULT_SIZE)                  # place_on_screen() fits it before showing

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
        side = self.side = QWidget()
        side.setObjectName("sidebar")
        lay = QVBoxLayout(side)
        lay.setContentsMargins(12, 18, 12, 18)
        lay.setSpacing(4)
        self.nav_head = label("TASKS", "navhead")
        self.fold_btn = QToolButton()
        self.fold_btn.setObjectName("navfold")
        self.fold_btn.setIconSize(QSize(20, 20))
        self.fold_btn.setCursor(Qt.PointingHandCursor)
        self.fold_btn.clicked.connect(self.toggle_sidebar)
        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 6)
        head.addWidget(self.nav_head)
        head.addStretch(1)
        head.addWidget(self.fold_btn)
        lay.addLayout(head)
        self.nav, self.nav_text = {}, {}
        group = QButtonGroup(self)
        group.setExclusive(True)
        for key, text, view, _busy in TASKS:
            b = button(text, "", lambda _=False, v=view: self._nav(v))
            b.setObjectName("nav")
            b.setCheckable(True)
            b.setIcon(QIcon(str(ICONS / f"task-{key}.svg")))
            b.setIconSize(QSize(20, 20))
            group.addButton(b)
            self.nav[key] = b
            self.nav_text[key] = (text, "")
            lay.addWidget(b)
        self.nav_group = group
        self.later_box = QWidget()
        later = QVBoxLayout(self.later_box)
        later.setContentsMargins(0, 14, 0, 0)
        later.setSpacing(4)
        later.addWidget(label("LATER · COMMAND LINE FOR NOW", "navhead"))
        for t in LATER:
            lab = label(t, "later")
            lab.setToolTip("Not in the window yet; use the painter command. See docs/manual.md.")
            later.addWidget(lab)
        lay.addWidget(self.later_box)
        lay.addStretch(1)
        self._fold(bool(self.session.settings.sidebar_collapsed))
        return side

    # ---- the task pane, full width or folded to a column of icons ----
    def toggle_sidebar(self) -> None:
        self.session.settings.sidebar_collapsed = not self.session.settings.sidebar_collapsed
        self.session.save()
        self._fold(self.session.settings.sidebar_collapsed)

    def _fold(self, folded: bool) -> None:
        """Folded: square icon buttons, each task's name on hover, and the button that
        opens the pane again at the top. Full: the names, and the button that folds
        it in the top right corner."""
        self.folded = folded
        self.side.setFixedWidth(SIDEBAR_NARROW if folded else SIDEBAR_WIDE)
        self.nav_head.setVisible(not folded)
        self.later_box.setVisible(not folded)
        self.fold_btn.setIcon(QIcon(str(ICONS / ("panel-expand.svg" if folded
                                                 else "panel-collapse.svg"))))
        self.fold_btn.setFixedSize(NAV_ICON if folded else 32, 32)
        tip = "Show the task names" if folded else "Fold the task pane to icons"
        self.fold_btn.setToolTip(tip)
        self.fold_btn.setAccessibleName(tip)
        for key, b in self.nav.items():
            restyle(b, compact=folded)       # first: its min-height would undo the size
            if folded:
                b.setFixedSize(NAV_ICON, NAV_ICON)
            else:
                b.setMinimumSize(0, 0)
                b.setMaximumSize(QWIDGETSIZE_MAX, QWIDGETSIZE_MAX)
            self._show_nav(key)

    def _show_nav(self, key: str) -> None:
        """A task button's text and tooltip, as the pane is now (folded: on hover)."""
        b, (text, tip) = self.nav[key], self.nav_text[key]
        b.setText("" if self.folded else text)
        b.setToolTip((f"{text}\n{tip}" if tip else text) if self.folded else tip)
        b.setAccessibleName(text)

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
            self.nav_text[key] = (
                busy if on and key == cur else f"{base} (later)" if on else base,
                "Available after the current task finishes" if on and key != cur else "")
            self._show_nav(key)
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
        self.settings_btn.setToolTip("Close settings" if self.settings_dialog else
                                     "Back to your courses" if back else
                                     "You're in Settings" if on else "Open settings")

    def open_settings(self):
        """Before connecting, Settings is the screen itself. After, it opens in a
        window over whatever is open, which stays as it is underneath."""
        if self.settings_dialog is not None:
            self.settings_dialog.close()         # the button closes the window too
        elif self.runner.running:
            pass
        elif self.current is self.views["connect"]:
            if self.session.canvas is not None:
                self.go("home")                  # the button closes Settings
        else:
            self._open_settings_window()
            return
        self._settings_state(self.current is self.views["connect"])

    def _who(self) -> tuple:
        s = self.session
        return (s.canvas.base if s.canvas else None, s.user_id)

    def _open_settings_window(self) -> None:
        view = self.views["connect"]
        self._before = (copy.deepcopy(asdict(self.session.settings)), self._who())
        self.stack.removeWidget(view)
        self.settings_dialog = SettingsDialog(self, view)
        view.dialog = self.settings_dialog
        view.enter()
        if self.current is not None:
            self.current.settings_opened()
        self.settings_dialog.finished.connect(self._settings_window_closed)
        self._settings_state(True)
        self.settings_dialog.open()

    def _settings_window_closed(self, _result: int = 0) -> None:
        """Give the Settings screen back to the stack; the task carries on, told what
        changed. Signed in as someone else meanwhile: back to the course list."""
        view, dlg = self.views["connect"], self.settings_dialog
        view.dialog, self.settings_dialog = None, None
        self.stack.addWidget(view)
        dlg.deleteLater()
        self._settings_state(False)
        before, who = self._before
        after = asdict(self.session.settings)
        changed = {k for k, v in after.items() if before.get(k) != v}
        if who != self._who() and self.current is not None and self.current.needs_canvas:
            self.go("home")
        elif self.current is not None:
            self.current.settings_closed(changed)

    # ---- where the window opens ----
    def place_on_screen(self) -> None:
        """Before showing: where it was when last closed, if that's still on a screen;
        else at most FIT of the free space (taskbar left out) of the screen the
        mouse is on, centred. A fixed 1240x860 left to Windows' cascading
        default position used to run off scaled laptop screens."""
        saved = self.session.settings.window_geometry
        if saved and self.restoreGeometry(QByteArray.fromBase64(saved.encode("ascii"))) \
                and self._title_visible():
            return
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        free = screen.availableGeometry()
        size = DEFAULT_SIZE.boundedTo(QSize(int(free.width() * FIT), int(free.height() * FIT)))
        self.setGeometry(QRect(free.x() + (free.width() - size.width()) // 2,
                               free.y() + (free.height() - size.height()) // 2,
                               size.width(), size.height()))

    def _title_visible(self) -> bool:
        """Enough of the top edge (where the title bar is) on some screen to drag it."""
        g = self.geometry()
        top = QRect(g.x(), g.y() - TITLE_SEEN.height(), g.width(), TITLE_SEEN.height() * 2)
        for screen in QGuiApplication.screens():
            seen = screen.availableGeometry().intersected(top)
            if seen.width() >= TITLE_SEEN.width() and seen.height() >= TITLE_SEEN.height():
                return True
        return False

    def keep_on_screen(self) -> None:
        """Once shown (the frame's size is known): pull the whole frame, title bar
        included, inside its screen's free space, shrinking it if it's bigger."""
        if self.isMaximized() or self.isFullScreen():
            return
        screen = self.screen() or QGuiApplication.primaryScreen()
        free, frame = screen.availableGeometry(), self.frameGeometry()
        extra_w, extra_h = frame.width() - self.width(), frame.height() - self.height()
        w = min(frame.width(), free.width()) - extra_w
        h = min(frame.height(), free.height()) - extra_h
        if (w, h) != (self.width(), self.height()):
            self.resize(max(w, self.minimumWidth()), max(h, self.minimumHeight()))
            frame = self.frameGeometry()
        x = min(max(frame.x(), free.x()), free.right() - frame.width() + 1)
        y = min(max(frame.y(), free.y()), free.bottom() - frame.height() + 1)
        if (x, y) != (frame.x(), frame.y()):
            self.move(x, y)

    def _remember_geometry(self) -> None:
        self.session.settings.window_geometry = bytes(self.saveGeometry().toBase64()).decode()
        self.session.save()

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
            self._remember_geometry()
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
        self._remember_geometry()
        ev.accept()


def main(argv=None) -> int:
    app = QApplication.instance() or QApplication(sys.argv if argv is None else argv)
    app.setApplicationName("Painter")
    load_fonts()
    app.setStyleSheet(build_qss())
    win = MainWindow()
    win.place_on_screen()
    win.show()
    QTimer.singleShot(0, win.keep_on_screen)     # the frame's size is known once shown
    return app.exec()


if __name__ == "__main__":       # pragma: no cover
    sys.exit(main())
