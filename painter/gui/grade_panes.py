"""The rubric and score panes, shared by the Grade screen and the rubric editor's Try
it, so what a try-out shows is what grading shows. They display and report; the rules
are services/grading_actions.py's Editor, and the screen decides."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QLayout, QPlainTextEdit, QProgressBar, QScrollArea, QVBoxLayout, QWidget,
)

from painter.gui.grade_widgets import CategoryBox, CodeRow, RowState
from painter.gui.widgets import Banner, button, clear, hbox, label
from painter.rubric import fmt, fmt_grade
from painter.rubric.model import INSTRUCTOR, PER
from painter.services.grading_actions import describe

PANE_PADDING = 10             # inside each pane, off its edges


def scroller(inner: QWidget) -> QScrollArea:
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setWidget(inner)
    area.setFrameShape(QScrollArea.NoFrame)
    # Rows wrap to the width; a pane dragged narrower than its content scrolls
    # sideways rather than cutting the content off.
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
    if inner.layout() is not None:          # scroll rather than squash when content grows
        inner.layout().setSizeConstraint(QLayout.SetMinimumSize)
    return area


def column() -> tuple[QWidget, QVBoxLayout]:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(*[PANE_PADDING] * 4)
    lay.setSpacing(8)
    return w, lay


class CodeRows(QWidget):
    """The rubric's notes, then a row per code under its category and subcategory."""
    toggled = Signal(str, bool)
    counted = Signal(str, int)
    entered = Signal(str, str, str)          # code, points, note

    def __init__(self):
        super().__init__()
        self.rubric = None
        self.rows: dict[str, CodeRow] = {}
        self.cats: dict[str, CategoryBox] = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.notes = label("", "muted", wrap=True)
        lay.addWidget(self.notes)
        inner, self.cats_layout = column()
        self.cats_layout.setContentsMargins(0, 0, 8, 0)     # clear of the scroll bar
        self.area = scroller(inner)
        lay.addWidget(self.area, 1)

    def build(self, session) -> None:
        """Rows for the session's rubric, from scratch."""
        rubric = self.rubric = session.rubric
        clear(self.cats_layout)
        self.rows, self.cats = {}, {}
        for cat in rubric.categories:
            box = CategoryBox(cat)
            self.cats[cat.id] = box
            subs = cat.subcategories or [None]
            for sub in subs:
                if sub is not None:
                    box.add_sub(sub.id)
                for code in [c for c in cat.codes if c.sub == (sub.id if sub else None)
                             or (sub is None and not cat.subcategories)]:
                    self._add_row(session, box, code)
            for code in [c for c in cat.codes if cat.subcategories and not c.sub]:
                self._add_row(session, box, code)
            self.cats_layout.addWidget(box)
        self.cats_layout.addStretch(1)
        notes = list(rubric.notes)
        notes += [f"{', '.join(lim.codes)}: up to {lim.max} together. {lim.note}".strip()
                  for cat in rubric.categories for lim in cat.limits]
        self.notes.setText("<br>".join(notes))
        self.notes.setVisible(bool(notes))

    def _add_row(self, session, box: CategoryBox, code) -> None:
        row = CodeRow(code, describe(session, code.code))
        row.toggled.connect(self.toggled)
        row.counted.connect(self.counted)
        row.entered.connect(self.entered)
        self.rows[code.code] = row
        box.rows_layout.addWidget(row)

    def show_result(self, ed, res, name: str) -> None:
        """What the editor's student has chosen and scored. name: theirs, for the
        tags that say whose a group member's code is."""
        sel, other, covered = ed.sel, ed.other, ed.covered()
        for code, row in self.rows.items():
            d = self.rubric.codes[code].deduction
            v, ov = sel.get(code), other.get(code)
            locked = ed.individual and ov is not None and d.kind != PER
            src = "shared" if locked or not ed.individual else "individual"
            line = next((ln for ln in res.lines if ln.code == code and ln.source == src), None)
            on = v is not None or locked
            pts = (f"−{fmt(line.points_c)}" if on and line else
                   "—" if d.kind == INSTRUCTOR else f"−{fmt(d.points_c or 0)}")
            tag = ""
            if ov is not None:
                n = ov if isinstance(ov, int) and not isinstance(ov, bool) else 0
                tag = (f"Whole group: {n}" if d.kind == PER else "Whole group") if ed.individual \
                    else (f"+{n} for {name} only" if d.kind == PER else f"Also on {name} only")
            row.show_state(RowState(on, locked, covered.get(code, ""),
                                    v if isinstance(v, int) and not isinstance(v, bool) else 0,
                                    pts, tag, v if isinstance(v, dict) else None))
        for cat in res.categories:
            text = (f"−{fmt_grade(cat.ded_c)} off the top" if cat.off_the_top and cat.ded_c else
                    "Off the top" if cat.off_the_top else
                    f"{fmt_grade(cat.score_c)} / {fmt_grade(cat.cap_c)}")
            subs = {s.id: f"{s.name}   {fmt_grade(s.cap_c - s.ded_c)} / {fmt_grade(s.cap_c)}"
                    for s in cat.subs}
            self.cats[cat.id].set_scores(text, subs)


class ScoreView(QWidget):
    """The total, a bar per category, what to fix or look at, and the comment as it
    will be written. .middle: room under the total for the screen's own cards."""

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.total = label("", "big")
        self.state = label("", "muted")
        lay.addLayout(hbox(self.total, None, self.state))
        self.middle = QVBoxLayout()
        self.middle.setSpacing(8)
        lay.addLayout(self.middle)
        self.bars = QVBoxLayout()
        lay.addLayout(self.bars)
        self.errors, self.flags, self.warnings = Banner(), Banner(), Banner()
        for b in (self.errors, self.flags, self.warnings):
            lay.addWidget(b)
        self.copied = label("", "muted")
        lay.addLayout(hbox(label("Comment", "h2"), None, self.copied,
                           button("Copy", "link", self.copy_comment)))
        self.comment = QPlainTextEdit()
        self.comment.setObjectName("comment")
        self.comment.setReadOnly(True)
        self.comment.setAccessibleName("The comment as it will be written")
        self.comment.setMinimumHeight(170)
        lay.addWidget(self.comment)

    def show_result(self, res, comment: str, notes: list[str], check: bool,
                    errors_title: str = "Fix before marking done") -> None:
        """notes: lines for the last banner; check: one of them is worth a look."""
        self.total.setText(f"{fmt_grade(res.total_c)}  / {fmt_grade(res.max_c)}")
        self._show_bars(res)
        self.errors.set("error", errors_title, "\n".join(res.errors)) \
            if res.errors else self.errors.set("info")
        self.flags.set("attention", "Flag for review",
                       "\n".join(f"{c} {n}" for c, n in res.flags)) \
            if res.flags else self.flags.set("info")
        self.warnings.set("attention" if check else "info", "", "\n".join(notes))
        if comment != self.comment.toPlainText():
            self.copied.setText("")
        self.comment.setPlainText(comment)

    def _show_bars(self, res) -> None:
        clear(self.bars)
        for cat in res.categories:
            if cat.off_the_top:
                if cat.ded_c:
                    self.bars.addWidget(label(f"{cat.name}: −{fmt_grade(cat.ded_c)} off the top",
                                              "muted", wrap=True))
                continue
            bar = QProgressBar()
            bar.setObjectName("catbar")
            bar.setTextVisible(False)
            bar.setFixedHeight(10)
            bar.setMinimumWidth(40)
            bar.setMaximum(max(cat.cap_c, 1))
            bar.setValue(cat.score_c)
            self.bars.addLayout(hbox(label(cat.id, "code"), bar,
                                     label(f"{fmt_grade(cat.score_c)} / {fmt_grade(cat.cap_c)}"),
                                     spacing=8))
        if res.adjustment_c:
            sign = "+" if res.adjustment_c > 0 else "−"
            self.bars.addWidget(label(f"Adjustments: {sign}{fmt(abs(res.adjustment_c))}", "muted"))

    def copy_comment(self) -> None:
        QGuiApplication.clipboard().setText(self.comment.toPlainText())
        self.copied.setText("✓ Copied")
