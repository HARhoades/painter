"""One module per screen. Each view is a QWidget the main window shows in
its stack; enter(**kw) is called every time it is shown."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QWidget

from painter.gui.widgets import scroll_page


class View(QWidget):
    name = ""
    section = None            # which sidebar task it belongs to: "download" | "gradefiles" | "rubrics" | "grading" | "grades" | "quizzes" | "ask" | None
    title = "Painter"
    needs_canvas = True       # False: works offline, before connecting (quiz drafts)
    assist_changed = Signal()  # what assist() says is different now

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.session = win.session
        self.area, self.page = scroll_page(self)

    def enter(self, **kw) -> None:
        pass

    def assist(self):
        """What Model assistance needs to stand beside this screen (gui/assist.Assist),
        or None if it doesn't here."""
        return None

    def beside(self, on: bool) -> None:
        """Model assistance opened beside this screen, or closed."""

    def unsaved_ok(self, closing: bool = False) -> bool:
        """Called before the window shows another screen: False stays here
        (the view has asked about, and kept, changes not saved yet)."""
        return True

    def save_or_recover(self) -> str:
        """After an unexpected error: save what can be saved without asking. A
        sentence for the message saying what was kept, or ""."""
        return ""

    def leave_ok(self) -> bool:
        """False to keep the user here (e.g. a run is going)."""
        return True

    def settings_opened(self) -> None:
        """Settings is opening in a window over this screen, which stays as it is."""

    def settings_closed(self, changed: set[str]) -> None:
        """The Settings window closed; changed: the names of the Settings fields
        (painter.config.Settings) that are different now. Refresh what uses them."""


def all_views():
    """Every screen, in the order they're added to the stack."""
    from painter.gui.views.ask_model import AskModelView
    from painter.gui.views.connect import ConnectView
    from painter.gui.views.home import HomeView
    from painter.gui.views.download_done import DownloadDoneView
    from painter.gui.views.download_run import DownloadRunView
    from painter.gui.views.download_setup import DownloadSetupView
    from painter.gui.views.grade_files_make import GradeFilesMakeView
    from painter.gui.views.grade_session import GradeSessionView
    from painter.gui.views.grade_setup import GradeSetupView
    from painter.gui.views.grades_pick import GradesPickView
    from painter.gui.views.grades_preview import GradesPreviewView
    from painter.gui.views.grades_result import GradesResultView
    from painter.gui.views.grades_review import GradesReviewView
    from painter.gui.views.quiz_editor import QuizEditorView
    from painter.gui.views.quiz_push import QuizPushView
    from painter.gui.views.quizzes_library import QuizzesLibraryView
    from painter.gui.views.rubric_editor import RubricEditorView
    from painter.gui.views.rubrics_library import RubricsLibraryView
    return [ConnectView, HomeView, DownloadSetupView, DownloadRunView, DownloadDoneView,
            GradeFilesMakeView, RubricsLibraryView, RubricEditorView, GradeSetupView, GradeSessionView, GradesPickView, GradesPreviewView, GradesReviewView,
            GradesResultView, QuizzesLibraryView, QuizEditorView, QuizPushView,
            AskModelView]
