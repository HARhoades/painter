"""The Grade screen's section summary: a strip across the top that folds to one line.

Left, the section-wide figures (average, spread, range, time, flagged, codes);
right, an average bar per rubric category. Every figure counts the students
marked done, except the time, which counts every student graded so far.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from statistics import median

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QProgressBar, QVBoxLayout, QWidget

from painter.gui.widgets import Card, badge, button, clear, hbox, label
from painter.rubric import CategoryAverage, Summary

TWO_COLUMNS_FROM = 5          # categories in two columns from this many


@dataclass
class StripFigures:
    done: int
    total: int
    summary: Summary
    seconds: list[float] = field(default_factory=list)    # active time per student graded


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


def overall_figures(f: StripFigures) -> list[tuple[str, str, str]]:
    """(big text, caption, tooltip) for the left panel."""
    sm, out = f.summary, []
    if sm.students:
        out += [(f"{points(sm.mean_c)} / {points(sm.max_c)}",
                 f"average · {percent(sm.mean_c, sm.max_c)}", ""),
                (points(sm.sd_c), f"std dev · {percent(sm.sd_c, sm.max_c)}",
                 "Population standard deviation of the totals"),
                (f"{points(sm.low_c)} – {points(sm.high_c)}",
                 f"range · {percent(sm.low_c, sm.max_c)} – {percent(sm.high_c, sm.max_c)}", "")]
    if f.seconds:
        out.append((span(sum(f.seconds)), f"{span(median(f.seconds))} each",
                    "Time with the window active; median per student graded"))
    if sm.students:
        out.append((str(len(sm.flagged)), "flagged",
                    "\n".join(f"{who}: {', '.join(c)}" for who, c in sm.flagged)))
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
        row = QHBoxLayout(self.body_w)
        row.setContentsMargins(0, 6, 0, 0)
        row.setSpacing(12)
        self.overall = panel()
        self.figs = QGridLayout()
        self.figs.setHorizontalSpacing(28)
        self.figs.setVerticalSpacing(10)
        self.overall.layout().addLayout(self.figs)
        self.cats = panel()
        self.cats.layout().addWidget(label("By category", "subhead"))
        self.cat_grid = QGridLayout()
        self.cat_grid.setHorizontalSpacing(8)
        self.cat_grid.setVerticalSpacing(6)
        self.cats.layout().addLayout(self.cat_grid)
        self.cats.layout().addStretch(1)
        row.addWidget(self.overall, 0)
        row.addWidget(self.cats, 1)
        self.body.addWidget(self.body_w)

    def update_figures(self, f: StripFigures, opened: bool) -> None:
        self.done_text.setText(f"· {f.done} of {f.total} done")
        self.body_w.setVisible(opened)
        self.line.setVisible(not opened)
        self.line.setText(f"· {folded_line(f)}")
        self.toggle_btn.setText("Hide" if opened else "Show")
        if opened:
            self._fill_overall(f)
            self._fill_categories(f.summary.categories)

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
        groups = 2 if len(cats) >= TWO_COLUMNS_FROM else 1
        per_col = -(-len(cats) // groups)
        for i, cat in enumerate(cats):
            g, r = divmod(i, per_col)
            self._category_row(cat, r, g * 6, cat.id == low, named=groups == 1)
        for g in range(groups):
            self.cat_grid.setColumnStretch(g * 6 + 2, 1)
            if g:
                self.cat_grid.setColumnMinimumWidth(g * 6 - 1, 20)

    def _category_row(self, cat: CategoryAverage, r: int, c: int, is_low: bool,
                      named: bool) -> None:
        """One category. In two columns the name is on hover only, as in the score pane."""
        tip = "\n".join([f"{cat.id} {cat.name}"] + [
            f"{name}: −{points(off)} average off (cap {points(cap)})" for name, off, cap in cat.subs])
        code = label(cat.id, "code")
        code.setToolTip(tip)
        self.cat_grid.addWidget(code, r, c)
        if named:
            name = label(cat.name, wrap=True)
            name.setMaximumWidth(220)
            name.setToolTip(tip)
            self.cat_grid.addWidget(name, r, c + 1)
        if cat.off_the_top:
            off = label(f"−{points(cat.mean_c)} average, off the top", "muted")
            self.cat_grid.addWidget(off, r, c + 2, 1, 2)
            return
        bar = QProgressBar()
        bar.setObjectName("catbar")
        bar.setTextVisible(False)
        bar.setFixedHeight(10)
        bar.setMinimumWidth(60)
        bar.setMaximum(max(cat.cap_c, 1))
        bar.setValue(round(cat.mean_c))
        bar.setToolTip(tip)
        self.cat_grid.addWidget(bar, r, c + 2)
        self.cat_grid.addWidget(label(f"{points(cat.mean_c)} / {points(cat.cap_c)}"), r, c + 3)
        if is_low:
            self.cat_grid.addWidget(badge("lowest", "warn"), r, c + 4, Qt.AlignLeft)


def panel() -> QFrame:
    frame = QFrame()
    frame.setObjectName("stattile")
    lay = QVBoxLayout(frame)
    lay.setContentsMargins(16, 10, 16, 12)
    lay.setSpacing(4)
    return frame
