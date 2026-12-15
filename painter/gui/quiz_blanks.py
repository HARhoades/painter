"""The blanks of a fill-in-the-blank card: one row per [[ ]] in the question text.

Each blank is a typed answer (accepted answers, how they match), a dropdown
(choices, one correct) or a word bank blank (its answer is a word from the
card's word bank). Below the rows, the word bank itself: its words (answers
and wrong words) and whether a word can be used more than once.

Rows follow the question text: the card calls follow_stem() after each edit
of the stem, and quiz.types.rich_fill_blank.sync_blanks matches rows to markers.
The widget edits the card's body in place (bind()).
"""
from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QLineEdit, QPlainTextEdit, QRadioButton, QSpinBox,
    QVBoxLayout, QWidget,
)

from painter.gui.quiz_fields import FieldWidget, row_frame
from painter.gui.widgets import button, clear, hbox, label
from painter.quiz.types._shared import new_id
from painter.quiz.types.rich_fill_blank import markers, new_blank, plain, sync_blanks

BLANK_KINDS = (("open", "Typed answer"), ("dropdown", "Dropdown"),
               ("wordbank", "Word bank"))
MATCHES = (("exact", "Exactly one of these"), ("close", "Close enough (typos allowed)"),
           ("contains", "Contains the answer"), ("regex", "Matches a pattern"))


def combo(name: str, options, value) -> QComboBox:
    c = QComboBox()
    c.setAccessibleName(name)
    for val, text in options:
        c.addItem(text, val)
    c.setCurrentIndex(max(c.findData(value), 0))
    return c


class BlankListField(FieldWidget):
    """Edits body["blanks"] (and the word bank) in place; `edited` after each
    change by the user."""

    def __init__(self, name: str):
        super().__init__()
        self.name = name
        self.body: dict = {"blanks": [], "word_bank": [], "reuse_word_bank": False}
        self.texts: list[str] = []
        self.box = QVBoxLayout()
        self.box.setSpacing(8)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(self.box)

    @property
    def rows(self) -> list[dict]:
        return self.body.setdefault("blanks", [])

    @property
    def bank(self) -> list[dict]:
        return self.body.setdefault("word_bank", [])

    def bind(self, body: dict) -> None:
        """The card's body: blanks, word_bank and reuse_word_bank are edited there."""
        self.body = body
        self._build()

    # ---- following the question text ----
    def follow_stem(self, stem_html: str, sync: bool = True) -> None:
        """Show the stem's markers; with sync, also add, drop or re-match blanks
        so there is one per marker (the list is changed in place)."""
        self.texts = [plain(t) for t in markers(stem_html)]
        if sync:
            self.rows[:] = sync_blanks(stem_html, self.rows, self.bank)
        self._build()

    def _build(self):
        clear(self.box)
        if not self.rows:
            self.box.addWidget(label("No blanks yet. Type [[ ]] around a missing word in "
                                     "the question text, for example \"Roses are [[red]]\".",
                                     "muted", wrap=True))
        for n, row in enumerate(self.rows, start=1):
            self.box.addWidget(self._row(n, row))
        if self.bank or any(r.get("kind") == "wordbank" for r in self.rows):
            self.box.addWidget(self._word_bank())

    def _row(self, n: int, row: dict) -> QWidget:
        frame = row_frame()
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(10, 8, 10, 8)
        shown = self.texts[n - 1] if n <= len(self.texts) else "(not in the question text)"
        kind = combo(f"Blank {n}: kind", BLANK_KINDS, row.get("kind"))
        kind.activated.connect(lambda _=0, r=row, k=kind: self._kind(r, k.currentData()))
        lay.addLayout(hbox(label(f"<b>Blank {n}</b>"), label(f"[[{shown}]]", "muted"),
                           None, kind, spacing=6))
        {"dropdown": self._dropdown, "wordbank": self._wordbank_blank}.get(
            row.get("kind"), self._open)(n, row, lay)
        return frame

    # ---- a typed answer ----
    def _open(self, n: int, row: dict, lay) -> None:
        match = combo(f"Blank {n}: how answers match", MATCHES, row.get("match"))
        match.activated.connect(lambda _=0, r=row, m=match: self._match(r, m.currentData()))
        lay.addLayout(hbox(label("Accept", "muted"), match, None, spacing=6))
        answers = QPlainTextEdit("\n".join(str(a) for a in row.get("answers") or []))
        answers.setAccessibleName(f"Blank {n}: accepted answers, one per line")
        answers.setPlaceholderText("One accepted answer per line"
                                   if row.get("match") == "exact" else "The answer")
        answers.setMaximumHeight(72 if row.get("match") == "exact" else 34)
        answers.textChanged.connect(lambda r=row, a=answers: self._set(
            r, "answers", [x.strip() for x in a.toPlainText().splitlines() if x.strip()]))
        lay.addWidget(answers)
        if row.get("match") == "close":
            case = QCheckBox("Ignore capitals")
            case.setChecked(bool(row.get("ignore_case")))
            case.clicked.connect(lambda on, r=row: self._set(r, "ignore_case", on))
            off = QSpinBox()
            off.setRange(0, 10)
            off.setAccessibleName(f"Blank {n}: letters allowed off")
            off.setValue(int(row.get("edit_distance") or 0)
                         if str(row.get("edit_distance")).isdigit() else 1)
            off.valueChanged.connect(lambda v, r=row: self._set(r, "edit_distance", v))
            lay.addLayout(hbox(case, None, label("letters allowed off", "muted"), off,
                               spacing=6))

    # ---- a dropdown ----
    def _dropdown(self, n: int, row: dict, lay) -> None:
        group = QButtonGroup(self)
        choices = row.setdefault("choices", [])
        for m, c in enumerate(choices):
            mark = QRadioButton("Correct")
            mark.setAccessibleName(f"Blank {n}: choice {m + 1} is correct")
            mark.setChecked(bool(c.get("correct")))
            group.addButton(mark)
            mark.clicked.connect(lambda _=False, r=row, i=m: self._correct(r, i))
            text = QLineEdit(c.get("text") or "")
            text.setAccessibleName(f"Blank {n}: choice {m + 1}")
            text.textEdited.connect(lambda t, ch=c: self._set(ch, "text", t))
            drop = button("✕", "icon", lambda _=False, r=row, i=m: self._drop_choice(r, i),
                          f"Remove choice {m + 1} of blank {n}")
            lay.addLayout(hbox(mark, text, drop, spacing=6))
        add = button("＋ Add choice", "secondary", lambda _=False, r=row: self._add_choice(r))
        lay.addLayout(hbox(add, None, self._shuffle_box(row), spacing=6))

    def _shuffle_box(self, row: dict, what: str = "choices") -> QCheckBox:
        shuffle = QCheckBox(f"Shuffle the {what}")
        shuffle.setChecked(bool(row.get("shuffle")))
        shuffle.clicked.connect(lambda on, r=row: self._set(r, "shuffle", on))
        return shuffle

    # ---- a word bank blank ----
    def _wordbank_blank(self, n: int, row: dict, lay) -> None:
        words = [(w["id"], w.get("text") or "(empty word)") for w in self.bank]
        pick = combo(f"Blank {n}: answer from the word bank",
                     [(None, "Choose a word…")] + words, row.get("answer"))
        pick.activated.connect(lambda _=0, r=row, p=pick: self._set(r, "answer",
                                                                    p.currentData()))
        lay.addLayout(hbox(label("Answer", "muted"), pick, None, self._shuffle_box(row, "words"),
                           spacing=6))

    # ---- the word bank ----
    def _word_bank(self) -> QWidget:
        frame = row_frame()
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.addWidget(label("<b>Word bank</b>"))
        lay.addWidget(label("Students drag words from here into the word bank blanks. "
                            "Words no blank uses are wrong answers.", "muted", wrap=True))
        used = {r.get("answer") for r in self.rows if r.get("kind") == "wordbank"}
        for m, w in enumerate(self.bank):
            text = QLineEdit(w.get("text") or "")
            text.setAccessibleName(f"Word bank word {m + 1}")
            text.textEdited.connect(lambda t, word=w: self._set(word, "text", t))
            text.editingFinished.connect(lambda: QTimer.singleShot(0, self._build_later))
            note = label("answer" if w.get("id") in used else "wrong word", "muted")
            drop = button("✕", "icon", lambda _=False, i=m: self._drop_word(i),
                          f"Remove word {m + 1} from the word bank")
            lay.addLayout(hbox(text, note, drop, spacing=6))
        reuse = QCheckBox("Students can use a word more than once")
        reuse.setChecked(bool(self.body.get("reuse_word_bank")))
        reuse.clicked.connect(lambda on: self._set(self.body, "reuse_word_bank", on))
        add = button("＋ Add word", "secondary", lambda _=False: self._add_word())
        lay.addLayout(hbox(add, None, reuse, spacing=6))
        return frame

    def _build_later(self) -> None:
        """After a word is renamed: the blanks' answer lists show the new text."""
        if any(r.get("kind") == "wordbank" for r in self.rows):
            self._build()

    # ---- changes ----
    def _set(self, row: dict, key: str, value) -> None:
        row[key] = value
        self.edited.emit()

    def _kind(self, row: dict, kind: str) -> None:
        if kind == row.get("kind"):
            return
        i = next((n for n, r in enumerate(self.rows) if r is row), len(self.texts))
        taken = () if self.body.get("reuse_word_bank") else \
            {r.get("answer") for r in self.rows if r is not row and r.get("kind") == "wordbank"}
        fresh = new_blank(kind, self.texts[i] if i < len(self.texts) else "", self.bank, taken)
        fresh["id"] = row.get("id") or fresh["id"]
        row.clear()
        row.update(fresh)
        self._changed()

    def _match(self, row: dict, match: str) -> None:
        row["match"] = match
        if match == "close":
            row.setdefault("ignore_case", True)
            row.setdefault("edit_distance", 1)
        self._changed()

    def _correct(self, row: dict, i: int) -> None:
        for m, c in enumerate(row.get("choices") or []):
            c["correct"] = m == i
        self.edited.emit()

    def _add_choice(self, row: dict) -> None:
        row.setdefault("choices", []).append({"id": new_id(), "text": "", "correct": False})
        self._changed()

    def _drop_choice(self, row: dict, i: int) -> None:
        del row["choices"][i]
        self._changed()

    def _add_word(self) -> None:
        self.bank.append({"id": new_id(), "text": ""})
        self._changed()

    def _drop_word(self, i: int) -> None:
        del self.bank[i]
        self._changed()

    def _changed(self) -> None:
        self._build()
        self.edited.emit()

    def value(self) -> list[dict]:
        return self.rows

    def set_value(self, value) -> None:
        if isinstance(value, list):
            self.body["blanks"] = value
        self._build()
