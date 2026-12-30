"""The last stop for errors nobody handled, so none goes by unseen.

painter-gui has no console: an exception in a button's code, in a thread, or
from a task whose screen was left used to vanish, and the click just did
nothing. The hub takes them all (sys.excepthook, threading.excepthook and
TaskRunner's unclaimed failures), writes a report and a log line with tokens
and signed links removed, saves the screen's work, and says so in the message
bar. Installed by app.main() only, before the window is made; before there is a
window, a message box says it instead.
"""
from __future__ import annotations

from pathlib import Path
import sys
import threading

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QApplication, QMessageBox

from painter.crash import log_error, logs_dir, write_crash_report
from painter.gui import worker
from painter.gui.message_bar import ERROR, Message
from painter.gui.problems import EXPECTED, describe


def _signature(exc: BaseException) -> tuple:
    """The same error from the same line is one message, however often."""
    tb, where = exc.__traceback__, None
    while tb is not None:
        where, tb = (tb.tb_frame.f_code.co_filename, tb.tb_lineno), tb.tb_next
    return type(exc).__name__, where


class ErrorHub(QObject):
    _raised = Signal(object)            # from any thread, delivered on the window's

    def __init__(self):
        super().__init__()
        self.win = None
        self.counts: dict[tuple, int] = {}
        self.reports: dict[tuple, Path | None] = {}
        self._handling = False
        self._old = None
        self._raised.connect(self._handle, Qt.QueuedConnection)

    # ---- in and out ----
    def install(self) -> "ErrorHub":
        self._old = sys.excepthook, threading.excepthook, worker.on_unclaimed
        sys.excepthook = self._hook
        threading.excepthook = self._thread_hook
        worker.on_unclaimed = self.report
        return self

    def uninstall(self) -> None:
        if self._old:
            sys.excepthook, threading.excepthook, worker.on_unclaimed = self._old
            self._old = None

    def _hook(self, kind, exc, tb) -> None:
        if not isinstance(exc, Exception):          # Ctrl+C, leaving: Python's own business
            (self._old[0] if self._old else sys.__excepthook__)(kind, exc, tb)
            return
        self.report(exc if exc.__traceback__ else exc.with_traceback(tb))

    def _thread_hook(self, a) -> None:
        if isinstance(a.exc_value, Exception):
            self.report(a.exc_value)

    def report(self, exc: BaseException) -> None:
        """From any thread. Shown once the window is back in its event loop, so
        an error inside painting or closing can't start another."""
        self._raised.emit(exc)

    # ---- on the window's thread ----
    def _handle(self, exc: BaseException) -> None:
        if self._handling:                          # an error while showing an error
            log_error(exc)
            return
        self._handling = True
        try:
            self._tell(exc)
        except Exception as second:                 # noqa: BLE001 - nothing left to tell with
            log_error(exc)
            log_error(second)
        finally:
            self._handling = False

    def _tell(self, exc: BaseException) -> None:
        sig = _signature(exc)
        n = self.counts[sig] = self.counts.get(sig, 0) + 1
        key = f"error-{sig}"
        if n > 1 and (self.win is None or key not in self.win.messages):
            return                                  # said once, and closed since
        if n == 1:
            log_error(exc)
            self.reports[sig] = write_crash_report(exc, "painter-gui")
        title, body = self._words(exc)
        saved = self._save_work()
        if saved:
            body += f" {saved}"
        if n > 1:
            body += f" (It has happened {n} times.)"
        if self.win is None:
            QMessageBox.critical(None, title, f"{body}\n\n{self._where(sig)}")
            return
        actions = [("Open logs folder", self._open_logs)]
        if self.reports[sig]:
            actions.insert(0, ("Copy details", lambda p=self.reports[sig]: self._copy(p)))
        self.win.messages.post(Message(key, "error", title, body, ERROR, actions))

    @staticmethod
    def _words(exc: BaseException) -> tuple[str, str]:
        if isinstance(exc, EXPECTED):
            pr = describe(exc)
            return pr.title, pr.body
        return ("Something in Painter went wrong",
                "What you just did may not have finished; try it again.")

    def _save_work(self) -> str:
        view = getattr(self.win, "current", None)
        if view is None:
            return ""
        try:
            return view.save_or_recover()
        except Exception as exc:                    # noqa: BLE001 - the first error matters more
            log_error(exc)
            return ""

    def _where(self, sig) -> str:
        path = self.reports.get(sig)
        return f"Details were saved to {path}" if path else ""

    @staticmethod
    def _copy(path: Path) -> None:
        try:
            QApplication.clipboard().setText(path.read_text(encoding="utf-8"))
        except OSError:
            QApplication.clipboard().setText(str(path))

    @staticmethod
    def _open_logs() -> None:
        from painter.gui.file_viewers import open_folder
        open_folder(logs_dir())
