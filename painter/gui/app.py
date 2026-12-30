"""The main window: top bar, task sidebar (full or folded to icons), one screen
at a time, and Settings in a window of its own over the task in progress."""
from __future__ import annotations

from dataclasses import asdict, fields
import copy
import sys

from PySide6.QtCore import QByteArray, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QCursor, QGuiApplication, QIcon
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QDialog, QHBoxLayout, QMainWindow, QMessageBox, QPushButton,
    QStackedWidget, QToolButton, QVBoxLayout, QWidget,
)

from painter.gui.error_hub import ErrorHub
from painter.gui.file_viewers import open_folder
from painter.gui.grade_jobs import GradePostJobs
from painter.gui.model_panel import ModelPanel
from painter.gui.message_bar import CHECK, ERROR, NEWS, Message, MessageBar
from painter.gui.session import Session
from painter.gui.style import ICONS, build_qss, load_fonts
from painter.gui.widgets import Logo, WheelGuard, button, hbox, label, plain, restyle
from painter.gui.worker import TaskRunner
from painter.services.grade_check import UNCHECKED
from painter.services.grade_recheck import open_posts
from painter.services.quiz_authoring import unfinished_pushes
from painter.storage import pending_posts

TASKS = (("download", "Download submissions", "download_setup", "Downloading…"),
         ("gradefiles", "Build grading templates", "grade_files_make", "Building grading templates…"),
         ("rubrics", "Rubrics", "rubrics_library", "Working on rubrics…"),
         ("grading", "Grade student submissions", "grade_setup", "Grading…"),
         ("grades", "Post grades", "grades_pick", "Working on grades…"),
         ("quizzes", "Quizzes", "quizzes_library", "Working on quizzes…"),
         ("ask", "Ask a model", "ask_model", "Working…"))
DEFAULT_SIZE = QSize(1240, 860)            # logical pixels; never more than FIT of the screen
ROOMY = 1500                               # narrower, the task pane folds beside the panel
FIT = 0.9                                  # of the screen's free space, on a first launch
TITLE_SEEN = QSize(120, 30)                # how much of the title bar must be on a screen

# Wide: just fits the longest task name, 8 each side; the Grade screen needs the rest.
SIDEBAR_WIDE, SIDEBAR_NARROW = 244, 64     # narrow: 40-pixel square buttons, 12 each side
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
        self.grade_jobs.replanned.connect(lambda j, _p: self.messages.clear(self._job_key(j)))
        self._close_when_done = False
        self._close_after_task = False          # asked to close during a quiz push
        self.runner.finished.connect(self._task_over)
        self.runner.failed.connect(lambda _exc: self._task_over(None))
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
            v.assist_changed.connect(lambda v=v: self._show_assist() if v is self.current
                                     else None)
        self.assist_open = False                 # the panel, in the screens that have it
        self.panel = ModelPanel(self)
        self.panel.hide()
        self.tight = False
        body.layout().addWidget(self.panel)
        self.session.course_changed.connect(self._course_label)
        self.session.connected.connect(lambda _: self._course_label(self.session.course))
        self.session.connected.connect(lambda _: self._say_unfinished())
        self._course_label(None)
        self.current = None
        self.go("connect", auto=True)
        if self.session.damaged:
            self._say_settings_damaged()
        self._say_waiting_chats()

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
        self.assist_btn = button("Model assistance", "", self.toggle_assist,
                                 "Ask a model about what is open here, beside it")
        self.assist_btn.setObjectName("settings")
        self.assist_btn.setCheckable(True)
        self.assist_btn.hide()
        bar.setLayout(hbox(Logo(), brand, self.course_btn, None, self.host, self.assist_btn,
                           self.settings_btn,
                           spacing=14, margins=(20, 0, 20, 0)))
        return bar

    def _notice_bar(self) -> QWidget:
        """Messages under the top bar, on whatever screen is showing: grade posts
        in the background, work that isn't saved, errors (gui/message_bar.py)."""
        bar = self.messages = self.notice_wrap = MessageBar()
        self.notice, self.notice_close = bar.banner, bar.close_btn
        self._dismissed = set()          # pending posts whose line the user closed
        return bar

    @staticmethod
    def _job_key(job) -> str:
        return f"grade-job-{job.number}"

    def close_notice(self):
        """The ✕ of the message showing."""
        self.messages.close_current()

    def _showing_job(self, job) -> bool:
        res = self.views.get("grades_result")
        return self.current is res and res.job is job

    def _grade_job_changed(self, job):
        """While a post is pending, keep its line current, away from its screen."""
        if not self._showing_job(job) and job.pending and job.number not in self._dismissed:
            self._notice_pending(job)

    def _notice_pending(self, job):
        body = job.status()
        if self._close_when_done:
            body += " Painter will close once this is confirmed."
        # Closed: this post's line stays closed; its result is still announced.
        self.messages.post(Message(
            self._job_key(job), "info", ("Checking" if job.phase == "rechecking" else "Posting")
            + f" grades for {job.names}", body, NEWS,
            [("View progress", lambda: self.show_grade_job(job))],
            on_close=lambda: self._dismissed.add(job.number)))

    def _grade_job_done(self, job):
        if self._showing_job(job):
            job.seen = True
            self.messages.clear(self._job_key(job))
        else:
            self._notice_done(job)
        if self._close_when_done and not self.grade_jobs.running:
            self.close()

    def _notice_done(self, job):
        if job.error is not None:
            from painter.gui.problems import describe
            bad, kind = True, "error"
            title = f"Posting grades for {job.names} didn't finish"
            body = describe(job.error).title
        else:
            rows = [r for r in job.result.rows if r.get("grade_sent") or r.get("comment_sent")]
            bad = sum(1 for r in rows if r.get("problems"))
            unknown = sum(1 for r in rows if (r.get("problems") or "").startswith(UNCHECKED))
            kind = "ok" if not bad else "attention" if bad == unknown else "error"
            title = f"Canvas confirmed the grades for {job.names}"
            body = (f"{len(rows) - bad} of {len(rows)} update{'s' * (len(rows) != 1)} on Canvas"
                    + (f"; {bad} didn't take." if bad else "."))

        def closed():
            job.seen = True
        self.messages.post(Message(self._job_key(job), kind, title, body,
                                   ERROR if bad else NEWS,
                                   [("Show results", lambda: self.show_grade_job(job))],
                                   on_close=closed))

    def show_grade_job(self, job):
        self.messages.clear(self._job_key(job))
        if not job.pending:
            job.seen = True
        self.go("grades_result", job=job)

    # ---- posts and pushes an earlier run left open ----
    def _say_unfinished(self) -> None:
        s = self.session
        mine = {j.marker for j in self.grade_jobs.jobs}
        for post in open_posts(s.pending_dir, s.host()):
            if post.marker not in mine:
                self._say_open_post(post)
        for push in unfinished_pushes(s.settings.quiz_library, s.canvas.base):
            self.messages.post(Message(
                f"open-push-{push.draft}-{push.course_id}", "attention",
                f"Pushing {push.title} didn't finish",
                "Painter doesn't know yet whether everything reached Canvas. Comparing only "
                "reads; you decide what to send.", CHECK,
                [("Compare with Canvas", lambda p=push: self._compare_push(p))]))

    def _say_open_post(self, post) -> None:
        key = f"open-post-{post.marker.stem}"

        def check():
            self.messages.clear(key)
            self.show_grade_job(self.grade_jobs.reopen(post))
        n = post.unknown
        self.messages.post(Message(
            key, "attention", "Posting grades for "
            f"{', '.join(post.names) or 'an assignment'} wasn't confirmed",
            f"Started {post.when}. {n} update{'s' * (n != 1)} may or may not be on Canvas. "
            "Checking only reads.", CHECK,
            [("Check now", check), ("Open log", lambda: open_folder(post.log.parent))],
            on_close=lambda: pending_posts.remove(post.marker)))

    def _compare_push(self, push) -> None:
        course = next((c for c in self.session.courses if c.id == push.course_id), None)
        if course is None:
            self.go("home")
            self.views["home"].banner.set("info", "That course isn't in your list",
                                          f"{push.title} was pushed to course {push.course_id}.")
            return
        if self.session.course is None or self.session.course.id != course.id:
            self.session.choose_course(course)
        self.messages.clear(f"open-push-{push.draft}-{push.course_id}")
        self.go("quiz_push", path=push.draft)

    # ---- the deletion list of Ask a model ----
    def _say_waiting_chats(self) -> None:
        """Once, as Painter opens: how many conversations wait to be deleted. After
        that the line only follows the list down."""
        try:
            self.session.chats.finish_deleting()
            n = sum(bool(s.to_delete) for s in self.session.chats.list())
        except OSError:                          # said when Ask a model is opened
            return
        if n:
            self._waiting_line(n)
        self.views["ask_model"].waiting.connect(
            lambda n: self._waiting_line(n) if "chats-waiting" in self.messages else None)

    def _waiting_line(self, n: int) -> None:
        if not n:
            self.messages.clear("chats-waiting")
            return
        self.messages.post(Message(
            "chats-waiting", "info", f"{n} model conversation{'s are' if n != 1 else ' is'} "
            "waiting to be deleted", "", NEWS,
            [("Open the deletion list", lambda: self.go("ask_model", deletion=True))]))

    # ---- a settings file that can't be read ----
    def _say_settings_damaged(self, problem: str = "") -> None:
        s = self.session
        self.messages.post(Message(
            "settings", "error", "Painter couldn't read your settings",
            f"Default settings are in use because {s.damaged}. Nothing will be saved to "
            f"{s.settings_file().name} until you choose. Your grades, rubrics and quizzes "
            f"aren't affected.{problem}", ERROR,
            [("Replace with defaults", self._replace_settings),
             ("Try again", self._reread_settings),
             ("Open folder", lambda: open_folder(s.settings_file().parent))], closable=False))

    def _replace_settings(self) -> None:
        try:
            aside = self.session.replace_settings()
        except OSError as exc:
            self._say_settings_damaged(f" It couldn't be replaced: {exc.strerror or exc}.")
            return
        self.messages.post(Message(
            "settings", "ok", "Settings replaced",
            f"The damaged file was kept as {aside.name}." if aside else ""))

    def _reread_settings(self) -> None:
        if not self.session.reread_settings():
            self._say_settings_damaged(" It still can't be read.")
            return
        self.messages.post(Message("settings", "ok", "Your settings are back"))
        self._fold(bool(self.session.settings.sidebar_collapsed))
        if self.current is self.views["connect"]:
            self.go("connect", auto=True)
        elif self.current is not None:
            self.current.settings_closed({f.name for f in fields(self.session.settings)})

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
        lay.addStretch(1)
        self._fold(bool(self.session.settings.sidebar_collapsed))
        return side

    # ---- the task pane, full width or folded to a column of icons ----
    def toggle_sidebar(self) -> None:
        self.session.settings.sidebar_collapsed = not self.folded
        self.session.save()
        self._fold(self.session.settings.sidebar_collapsed)

    # ---- Model assistance: the panel beside some screens (gui/model_panel.py) ----
    def toggle_assist(self) -> None:
        self.assist_open = not self.assist_open
        self._show_assist()

    def _show_assist(self) -> None:
        """The button and the panel, for the screen showing and what is open in it."""
        a = self.current.assist() if self.current is not None else None
        on = a is not None and self.assist_open
        self.assist_btn.setVisible(a is not None)
        self.assist_btn.setChecked(on)
        if self.current is not None:
            self.current.beside(on)
        if on:
            self.panel.use(a)
        elif not self.panel.isHidden():
            self.panel.put_away()
        if on == self.panel.isHidden():
            self.panel.setVisible(on)
            self._fold_beside()

    def _fold_beside(self) -> None:
        """Folded while the panel needs the room; the user's own setting stays."""
        self.tight = not self.panel.isHidden() and self.width() < ROOMY
        self._fold(bool(self.session.settings.sidebar_collapsed) or self.tight)

    def resizeEvent(self, ev):                   # noqa: N802 (Qt name)
        super().resizeEvent(ev)
        if not self.panel.isHidden() and self.tight != (self.width() < ROOMY):
            self._fold_beside()

    def _fold(self, folded: bool) -> None:
        """Folded: square icon buttons, each task's name on hover, and the button that
        opens the pane again at the top. Full: the names, and the button that folds
        it in the top right corner."""
        self.folded = folded
        self.side.setFixedWidth(SIDEBAR_NARROW if folded else SIDEBAR_WIDE)
        side = 12 if folded else 8
        self.side.layout().setContentsMargins(side, 18, side, 18)
        self.nav_head.setVisible(not folded)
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
        self.course_btn.setText(plain(f"{course.name} · {course.term}  ▾") if course else "Choose a course  ▾")
        self.course_btn.setVisible(s.canvas is not None)
        self.host.setText(s.canvas.base.split("//", 1)[-1] if s.canvas else "")

    def _busy(self, on: bool):
        cur = self.current.section if self.current else None
        for key, b in self.nav.items():
            b.setEnabled(not on or key == cur)
            base, busy = next((t[1], t[3]) for t in TASKS if t[0] == key)
            self.nav_text[key] = (
                busy if on and key == cur else base,
                "Available after the current task finishes" if on and key != cur else "")
            self._show_nav(key)
        self.course_btn.setEnabled(not on)
        self.settings_btn.setEnabled(not on)

    # ---- navigation ----
    def _nav(self, view: str):
        if self.views[view].needs_canvas and not self.session.course:
            self.go("home")
            self.views["home"].banner.set("info", "Choose a course first",
                                          "Click a course in the list above.")
            return
        self.go(view)

    def go(self, name: str, **kw):
        view, beside = self.views[name], kw.pop("beside", None)
        if self.current is not None and self.current is not view \
                and not self.current.unsaved_ok():
            self._mark_nav(self.current)               # stay: undo the sidebar's tick
            return
        if name not in ("connect",) and view.needs_canvas and self.session.canvas is None:
            view = self.views["connect"]
        self.current = view
        if view.name == "ask_model":
            self.panel.give_back(kw.pop("same", False))
        view.enter(**kw)
        for job in self.grade_jobs.jobs:
            if self._showing_job(job):
                self.messages.clear(self._job_key(job))   # its own screen says it all
            elif job.pending:
                self._grade_job_changed(job)              # left the screen meanwhile
        self.stack.setCurrentWidget(view)
        self.setWindowTitle(f"Painter · {view.title}")
        self._mark_nav(view)
        if beside is not None and self.current is view:
            self.assist_open = True
        self._show_assist()
        if beside is not None and self.panel.here:     # a conversation, and an answer in it
            self.panel.show_answer(*beside)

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
        if self.panel.here:
            self.panel.pane.settings_changed()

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
        """An error here would otherwise leave the event accepted, and the window
        would close on whatever it hadn't saved."""
        try:
            self._closing(ev)
        except Exception as exc:                # noqa: BLE001 - reported, and the user decides
            ev.ignore()
            sys.excepthook(type(exc), exc, exc.__traceback__)
            if QMessageBox.warning(
                    self, "Close Painter?", "Something went wrong while closing, so your "
                    "latest changes may not be saved. Close anyway?",
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
                ev.accept()

    def _closing(self, ev):
        if not self.views["ask_model"].close_ok():
            ev.ignore()                         # an answer is still coming, and wanted
            return
        self.panel.put_away()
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
        if not self.runner.cancellable:         # a quiz push: it can't stop halfway
            ev.ignore()
            self._close_after_task = QMessageBox.question(
                self, "Close Painter?", "A quiz is being pushed to Canvas. Painter will close "
                "when the push is done and checked, or stay open if something goes wrong. "
                "Close when it's done?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes
            return
        msg = ("A task is running. Stop it and close? Painter finishes the current file, "
               "saves the manifest and log, and a rerun picks up where it left off.")
        ans = QMessageBox.question(self, "Close Painter?", msg,
                                   QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if ans != QMessageBox.Yes:
            ev.ignore()
            return
        self.runner.cancel()
        self.runner.wait(120)
        self._remember_geometry()
        ev.accept()

    def _task_over(self, result) -> None:
        """Asked to close during a push: close now, unless it ended with problems."""
        if self._close_after_task:
            self._close_after_task = False
            if getattr(result, "ok", False):
                QTimer.singleShot(0, self.close)


def main(argv=None) -> int:
    app = QApplication.instance() or QApplication(sys.argv if argv is None else argv)
    app.setApplicationName("Painter")
    hub = ErrorHub().install()                   # before the window: starting can fail too
    load_fonts()
    app.setStyleSheet(build_qss())
    win = MainWindow()
    hub.win = win
    win.place_on_screen()
    win.show()
    QTimer.singleShot(0, win.keep_on_screen)     # the frame's size is known once shown
    try:
        return app.exec()
    finally:
        hub.uninstall()


if __name__ == "__main__":       # pragma: no cover
    sys.exit(main())
