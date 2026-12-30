"""The two windows behind Settings › Models: a connection, and one of its models.

The key is typed here and goes straight to the credential store. A saved one is
never put back on screen: only its last four characters are shown.
"""
from __future__ import annotations

from dataclasses import replace
import re

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDialog, QFormLayout, QLabel, QLineEdit, QPlainTextEdit,
    QRadioButton, QSpinBox, QVBoxLayout, QWidget,
)

from painter.gui.problems import describe
from painter.gui.widgets import Banner, FoldButton, button, hbox, label
from painter.gui.worker import TaskRunner
from painter.llm.connections import (
    BEARER, WAITS, Connection, Model, check_connection, check_key, is_exposed, origin,
    parse_headers,
)
from painter.services import model_connections as mc

SIGN_INS = ((mc.NO_KEY, "No key"), (mc.SAVED_KEY, "A key, saved on this computer"),
            (mc.ENV_KEY, "A key from an environment variable"))
OTHER = "other"
HEADERS = ((BEARER, "Authorization: Bearer (most services)"), ("x-api-key", "x-api-key"),
           (OTHER, "Another header…"))
KEY_HINT = ("Kept in Windows Credential Manager, never in a file, and sent only to this "
            "address.")
PLAIN = ("This service is on a network I trust. What I send, the key included, isn't "
         "encrypted.")
PII_HINT = ("Names, grades and student work will only go to models marked Yes. Painter can't "
            "check this for you: ask whoever runs the service, or your privacy office.")


def _combo(name: str, rows) -> QComboBox:
    box = QComboBox()
    box.setAccessibleName(name)
    for value, text in rows:
        box.addItem(text, value)
    return box


def _line(name: str, placeholder: str = "", text: str = "") -> QLineEdit:
    edit = QLineEdit(text)
    edit.setAccessibleName(name)
    edit.setPlaceholderText(placeholder)
    return edit


def _pick(box: QComboBox, value: str) -> None:
    box.setCurrentIndex(max(0, box.findData(value)))


class _Form(QDialog):
    """A form with a message line, Cancel and Save. save() raises to stay open."""

    def __init__(self, parent, title: str):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowModality(Qt.WindowModal)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(22, 18, 22, 18)
        self.lay.setSpacing(12)
        self.form = QFormLayout()
        self.form.setSpacing(12)
        self.form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.lay.addLayout(self.form)
        self.banner = Banner()
        for part in (self.banner.title, self.banner.text):
            part.setTextFormat(Qt.PlainText)       # a service's words, as they are
        self.save_btn = button("Save", "primary", self.accept)
        self.save_btn.setDefault(True)
        self.cancel_btn = button("Cancel", "", self.reject)
        self.cancel_btn.setAutoDefault(False)

    def finish(self) -> None:
        self.lay.addWidget(self.banner)
        self.lay.addStretch(1)
        self.lay.addLayout(hbox(None, self.cancel_btn, self.save_btn))
        self.fit()

    def fit(self) -> None:
        """As tall as what shows needs, at this width."""
        self.lay.activate()
        width = max(660, self.minimumSizeHint().width(), self.width() if self.isVisible() else 0)
        self.resize(width, max(self.lay.totalHeightForWidth(width),
                               self.lay.totalMinimumSize().height()))

    def row(self, name: str, *widgets) -> QWidget:
        """A labelled row, which can be hidden whole."""
        w = widgets[0]
        if len(widgets) > 1:
            w = QWidget()
            w.setLayout(hbox(*widgets))
            w.layout().setStretch(0, 1)
        self.form.addRow(label(name, "h2") if name else QLabel(""), w)
        return w

    def show_row(self, w: QWidget, on: bool) -> None:
        self.form.setRowVisible(w, on)

    def accept(self) -> None:
        try:
            self.save()
        except Exception as exc:               # noqa: BLE001 - shown, and nothing saved
            pr = describe(exc)
            self.banner.set("error", pr.title, pr.body)
            self.fit()
            return
        super().accept()

    def save(self) -> None:
        raise NotImplementedError


class ConnectionDialog(_Form):
    def __init__(self, parent, session, conn: Connection | None = None):
        super().__init__(parent, "Edit connection" if conn else "Add a connection")
        self.session, self.old = session, conn
        self.conn = c = conn or mc.blank()
        self.name = _line("Connection name", "Such as Department server", c.name)
        self.row("Name", self.name)
        self.address = _line("Address", "https://models.example.edu/v1", c.address)
        self.row("Address", self.address)
        self.address_hint = self.row("", label(
            "The address its API is at. For a model running on this computer, something like "
            "http://localhost:11434/v1.", "muted", wrap=True))
        self.plain = QCheckBox(PLAIN)
        self.plain.setChecked(c.plain_ok)
        self.row("", self.plain)
        self.format = _combo("Request format", mc.FORMATS)
        _pick(self.format, c.format)
        self.row("Request format", self.format)
        self._key_rows(c)
        self._more(c)
        self.finish()
        for edit in (self.address, self.env):
            edit.textChanged.connect(self._shape)
        for box in (self.sign_in, self.header):
            box.currentIndexChanged.connect(self._shape)
        self._shape()

    def _key_rows(self, c: Connection) -> None:
        self.sign_in = _combo("Sign-in", SIGN_INS)
        _pick(self.sign_in, c.sign_in)
        self.row("Sign-in", self.sign_in)
        self.key = _line("Key")
        self.key.setEchoMode(QLineEdit.Password)
        self.show_btn = button("Show", "", self._toggle_key)
        self.show_btn.setAutoDefault(False)
        self.key_row = self.row("Key", self.key, self.show_btn)
        self.key_note = self.row("", label(KEY_HINT, "muted", wrap=True))
        self.env = _line("Environment variable", mc.ENV_PREFIX + "WORK", c.key_env)
        self.env_row = self.row("Variable", self.env)
        self.env_note = self.row("", label(
            f"Its name has to start with {mc.ENV_PREFIX}, so that no other secret can be sent "
            "by mistake.", "muted", wrap=True))
        self.header = _combo("Header the key goes in", HEADERS)
        known = c.key_header in (BEARER, "x-api-key")
        _pick(self.header, c.key_header if known else OTHER)
        self.header_row = self.row("Goes in", self.header)
        self.header_name = _line("Header name", "The header's name", "" if known
                                 else c.key_header)
        self.header_name_row = self.row("", self.header_name)

    def _more(self, c: Connection) -> None:
        self.fold = FoldButton("Advanced")
        self.lay.addWidget(self.fold)
        self.more = QWidget()
        lay = QVBoxLayout(self.more)
        lay.setContentsMargins(18, 0, 0, 0)
        self.wait = QSpinBox()
        self.wait.setRange(*WAITS)
        self.wait.setSuffix(" seconds")
        self.wait.setMinimumWidth(150)
        self.wait.setAccessibleName("Wait time")
        self.wait.setValue(c.wait)
        lay.addLayout(hbox(label("Give up after a silence of"), self.wait, None))
        lay.addWidget(label("A large model on this computer can take minutes to start.",
                            "muted", wrap=True))
        lay.addWidget(label("Extra headers, one per line, as Name: value. They're kept in a "
                            "plain file, so never put a key here.", wrap=True))
        self.headers = QPlainTextEdit("\n".join(f"{k}: {v}" for k, v in c.headers.items()))
        self.headers.setObjectName("comment")
        self.headers.setAccessibleName("Extra headers")
        self.headers.setFixedHeight(70)
        self.headers.setTabChangesFocus(True)
        lay.addWidget(self.headers)
        self.more.setVisible(False)
        self.lay.addWidget(self.more)
        self.fold.toggled.connect(self._fold)

    def _fold(self, on: bool) -> None:
        self.more.setVisible(on)
        self.fit()

    def _toggle_key(self) -> None:
        hidden = self.key.echoMode() == QLineEdit.Password
        self.key.setEchoMode(QLineEdit.Normal if hidden else QLineEdit.Password)
        self.show_btn.setText("Hide" if hidden else "Show")

    # ---- what shows depends on what's chosen ----
    def _hint(self) -> str:
        """The saved key's last characters, if one is saved for the address as typed."""
        return self.session.store.model_key_hint(self.conn.id, origin(self.address.text()))

    def _shape(self, *_) -> None:
        text = self.address.text().strip()
        self.show_row(self.plain, is_exposed(text))
        sign_in = self.sign_in.currentData()
        for w in (self.key_row, self.key_note):
            self.show_row(w, sign_in == mc.SAVED_KEY)
        for w in (self.env_row, self.env_note):
            self.show_row(w, sign_in == mc.ENV_KEY)
        self.show_row(self.header_row, sign_in != mc.NO_KEY)
        self.show_row(self.header_name_row,
                      sign_in != mc.NO_KEY and self.header.currentData() == OTHER)
        hint = self._hint()
        self.key.setPlaceholderText(
            "" if not hint else "Saved. Type to replace it" if hint == "saved"
            else f"Saved, ends in {hint}. Type to replace it")
        away = self.old is not None and origin(text) != self.old.origin and \
            bool(self.session.store.model_key_hint(self.old.id, self.old.origin))
        self.key_note.setText("The address changed, so the saved key won't be used. Enter the "
                              "key for this one." if away else KEY_HINT)
        self.fit()

    # ---- saving ----
    def result_connection(self) -> Connection:
        sign_in = self.sign_in.currentData()
        header = self.header.currentData()
        return check_connection(replace(
            self.conn, name=self.name.text(), address=self.address.text(),
            format=self.format.currentData(), sign_in=sign_in,
            key_header=(self.header_name.text().strip() if header == OTHER else header)
            if sign_in != mc.NO_KEY else BEARER,
            key_env=self.env.text().strip() if sign_in == mc.ENV_KEY else "",
            plain_ok=self.plain.isChecked() and is_exposed(self.address.text()),
            wait=self.wait.value(), headers=parse_headers(self.headers.toPlainText())))

    def save(self) -> None:
        conn = self.result_connection()
        store, settings = self.session.store, self.session.settings
        typed = self.key.text().strip()
        if conn.sign_in == mc.SAVED_KEY and (typed or not self._hint()):
            check_key(typed)
            before = list(settings.model_connections)
            mc.put(settings, conn)                 # says so first if it can't be kept
            settings.model_connections = before
            mc.save_key(conn, typed, store)
        self.conn = mc.put(settings, conn)
        if conn.sign_in != mc.SAVED_KEY:
            store.remove_model_key(conn.id)
        self.session.save()


def _tokens(edit: QLineEdit, what: str) -> int | None:
    """A number of tokens as people write it: 32000, 32,000 or 128k."""
    from painter.errors import InvalidInput
    text = re.sub(r"[\s,]", "", edit.text()).lower()
    if not text:
        return None
    m = re.fullmatch(r"(\d+)(k?)", text)
    if not m or not int(m.group(1)):
        raise InvalidInput(f"{what} is a number of tokens, such as 32,000. Leave it empty if "
                           "you don't know.")
    return int(m.group(1)) * (1000 if m.group(2) else 1)


class ModelDialog(_Form):
    def __init__(self, parent, session, conn: Connection, model: Model | None = None):
        super().__init__(parent, f"{'Edit' if model else 'Add a'} model · {conn.name}")
        self.session, self.conn, self.old = session, conn, model
        m = model or Model("")
        self.windows: dict[str, int] = {}
        self.name = QComboBox()
        self.name.setEditable(True)
        self.name.setInsertPolicy(QComboBox.NoInsert)
        self.name.setAccessibleName("Model name")
        self.name.lineEdit().setPlaceholderText("As the service names it")
        self.name.setEditText(m.name)
        self.list_btn = button("Get the list", "", self.get_list,
                               "Ask the service which models it has")
        self.list_btn.setAutoDefault(False)
        self.row("Model", self.name, self.list_btn)
        self.title = _line("Shown as", "Optional, such as Large model at work", m.title)
        self.row("Shown as", self.title)
        self._pii_rows(m)
        self.images = QCheckBox("Pictures")
        self.images.setChecked(m.images)
        self.pdfs = QCheckBox("PDF files as they are")
        self.pdfs.setChecked(m.pdfs)
        w = QWidget()
        w.setLayout(hbox(self.images, self.pdfs, None))
        self.form.addRow(label("Can also read", "h2"), w)
        self.window_edit = _line("Context window", "Not known", f"{m.window:,}" if m.window
                                 else "")
        self.row("Context window", self.window_edit)
        self.row("", label("The most it can take in at once, in tokens. For a model on this "
                           "computer, use the size it was started with, which can be much "
                           "smaller than the model's own.", "muted", wrap=True))
        self.longest = _line("Longest reply", "The service decides",
                             f"{m.longest_reply:,}" if m.longest_reply else "")
        self.row("Longest reply", self.longest)
        self.finish()
        self.lookup = TaskRunner(self)
        self.lookup.finished.connect(self._listed)
        self.lookup.failed.connect(self._list_failed)
        self.name.editTextChanged.connect(self._renamed)

    def _pii_rows(self, m: Model) -> None:
        self.pii = QButtonGroup(self)
        self.yes, self.no = QRadioButton("Yes"), QRadioButton("No")
        for rb, what in ((self.yes, "Yes"), (self.no, "No")):
            rb.setAccessibleName(f"Approved for PII: {what}")
            self.pii.addButton(rb)
        if self.conn.answered(m):
            (self.yes if m.pii else self.no).setChecked(True)
        w = QWidget()
        w.setLayout(hbox(self.yes, self.no, None, spacing=20))
        self.form.addRow(label("Approved for PII", "h2"), w)
        self.pii_note = label(PII_HINT, "muted", wrap=True)
        self.form.addRow(QLabel(""), self.pii_note)

    def _clear_pii(self) -> None:
        self.pii.setExclusive(False)               # else one of them can't be unticked
        self.yes.setChecked(False)
        self.no.setChecked(False)
        self.pii.setExclusive(True)

    def _renamed(self, text: str) -> None:
        """Another model: its approval has to be answered for itself."""
        if self.old is not None and text.strip() != self.old.name:
            self._clear_pii()
            self.old_name, self.old = self.old.name, None
        size = self.windows.get(text.strip())
        if size:
            self.window_edit.setText(f"{size:,}")

    # ---- the service's own list ----
    def get_list(self) -> None:
        if self.lookup.running:
            return
        try:
            key = mc.key_for(self.conn, self.session.store, self.session.env)
        except Exception as exc:                   # noqa: BLE001 - shown
            self._list_failed(exc)
            return
        self.list_btn.setEnabled(False)
        self.banner.set("info", "Asking the service for its models…")
        self.lookup.start(mc.list_models, self.conn, key)

    def _listed(self, models) -> None:
        self.list_btn.setEnabled(True)
        typed = self.name.currentText()
        self.windows = {m.name: m.window for m in models if m.window}
        self.name.blockSignals(True)
        self.name.clear()
        self.name.addItems([m.name for m in models])
        self.name.setCurrentIndex(self.name.findText(typed) if typed else -1)
        self.name.setEditText(typed)
        self.name.blockSignals(False)
        if not models:
            self.banner.set("attention", "The service lists no models",
                            "Type the model's name instead.")
            return
        n = len(models)
        self.banner.set("info", f"The service has {n} model{'s' * (n != 1)}. Choose one.")
        if not typed:
            self.name.showPopup()

    def _list_failed(self, exc) -> None:
        self.list_btn.setEnabled(True)
        pr = describe(exc)
        self.banner.set("error", pr.title, f"{pr.body}\nYou can type the model's name instead.")

    def done(self, result: int) -> None:
        self.lookup.cancel()
        super().done(result)

    # ---- saving ----
    def save(self) -> None:
        from painter.errors import InvalidInput
        name = self.name.currentText().strip()
        if not name:
            raise InvalidInput("Give the model's name, as the service has it.")
        if self.pii.checkedButton() is None:
            raise InvalidInput("Say whether this model is approved for PII. If you aren't "
                               "sure, choose No; you can change it later.")
        was = self.old.name if self.old is not None else getattr(self, "old_name", "")
        kept = self.conn.model(was) if was else None
        model = replace(
            kept or Model(name), name=name, title=self.title.text().strip(),
            pii=self.yes.isChecked(), pii_at=self.conn.origin, images=self.images.isChecked(),
            pdfs=self.pdfs.isChecked(), window=_tokens(self.window_edit, "The context window"),
            longest_reply=_tokens(self.longest, "The longest reply"))
        if not was and self.conn.model(name) is not None:
            raise InvalidInput(f"{name} is already on this connection.")
        self.conn = mc.put(self.session.settings, self.conn.with_model(model, was))
        self.session.save()
