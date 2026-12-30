"""Settings › Rubrics: the rubric folder (beside the quiz library, not in it), and
how the Grade screen arranges its panes."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QButtonGroup, QRadioButton

from painter.gui.open_rules import OpenRulesEditor
from painter.gui.widgets import (
    Banner, Card, FolderPicker, button, hbox, label, show_source_folder,
)
from painter.services.submission_files import rules_from

LAYOUTS = (
    ("columns", "Side by side",
     "Students, submissions, rubric and score in four columns. Best on a wide screen "
     "(about 1,600 pixels or more)."),
    ("stacked", "Stacked",
     "Students, rubric and score in a row, with the submissions full width underneath. "
     "For narrower screens, such as a laptop with display scaling."),
    ("grid", "Grid",
     "Students and rubric in the top row; the submissions and the score underneath. "
     "More room for the rubric and the file on a narrower screen."),
)

HINT = ("Where your rubric files are kept (.json, Painter's format or the browser "
        "grader's). Rubrics hold no student data, so the folder can be on OneDrive or in "
        "git. It's a folder of its own: keep it beside the quiz library, not inside it.")


def suggested_folder(settings) -> str:
    """A Rubrics folder beside the quiz library, if a library is set."""
    lib = (settings.quiz_library or "").strip()
    return str(Path(lib).parent / "Rubrics") if lib else ""


class RubricPrefs(Card):
    """The card; the folder is saved as soon as it's typed or chosen."""

    def __init__(self, session):
        super().__init__(padding=22)
        self.session = session
        self.body.addWidget(label("Rubrics", "h2"))
        self.body.addWidget(label("<b>Rubric folder</b>"))
        self.folder = FolderPicker("Choose the rubric folder")
        self.folder.changed.connect(self._save)
        self.body.addWidget(self.folder)
        self.where = Banner()
        self.body.addWidget(self.where)
        self.suggest = button("", "link", self._use_suggestion)
        self.body.addLayout(hbox(self.suggest, None))
        self.body.addWidget(label(HINT, "muted", wrap=True))
        self.body.addWidget(label("<b>Grade screen layout</b>"))
        self.layouts = QButtonGroup(self)
        self.layout_buttons: dict[str, QRadioButton] = {}
        for value, name, text in LAYOUTS:
            rb = QRadioButton(name)
            rb.setAccessibleName(f"Grade screen layout: {name}")
            self.layouts.addButton(rb)
            self.layout_buttons[value] = rb
            rb.toggled.connect(lambda on, v=value: on and self._save_layout(v))
            self.body.addWidget(rb)
            self.body.addWidget(label(text, "muted", wrap=True))
        self.body.addWidget(label("<b>Submissions: open first</b>"))
        self.body.addWidget(label(
            "Which of a student's files opens first in the Grade screen, for every "
            "assignment: the first rule that matches one of their files wins (nearest "
            "their folder, then the largest). An assignment's own rules, set by "
            "right-clicking a file in the submissions pane, are tried before these.",
            "muted", wrap=True))
        self.open_rules = OpenRulesEditor()
        self.open_rules.changed.connect(self._save_rules)
        self.body.addWidget(self.open_rules)

    def load(self) -> None:
        self.folder.blockSignals(True)
        self.folder.edit.blockSignals(True)
        self.folder.set_path(self.session.settings.rubric_library)
        self.folder.edit.blockSignals(False)
        self.folder.blockSignals(False)
        show_source_folder(self.where, self.session.settings.rubric_library, "rubrics")
        rb = self.layout_buttons.get(self.session.settings.grade_layout,
                                     self.layout_buttons["columns"])
        rb.blockSignals(True)
        rb.setChecked(True)
        rb.blockSignals(False)
        self.open_rules.set_rules(rules_from(self.session.settings.open_first_default))
        self._show_suggestion()

    def _show_suggestion(self):
        s = suggested_folder(self.session.settings)
        self.suggest.setText(f"Use {s}")
        self.suggest.setVisible(bool(s) and not self.session.settings.rubric_library)

    def _use_suggestion(self):
        path = Path(suggested_folder(self.session.settings))
        path.mkdir(parents=True, exist_ok=True)
        self.folder.set_path(str(path))

    def _save(self, text: str):
        text = text.strip()
        self.session.settings.rubric_library = str(Path(text)) if text else ""
        self.session.save()
        show_source_folder(self.where, text, "rubrics")
        self._show_suggestion()

    def _save_rules(self) -> None:
        self.session.settings.open_first_default = [r.to_data() for r in
                                                    self.open_rules.rules()]
        self.session.save()

    def _save_layout(self, value: str) -> None:
        self.session.settings.grade_layout = value
        self.session.save()
