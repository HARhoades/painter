"""Grade student submissions, step 1: the grade file and the rubric (rubric grading G3).

Starting opens the saved session for that file and rubric, or a new one.
A new session for a file that already has grades offers to rebuild it from
the latest grading record and the grade file; a saved session whose rubric
file has changed since asks which rubric to grade with.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFileDialog, QListWidget, QListWidgetItem, QMessageBox

from painter.errors import InvalidInput
from painter.gui.rubric_prefs import suggested_folder
from painter.gui.views import View
from painter.gui.widgets import (
    Banner, Card, SearchBox, button, heading, hbox, label, show_problem, words_match,
)
from painter.services.grade_flags import total_flag
from painter.services.grade_files import GradeFileError, find_grade_files, parse_grade_file
from painter.services.grading_rebuild import rebuild_session
from painter.services.grading_session import (
    SessionRequest, newer_safety_copy, open_session, set_safety_copy_aside, use_new_rubric,
)
from painter.services.rubric_authoring import close_gaps, same_id_conflicts
from painter.services.rubric_usage import grades_roots, scan_usage
from painter.storage.rubricfile import read_rubric_file
from painter.storage.rubriclib import has_gaps, read_doc
from painter.rubric.edit import renumber
from painter.errors import RubricFileError


def ask(parent, title: str, text: str, yes: str, no: str) -> bool:
    box = QMessageBox(QMessageBox.Question, title, text, parent=parent)
    y = box.addButton(yes, QMessageBox.AcceptRole)
    box.addButton(no, QMessageBox.RejectRole)
    box.exec()
    return box.clickedButton() is y


def tell(parent, title: str, text: str) -> None:
    QMessageBox.information(parent, title, text)


def rebuild_text(session, report) -> str:
    name = session.name_of
    lines = []
    if report.from_record:
        lines.append(f"From the grading record: {len(report.from_record)} student(s), "
                     "with their groups and time.")
    if report.from_file:
        lines.append(f"From the comments in the grade file: {len(report.from_file)} student(s).")
    for nr in report.not_rebuilt:
        lines.append(f"Not rebuilt: {nr.name}: {nr.reason}.")
    for group in report.likely_groups:
        lines.append("Likely a group (same codes): " + ", ".join(name(k) for k in group) + ".")
    lines += report.warnings
    return "\n".join(lines) or "Nothing to rebuild."


class GradeSetupView(View):
    name = "grade_setup"
    section = "grading"
    title = "Grade student submissions"
    needs_canvas = False          # grading is offline; the course comes from the file

    def __init__(self, win):
        super().__init__(win)
        self.page.addWidget(heading(
            "Grade student submissions", "Pick a grade file and the rubric to grade it with. Your "
            "work is saved as you go; nothing reaches Canvas until you post the file.")[0])
        self.page.addWidget(self._resume_card())
        self.page.addWidget(self._file_card())
        self.page.addWidget(self._rubric_card())
        self.scale = Banner()                    # the rubric's total against the assignment's
        self.page.addWidget(self.scale)
        self.banner = Banner()
        self.page.addWidget(self.banner)
        self.start_btn = button("Start grading", "primary", self.start)
        self.page.addLayout(hbox(self.start_btn, None))
        self.page.addStretch(1)
        self.grade_file: Path | None = None
        self.rubric_file: Path | None = None
        self.ask, self.tell = ask, tell            # replaced in tests
        self.compare = ""
        self._save_first = False                   # the session opened differs from its file

    # ---- the last pair ----
    def _resume_card(self) -> Card:
        self.resume = Card("primary")
        self.resume_text = label("", wrap=True)
        self.resume_btn = button("Resume grading", "primary", self.resume_last)
        self.resume.body.addLayout(hbox(self.resume_text, None, self.resume_btn, spacing=16))
        return self.resume

    def last_pair(self) -> tuple[Path, Path] | None:
        """The grade file and rubric graded last, if both are still there."""
        last = self.session.settings.last_grading or {}
        gf, rubric = last.get("grade_file"), last.get("rubric")
        if gf and rubric and Path(gf).is_file() and Path(rubric).is_file():
            return Path(gf), Path(rubric)
        return None

    def show_resume(self) -> None:
        pair = self.last_pair()
        self.resume.setVisible(pair is not None)
        if pair:
            try:
                title = read_rubric_file(pair[1]).rubric.title or pair[1].stem
            except RubricFileError:
                title = pair[1].name
            self.resume_text.setText(f"<b>Pick up where you left off</b><br>{pair[0].name} "
                                     f"graded with {title}")

    def resume_last(self) -> None:
        pair = self.last_pair()
        if pair:
            self.pick_file(pair[0])
            self.pick_rubric(pair[1])
            self.start()

    # ---- grade files ----
    def _file_card(self) -> Card:
        card = Card()
        card.body.addLayout(hbox(label("1. Grade file", "h2"), None,
                                 button("Choose file…", "secondary", self.choose_file)))
        self.file_search = SearchBox("grade files (name, assignment, section)")
        self.file_search.textChanged.connect(self._filter_files)
        card.body.addWidget(self.file_search)
        self.files = QListWidget()
        self.files.setMinimumHeight(170)
        self.files.currentItemChanged.connect(self._file_picked)
        card.body.addWidget(self.files)
        self.file_note = label("", "muted", wrap=True)
        card.body.addWidget(self.file_note)
        return card

    def folders(self) -> list[tuple[Path, bool]]:
        out = [(self.session.grades_root, True)]
        out += [(Path(f), False) for f in (self.session.settings.course_folders or {}).values()]
        return out

    def scan_files(self) -> None:
        found: dict[str, Path] = {}
        for folder, deep in self.folders():
            for p in find_grade_files(folder, recursive=deep):
                if "_sessions" not in p.parts and "_records" not in p.parts:
                    found.setdefault(str(p.resolve()), p)
        self.files.blockSignals(True)
        self.files.clear()
        for p in found.values():
            self._add_file_item(p)
        self.files.blockSignals(False)
        self.file_note.setText("" if found else "No grade files in Painter's folder yet: make "
                               "them in Build grading templates, or choose a file.")
        self._filter_files()

    def _add_file_item(self, p: Path) -> QListWidgetItem:
        try:
            gf = parse_grade_file(p)
            text = (f"{p.name}   ·   {gf.assignment_title or gf.assignment_id}   ·   "
                    f"{gf.section_title or 'no section'}   ·   {len(gf.students)} students")
        except (GradeFileError, OSError, UnicodeDecodeError) as exc:
            text = f"{p.name}   ·   ✕ {str(exc).split(': ', 1)[-1]}"
        item = QListWidgetItem(text)
        item.setData(Qt.UserRole, str(p))
        self.files.addItem(item)
        return item

    def _filter_files(self, *_):
        q = self.file_search.text()
        for i in range(self.files.count()):
            it = self.files.item(i)
            it.setHidden(not words_match(q, it.text()))

    def choose_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose a grade file",
                                              str(self.session.grades_root), "Grade files (*.txt)")
        if path:
            self.pick_file(Path(path))

    def pick_file(self, path: Path) -> None:
        for i in range(self.files.count()):
            if Path(self.files.item(i).data(Qt.UserRole)) == Path(path):
                self.files.setCurrentRow(i)
                return
        self.files.setCurrentItem(self._add_file_item(Path(path)))

    def _file_picked(self, item, _prev=None):
        self.grade_file = Path(item.data(Qt.UserRole)) if item else None
        if not self.grade_file:
            return
        try:
            aid = str(parse_grade_file(self.grade_file).assignment_id)
        except (GradeFileError, OSError, UnicodeDecodeError):
            return
        last = (self.session.settings.rubric_choices or {}).get(aid)
        if last and Path(last).exists():
            self.pick_rubric(Path(last))
        self._show_scale()

    # ---- rubrics ----
    def _rubric_card(self) -> Card:
        card = Card()
        self.edit_btn = button("Edit", "", self.edit_rubric, "Open the rubric in the editor")
        card.body.addLayout(hbox(label("2. Rubric", "h2"), None, self.edit_btn,
                                 button("Choose file…", "secondary", self.choose_rubric)))
        self.rubric_folder = label("", "muted", wrap=True)
        self.use_suggested = button("", "link", self._use_suggested)
        card.body.addLayout(hbox(self.rubric_folder, self.use_suggested, None))
        self.rubrics = QListWidget()
        self.rubrics.setMinimumHeight(140)
        self.rubrics.currentItemChanged.connect(self._rubric_picked)
        card.body.addWidget(self.rubrics)
        return card

    def scan_rubrics(self) -> None:
        folder = (self.session.settings.rubric_library or "").strip()
        suggestion = suggested_folder(self.session.settings)
        self.use_suggested.setVisible(not folder and bool(suggestion))
        self.use_suggested.setText(f"Use {suggestion}")
        self.rubrics.blockSignals(True)
        self.rubrics.clear()
        if not folder:
            self.rubric_folder.setText("No rubric folder chosen yet (Settings › Rubrics). "
                                       "You can still choose a rubric file.")
        elif not Path(folder).is_dir():
            self.rubric_folder.setText(f"The rubric folder isn't there: {folder}. Choose it "
                                       "again in Settings › Rubrics; Painter won't use another.")
        else:
            self.rubric_folder.setText(f"From {folder}")
            for p in sorted(Path(folder).glob("*.json")):
                self._add_rubric_item(p)
        self.rubrics.blockSignals(False)

    def _add_rubric_item(self, p: Path) -> QListWidgetItem:
        try:
            check = read_rubric_file(p)
            r = check.rubric
            codes = sum(len(c.codes) for c in r.categories)
            state = "ready" if check.ok else f"✕ {len(check.errors)} to fix"
            text = f"{r.title or p.stem}   ·   {codes} codes, {r.max_c / 100:g} points   ·   {state}"
        except RubricFileError as exc:
            text = f"{p.name}   ·   ✕ {str(exc).split(': ', 1)[-1]}"
        item = QListWidgetItem(text)
        item.setData(Qt.UserRole, str(p))
        self.rubrics.addItem(item)
        return item

    def _use_suggested(self):
        path = Path(suggested_folder(self.session.settings))
        path.mkdir(parents=True, exist_ok=True)
        self.session.settings.rubric_library = str(path)
        self.session.save()
        self.scan_rubrics()

    def choose_rubric(self):
        start = self.session.settings.rubric_library or str(Path.home())
        path, _ = QFileDialog.getOpenFileName(self, "Choose a rubric", start, "Rubrics (*.json)")
        if path:
            self.pick_rubric(Path(path))

    def pick_rubric(self, path: Path) -> None:
        for i in range(self.rubrics.count()):
            if Path(self.rubrics.item(i).data(Qt.UserRole)) == Path(path):
                self.rubrics.setCurrentRow(i)
                return
        self.rubrics.setCurrentItem(self._add_rubric_item(Path(path)))

    def _rubric_picked(self, item, _prev=None):
        self.rubric_file = Path(item.data(Qt.UserRole)) if item else None
        self.edit_btn.setEnabled(self.rubric_file is not None)
        self._show_scale()

    def _show_scale(self) -> None:
        """Yellow when the rubric's total isn't the assignment's points, once Canvas
        has given them (they're kept with the saved assignment list)."""
        flag = ""
        try:
            if self.grade_file and self.rubric_file:
                gf = parse_grade_file(self.grade_file)
                course = gf.course_id or (self.session.course.id if self.session.course
                                          else None)
                scale = self.session.assignment_scale(course, gf.assignment_id)
                rubric = read_rubric_file(self.rubric_file).rubric
                if scale and rubric:
                    flag = total_flag(rubric.max_c / 100, *scale)
        except (GradeFileError, RubricFileError, OSError, UnicodeDecodeError):
            pass                                 # said where they're listed
        self.scale.set("attention" if flag else "info", "Check this" if flag else "",
                       flag[:1].upper() + flag[1:])

    def edit_rubric(self) -> None:
        """The chosen rubric in the editor; back here afterwards, with both still picked."""
        if not self.rubric_file:
            self.banner.set("info", "Pick a rubric first")
            return
        back = ("grade_setup", {"pick": (str(self.grade_file) if self.grade_file else None,
                                         str(self.rubric_file))})
        self.win.go("rubric_editor", path=self.rubric_file, back=back)

    # ---- going ----
    def settings_closed(self, changed: set[str]) -> None:
        """The lists follow a folder changed in Settings."""
        if "course_folders" in changed:
            self.scan_files()
        if "rubric_library" in changed:
            self.scan_rubrics()

    def enter(self, pick=None, start=False, compare="", **kw):
        self.compare = compare                    # an answer to look at once it opens
        self.banner.set("info")
        self.scan_files()
        self.scan_rubrics()
        self.show_resume()
        self.edit_btn.setEnabled(self.rubric_file is not None)
        if pick:                                   # back from the rubric editor
            gf, rubric = pick
            if gf:
                self.pick_file(Path(gf))
            self.pick_rubric(Path(rubric))
            if start and self.grade_file and self.rubric_file:
                QTimer.singleShot(0, self.start)     # once this screen is showing

    def request(self) -> SessionRequest:
        course, canvas = self.session.course, self.session.canvas
        return SessionRequest(self.grade_file, self.rubric_file,
                              course_id=course.id if course else None,
                              course_name=course.name if course else "",
                              host=canvas.base.split("//", 1)[-1] if canvas else "",
                              term=course.term if course else "",
                              root=self.session.grades_root)

    def start(self):
        if not self.grade_file or not self.rubric_file:
            self.banner.set("info", "Pick a grade file and a rubric first")
            return
        if not self._rubric_ok():
            return
        try:
            opened = self._open()
        except InvalidInput as exc:
            show_problem(self.banner, exc)
            return
        s = opened.session
        self._rubric_change(opened)
        report = None
        if opened.can_rebuild and self.ask(
                self, "Rebuild from what's there?",
                f"{self.grade_file.name} already has grades or comments. Rebuild the grading "
                "from the latest grading record and the comments in the file? Anyone whose "
                "comment doesn't match the rubric exactly is left not started.",
                "Rebuild", "Start blank"):
            report = rebuild_session(s)
            self.tell(self, "Rebuilt", rebuild_text(s, report))
        if opened.missing:
            self.tell(self, "Students not in the file",
                      "These students have grading in the session but are no longer in the "
                      "grade file; their work is kept: " + ", ".join(opened.missing))
        choices = self.session.settings.rubric_choices or {}
        choices[str(s.assignment_id)] = str(self.rubric_file)
        self.session.settings.rubric_choices = choices
        self.session.settings.last_grading = {"grade_file": str(self.grade_file),
                                              "rubric": str(self.rubric_file)}
        self.session.save()
        compare, self.compare = self.compare, ""
        self.win.go("grade_session", session=s, report=report, compare=compare)
        if self._save_first or report is not None:
            self.win.views["grade_session"].save_now()       # says so if it can't

    def _open(self):
        """The session to grade in: a safety copy from when it couldn't be saved,
        if there's a newer one and the user wants it."""
        self._save_first = False
        opened = open_session(self.request())
        folder = self.session.recovery_dir
        copy = newer_safety_copy(opened.session, folder)
        if copy is None:
            return opened
        when = str(copy.get("updated") or "").replace("T", " ")[:16]
        if not self.ask(self, "Newer grading was kept",
                        f"Painter couldn't save this grading last time, so it kept a copy "
                        f"from {when}. Carry on from that copy, or from what was saved "
                        "before it?", "Use the newer copy", "Use the saved one"):
            set_safety_copy_aside(opened.session, folder)
            return opened
        self._save_first = True
        return open_session(self.request(), copy)

    def _rubric_ok(self) -> bool:
        """Before the first Start with a rubric: offer to close gaps in its code
        numbers (never afterwards: codes go into comments), and say when another
        rubric file has the same id. False: don't start."""
        try:
            check = read_rubric_file(self.rubric_file)
        except RubricFileError:
            return True                                     # open_session says why
        folder = self.session.settings.rubric_library
        twins = same_id_conflicts(Path(folder), self.rubric_file, check) if folder else []
        if twins and not self.ask(
                self, "Another rubric has the same id",
                f"{', '.join(p.name for p in twins)} has the id {check.rubric.id} too, with "
                "different codes. Rubrics with one id share grading sessions and saved notes.",
                "Use it anyway", "Cancel"):
            return False
        if check.rubric.source_format == "page" or not check.ok:
            return True
        doc = read_doc(self.rubric_file)
        if not has_gaps(doc):
            return True
        s = self.session.settings
        usage = scan_usage(s, grades_roots(s, self.session.grades_root)).of(
            self.rubric_file, check.rubric.id)
        if usage.in_use:
            return True
        plan = renumber(doc).plan
        if self.ask(self, "Close the gaps in code numbers first?",
                    "This rubric hasn't been graded with yet, and its codes have gaps: "
                    + ", ".join(f"{a} → {b}" for a, b in plan.items())
                    + ". Once you grade with it, codes stay as they are (they go into "
                    "comments). Renumber now?", "Renumber", "Not now"):
            try:
                close_gaps(self.rubric_file, usage)
            except (InvalidInput, RubricFileError, OSError) as exc:
                show_problem(self.banner, exc)
                return False
        return True

    def _rubric_change(self, opened) -> None:
        change = opened.rubric_change
        if change is None:
            return
        gone = (" Codes no longer in it are dropped from every student: "
                + ", ".join(change.removed) + ".") if change.removed else ""
        if self.ask(self, "The rubric file has changed",
                    "This session was started with an earlier version of "
                    f"{self.rubric_file.name}. Grade with the file as it is now?{gone}",
                    "Use the new rubric", "Keep the session's copy"):
            dropped = use_new_rubric(opened.session, change)
            self._save_first = True
            if dropped:
                self.tell(self, "Codes dropped", "\n".join(dropped))
