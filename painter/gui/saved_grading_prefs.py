"""Settings › Saved grading (rubric grading G6): the working sessions and grading
records kept in the grades folder, their size, and deleting them.

Rules and counts are in services/saved_grading.py; this asks, calls and redraws.
"""
from __future__ import annotations

from datetime import datetime

from PySide6.QtWidgets import QComboBox, QMessageBox

from painter.gui.file_viewers import open_folder
from painter.gui.widgets import Card, button, hbox, label
from painter.services.saved_grading import (
    delete_records_older_than, delete_sessions, saved_grading, size_text,
)

HINT = ("Grading with a rubric keeps two kinds of file in the grades folder, which git "
        "ignores. <b>Working sessions</b> hold grading in progress, saved as you go. "
        "<b>Grading records</b> are kept after each clean post (Canvas IDs, codes and "
        "scores, no names), with a copy of each rubric version, and are enough to "
        "rebuild a session.")

AGES = (("older than a year", 365), ("older than 6 months", 182),
        ("older than 30 days", 30), ("all records", None))


def ask(parent, title: str, text: str, yes: str) -> bool:
    box = QMessageBox(QMessageBox.Warning, title, text, parent=parent)
    y = box.addButton(yes, QMessageBox.DestructiveRole)
    box.addButton("Cancel", QMessageBox.RejectRole)
    box.exec()
    return box.clickedButton() is y


def plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def when(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso).strftime("%d %b %Y")
    except ValueError:
        return iso


class SavedGradingPrefs(Card):
    def __init__(self, session):
        super().__init__(padding=22)
        self.session = session
        self.ask = ask                                         # replaced in tests
        self.body.addWidget(label("Saved grading", "h2"))
        self.body.addWidget(label(HINT, "muted", wrap=True))

        self.sessions_text = label("", wrap=True)
        self.open_sessions = button("Open folder", "link", lambda: self._open("sessions"))
        self.body.addLayout(hbox(self.sessions_text, self.open_sessions, spacing=12))
        self.del_posted = button("Delete posted sessions…", "secondary", self.delete_posted,
                                 "Sessions whose grades have all been posted since their "
                                 "last change; their records stay")
        self.del_all = button("Delete all sessions…", "link", self.delete_all)
        self.body.addLayout(hbox(self.del_posted, self.del_all, None, spacing=12))

        self.records_text = label("", wrap=True)
        self.open_records = button("Open folder", "link", lambda: self._open("records"))
        self.body.addLayout(hbox(self.records_text, self.open_records, spacing=12))
        self.age = QComboBox()
        self.age.setAccessibleName("Delete records posted")
        for text, days in AGES:
            self.age.addItem(text, days)
        self.del_records = button("Delete records…", "secondary", self.delete_records)
        self.body.addLayout(hbox(label("Delete"), self.age, self.del_records, None, spacing=10))
        self.result = label("", "muted", wrap=True)
        self.body.addWidget(self.result)
        self.sg = None

    # ---- what is there ------------------------------------------------------------------
    def load(self) -> None:
        self.sg = sg = saved_grading(self.session.grades_root)
        posted = len(sg.posted_sessions)
        self.sessions_text.setText(
            f"<b>Working sessions:</b> {plural(sg.sessions.files, 'session')}, "
            f"{size_text(sg.sessions.bytes)}"
            + (f"; {posted} already posted" if posted else ""))
        self.records_text.setText(
            f"<b>Grading records:</b> {plural(sg.records.files, 'record')}, "
            f"{size_text(sg.records.bytes + sg.rubrics.bytes)}"
            + (f"; the oldest posted {when(sg.oldest_record)}" if sg.oldest_record else ""))
        self.del_posted.setEnabled(posted > 0)
        self.del_all.setEnabled(sg.sessions.files > 0)
        self.del_records.setEnabled(sg.records.files > 0)
        self.open_sessions.setVisible(sg.sessions.path.is_dir())
        self.open_records.setVisible(sg.records.path.is_dir())
        if sg.warnings:
            self.result.setText("\n".join(sg.warnings))

    def _open(self, which: str) -> None:
        if self.sg is not None:
            open_folder(self.sg.sessions.path if which == "sessions" else self.sg.records.path)

    # ---- deleting -----------------------------------------------------------------------
    def delete_posted(self) -> None:
        n = len(self.sg.posted_sessions) if self.sg else 0
        if n and self.ask(self, "Delete posted sessions?",
                          f"Delete {plural(n, 'working session')} whose grades have all been "
                          "posted? Their grading records stay, so each can be rebuilt.",
                          "Delete"):
            self._done(f"Deleted {plural(delete_sessions(self.session.grades_root), 'session')}.")

    def delete_all(self) -> None:
        n = self.sg.sessions.files if self.sg else 0
        unposted = n - len(self.sg.posted_sessions) if self.sg else 0
        if n and self.ask(self, "Delete all working sessions?",
                          f"Delete all {plural(n, 'working session')}?"
                          + (f" {plural(unposted, 'session')} {'has' if unposted == 1 else 'have'}"
                             " grading that was never posted: exported grades stay in the "
                             "grade files, but codes, notes and anything not exported are "
                             "lost." if unposted else "")
                          + " This can't be undone.", "Delete all"):
            n = delete_sessions(self.session.grades_root, posted_only=False)
            self._done(f"Deleted {plural(n, 'session')}.")

    def delete_records(self) -> None:
        text, days = self.age.currentText(), self.age.currentData()
        if self.sg and self.ask(self, "Delete grading records?",
                                f"Delete {text}? A session can't be rebuilt exactly from "
                                "a deleted record (only from the grade file's comments). "
                                "This can't be undone.", "Delete"):
            n = delete_records_older_than(self.session.grades_root, days)
            self._done(f"Deleted {plural(n, 'record')}.")

    def _done(self, text: str) -> None:
        self.load()
        self.result.setText(text)
