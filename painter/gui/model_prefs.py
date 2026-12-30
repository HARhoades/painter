"""Settings › Models: the model services Painter can use, and whether each model is
approved for PII. Test sends one fixed sentence; nothing else here sends anything
but a request for the service's list of models."""
from __future__ import annotations

from html import escape

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QLabel, QMessageBox, QVBoxLayout, QWidget

from painter.gui.model_dialogs import ConnectionDialog, ModelDialog
from painter.gui.problems import describe
from painter.gui.widgets import Banner, Card, Pill, button, clear, hbox, label, show_now
from painter.gui.worker import TaskRunner
from painter.services import model_connections as mc

HINT = ("Models you can ask for help, on this computer, on your network or at a service. "
        "Student information will only ever go to models you mark as approved for PII.")
TEST_HINT = f"Test sends this and nothing else: “{mc.TEST_SENTENCE}”"


def as_typed(text: str) -> QLabel:
    """Words from the user or a service, shown letter for letter: never read as
    formatting, which could hide something or fetch a picture."""
    out = label("", "muted", wrap=True)
    out.setTextFormat(Qt.PlainText)
    out.setText(text)
    return out


class ModelPrefs(Card):
    def __init__(self, session):
        super().__init__(padding=22)
        self.session = session
        self.body.addWidget(label("Models", "h2"))
        self.body.addWidget(label(HINT, "muted", wrap=True))
        self.rows = QVBoxLayout()
        self.rows.setSpacing(12)
        self.body.addLayout(self.rows)
        self.empty = label("No connections yet.")
        self.body.addWidget(self.empty)
        self.add_btn = button("Add a connection", "secondary", self.add_connection)
        self.stop_btn = button("Stop", "", self.stop)
        self.body.addLayout(hbox(self.add_btn, None))
        self.banner = Banner()
        for part in (self.banner.title, self.banner.text):
            part.setTextFormat(Qt.PlainText)       # a service's words, as they are
        self.body.addWidget(self.banner)
        self.stop_row = QWidget()
        self.stop_row.setLayout(hbox(self.stop_btn, None))
        self.body.addWidget(self.stop_row)
        self.test_note = label(TEST_HINT, "muted", wrap=True)
        self.body.addWidget(self.test_note)
        self.dialog = None                         # the open form, if any
        self.testing = ("", "")                    # what's being tested, in words
        self.runner = TaskRunner(self)
        self.runner.finished.connect(self._tested)
        self.runner.failed.connect(self._test_failed)
        self.runner.cancelled.connect(self._test_stopped)
        self.runner.event.connect(self._waiting)
        self.buttons: dict[tuple, object] = {}     # (what, connection id, model name)
        self.stop_row.setVisible(False)

    # ---- the list ----
    def load(self) -> None:
        clear(self.rows)
        self.buttons.clear()
        found = mc.connections(self.session.settings)
        for conn in found:
            box = self._connection(conn)
            self.rows.addWidget(box)
            show_now(box)
            box.show()
        self.empty.setVisible(not found)
        self.test_note.setVisible(any(c.models for c in found))
        self._lock(self.runner.running)

    def _button(self, what: str, text: str, slot, conn, model: str = "", role: str = "link"):
        b = button(text, role, slot)
        b.setAccessibleName(f"{text} {model or conn.name}")
        self.buttons[what, conn.id, model] = b
        return b

    def _connection(self, conn) -> QFrame:
        box = Card(accent="secondary")
        fine, key = mc.key_words(conn, self.session.store, self.session.env)
        box.body.addLayout(hbox(
            label(f"<b>{escape(conn.name)}</b>"), None,
            self._button("edit", "Edit", lambda: self.edit_connection(conn), conn),
            self._button("remove", "Remove", lambda: self.remove_connection(conn), conn),
            spacing=14))
        box.body.addWidget(as_typed(conn.address))
        sign = hbox(label(key, "muted") if fine else Pill("check", key), None)
        box.body.addLayout(sign)
        for model in conn.models:
            box.body.addWidget(self._model(conn, model))
        box.body.addLayout(hbox(self._button(
            "add", "Add a model", lambda: self.add_model(conn), conn, role=""), None))
        return box

    def _model(self, conn, model) -> QFrame:
        w = QFrame()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 6, 0, 0)
        lay.setSpacing(4)
        name = model.name
        if conn.approved(model):
            pill = Pill("ok", "Approved for PII")
        elif conn.answered(model):
            pill = Pill("cached", "Not approved for PII")
        else:
            pill = Pill("check", "Approved for PII? Not answered for this address")
        lay.addLayout(hbox(
            label(f"<b>{escape(model.shown)}</b>"), pill, None,
            self._button("test", "Test", lambda: self.test(conn, model), conn, name, "secondary"),
            self._button("edit", "Edit", lambda: self.edit_model(conn, model), conn, name),
            self._button("remove", "Remove", lambda: self.remove_model(conn, model), conn, name),
            spacing=12))
        facts = [name] if model.title else []
        facts.append(f"context window {model.window:,} tokens" if model.window
                     else "context window not known")
        facts += ["reads pictures"] * model.images + ["reads PDFs"] * model.pdfs
        lay.addWidget(as_typed(" · ".join(facts)))
        return w

    def _lock(self, busy: bool) -> None:
        """While a test runs, nothing under it changes."""
        for b in (*self.buttons.values(), self.add_btn):
            b.setEnabled(not busy)
        self.stop_row.setVisible(busy)

    # ---- changing it ----
    def _open(self, dialog) -> None:
        self.dialog = dialog
        dialog.accepted.connect(self._saved)
        dialog.finished.connect(self._closed)
        dialog.open()

    def _saved(self) -> None:
        self.banner.set("info")
        self.load()

    def _closed(self, *_) -> None:
        if self.dialog is not None:
            self.dialog.deleteLater()
        self.dialog = None

    def add_connection(self) -> None:
        self._open(ConnectionDialog(self, self.session))

    def edit_connection(self, conn) -> None:
        self._open(ConnectionDialog(self, self.session, conn))

    def add_model(self, conn) -> None:
        self._open(ModelDialog(self, self.session, conn))

    def edit_model(self, conn, model) -> None:
        self._open(ModelDialog(self, self.session, conn, model))

    def confirm(self, title: str, text: str) -> bool:
        return QMessageBox.question(self, title, text, QMessageBox.Yes | QMessageBox.No,
                                    QMessageBox.No) == QMessageBox.Yes

    def remove_connection(self, conn) -> None:
        n = len(conn.models)
        what = f"its {n} model{'s' * (n != 1)} and its key" if n else "its key"
        if self.confirm("Remove connection?", f"Forget {conn.name}, {what} on this computer?"):
            mc.remove(self.session.settings, conn.id, self.session.store)
            self.session.save()
            self._saved()

    def remove_model(self, conn, model) -> None:
        if self.confirm("Remove model?", f"Forget {model.shown} on {conn.name}?"):
            mc.put(self.session.settings, conn.without_model(model.name))
            self.session.save()
            self._saved()

    # ---- Test ----
    def test(self, conn, model) -> None:
        if self.runner.running:
            return
        self.testing = (model.shown, conn.name)
        try:
            key = mc.key_for(conn, self.session.store, self.session.env)
        except Exception as exc:                   # noqa: BLE001 - shown
            self._test_failed(exc)
            return
        self.banner.set("info", f"Testing {model.shown}…",
                        "A model on this computer can take a while to start.")
        self.runner.start(mc.try_model, conn, model.name, key)
        self._lock(True)

    def stop(self) -> None:
        self.runner.cancel()

    def _waiting(self, event) -> None:
        seconds = getattr(event, "seconds", None)
        if seconds:
            self.banner.set("info", f"Testing {self.testing[0]}…",
                            f"The service is busy. Trying again in {seconds:.0f} seconds.")

    def _tested(self, done) -> None:
        self._lock(False)
        reply, usage = done.reply, done.reply.usage
        said = " ".join(reply.text.split())
        said = f"It answered: “{said[:120]}{'…' if len(said) > 120 else ''}”" if said else \
            "It answered without any text."
        about = "" if usage.reported else "about "
        note = "" if usage.reported else " The service doesn't report tokens, so Painter " \
            "estimates them."
        self.banner.set("ok", f"{self.testing[0]} works",
                        f"{said}\n{done.seconds:.1f} seconds, {about}{usage.sent:,} tokens "
                        f"sent and {usage.received:,} received.{note}")

    def _test_failed(self, exc) -> None:
        self._lock(False)
        pr = describe(exc)
        self.banner.set("error", f"{self.testing[0]} on {self.testing[1]}: {pr.title}", pr.body)

    def _test_stopped(self, _reply) -> None:
        self._lock(False)
        self.banner.set("info", "Test stopped",
                        "The model may still finish working on it.")
