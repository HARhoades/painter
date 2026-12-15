"""The Grade screen's section summary: a strip across the top that folds to one line.

Left, the section-wide figures (average, median, spread, range, time, codes);
right, a table of the rubric's categories: average, most missed code, and a
dot per student with a tick at the average. Every figure counts the students
marked done, except the time, which counts every student graded so far.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from statistics import median

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame, QGridLayout, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget,
)

from painter.gui.style import PAINTER
from painter.gui.widgets import (
    Card, button, clear, hbox, label, lay_out_parents_now, show_now,
)
from painter.rubric import PACE_AFTER, CategoryAverage, Pace, Summary

QWIDGETSIZE_MAX = (1 << 24) - 1      # Qt's "no maximum" size; PySide6 doesn't export it


@dataclass
class StripFigures:
    done: int
    total: int
    summary: Summary
    seconds: list[float] = field(default_factory=list)    # active time per student graded
    pace: Pace | None = None                              # time left at the grader's pace


def points(c: float) -> str:
    """Hundredths as points, two decimals at most: 1850 -> '18.5', 143.4 -> '1.43'."""
    text = f"{c / 100:.2f}"
    return text.rstrip("0").rstrip(".")


def percent(c: float, max_c: int) -> str:
    return f"{100 * c / max_c:.1f}%" if max_c else "—"


def span(seconds: float) -> str:
    """45 s, 12 min, 1 h 05 min."""
    if seconds < 1:
        return "under 1 s"
    if seconds < 60:
        return f"{seconds:.0f} s"
    minutes = round(seconds / 60)
    return f"{minutes} min" if minutes < 60 else f"{minutes // 60} h {minutes % 60:02d} min"


def about(seconds: float) -> str:
    """Time left, rounded as an estimate deserves: to 5 min above an hour, else to the
    minute. 4210 -> '≈ 1 h 10 min'; 1500 -> '≈ 25 min'."""
    if seconds < 60:
        return "under 1 min"
    minutes = round(seconds / 60)
    if minutes < 60:
        return f"≈ {minutes} min"
    minutes = 5 * round(minutes / 5)
    return f"≈ {minutes // 60} h {minutes % 60:02d} min"


def pace_figure(p: Pace | None) -> tuple[str, str, str]:
    """The time-left figure. Always one, so the strip's height holds while grading."""
    if p is not None and not p.units_left:
        return ("0 min", "left · all done", "Every student is marked done.")
    if p is None or p.seconds_left is None:
        return ("—", f"time left · after {PACE_AFTER} done",
                f"Painter estimates the time left once {PACE_AFTER} students (or groups) "
                "are marked done.")
    return (about(p.seconds_left), f"left at your pace · {p.units_left} to go",
            f"The median time of the {p.units_done} students marked done "
            f"({span(p.unit_seconds)} each, a group counting once), times the "
            f"{p.units_left} still to grade.")


def overall_figures(f: StripFigures) -> list[tuple[str, str, str]]:
    """(big text, caption, tooltip) for the left panel."""
    sm, out = f.summary, []
    if sm.students:
        out += [(f"{points(sm.mean_c)} / {points(sm.max_c)}",
                 f"average · {percent(sm.mean_c, sm.max_c)}", ""),
                (f"{points(sm.median_c)} / {points(sm.max_c)}",
                 f"median · {percent(sm.median_c, sm.max_c)}", ""),
                (points(sm.sd_c), f"std dev · {percent(sm.sd_c, sm.max_c)}",
                 "Population standard deviation of the totals"),
                (f"{points(sm.low_c)} – {points(sm.high_c)}",
                 f"range · {percent(sm.low_c, sm.max_c)} – {percent(sm.high_c, sm.max_c)}", "")]
    if f.seconds:
        out.append((span(sum(f.seconds)), f"{span(median(f.seconds))} each",
                    "Time with the window active; median per student graded"))
    elif sm.students:                       # a slot kept, so the strip doesn't grow later
        out.append(("—", "time so far", "Time with the window active, once some is recorded"))
    if sm.students:
        out.append(pace_figure(f.pace))
        top = sm.codes[0] if sm.codes else None
        out.append((f"{top.code} ×{top.students}" if top else "—",
                    "most common code" if top else "no codes yet",
                    "\n".join(f"{c.code} {c.name}: {c.students} student"
                              f"{'s' * (c.students != 1)}" for c in sm.codes)))
    return out


def folded_line(f: StripFigures) -> str:
    sm = f.summary
    if not sm.students:
        return "no students marked done yet"
    parts = [f"average {points(sm.mean_c)}", f"SD {points(sm.sd_c)}",
             f"range {points(sm.low_c)} – {points(sm.high_c)}"]
    if sm.flagged:
        parts.append(f"{len(sm.flagged)} flagged")
    if f.pace is not None and f.pace.seconds_left is not None and f.pace.units_left:
        parts.append(f"{about(f.pace.seconds_left)} left")
    return " · ".join(parts)


def lowest(cats: list[CategoryAverage]) -> str | None:
    """The capped category with the smallest share of its points, if any fell short."""
    capped = [c for c in cats if not c.off_the_top and c.cap_c]
    if len(capped) < 2:
        return None
    low = min(capped, key=lambda c: c.mean_c / c.cap_c)
    return low.id if low.mean_c < low.cap_c else None


class SummaryStrip(Card):
    toggle_requested = Signal()

    def __init__(self):
        super().__init__(padding=14)
        self.done_text = label("", "muted")
        self.line = label("", "muted")
        self.toggle_btn = button("", "link", self.toggle_requested.emit)
        self.body.addLayout(hbox(label("Section summary", "h2"), self.done_text, self.line,
                                 None, self.toggle_btn, spacing=12))
        self.body_w = QWidget()
        row = self.row = QHBoxLayout(self.body_w)
        row.setContentsMargins(0, 6, 0, 0)
        row.setSpacing(12)
        self.overall = panel()
        self.figs = QGridLayout()
        self.figs.setHorizontalSpacing(24)
        self.figs.setVerticalSpacing(10)
        self.overall.layout().addStretch(1)         # figures centred top to bottom
        self.overall.layout().addLayout(self.figs)
        self.overall.layout().addStretch(1)
        self.cats = panel()
        self.cats.layout().addWidget(label("By category", "h2"))
        self.cat_grid = QGridLayout()
        self.cat_grid.setHorizontalSpacing(14)
        self.cat_grid.setVerticalSpacing(4)
        self.cats.layout().addLayout(self.cat_grid)
        self.cats.layout().addStretch(1)
        row.addWidget(self.overall, 0)
        row.addWidget(self.cats, 1)
        self.body.addWidget(self.body_w)
        self.shown = None           # what the open strip shows, so it's rebuilt only on a change

    def update_figures(self, f: StripFigures, opened: bool) -> None:
        self.done_text.setText(f"· {f.done} of {f.total} done")
        self.body_w.setVisible(opened)
        self.line.setVisible(not opened)
        self.line.setText(f"· {folded_line(f)}")
        self.toggle_btn.setText("Hide" if opened else "Show")
        shown = (overall_figures(f), f.summary.categories)
        if opened and shown != self.shown:
            self._rebuild(f, hold=self.shown is not None)
            self.shown = shown

    def _rebuild(self, f: StripFigures, hold: bool) -> None:
        """Rebuild the figures and the table, holding the strip's height meanwhile.

        This runs on every key press and click while grading (the time figure
        moves with each one). Qt lays the whole page out again each time one of
        the new widgets is shown, so unheld the strip shrinks when cleared and
        regrows a row at a time, moving the panes under it up and back down; a
        playing video, a native window, visibly jumps. Held, the panes move at
        most once, to the strip's new height."""
        if hold:
            self.body_w.setFixedHeight(self.body_w.height())
        self._fill_overall(f)
        self._fill_categories(f.summary.categories)
        show_now(self.body_w)                 # while held, not on a later turn of the loop
        if hold:
            self.body_w.setMinimumHeight(0)
            self.body_w.setMaximumHeight(QWIDGETSIZE_MAX)
            lay_out_parents_now(self.body_w)

    def _fill_overall(self, f: StripFigures) -> None:
        clear(self.figs)
        figures = overall_figures(f)
        if not f.summary.students:
            self.figs.addWidget(label("Figures appear as you mark students done.", "muted"),
                                0, 0, 1, 3)
        start = 1 if not f.summary.students else 0
        for i, (big, caption, tip) in enumerate(figures):
            cell = QVBoxLayout()
            cell.setSpacing(0)
            for w in (label(big, "stat"), label(caption, "muted")):
                w.setToolTip(tip)
                cell.addWidget(w)
            self.figs.addLayout(cell, start + i // 3, i % 3)

    def _fill_categories(self, cats: list[CategoryAverage]) -> None:
        clear(self.cat_grid)
        self.cats.setVisible(bool(cats))
        low = lowest(cats)
        for r, cat in enumerate(cats):
            self._category_row(cat, r, cat.id == low)
        self.cat_grid.setColumnStretch(4, 1)

    def _category_row(self, cat: CategoryAverage, r: int, is_low: bool) -> None:
        """Letter · name · average · most missed · a dot per student."""
        tip = "\n".join([f"{cat.id} {cat.name}"] + [
            f"{name}: −{points(off)} average off (cap {points(cap)})" for name, off, cap in cat.subs])
        name = label(cat.name, wrap=True)
        name.setMaximumWidth(170)
        if cat.off_the_top:
            avg = label(f"−{points(cat.mean_c)}" if round(cat.mean_c) else "0")
            tip += "\nAverage taken off the top of the total"
        else:
            avg = label(f"{points(cat.mean_c)} / {points(cat.cap_c)}", "lowavg" if is_low else "")
            if is_low:
                tip += "\nThe lowest share of its points of any category"
        top = cat.top_code
        missed = Elided(f"{top.code} {top.name} ({top.students})" if top else "—", "muted", 190)
        cells = [label(cat.id, "code"), name, avg, missed]
        if cat.off_the_top:
            taken = sum(1 for v in cat.values_c if v)
            cells.append(label(f"taken off for {taken} of {len(cat.values_c)}", "muted"))
        else:
            cells.append(DotPlot(cat.values_c, cat.cap_c, cat.mean_c))
        for c, w in enumerate(cells):
            w.setToolTip(tip if c < 3 else w.toolTip())
            self.cat_grid.addWidget(w, r, c, Qt.AlignVCenter)


class Elided(QLabel):
    """One line, cut with … to the room it gets; the whole text on hover."""

    def __init__(self, text: str, name: str, max_width: int):
        super().__init__(text)
        self.full, self.max_width = text, max_width
        self.setObjectName(name)
        self.setToolTip(text)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)

    def set_full(self, text: str) -> None:
        self.full = text
        self.setToolTip(text)
        self.setText(self.fontMetrics().elidedText(text, Qt.ElideRight, max(self.width(), 1)))
        self.updateGeometry()

    def sizeHint(self) -> QSize:                       # noqa: N802 - Qt name
        w = self.fontMetrics().horizontalAdvance(self.full) + 4
        return QSize(min(w, self.max_width), super().sizeHint().height())

    def minimumSizeHint(self) -> QSize:                # noqa: N802 - Qt name
        return QSize(min(60, self.sizeHint().width()), super().minimumSizeHint().height())

    def resizeEvent(self, ev):                         # noqa: N802 - Qt name
        self.setText(self.fontMetrics().elidedText(self.full, Qt.ElideRight, self.width()))
        super().resizeEvent(ev)


class DotPlot(QWidget):
    """A track from 0 to the category's cap: a dot per student, a tick at the average."""

    def __init__(self, values_c: list[int], cap_c: int, mean_c: float):
        super().__init__()
        self.values, self.cap, self.mean = values_c, max(cap_c, 1), mean_c
        self.setMinimumSize(100, 20)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setToolTip(f"A dot per student marked done, from 0 to {points(cap_c)}; "
                        f"the tick is the average.\nLow {points(min(values_c))}, "
                        f"high {points(max(values_c))}" if values_c else "")

    def x(self, value: float) -> float:
        return 7 + (self.width() - 14) * min(max(value, 0), self.cap) / self.cap

    def paintEvent(self, _):                          # noqa: N802 - Qt name
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        mid = self.height() / 2
        p.setPen(QPen(QColor(PAINTER.line), 2))
        p.drawLine(QPointF(self.x(0), mid), QPointF(self.x(self.cap), mid))
        dot = QColor(PAINTER.secondary)
        dot.setAlpha(150)
        p.setPen(Qt.NoPen)
        p.setBrush(dot)
        for v in self.values:
            p.drawEllipse(QRectF(self.x(v) - 4.5, mid - 4.5, 9, 9))
        p.setPen(QPen(QColor(PAINTER.ink), 2))
        p.drawLine(QPointF(self.x(self.mean), mid - 8), QPointF(self.x(self.mean), mid + 8))
        p.end()


def panel() -> QFrame:
    frame = QFrame()
    frame.setObjectName("stattile")
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(16, 10, 16, 12)
    lay.setSpacing(4)
    return frame
