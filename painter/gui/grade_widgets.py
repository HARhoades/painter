"""The rubric pane of the Grade screen: a row per code, grouped by category
and subcategory (rubric grading G3). The rows only show and report; the
screen decides (services/grading_actions.py) and tells them what to show."""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QPoint, QStringListModel, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QCompleter, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from painter.gui.widgets import badge, button, clear, hbox, label, plain, restyle
from painter.rubric.model import INSTRUCTOR, PER, fmt


def saved_completer(edit: QLineEdit) -> QCompleter:
    """Suggestions from saved notes as you type (any part of a note, any capitals)."""
    comp = QCompleter(QStringListModel([], edit), edit)      # parented: Qt keeps the model
    comp.setCaseSensitivity(Qt.CaseInsensitive)
    comp.setFilterMode(Qt.MatchContains)
    edit.setCompleter(comp)
    return comp


def popup_below(menu, w: QWidget) -> None:
    menu.popup(w.mapToGlobal(QPoint(0, w.height())))


@dataclass
class RowState:
    """What one code's row shows for the current student and scope."""
    on: bool = False
    locked: bool = False           # chosen for the whole group, seen from "Only this student"
    covered_by: str = ""
    count: int = 0
    points: str = ""               # "−1.50", or "—" for an instructor code not chosen
    tag: str = ""                  # "Whole group: 2", "Also on Ana only", ...
    instructor: dict | None = None  # {"points", "note"} while an instructor code is chosen


class CodeRow(QFrame):
    toggled = Signal(str, bool)
    counted = Signal(str, int)
    entered = Signal(str, str, str)          # code, points, note
    note_used = Signal(str, str)             # code, a saved note picked as you typed

    def __init__(self, code, describe_text: str):
        super().__init__()
        self.setObjectName("coderow")
        self.setCursor(Qt.PointingHandCursor)       # the whole card toggles the code
        self._state = RowState()
        self.code = code.code
        self.kind = code.deduction.kind
        col = QVBoxLayout(self)
        col.setContentsMargins(10, 6, 10, 6)
        col.setSpacing(3)
        col.addLayout(self._top(code))
        self.meta = label(describe_text, "muted", wrap=True)
        self.meta.setVisible(bool(describe_text))
        col.addWidget(self.meta)
        self.note = label(code.note, "muted", wrap=True)
        self.note.setVisible(bool(code.note))
        col.addWidget(self.note)
        self.fields = self._instructor_fields() if self.kind == INSTRUCTOR else None
        if self.fields:
            col.addWidget(self.fields)
        self.info = label("", wrap=True)
        self.info.setText("".join([f"<p>{code.desc}</p>" if code.desc else "",
                                   f"<p><i>Example:</i> {code.example}</p>" if code.example else ""]))
        self.info.setVisible(False)
        for lab in self.findChildren(QLabel):       # text in a card is for clicking, not selecting
            lab.setTextInteractionFlags(Qt.NoTextInteraction)
        col.addWidget(self.info)

    def _top(self, code) -> QHBoxLayout:
        if self.kind == PER:
            self.minus = button("−", "icon", lambda: self.counted.emit(self.code, self._n - 1),
                                f"Remove one {self.code}")
            self.count = label("0")
            self.count.setAlignment(Qt.AlignCenter)
            self.count.setMinimumWidth(22)
            self.plus = button("+", "icon", lambda: self.counted.emit(self.code, self._n + 1),
                               f"Add one {self.code}")
            control = QWidget()
            control.setLayout(hbox(self.minus, self.count, self.plus, spacing=2))
            self.check = None
        else:
            self.check = QCheckBox()
            self.check.setAccessibleName(f"{code.code} {code.name}")
            self.check.clicked.connect(lambda on: self.toggled.emit(self.code, on))
            control = self.check
        self._n = 0
        self.code_label = label(code.code, "code")
        self.name = label(code.name, wrap=True)
        self.flag = badge("Review", "warn") if code.review_flag else None
        self.tag = label("", "tag")
        self.points = label("")
        self.more = button("?", "icon", self._toggle_info, f"Details for {code.code}")
        items = [control, self.code_label, self.name] + ([self.flag] if self.flag else [])
        lay = hbox(*items, self.tag, self.points, self.more, spacing=6)
        lay.setStretch(2, 1)                      # the name takes the room, and wraps
        return lay

    def _instructor_fields(self) -> QWidget:
        w = QWidget()
        self.p_edit = QLineEdit()
        self.p_edit.setPlaceholderText("Points")
        self.p_edit.setAccessibleName(f"{self.code} points")
        self.p_edit.setMaximumWidth(90)
        self.n_edit = QLineEdit()
        self.n_edit.setPlaceholderText("What was missing (goes in the comment)")
        self.n_edit.setAccessibleName(f"{self.code} note")
        for e in (self.p_edit, self.n_edit):
            e.textEdited.connect(lambda _t: self.entered.emit(self.code, self.p_edit.text(),
                                                              self.n_edit.text()))
        # Saved notes (G10): suggestions as you type, and a menu (built by the screen).
        self.completer = saved_completer(self.n_edit)
        self.completer.activated.connect(self._completed)
        self.saved_points: dict[str, str] = {}
        self.notes_menu = None                       # set by the screen: () -> QMenu
        self.saved_btn = button("★", "icon", self._show_notes, f"Saved notes for {self.code}")
        self.saved_btn.setAccessibleName(f"Saved notes for {self.code}")
        w.setLayout(hbox(self.p_edit, self.n_edit, self.saved_btn, spacing=6))
        return w

    def set_saved(self, notes) -> None:
        """The saved notes offered as you type (SavedNote list, most used first)."""
        self.saved_points = {n.text: n.points for n in notes}
        self.completer.model().setStringList([n.text for n in notes])

    def fill(self, points: str, note: str) -> None:
        """A saved note chosen: as if typed. Its points only fill an empty field."""
        if points and not self.p_edit.text().strip():
            self.p_edit.setText(points)
        self.n_edit.setText(note)
        self.entered.emit(self.code, self.p_edit.text(), note)

    def _completed(self, text: str) -> None:
        self.fill(self.saved_points.get(text, ""), text)
        self.note_used.emit(self.code, text)

    def _show_notes(self) -> None:
        if self.notes_menu is not None:
            popup_below(self.notes_menu(), self.saved_btn)

    def mousePressEvent(self, ev):                    # noqa: N802 - Qt name
        if ev.button() == Qt.LeftButton:
            ev.accept()                               # so the release comes here too
        else:
            super().mousePressEvent(ev)

    def mouseReleaseEvent(self, ev):                  # noqa: N802 - Qt name
        """A click anywhere on the card toggles the code. Buttons, the tick box
        and the instructor fields take their own clicks, so they never get here."""
        if ev.button() != Qt.LeftButton or not self.rect().contains(ev.position().toPoint()):
            return super().mouseReleaseEvent(ev)
        st = self._state
        if st.covered_by or st.locked:
            return
        if self.kind == PER:
            self.counted.emit(self.code, 0 if st.count else 1)
        else:
            self.toggled.emit(self.code, not st.on)

    def _toggle_info(self):
        self.info.setVisible(not self.info.isVisible())

    def show_state(self, st: RowState) -> None:
        self._state = st
        self._n = st.count
        state = "covered" if st.covered_by else "inherited" if st.locked else "on" if st.on else ""
        restyle(self, state=state)
        if self.check is not None:
            self.check.setChecked(st.on)
            self.check.setEnabled(not st.covered_by and not st.locked)
        else:
            self.count.setText(str(st.count))
            self.minus.setEnabled(st.count > 0)
            self.plus.setEnabled(not st.covered_by)
        self.points.setText(st.points)
        tag = st.tag + (f"  Covered by {st.covered_by}" if st.covered_by else "")
        self.tag.setText(tag.strip())
        self.tag.setVisible(bool(tag.strip()))
        if self.fields is not None:
            self.fields.setVisible(st.instructor is not None)
            if st.instructor is not None:
                for edit, key in ((self.p_edit, "points"), (self.n_edit, "note")):
                    if not edit.hasFocus() and edit.text() != str(st.instructor.get(key) or ""):
                        edit.setText(str(st.instructor.get(key) or ""))


class CategoryBox(QWidget):
    """A category: its header (click to fold) and its subcategories' rows."""

    def __init__(self, cat):
        super().__init__()
        self.cat_id = cat.id
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(4)
        self.head = QPushButton()
        self.head.setObjectName("cathead")
        self.head.setCheckable(True)
        self.head.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)   # long names don't widen the pane
        self.head.setChecked(True)
        self.head.clicked.connect(lambda on: self.body.setVisible(on))
        col.addWidget(self.head)
        self.body = QWidget()
        self.rows_layout = QVBoxLayout(self.body)
        self.rows_layout.setContentsMargins(0, 0, 0, 0)
        self.rows_layout.setSpacing(4)
        col.addWidget(self.body)
        self.sub_labels: dict[str, object] = {}
        self.name = cat.name

    def add_sub(self, sub_id: str) -> None:
        lab = label("", "subhead")
        self.sub_labels[sub_id] = lab
        self.rows_layout.addWidget(lab)

    def set_scores(self, text: str, subs: dict[str, str]) -> None:
        self.head.setText(plain(f"▾  {self.cat_id}   {self.name}      {text}"))
        for sub_id, t in subs.items():
            if sub_id in self.sub_labels:
                self.sub_labels[sub_id].setText(t)


class AdjustmentsBox(QFrame):
    """Points taken off or added for one student, each with a reason."""
    changed = Signal()
    reason_used = Signal(str)                # a saved reason picked as you typed

    def __init__(self):
        super().__init__()
        self.setObjectName("card")
        col = QVBoxLayout(self)
        col.setContentsMargins(12, 8, 12, 8)
        self.title = label("", "h2", wrap=True)     # its own row: wraps between words
        self.add_btn = button("Add adjustment", "secondary", self._add)
        col.addWidget(self.title)
        col.addWidget(label("Comes off (or is added to) the total after the rubric, such as "
                            "a late penalty or a bump. Each goes in the comment with its reason.",
                            "muted", wrap=True))
        self.grid = QGridLayout()
        col.addLayout(self.grid)
        col.addLayout(hbox(self.add_btn, None))
        self.items: list[dict] = []
        self.saved: list = []                    # saved reasons (G10), most used first
        self.notes_menu = None                   # set by the screen: (reason, points, fill) -> QMenu

    def set_saved(self, notes) -> None:
        self.saved = list(notes)
        for comp in self.findChildren(QCompleter):
            comp.model().setStringList([n.text for n in self.saved])

    def show_items(self, who: str, items: list[dict]) -> None:
        """items is the student's list itself: edits change it in place."""
        self.items = items
        self.title.setText(f"Adjustments for {who}")
        clear(self.grid)
        for k, it in enumerate(items):
            self._row(k, it)

    def _row(self, k: int, it: dict) -> None:
        raw = str(it.get("points") or "").strip()
        sign = QComboBox()
        sign.addItems(["Take off", "Add"])
        sign.setCurrentIndex(0 if raw.startswith("-") or not raw else 1)
        amount = QLineEdit(raw.lstrip("+-"))
        amount.setPlaceholderText("Points")
        amount.setAccessibleName("Points")
        amount.setMaximumWidth(90)
        reason = QLineEdit(it.get("reason") or "")
        reason.setPlaceholderText("Reason, e.g. Late submission (2 days)")
        reason.setAccessibleName("Reason")

        def update(*_):
            n = amount.text().strip()
            it["points"] = (("-" if sign.currentIndex() == 0 else "+") + n) if n else ""
            it["reason"] = reason.text()
            self.changed.emit()

        def fill(points: str, text: str):
            """A saved reason chosen; its signed points fill an empty amount."""
            p = str(points or "").strip()
            if p and not amount.text().strip():
                sign.setCurrentIndex(1 if p.startswith("+") else 0)
                amount.setText(p.lstrip("+-"))
            reason.setText(text)
            update()

        def completed(text: str):
            fill(next((n.points for n in self.saved if n.text == text), ""), text)
            self.reason_used.emit(text)
        sign.currentIndexChanged.connect(update)
        amount.textEdited.connect(update)
        reason.textEdited.connect(update)
        comp = saved_completer(reason)
        comp.model().setStringList([n.text for n in self.saved])
        comp.activated.connect(completed)
        star = button("★", "icon", None, "Saved reasons")
        star.setAccessibleName("Saved reasons")
        star.clicked.connect(lambda: self.notes_menu and popup_below(
            self.notes_menu(reason.text(), it.get("points") or "", fill), star))
        remove = button("✕", "icon", lambda: self._remove(it), "Remove this adjustment")
        for col, w in enumerate((sign, amount, reason, star, remove)):
            self.grid.addWidget(w, k, col)
        self.grid.setColumnStretch(2, 1)

    def _add(self):
        self.items.append({"points": "", "reason": ""})
        self._row(len(self.items) - 1, self.items[-1])
        self.changed.emit()

    def _remove(self, it: dict):
        self.items.remove(it)
        self.show_items(self.title.text().removeprefix("Adjustments for "), self.items)
        self.changed.emit()
