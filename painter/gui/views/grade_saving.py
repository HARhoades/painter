"""The Grade screen's saving: every change is saved at once, and a save that
fails is never silent.

- "In use" (PermissionError: OneDrive syncing, a scanner, another program):
  tried again after 0.5, 1, 2 and 4 seconds without stopping the user. Any
  other error is said at once.
- While it isn't saved, the work is kept in a safety copy in the per-user app
  data folder, dropped after the next good save. Grade setup offers the copy
  when it's newer than what was saved.
- Then a message on every screen says so, with Save now and Save a copy; it
  stays until a save works. Leaving or closing asks first.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QThread, QTimer
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from painter.crash import log_error
from painter.gui.message_bar import UNSAVED, Message
from painter.services.grading_session import (
    drop_safety_copy, save_copy_as, save_safety_copy, save_session,
)

SAVE_AFTER_MS = 400
RETRY_MS = (500, 1000, 2000, 4000)
LEAVE_TRIES, LEAVE_WAIT_MS = 4, 250     # on leaving, before asking
KEY = "grading-unsaved"


def ask_unsaved(parent, closing: bool, kept: bool) -> str:
    """"retry", "copy", "leave" or "stay"."""
    box = QMessageBox(QMessageBox.Warning, "Your grading isn't saved",
                      "Painter can't save this grading session. The file may be open in "
                      "another program, or its drive may be gone."
                      + (" A safety copy was kept on this computer; Painter offers it next "
                         "time you open this grade file." if kept else
                         " A safety copy couldn't be kept either."), parent=parent)
    picks = {box.addButton("Try again", QMessageBox.AcceptRole): "retry",
             box.addButton("Save a copy…", QMessageBox.ActionRole): "copy",
             box.addButton("Close without saving" if closing else "Leave without saving",
                           QMessageBox.DestructiveRole): "leave",
             box.addButton("Stay here", QMessageBox.RejectRole): "stay"}
    box.exec()
    return next((v for b, v in picks.items() if b is box.clickedButton()), "stay")


def pick_copy(parent, start: str) -> str:
    return QFileDialog.getSaveFileName(parent, "Save a copy of this grading", start,
                                       "Grading session (*.json)")[0]


class SavingMixin:
    def _saving_setup(self) -> None:
        self.save_timer = QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.setInterval(SAVE_AFTER_MS)
        self.save_timer.timeout.connect(self.save_now)
        self.retry_timer = QTimer(self)
        self.retry_timer.setSingleShot(True)
        self.retry_timer.timeout.connect(self.save_now)
        self.retries = 0                       # waits used since the last good save
        self.unsaved: Exception | None = None  # why the last save failed
        self.copy_kept = False
        self.last_saved: datetime | None = None
        self.ask_unsaved, self.pick_copy = ask_unsaved, pick_copy     # replaced in tests

    def save_now(self) -> bool:
        """Save the session; False if it couldn't be (the user is told)."""
        self.save_timer.stop()
        self.retry_timer.stop()
        if self.s is None:
            return True
        if self.timekeeper is not None:
            self.timekeeper.flush()
        self.s.current = self.key
        before = self.s.updated
        try:
            save_session(self.s)
        except Exception as exc:               # noqa: BLE001 - any reason: the work isn't saved
            self.s.updated = before
            self._save_failed(exc)
            return False
        self._saved()
        return True

    def _saved(self) -> None:
        self.last_saved = datetime.now()
        if self.unsaved is not None or self.copy_kept or self.retries:
            self.unsaved, self.copy_kept, self.retries = None, False, 0
            self.win.messages.clear(KEY)
        drop_safety_copy(self.s, self.session.recovery_dir)

    def _save_failed(self, exc: Exception) -> None:
        self.unsaved = exc
        try:
            save_safety_copy(self.s, self.session.recovery_dir)
            self.copy_kept = True
        except Exception as second:            # noqa: BLE001
            self.copy_kept = False
            log_error(second)
        if isinstance(exc, PermissionError) and self.retries < len(RETRY_MS):
            self.retry_timer.start(RETRY_MS[self.retries])
            self.retries += 1
            return                             # in use for a moment: quietly try again
        if KEY not in self.win.messages:
            log_error(exc)
        self._say_unsaved()

    def _say_unsaved(self) -> None:
        why = ("The file is in use by another program."
               if isinstance(self.unsaved, PermissionError)
               else str(self.unsaved) or type(self.unsaved).__name__)
        last = (f"Last saved at {self.last_saved:%H:%M}. " if self.last_saved
                else "Nothing has been saved since you opened it. ")
        kept = ("A safety copy is kept on this computer." if self.copy_kept else
                "A safety copy couldn't be kept either: save a copy somewhere else.")
        self.win.messages.post(Message(
            KEY, "error", "Your grading isn't saved", f"{last}{why} {kept}", UNSAVED,
            [("Save now", self.save_now), ("Save a copy…", self.save_a_copy)], closable=False))

    def save_a_copy(self) -> bool:
        if self.s is None:
            return False
        path = self.pick_copy(self, str(Path.home() / self.s.path.name))
        if not path:
            return False
        try:
            save_copy_as(self.s, Path(path))
        except OSError as exc:
            self.banner.set("error", "The copy wasn't saved", str(exc))
            return False
        self.banner.set("ok", "Saved a copy", path)
        return True

    # ---- leaving, closing, errors ----
    def unsaved_ok(self, closing: bool = False) -> bool:
        if self.win.current is not self:
            return True
        saved = self.stop()
        for _ in range(LEAVE_TRIES):           # in use for a moment: don't ask about it
            if saved or not isinstance(self.unsaved, PermissionError):
                break
            QThread.msleep(LEAVE_WAIT_MS)
            saved = self.save_now()
        while not saved:
            pick = self.ask_unsaved(self, closing, self.copy_kept)
            if pick == "leave" or (pick == "copy" and self.save_a_copy()):
                self._let_go()
                return True
            if pick == "stay":
                self._say_unsaved()
                self._start_timer()
                QApplication.instance().installEventFilter(self)
                return False
            if pick == "retry":
                saved = self.save_now()
        return True

    def _let_go(self) -> None:
        """Left without a save: stop trying, and stop saying it."""
        self.retry_timer.stop()
        self.unsaved, self.retries, self.copy_kept = None, 0, False
        self.win.messages.clear(KEY)

    def save_or_recover(self) -> str:
        if self.s is None:
            return ""
        if self.save_now():
            return "Your grading is saved."
        return ("Your grading couldn't be saved, but a safety copy was kept."
                if self.copy_kept else "")
