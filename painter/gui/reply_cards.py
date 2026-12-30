"""The files in an answer, a card each. A file of a category Painter can read gets that
category's buttons; any other can be looked at, copied and saved.

Nothing in a file is opened or run, and nothing is saved until a button is pressed.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QPlainTextEdit, QVBoxLayout

from painter.gui.chat_text import as_typed
from painter.gui.widgets import Card, FoldButton, Pill, button, hbox, label
from painter.rubric.model import fmt_grade
from painter.rubric.outline import outline
from painter.services.ai_replies import (
    NOT_ONE, PROBLEMS, READY, STUDENT_BLOCK, ReplyFile,
)

FIRST = 4                              # problems shown before the rest are folded away


class LookDialog(QDialog):
    def __init__(self, parent, name: str, text: str):
        super().__init__(parent)
        self.setWindowTitle(name)
        self.resize(760, 620)
        lay = QVBoxLayout(self)
        self.text = QPlainTextEdit(text)
        self.text.setObjectName("filetext")
        self.text.setReadOnly(True)
        lay.addWidget(self.text, 1)
        lay.addLayout(hbox(None, button("Close", "primary", self.accept)))


def lines(items) -> str:
    return "\n".join(f"• {t}" for t in items)


class FileCard(Card):
    """Any file: Look, Copy, Save."""

    def __init__(self, pane, x, f: ReplyFile):
        super().__init__(padding=14)
        self.pane, self.x, self.f = pane, x, f
        self.dialog = None
        self.head()
        self.actions()

    def head(self) -> None:
        name = as_typed(self.f.found.file_name, "h2")
        pill = None if self.f.found.closed else Pill("check", "Not complete")
        self.body.addLayout(hbox(name, pill, None) if pill else hbox(name, None))
        n = self.f.found.text.count("\n") + 1
        self.body.addWidget(label(f"{n:,} line{'s' * (n != 1)}", "muted"))

    def actions(self) -> None:
        self.body.addLayout(hbox(*self.plain_buttons(), None, spacing=14))

    def plain_buttons(self) -> list:
        f = self.f.found
        return [button("Look", "link", self.look),
                button("Copy", "link", lambda: QApplication.clipboard().setText(f.text)),
                button("Save as…", "link", lambda: self.pane.save_text(f.text, f.file_name))]

    def look_text(self) -> str:
        return self.f.found.text

    def look(self) -> None:
        self.dialog = LookDialog(self, self.f.found.file_name, self.look_text())
        self.dialog.open()


class RubricCard(FileCard):
    """A rubric, or what should have been one."""

    def head(self) -> None:
        r, f = self.f.rubric, self.f.found
        if r is None:                              # cut off, so it wasn't read
            self.body.addLayout(hbox(label("Rubric", "h2"), Pill("check", "Not complete"), None))
            self.body.addWidget(label("The answer ended before the rubric did. Continue asks "
                                      "for the rest.", "muted", wrap=True))
            return
        n = len(r.errors)
        pill = {READY: ("ok", "Ready"), PROBLEMS: ("bad", f"{n} problem{'s' * (n != 1)}"),
                NOT_ONE: ("check", "Not a rubric Painter can read")}[r.state]
        title = r.rubric.title if r.rubric else ""
        self.body.addWidget(as_typed(title or "Rubric", "h2"))
        self.body.addLayout(hbox(Pill(*pill), None))
        if r.state == NOT_ONE:
            self.body.addWidget(as_typed(r.why))
            return
        cats, codes = len(r.rubric.categories), len(r.rubric.codes)
        points = "no total" if r.rubric.total_points_c is None else \
            f"{fmt_grade(r.rubric.total_points_c)} points"
        self.body.addWidget(label(f"{points} · {cats} categor{'ies' if cats != 1 else 'y'} · "
                                  f"{codes} code{'s' * (codes != 1)}", "muted"))
        if r.errors:
            self.body.addWidget(as_typed(lines(r.errors[:FIRST])))
            self._fold(f"{n - FIRST} more", r.errors[FIRST:])
        self._fold(f"{len(r.notes)} to look at", r.notes)

    def _fold(self, title: str, items) -> None:
        if not items:
            return
        fold, text = FoldButton(title), as_typed(lines(items), "muted")
        text.setVisible(False)
        fold.toggled.connect(text.setVisible)
        self.body.addWidget(fold, 0, Qt.AlignLeft)
        self.body.addWidget(text)

    def actions(self) -> None:
        r, pane = self.f.rubric, self.pane
        saved = pane.saved_at(self.x, self.f)
        if saved:
            self.body.addWidget(as_typed(f"Saved to your rubrics as {saved.name}", "muted"))
        beside = pane.assist is not None
        if r is not None and r.state != NOT_ONE and pane.conv.about:
            on = beside and pane.assist.showing(pane.conv, self.x, self.f)
            b = button("✓ Showing in the outline" if on else "Show in the outline" if beside
                       else "Show the changes in the rubric", "secondary",
                       lambda: pane.show_changes(self.x, self.f),
                       "" if on else "Marks what it would change. Nothing changes until you "
                       "accept it")
            b.setEnabled(not on)
            self.body.addLayout(hbox(b, None))
        if r is not None and r.state != NOT_ONE and not beside:
            row = [button("Open in the rubric editor", "secondary",
                          lambda: pane.open_rubric(self.x, self.f),
                          "" if saved else "Saves it to your rubrics as a new file first")]
            if r.state == READY:
                row.append(button("Grade with it", "", lambda: pane.grade_with(self.x, self.f)))
            self.body.addLayout(hbox(*row, None))
        links = self.plain_buttons()
        if r is not None and r.state != NOT_ONE and not saved:
            links.insert(0, button("Save as a new rubric" if beside else "Save to rubrics", "link",
                                   lambda: pane.keep_rubric(self.x, self.f)))
        self.body.addLayout(hbox(*links, None, spacing=14))
        if r is not None and r.state != READY:
            self.body.addLayout(hbox(button(
                "Ask the model to fix this", "", lambda: pane.ask_to_fix(r),
                "Writes the message for you to read and send"), None))

    def look_text(self) -> str:
        r = self.f.rubric
        if r is None or r.rubric is None:
            return self.f.found.text
        return "\n".join([*outline(r.rubric), "", "===== The file, as the model wrote it =====",
                          self.f.found.text])


class GradesCard(FileCard):
    """A grade file. It's compared with your grading; saving it is never offered as the
    way to use it, because its grading record would be lost."""

    def head(self) -> None:
        text = self.f.found.text
        n = len(STUDENT_BLOCK.findall(text))
        self.body.addWidget(label("Grade file", "h2"))
        self.body.addWidget(label(f"{n} student{'s' * (n != 1)}", "muted"))
        if not self.f.grades:
            self.body.addWidget(label("The answer ended before the file did. Continue asks for "
                                      "the rest.", "muted", wrap=True))

    def actions(self) -> None:
        if self.f.grades:
            self.body.addLayout(hbox(button(
                "Compare with your notes", "secondary",
                lambda: self.pane.show_changes(self.x, self.f),
                "Shows what it words differently. You choose what goes into your notes"), None))
        super().actions()
        self.body.addWidget(label("Posting a saved copy would work, but its grading couldn't be "
                                  "rebuilt afterwards.", "muted", wrap=True))


def card_for(pane, x, f: ReplyFile, category: str) -> FileCard:
    """The card for a file, by the category its answer is read as."""
    if category == "grades" and STUDENT_BLOCK.search(f.found.text):
        return GradesCard(pane, x, f)
    cls = RubricCard if category == "rubric" and f.found.is_json else FileCard
    return cls(pane, x, f)
