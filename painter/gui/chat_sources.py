"""Adding something from the open course to a conversation: a grade file, the class list,
or submissions already downloaded. Painter reads them; the model gets a copy."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMenu

from painter.domain.roster import Roster
from painter.errors import PainterError
from painter.gui.chat_inputs import Picker
from painter.gui.widgets import button, show_problem
from painter.gui.worker import TaskRunner
from painter.services import ai_categories as cats
from painter.services import ai_course
from painter.services.grade_files import GradeFileError, find_grade_files, parse_grade_file
from painter.services.submission_files import index_submissions, other_assignments


def course_menu(pane) -> QMenu:
    menu, here = QMenu(pane), pane.session.course is not None
    menu.addAction("Grade file…", lambda: open_picker(pane, GradeFilePicker))
    for text, picker in (("Class list…", ClassListPicker), ("Submissions…", DownloadPicker)):
        menu.addAction(text, lambda p=picker: open_picker(pane, p)).setEnabled(here)
    if not here:
        menu.addSeparator()
        menu.addAction("Choose a course for the other two").setEnabled(False)
    return menu


def open_picker(pane, picker) -> None:
    pane.dialog = d = picker(pane)
    d.open()


class GradeFilePicker(Picker):
    """The open course's grade files; all of them if no course is open."""

    def __init__(self, pane):
        super().__init__(pane, "A grade file", "Its students, grades and comments. The model gets "
                         "a copy; your file isn't changed.", "grade files", "Add the grade file")
        self.pane = pane
        s, seen, rows = pane.session, set(), []
        course = s.course.id if s.course else None
        own = [Path(f) for k, f in (s.settings.course_folders or {}).items()
               if course is None or str(k) == str(course)]
        for folder, deep in [(s.grades_root, True), *((f, False) for f in own)]:
            for p in find_grade_files(folder, recursive=deep):
                if p.resolve() in seen or {"_sessions", "_records"} & set(p.parts):
                    continue
                seen.add(p.resolve())
                try:
                    gf = parse_grade_file(p)
                except (GradeFileError, OSError, UnicodeDecodeError):
                    continue
                if course is None or gf.course_id in (None, course):
                    rows.append((f"{gf.assignment_title or p.name}  ·  "
                                 f"{gf.section_title or 'no section'}  ·  {p.name}", str(p)))
        self.fill(sorted(rows, key=lambda r: r[0].casefold()))
        if not rows:
            self.banner.set("info", "There are no grade files for this course yet")

    def choose(self) -> None:
        if self.value() is not None:
            self.pane.add_paths([self.value()], cats.GRADED, "it has students' grades")
            self.accept()


class ClassListPicker(Picker):
    """The whole course, or one of its sections."""

    def __init__(self, pane):
        self.course = pane.session.course
        super().__init__(pane, "The class list", f"{self.course.name}. Names, Canvas ids, "
                         "sections and instructors: no grades.", "sections", "Add the class list")
        self.pane, self.session, self.roster = pane, pane.session, None
        self.refresh_btn = button("Refresh the list", "link", self.refresh)
        self.foot.insertWidget(0, self.refresh_btn)
        self.runner = TaskRunner(self)
        self.runner.finished.connect(self._got)
        self.runner.failed.connect(self._failed)
        try:
            self._show(Roster.from_data(self.session.cached("rosters", self.course.id).data))
        except (KeyError, TypeError, ValueError, AttributeError):    # none kept, or damaged
            self.refresh()

    def _show(self, roster) -> None:
        self.roster = roster
        n = len(roster.users)
        rows = [(f"{s.get('name', '')}  ·  {len(roster.users_of_section[s['id']])} students",
                 s["id"]) for s in roster.sections]
        self.fill([(f"Whole course  ·  {n} students", 0), *rows])

    def refresh(self) -> None:
        if not self.runner.running:
            self.refresh_btn.setEnabled(False)
            self.banner.set("info", "Asking Canvas for the class list…")
            self.runner.start(Roster.load, self.session.task_canvas(), self.course.id)

    def _got(self, roster) -> None:
        self.refresh_btn.setEnabled(True)
        self.banner.set("info")
        self.session.remember("rosters", self.course.id, roster.to_data())
        self._show(roster)

    def _failed(self, exc) -> None:
        self.refresh_btn.setEnabled(True)
        show_problem(self.banner, exc)

    def choose(self) -> None:
        sid = self.value()
        if sid is None or self.roster is None:
            return
        section = self.roster.section_by_id.get(sid, {}).get("name", "")
        self.pane.add_text(f"Class list - {section or self.course.name}.csv",
                           ai_course.class_list(self.roster, sid or None), ai_course.WHY)
        self.accept()

    def reject(self) -> None:
        self.runner.cancel()
        super().reject()


class DownloadPicker(Picker):
    """An assignment whose submissions are on this computer; its files come next."""

    def __init__(self, pane):
        s = pane.session
        super().__init__(pane, "Submissions", f"{s.course.name}. Submissions you downloaded; the "
                         "next step lists the students' files.", "assignments", "Next")
        self.pane = pane
        roots = [s.settings.submission_roots.get(str(s.course.id), ""), s.settings.download_folder,
                 s.settings.course_folders.get(str(s.course.id), "")]
        found = {str(p): (name, str(p)) for r in roots if r
                 for name, p in other_assignments(Path(r))}
        self.fill(sorted(found.values()))
        if not found:
            self.banner.set("info", "No downloaded submissions were found for this course",
                            "Download them first, or use Add files if they're somewhere else.")

    def choose(self) -> None:
        if self.value() is None:
            return
        folder = Path(self.value())
        files = ai_course.submitted(index_submissions(folder, int(folder.name.rsplit("_", 1)[1])))
        self.accept()
        self.pane.dialog = d = FilesPicker(self.pane, files, folder.name.rsplit("_", 1)[0])
        d.open()


class FilesPicker(Picker):
    """Files students submitted: any number of them."""

    def __init__(self, pane, files, title: str):
        super().__init__(pane, title, "Tick what the model should read. Long files use up what it "
                         "can take in.", "students and files", "Add")
        self.pane = pane
        self.list.itemChanged.connect(lambda _: self._buttons())
        self.fill([(x.name, x) for x in files])
        for i in range(self.list.count()):
            it = self.list.item(i)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Unchecked)
        self.foot.insertWidget(0, button("Tick all shown", "link", self.tick_shown))

    def tick_shown(self) -> None:
        for i in range(self.list.count()):
            if not self.list.item(i).isHidden():
                self.list.item(i).setCheckState(Qt.Checked)

    def ticked(self) -> list:
        items = [self.list.item(i) for i in range(self.list.count())]
        return [it.data(Qt.UserRole) for it in items if it.checkState() == Qt.Checked]

    def _buttons(self) -> None:
        n = len(self.ticked())
        self.yes.setText(f"Add {n} file{'s' * (n != 1)}" if n else "Add")
        self.yes.setEnabled(bool(n))

    def choose(self) -> None:
        if self.ticked():
            add_submitted(self.pane, self.ticked())
            self.accept()


def add_submitted(pane, files) -> None:
    names, bad = {}, []
    for x in files:
        try:
            names[ai_course.on_disk(x)] = x.name
        except (PainterError, OSError) as exc:
            bad.append(f"{x.name}: {exc}")
    pane.add_paths(list(names), cats.SUBMISSION, "it is a student's work", names)
    if bad:
        pane.banner.set("attention", "Some files couldn't be taken out of their archive",
                        "\n".join(bad))


def pick_submitted(pane, files, title: str) -> None:
    """One file is added; of more, the user ticks which."""
    if len(files) == 1:
        add_submitted(pane, files)
        return
    pane.dialog = d = FilesPicker(pane, files, title)
    d.open()
