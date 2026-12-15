"""Grading G10 in the window: saved notes for instructor-entered codes and for
adjustment reasons. A mixin for GradeSessionView (views/grade_session.py), kept
apart so that file stays readable; the notes are kept by
services/saved_notes.NoteBank, beside the rubric, shared by every section.

- Each instructor code's note field suggests its saved notes as you type, and its
  ★ button lists them (with their points), then "Save this note" and "Manage…".
- Each adjustment's reason does the same with the saved reasons.
- Choosing a note copies it in as if typed; nothing about scoring changes.
"""
from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QLineEdit, QListWidget, QMenu, QVBoxLayout,
)

from painter.gui.widgets import button, hbox, label
from painter.services.saved_notes import ADJUSTMENTS, NoteBank, names_in

MENU_TEXT = 60                       # a long note is cut to this many characters in the menu


def menu_text(note) -> str:
    text = note.text if len(note.text) <= MENU_TEXT else note.text[:MENU_TEXT - 1] + "…"
    return f"{text}   ({note.points})" if note.points else text


class NotesMixin:
    """Needs: self.s (Session), self.rows, self.adjust, self.ask, self.tell,
    self.banner. Call open_notes() after the rubric's rows are built."""

    def open_notes(self) -> None:
        self.bank = NoteBank(self.s.rubric_file, self.s.rubric.id)
        for code, row in self.rows.items():
            if row.fields is not None:
                row.notes_menu = lambda c=code: self.code_notes_menu(c)
                row.note_used.connect(self._note_used)
        self.adjust.notes_menu = self.reason_menu
        self.adjust.reason_used.connect(lambda text: self._note_used(ADJUSTMENTS, text))
        self.refresh_saved()

    def refresh_saved(self) -> None:
        """Re-read the notes (another section or computer may have saved some)."""
        try:
            for code, row in self.rows.items():
                if row.fields is not None:
                    row.set_saved(self.bank.notes_for(code))
            self.adjust.set_saved(self.bank.notes_for(ADJUSTMENTS))
        except OSError:
            pass                                        # reported when saving is tried

    # ---- menus ----
    def code_notes_menu(self, code: str) -> QMenu:
        row = self.rows[code]
        return self._menu(code, row.n_edit.text(), row.p_edit.text(), row.fill,
                          f"{code} {self.s.rubric.codes[code].name}")

    def reason_menu(self, reason: str, points: str, fill) -> QMenu:
        return self._menu(ADJUSTMENTS, reason, points, fill, "Adjustment reasons")

    def _menu(self, code: str, text: str, points: str, fill, title: str) -> QMenu:
        menu = QMenu(self)
        notes = self.bank.notes_for(code)
        for n in notes:
            menu.addAction(menu_text(n)).triggered.connect(
                lambda _=False, n=n: self._choose(code, n, fill))
        if not notes:
            menu.addAction("No saved notes yet").setEnabled(False)
        menu.addSeparator()
        save = menu.addAction("☆ Save this note")
        save.setEnabled(bool(text.strip()) and not self.bank.has(code, text))
        save.triggered.connect(lambda: self.save_note(code, text, points))
        manage = menu.addAction("Manage…")
        manage.setEnabled(bool(notes))
        manage.triggered.connect(lambda: self.manage_notes(code, title))
        return menu

    def _choose(self, code: str, note, fill) -> None:
        fill(note.points, note.text)
        self._note_used(code, note.text)

    def _note_used(self, code: str, text: str) -> None:
        try:
            self.bank.use_note(code, text)
        except OSError:
            pass                                        # the count is only for the order

    # ---- saving ----
    def save_note(self, code: str, text: str, points: str = "") -> bool:
        """Save for every section: asks first if it names a student in this file."""
        people = [(e.name, e.id) for e in self.s.entries]
        named = names_in(text, people)
        if named and not self.ask(
                self, "Save a note that names a student?",
                f"This note mentions {', '.join(named)}. Saved notes are offered in every "
                "section graded with this rubric. Save it anyway?",
                "Save anyway", "Cancel"):
            return False
        try:
            self.bank.save_note(code, text, points)
        except OSError as exc:
            self.banner.set("error", "The note wasn't saved", str(exc))
            return False
        self.refresh_saved()
        self.banner.set("ok", "Note saved",
                        f"Offered for {code or 'adjustment reasons'} in every section graded "
                        "with this rubric.")
        return True

    def manage_notes(self, code: str, title: str) -> None:
        dlg = ManageNotes(self, self.bank, code, title)
        self.run_dialog(dlg)
        self.refresh_saved()

    @staticmethod
    def run_dialog(dlg: QDialog) -> None:              # replaced in tests
        dlg.exec()


class ManageNotes(QDialog):
    """One code's saved notes: change the text or points, or delete."""

    def __init__(self, parent, bank: NoteBank, code: str, title: str):
        super().__init__(parent)
        self.bank, self.code = bank, code
        self.setWindowTitle(f"Saved notes · {title}")
        lay = QVBoxLayout(self)
        lay.addWidget(label("Shared with every section graded with this rubric. Most used "
                            "first.", "muted", wrap=True))
        self.list = QListWidget()
        self.list.currentRowChanged.connect(self._picked)
        lay.addWidget(self.list)
        self.text = QLineEdit()
        self.text.setAccessibleName("Note")
        self.points = QLineEdit()
        self.points.setPlaceholderText("Points (optional)")
        self.points.setAccessibleName("Points")
        self.points.setMaximumWidth(140)
        lay.addLayout(hbox(self.text, self.points, spacing=8))
        self.update_btn = button("Save changes", "secondary", self.update_note)
        self.delete_btn = button("Delete", "link", self.delete_note)
        lay.addLayout(hbox(self.update_btn, self.delete_btn, None, spacing=12))
        box = QDialogButtonBox(QDialogButtonBox.Close)
        box.rejected.connect(self.reject)
        lay.addWidget(box)
        self.resize(560, 380)
        self.reload()

    def reload(self, row: int = 0) -> None:
        self.notes = self.bank.notes_for(self.code)
        self.list.clear()
        for n in self.notes:
            self.list.addItem(f"{menu_text(n)}   · used {n.uses}×")
        self.list.setCurrentRow(min(row, len(self.notes) - 1))
        self._picked(self.list.currentRow())

    def _picked(self, row: int) -> None:
        note = self.notes[row] if 0 <= row < len(self.notes) else None
        self.text.setText(note.text if note else "")
        self.points.setText(note.points if note else "")
        self.update_btn.setEnabled(note is not None)
        self.delete_btn.setEnabled(note is not None)

    def update_note(self) -> None:
        row = self.list.currentRow()
        if 0 <= row < len(self.notes):
            self.bank.edit_note(self.code, self.notes[row].text, self.text.text(),
                                self.points.text())
            self.reload(row)

    def delete_note(self) -> None:
        row = self.list.currentRow()
        if 0 <= row < len(self.notes):
            self.bank.delete_note(self.code, self.notes[row].text)
            self.reload(row)
