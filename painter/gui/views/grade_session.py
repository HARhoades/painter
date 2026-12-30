"""Grade student submissions, step 2: the Grade screen (rubric grading G3).

Three panes: the students, the rubric (a row per code, quick entry,
adjustments) and the score (total, categories, problems, the comment as it
will be written, the notes). Every change is saved to the session at once
(debounced); Export writes the done students into the grade file, and Post
these grades hands the file to Post grades. Keys: / quick entry,
Ctrl+Enter done and next, Alt+Down/Up next and previous student.
"""
from __future__ import annotations

from pathlib import Path
import time

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit,
    QProgressBar, QSplitter, QVBoxLayout, QWidget,
)

from painter.gui.grade_summary import StripFigures, SummaryStrip
from painter.gui.views.grade_assist import AssistMixin
from painter.gui.views.grade_grouping import GroupingMixin
from painter.gui.views.grade_late import LateCard, LateMixin, LateQuestion
from painter.gui.views.grade_notes import NotesMixin
from painter.gui.views.grade_saving import SavingMixin
from painter.gui.submissions_pane import FilesWindow, SubmissionsPane, canvas_id
from painter.gui.grade_panes import CodeRows, ScoreView, column, scroller
from painter.gui.grade_widgets import AdjustmentsBox, CategoryBox, CodeRow
from painter.gui.views import View
from painter.gui.views.grade_setup import ask, rebuild_text, tell
from painter.gui.widgets import Banner, Card, button, clear, heading, hbox, label, plain
from painter.rubric import fmt_grade, summarize, time_left
from painter.services.grade_edits import EditRefused, FileChanged
from painter.services.grade_files import GradeFileError
from painter.services.grading_actions import GROUP, INDIVIDUAL, Editor
from painter.services.submission_files import find_root, rules_from
from painter.services.grading_session import (
    TimeKeeper, comment_for, export_grades, grading_units, is_done, mark_done, result_for,
)


EXPORT_ERRORS = (FileChanged, EditRefused, GradeFileError, OSError, UnicodeDecodeError)
SPLITTER_HANDLE = 14         # the gap between panes, with the divider line in it


# Side by side: the four panes fit a 1366-pixel-wide window beside the sidebar, the
# content inside wrapping to fit. Narrower windows: the stacked or grid layout.
PANE_MIN = (180, 260, 330, 250)      # submissions: room for Open folder and Open terminal
COLUMNS_MIN_HEIGHT = 640
STACKED_TOP_MIN = 480          # stacked: the row of students, rubric and score
STACKED_FILES_MIN = 360        # stacked: the submissions underneath
GRID_TOP_MIN = 360             # grid: the row of students and rubric
GRID_BOTTOM_MIN = 400          # grid: the row of submissions and score
TOP_MIN = {"columns": COLUMNS_MIN_HEIGHT, "stacked": STACKED_TOP_MIN, "grid": GRID_TOP_MIN}


class GradeSessionView(AssistMixin, SavingMixin, GroupingMixin, NotesMixin, LateMixin, View):
    name = "grade_session"
    section = "grading"
    title = "Grade student submissions"
    needs_canvas = False

    def __init__(self, win):
        super().__init__(win)
        head, self.head_title, self.head_sub = heading("Grade student submissions")
        self.page.addWidget(head)
        self.export_btn = button("Export grades…", "primary", self.export)
        self.files_btn = button("", "secondary", self.toggle_files,
                                "Show or hide the student's downloaded files")
        self.late_btn = button("", "secondary", self.review_late,
                               "Late submissions: decide each penalty")
        self.late_btn.hide()                             # shown when someone is late (G11)
        self.edit_rubric_btn = button("Edit rubric…", "secondary", self.edit_rubric,
                                      "Change the rubric; back here, the session offers the "
                                      "new version")
        self.page.addLayout(hbox(button("‹ Change file or rubric", "link",
                                        lambda: self.win.go("grade_setup")), None,
                                 self.late_btn, self.files_btn, self.edit_rubric_btn,
                                 self.export_btn))
        self.page.addWidget(self._summary_strip())
        self.late_question = LateQuestion()              # who takes off late points
        self.page.addWidget(self.late_question)
        self.banner = Banner()
        self.page.addWidget(self.banner)
        self.page.setContentsMargins(24, 28, 24, 28)     # a little more room for the panes
        split = QSplitter(Qt.Horizontal)
        split.setObjectName("gradepanes")
        split.setHandleWidth(SPLITTER_HANDLE)
        self.students_w = self._students_pane()
        split.addWidget(self.students_w)
        self.files = SubmissionsPane()
        self.files.folder_chosen.connect(self._folder_chosen)
        self.files.popout_requested.connect(self.toggle_popout)
        self.files.viewer.set_media_rate(self.session.settings.media_rate)
        self.files.viewer.rate_changed.connect(self._rate_chosen)
        self.files.rules_edited.connect(self._rules_edited)
        self.files_window: FilesWindow | None = None
        split.addWidget(self.files)
        split.addWidget(self._rubric_pane())
        self.score_w = self._score_pane()
        split.addWidget(self.score_w)
        for i, least in enumerate(PANE_MIN):              # students, files, rubric, score
            split.widget(i).setMinimumWidth(least)
            split.setCollapsible(i, False)
        split.setSizes([190, 500, 480, 370])
        self.split = split
        # Rows: the panes above, and (stacked) the submissions full width below.
        self.outer = QSplitter(Qt.Vertical)
        self.outer.setObjectName("graderows")
        self.outer.setHandleWidth(SPLITTER_HANDLE)
        self.outer.setChildrenCollapsible(False)
        self.outer.addWidget(split)
        self.page.addWidget(self.outer, 1)
        # Grid: a second row, the submissions beside the score; in the rows only then.
        self.bottom = QSplitter(Qt.Horizontal)
        self.bottom.setObjectName("gradepanes")
        self.bottom.setHandleWidth(SPLITTER_HANDLE)
        self.bottom.setChildrenCollapsible(False)
        self.bottom.setMinimumHeight(GRID_BOTTOM_MIN)
        self.layout_now = "columns"
        self.s = None
        self.key: str | None = None
        self.scope = GROUP
        self.rows: dict[str, CodeRow] = {}
        self.cats: dict[str, CategoryBox] = {}
        self.ask, self.tell = ask, tell                       # replaced in tests
        self._saving_setup()
        self._assist_setup()
        self.timekeeper: TimeKeeper | None = None
        self.clock = time.monotonic                           # replaced in tests
        self._keys()
        QGuiApplication.instance().applicationStateChanged.connect(self._app_state)

    # ---- the submissions pane (gui/submissions_pane.py) ----
    def toggle_popout(self) -> None:
        if self.files_window is None:
            self.files_window = FilesWindow(f"Submissions · {self.head_title.text()}")
            self.files_window.lay.addWidget(self.files)
            self.files_window.closed.connect(self.dock_files)
            self.files.show()
            self.files_window.show()
            self.files.popout_btn.setText("Dock")
            self.files_btn.setText("Dock submissions")
        else:
            self.files_window.close()                  # closed -> dock_files

    def dock_files(self) -> None:
        if self.files_window is None:
            return
        window, self.files_window = self.files_window, None
        self._place_files()
        self.files.popout_btn.setText("Pop out")
        window.closed.disconnect(self.dock_files)
        window.deleteLater()
        self._show_files_pane()

    def _apply_open_rules(self) -> None:
        """Which file opens first: this assignment's rules, then the default (G9)."""
        st = self.session.settings
        own = (st.open_first or {}).get(str(self.s.assignment_id)) if self.s else None
        self.files.set_rules(rules_from(own), rules_from(st.open_first_default))

    def _rules_edited(self, rules: list) -> None:
        if self.s is None:
            return
        st = self.session.settings
        if rules:
            st.open_first[str(self.s.assignment_id)] = [r.to_data() for r in rules]
        else:
            st.open_first.pop(str(self.s.assignment_id), None)
        self.session.save()

    def _rate_chosen(self, rate: float) -> None:
        self.session.settings.media_rate = rate          # kept for the next recording and run
        self.session.save()

    def toggle_files(self) -> None:
        if self.files_window is not None:
            self.dock_files()
            return
        if self._files_make_way():                 # no room beside the panel: a window
            self.toggle_popout()
            return
        st = self.session.settings
        st.grade_files_open = not st.grade_files_open
        self.session.save()
        self._show_files_pane()

    def arrange(self) -> None:
        """The layout set in Settings › Rubrics: side by side (four columns), stacked
        (students, rubric, score; the submissions full width underneath) or grid
        (students and rubric; the submissions and score underneath). The submissions
        pane goes back to its place unless it's popped out."""
        before, self.layout_now = self.layout_now, self.session.settings.grade_layout
        grid = self.layout_now == "grid"
        self.split.setMinimumHeight(TOP_MIN.get(self.layout_now, COLUMNS_MIN_HEIGHT))
        if grid:
            self.outer.insertWidget(1, self.bottom)
            self.bottom.addWidget(self.score_w)
            self.bottom.setCollapsible(self.bottom.indexOf(self.score_w), False)
        else:
            self.split.addWidget(self.score_w)            # the last column again
        if self.files_window is None:
            self._place_files()
        if not grid and self.bottom.parent() is not None:
            self.bottom.setParent(None)                   # empty now; out of the rows
        if self.layout_now != before or self.layout_now == "stacked":
            self._default_sizes()

    def _default_sizes(self) -> None:
        if self.layout_now == "stacked":
            self.outer.setSizes([STACKED_TOP_MIN + 80, STACKED_FILES_MIN + 160])
        elif self.layout_now == "grid":
            self.split.setSizes([200, 900])
            self.bottom.setSizes([640, 400])
            self.outer.setSizes([GRID_TOP_MIN + 120, GRID_BOTTOM_MIN + 120])
        else:
            self.split.setSizes([190, 500, 480, 370])

    def _place_files(self) -> None:
        where = self.layout_now
        if where == "stacked":
            self.outer.insertWidget(1, self.files)
            self.files.setMinimumWidth(0)
            self.files.setMinimumHeight(STACKED_FILES_MIN)
        elif where == "grid":
            self.bottom.insertWidget(0, self.files)
            self.bottom.setCollapsible(0, False)
            self.files.setMinimumWidth(PANE_MIN[1])
            self.files.setMinimumHeight(0)
        else:
            self.split.insertWidget(1, self.files)
            self.split.setCollapsible(1, False)
            self.files.setMinimumWidth(PANE_MIN[1])
            self.files.setMinimumHeight(0)
        # Stacked: full width, the list beside the file; grid: as the pane's width allows.
        self.files.set_wide(True if where == "stacked" else None if where == "grid" else False)

    def _show_files_pane(self) -> None:
        opened = self.session.settings.grade_files_open
        if self.files_window is not None:
            return
        away = self._files_make_way()
        self.files.setVisible(opened and not away)
        self.files_btn.setText("Pop out submissions" if away else
                               "Hide submissions" if opened else "Show submissions")

    def _folder_chosen(self, folder: str, course_folder: bool) -> None:
        """A course folder serves every assignment of the course; any other folder
        (an assignment, section or student folder) serves this assignment only."""
        if self.s is None:
            return
        st = self.session.settings
        if course_folder and self.s.course_id is not None:
            st.submission_roots[str(self.s.course_id)] = folder
            st.submission_folders.pop(str(self.s.assignment_id), None)
        elif not course_folder:
            st.submission_folders[str(self.s.assignment_id)] = folder
        self.session.save()

    # ---- the section summary strip (gui/grade_summary.py) ----
    def _summary_strip(self) -> SummaryStrip:
        self.strip = SummaryStrip()
        self.strip.toggle_requested.connect(self.toggle_summary)
        return self.strip

    def toggle_summary(self) -> None:
        if self.compact:                           # beside the panel: just for now
            self.summary_here = not self.summary_here
        else:
            self.session.settings.grade_summary_open = not \
                self.session.settings.grade_summary_open
            self.session.save()
        self.refresh_summary()

    def summary_figures(self) -> StripFigures:
        """The students marked done; the time of every student graded so far."""
        s = self.s
        done = [k for k in s.keys if is_done(s, k)]
        sm = summarize(s.rubric, [(s.name_of(k), result_for(s, k)) for k in done])
        seconds = [s.state(k).active_seconds for k in s.keys if s.state(k).active_seconds]
        return StripFigures(len(done), len(s.keys), sm, seconds, time_left(*grading_units(s)))

    def refresh_summary(self) -> None:
        if self.s is not None:
            self.strip.update_figures(self.summary_figures(),
                                      self.summary_here if self.compact else
                                      self.session.settings.grade_summary_open)

    # ---- panes ----
    def _students_pane(self) -> QWidget:
        w, lay = column()
        self.progress_text = label("", "h2")
        self.progress = QProgressBar()
        self.progress.setObjectName("catbar")
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(10)
        lay.addWidget(self.progress_text)
        lay.addWidget(self.progress)
        self.list = QListWidget()
        self.list.setObjectName("gradestudents")
        self.list.currentRowChanged.connect(self._row_changed)
        lay.addWidget(self.list, 1)
        self._grouping_controls(lay)
        return w

    def _rubric_pane(self) -> QWidget:
        w, lay = column()
        self.scope_bar = QWidget()
        self.scope_group = button("", "chip", lambda: self.set_scope(GROUP))
        self.scope_mine = button("", "chip", lambda: self.set_scope(INDIVIDUAL))
        for b in (self.scope_group, self.scope_mine):
            b.setCheckable(True)
        self.scope_hint = label("", "muted", wrap=True)
        sb = QVBoxLayout(self.scope_bar)
        sb.setContentsMargins(0, 0, 0, 0)
        sb.addLayout(hbox(self.scope_group, self.scope_mine, None))
        sb.addWidget(self.scope_hint)
        lay.addWidget(self.scope_bar)
        self.adjust = AdjustmentsBox()
        self.adjust.changed.connect(self.changed)
        lay.addWidget(self.adjust)
        self.quick = QLineEdit()
        self.quick.setPlaceholderText("Type codes, e.g. A4 or A4x2 B5 -F6   (Enter applies; "
                                      "a minus removes)")
        self.quick.setAccessibleName("Code entry")
        self.quick.returnPressed.connect(self.apply_quick)
        lay.addWidget(self.quick)
        self.codes = CodeRows()
        self.codes.toggled.connect(self.toggle)
        self.codes.counted.connect(self.count)
        self.codes.entered.connect(self.instructor)
        lay.addWidget(self.codes, 1)
        return w

    def _score_pane(self) -> QWidget:
        w, lay = column()
        view = self.score_view = ScoreView()
        self.total, self.state, self.comment = view.total, view.state, view.comment
        self.errors, self.flags, self.warnings = view.errors, view.flags, view.warnings
        lay.addWidget(view)
        self.who = label("", wrap=True)
        view.middle.addWidget(self.who)
        self.group_box = Card()
        self.group_title = label("", "h2", wrap=True)
        self.group_box.body.addWidget(self.group_title)
        self.group_members = QVBoxLayout()
        self.group_box.body.addLayout(self.group_members)
        view.middle.addWidget(self.group_box)
        self.late_card = LateCard(self)                  # a late student's penalty (G11)
        self.late_card.hide()
        view.middle.addWidget(self.late_card)
        self.note_label = label("", "h2", wrap=True)
        self.note = QPlainTextEdit()
        self.note.setAccessibleName("Note at the end of the comment")
        self.note.setMaximumHeight(80)
        self.note.textChanged.connect(self._note_changed)
        self.own_label = label("", "h2", wrap=True)
        self.own_note = QPlainTextEdit()
        self.own_note.setMaximumHeight(70)
        self.own_note.textChanged.connect(self._note_changed)
        for x in (self.note_label, self.note, self.own_label, self.own_note,
                  self._wording_box()):
            lay.addWidget(x)
        self.done_btn = button("Mark done and go to next", "primary", self.done_next)
        self.undone_btn = button("Not done", "secondary", self.not_done)
        self.clear_btn = button("Clear codes", "link", self.clear_codes)
        lay.addLayout(hbox(self.done_btn, self.undone_btn, None))
        lay.addLayout(hbox(None, self.clear_btn))           # its own row: the pane stays narrow
        lay.addWidget(label("/ code entry · Ctrl+Enter done and next · Alt+↓ / Alt+↑ next / "
                            "previous student", "muted", wrap=True))
        lay.addWidget(self._word_count())
        lay.addStretch(1)
        return scroller(w)

    def _word_count(self) -> QWidget:
        card = Card()
        self.wc_count = label("0 words", "muted")
        card.body.addLayout(hbox(label("Word count", "h2"), None, self.wc_count))
        self.wc_text = QPlainTextEdit()
        self.wc_text.setPlaceholderText("Paste text here to count its words")
        self.wc_text.setMaximumHeight(90)
        self.wc_text.textChanged.connect(lambda: self.wc_count.setText(
            f"{len(self.wc_text.toPlainText().split())} words"))
        card.body.addWidget(self.wc_text)
        return card

    def _keys(self) -> None:
        for seq, slot in (("Ctrl+Return", self.done_next), ("Ctrl+Enter", self.done_next),
                          ("Alt+Down", lambda: self.step(1)), ("Alt+Up", lambda: self.step(-1))):
            sc = QShortcut(QKeySequence(seq), self)
            sc.setContext(Qt.WidgetWithChildrenShortcut)
            sc.activated.connect(slot)

    def keyPressEvent(self, ev):
        if ev.text() == "/":
            self.quick.setFocus()
            return
        super().keyPressEvent(ev)

    # ---- entering and leaving ----
    def enter(self, session=None, report=None, compare="", **kw):
        if session is not None:
            self.load(session)
            self.banner.clear_actions()
            if report is not None:
                self.banner.set("info", "Rebuilt from what was already there",
                                rebuild_text(session, report))
                self.offer_regroup(report.likely_groups)
            else:
                self.banner.set("info")
            if compare:                              # a grade file from Ask a model
                self.compare(compare)
        if self.s is not None:
            if self.layout_now != self.session.settings.grade_layout:
                self.arrange()                       # changed in Settings meanwhile
            self._start_timer()
            QApplication.instance().installEventFilter(self)

    def load(self, s) -> None:
        self.s = s
        self._forget_wording()
        self._show_review()
        self._let_go()
        self.last_saved = None
        self.picking, self.likely_groups = False, []
        self.list.setSelectionMode(QAbstractItemView.SingleSelection)
        self._show_picking()
        self.head_title.setText(s.assignment_title or f"Assignment {s.assignment_id}")
        self.head_title.setAccessibleName(self.head_title.text())
        self.head_sub.setText(", ".join(x for x in (
            f"Section {s.section_title}" if s.section_title else "", s.instructor,
            s.rubric.title, s.grade_file.name) if x))
        self.head_sub.setVisible(True)
        self.codes.build(s)
        self.rows, self.cats = self.codes.rows, self.codes.cats
        self.open_notes()                            # saved notes for this rubric (G10)
        self.arrange()
        self.key = s.current if s.current in s.keys else (s.keys[0] if s.keys else None)
        self.scope = GROUP
        self._show_files_pane()
        st = self.session.settings
        root = submissions_folder(st, s.course_id, s.assignment_id)
        self.files.student = (None, "")           # a new session: list its first student
        self.files.title = s.assignment_title or f"Assignment {s.assignment_id}"
        self._apply_open_rules()
        self.files.set_root(root, s.assignment_id, s.host or st.base_url)
        self.open_late()                             # submission times, from the download
        self.refresh_list()
        self.show_student()

    def _start_timer(self) -> None:
        self.timekeeper = TimeKeeper(self.s, self.clock)
        self._focus_time()

    def settings_opened(self) -> None:
        """Settings over the Grade screen: the clock stops and the work is saved."""
        if self.timekeeper is not None:
            self.timekeeper.window_active(False)
        self.save_now()

    def settings_closed(self, changed: set[str]) -> None:
        if self.s is None:
            return
        if self.timekeeper is not None:
            self.timekeeper.window_active(True)
        if self.layout_now != self.session.settings.grade_layout:
            self.arrange()                           # changed in Settings
        if "open_first_default" in changed:
            self._apply_open_rules()
            if self.files.index is not None and self.files.student[0] is not None:
                self.files.open_first()

    def stop(self) -> bool:
        """Leaving the screen: stop the clock and save now. False: not saved."""
        QApplication.instance().removeEventFilter(self)
        if self.files_window is not None:
            self.files_window.close()
        if self.timekeeper is not None:
            self.timekeeper.window_active(False)
        return self.save_now()

    def eventFilter(self, obj, ev):
        if self.timekeeper is not None and ev.type() in (QEvent.KeyPress, QEvent.MouseButtonPress):
            self.timekeeper.activity()
        return False

    def _app_state(self, state):
        if self.timekeeper is not None and self.win.current is self:
            self.timekeeper.window_active(state == Qt.ApplicationActive)

    def _focus_time(self) -> None:
        if self.timekeeper is None or self.key is None:
            return
        g = self.s.group_of(self.key)
        self.timekeeper.focus(g.members if g and self.scope == GROUP else [self.key])

    # ---- changes ----
    def editor(self) -> Editor:
        return Editor(self.s, self.key, self.scope)

    def _report(self, messages) -> None:
        if messages:
            bad = any(m.bad for m in messages)
            self.banner.set("attention" if bad else "info", "",
                            " · ".join(m.text for m in messages))

    def toggle(self, code: str, on: bool) -> None:
        self._report(self.editor().set_on(code, on))
        self.changed()

    def count(self, code: str, n: int) -> None:
        self._report(self.editor().set_count(code, max(0, n)))
        self.changed()

    def instructor(self, code: str, points: str, note: str) -> None:
        self.editor().set_instructor(code, points, note)
        self.changed()

    def apply_quick(self) -> None:
        r = self.editor().quick_entry(self.quick.text())
        parts = [", ".join(r.done)] if r.done else []
        parts += [m.text for m in r.messages]
        if r.unknown:
            parts.append(f"Not a code in this rubric: {', '.join(r.unknown)}")
        self.banner.set("attention" if r.unknown or any(m.bad for m in r.messages) else "info",
                        "", " · ".join(p for p in parts if p))
        self.quick.clear()
        self.changed()
        if r.focus and self.rows[r.focus].fields is not None:
            self.rows[r.focus].p_edit.setFocus()

    def set_scope(self, scope: str) -> None:
        self.scope = scope
        self._focus_time()
        self.show_student()

    def changed(self) -> None:
        self.refresh_student()
        self.refresh_list_row(self.key)
        self.save_timer.start()
        self.assist_changed.emit()

    def _note_changed(self) -> None:
        if self.s is None or self.key is None or getattr(self, "_loading", False):
            return
        g, st = self.s.group_of(self.key), self.s.state(self.key)
        if g:
            g.note = self.note.toPlainText()
            st.own_note = self.own_note.toPlainText()
        else:
            st.note = self.note.toPlainText()
        self.changed()

    def clear_codes(self) -> None:
        self.editor().clear()
        self.changed()

    # ---- students ----
    def _row_changed(self, row: int) -> None:
        if self.s is None or self.picking or row < 0 or row >= len(self.s.keys):
            return
        key = self.s.keys[row]
        if key != self.key:
            g_old = self.s.group_of(self.key) if self.key else None
            if g_old is None or key not in g_old.members:
                self.scope = GROUP
            self.key = key
            self._focus_time()
            self.show_student()
            self.save_timer.start()

    def step(self, delta: int) -> None:
        if self.s and self.s.keys:
            self.list.setCurrentRow(max(0, min(len(self.s.keys) - 1, self.list.currentRow() + delta)))
            self.quick.setFocus()

    def go_to(self, key: str) -> None:
        self.list.setCurrentRow(self.s.keys.index(key))

    def done_next(self) -> None:
        if self.s is None or self.key is None:
            return
        if not self.late_ok_to_finish(self.key):     # a late student needs a decision
            return
        problems = mark_done(self.s, self.key)
        if problems:
            self.banner.set("error", "Fix these before marking done", "\n".join(problems))
            return
        self.banner.set("info")
        g = self.s.group_of(self.key)
        self.refresh_list()
        keys = self.s.keys
        start = keys.index(self.key)
        for k in keys[start + 1:] + keys[:start]:
            if not is_done(self.s, k) and not (g and k in g.members):
                self.go_to(k)
                self.quick.setFocus()
                break
        else:
            self.show_student()
            self.banner.set("ok", "Every student is marked done", "Export when you're ready.")
        self.save_timer.start()

    def not_done(self) -> None:
        mark_done(self.s, self.key, False)
        self.changed()
        self.refresh_list()

    # ---- showing ----
    def status_of(self, key: str) -> tuple[str, str]:
        """(score text, status text) for the list."""
        st, g, e = self.s.state(key), self.s.group_of(key), self.s.entry(key)
        if not (st.has_work() or g):
            return "", f"In file: {e.grade}" if e and e.grade else "Not started"
        res = result_for(self.s, key)
        bits = ["Done" if is_done(self.s, key) else "In progress"]
        if g:
            bits.append(g.name)
        if res.flags:
            bits.append("Review")
        if res.errors:
            bits.append("Needs fix")
        return fmt_grade(res.total_c), " · ".join(bits)

    def refresh_list(self) -> None:
        self.list.blockSignals(True)
        self.list.clear()
        for key in self.s.keys:
            item = QListWidgetItem()
            self.list.addItem(item)
            self._set_item(item, key)
        if self.key in self.s.keys:
            self.list.setCurrentRow(self.s.keys.index(self.key))
        self.list.blockSignals(False)
        self._progress()

    def _set_item(self, item: QListWidgetItem, key: str) -> None:
        score, status = self.status_of(key)
        late = " · ".join(x for x in (self.late_list_text(key), self.wording_text(key)) if x)
        item.setText(f"{self.s.name_of(key)}    {score}\n{status}" + (f" · {late}" if late else ""))

    def refresh_list_row(self, key: str | None) -> None:
        g = self.s.group_of(key) if key else None
        for k in (g.members if g else [key] if key else []):
            if k in self.s.keys:
                self._set_item(self.list.item(self.s.keys.index(k)), k)
        self._progress()

    def _progress(self) -> None:
        n = len(self.s.keys)
        done = sum(1 for k in self.s.keys if is_done(self.s, k))
        self.progress_text.setText(f"{done} of {n} done")
        self.progress.setMaximum(max(n, 1))
        self.progress.setValue(done)
        self._show_who()
        self.refresh_summary()

    def show_student(self) -> None:
        if self.s is None or self.key is None:
            return
        if self.files.student != (canvas_id(self.key), self.s.name_of(self.key)):
            self.files.show_student(canvas_id(self.key), self.s.name_of(self.key))
        self._loading = True
        g, st = self.s.group_of(self.key), self.s.state(self.key)
        self.scope_bar.setVisible(g is not None)
        if g:
            self.scope_group.setText(f"Whole group ({len(g.members)})")
            self.scope_mine.setText(plain(f"Only {self.s.name_of(self.key)}"))
            self.scope_group.setChecked(self.scope == GROUP)
            self.scope_mine.setChecked(self.scope == INDIVIDUAL)
            self.scope_hint.setText(
                f"Codes and adjustments here apply to {self.s.name_of(self.key)} only, on top "
                "of the group's." if self.scope == INDIVIDUAL else
                f"Checked codes apply to everyone in {g.name}.")
        self.adjust.setVisible(g is None or self.scope == INDIVIDUAL)
        self.adjust.show_items(self.s.name_of(self.key), st.adjustments)
        self.note_label.setText(f"Group comment (all of {g.name})" if g else
                                "Note added to the end of the comment")
        self.note.setPlainText(g.note if g else st.note)
        self.own_label.setVisible(g is not None)
        self.own_note.setVisible(g is not None)
        self.own_label.setText(f"Note for {self.s.name_of(self.key)} only")
        self.own_note.setPlainText(st.own_note)
        self._loading = False
        self.refresh_student()
        if self.who_box.count() == len(self.s.keys):
            self.who_box.setCurrentIndex(self.s.keys.index(self.key))
        self._show_wording()
        self.assist_changed.emit()

    def refresh_student(self) -> None:
        res = result_for(self.s, self.key)
        self.codes.show_result(self.editor(), res, self.s.name_of(self.key))
        self._score(res)

    def _score(self, res) -> None:
        s, key = self.s, self.key
        g, e = s.group_of(key), s.entry(key)
        done = is_done(s, key)
        self.state.setText("Done" if done else "In progress" if s.state(key).has_work() or g
                           else "Not started")
        self.who.setText(f"<b>{s.name_of(key)}</b>" + (f", Canvas ID {e.id}" if e and e.id else ""))
        self.done_btn.setVisible(not done)
        self.undone_btn.setVisible(done)
        self._group_box(g)
        flags = list(res.warnings)
        scale = self.session.assignment_scale(s.course_id, s.assignment_id)
        if scale and scale[1] and res.total_c > scale[1] * 100 and res.total_c <= res.max_c:
            flags.append(f"Above the assignment's points: {fmt_grade(res.total_c)} of "
                         f"{scale[1]:g}.")
        notes = list(flags)
        if not s.state(key).has_work() and not g and e and (e.grade or e.comments):
            notes.append(f"The grade file already has {'a grade of ' + e.grade if e.grade else 'a comment'} "
                         "for this student; exporting after marking done replaces it.")
        self.score_view.show_result(res, comment_for(s, key, res), notes, bool(flags))
        self.refresh_late_card()

    def _group_box(self, g) -> None:
        self.group_box.setVisible(g is not None)
        clear(self.group_members)
        if g is None:
            return
        self.group_title.setText(g.name)
        self._group_box_controls(g)

    def edit_rubric(self) -> None:
        """The rubric in the editor. Back from it, Grade setup starts this session
        again, which offers the new version when the rubric changed."""
        if self.s is None:
            return
        self.save_now()
        pick = (str(self.s.grade_file), self.s.rubric_file)
        self.win.go("rubric_editor", path=Path(self.s.rubric_file),
                    back=("grade_setup", {"pick": pick, "start": True}))

    # ---- export, post, summary ----
    def export(self) -> None:
        s = self.s
        done = [k for k in s.keys if is_done(s, k)]
        if not done:
            self.tell(self, "Nothing to export yet",
                      "Only students marked done are written. Mark at least one student done.")
            return
        rest = len(s.keys) - len(done)
        if rest and not self.ask(self, "Export done students only?",
                                 f"{len(done)} of {len(s.keys)} students are done and will be "
                                 f"written to {s.grade_file.name}. The other {rest} are left "
                                 "exactly as they are in the file.",
                                 f"Export {len(done)} grades", "Cancel"):
            return
        self.save_now()
        try:
            r = export_grades(s)
        except FileChanged:
            if not self.ask(self, "The grade file changed",
                            f"{s.grade_file.name} was changed by another program after Painter "
                            "read it. Write the done students' grades and comments over it? The "
                            "rest of the file stays as it is now.", "Write over it", "Cancel"):
                return
            try:
                r = export_grades(s, overwrite=True)
            except EXPORT_ERRORS as exc:
                self._not_exported(exc)
                return
        except EXPORT_ERRORS as exc:
            self._not_exported(exc)
            return
        self._exported(r)

    def _not_exported(self, exc) -> None:
        """The grade file is as it was: written whole or not at all."""
        if isinstance(exc, FileChanged):
            why = "It was changed by another program just now. Export again."
        elif isinstance(exc, PermissionError):
            why = "It's open in another program, or being synced. Close it there and export again."
        else:
            why = str(exc).split(": ", 1)[-1]
        self.banner.clear_actions()
        self.banner.set("error", f"Nothing was written to {self.s.grade_file.name}", why)
        self.banner.add_action(button("Try again", "link", self.export))

    def _exported(self, r) -> None:
        if r.problems:
            self.banner.set("error", "Nothing was written: fix these first", "\n".join(r.problems))
            return
        self.banner.set("ok", f"Wrote {len(r.written)} grade{'s' * (len(r.written) != 1)} to "
                        f"{self.s.grade_file.name}",
                        f"{r.left} student{'s' * (r.left != 1)} left as they were. "
                        "Next: post the file to Canvas.")
        self.banner.clear_actions()
        self.banner.add_action(button("Post these grades", "link", self.post))
        self.refresh_list()

    def post(self) -> None:
        path = str(self.s.grade_file)
        if self.session.course is None or self.session.canvas is None:
            self.banner.set("info", "Connect and choose the course to post",
                            "Posting needs Canvas: connect in Settings and choose the course, "
                            "then use Post grades with this file.")
            return
        self.win.go("grades_pick")
        pick = self.win.views["grades_pick"]
        pick.add([path])


def submissions_folder(st, course_id, assignment_id) -> Path | None:
    """Where the submissions pane looks: a folder chosen for this assignment; else
    one holding the assignment's folder; else the course's folder as it is, so the
    pane can offer other assignments' downloads."""
    chosen = st.submission_folders.get(str(assignment_id), "")
    if chosen and Path(chosen).is_dir():
        return Path(chosen)
    course = st.submission_roots.get(str(course_id), "")
    found = find_root([course, st.download_folder], assignment_id)
    if found is not None:
        return found
    return next((Path(p) for p in (course, st.download_folder) if p and Path(p).is_dir()), None)
