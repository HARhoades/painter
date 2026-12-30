"""The rubric editor's outline (rubric authoring R2): Rubric settings, then a
card per category holding its subcategories and codes, each a row with its
points and a mark for problems (● stops grading, ▲ worth a look).

What a model suggests is marked on the rows it would change, with buttons to accept or
dismiss it; something new has a row of its own (a ghost) where it would go.

The outline never moves anything itself. A drag (or Alt+Shift+↑/↓) becomes a
move request, (what, index in its own list, subcategory for a code), which the
editor applies with painter.rubric.edit.move and then shows the document again.
Codes stay in their category: moving one to another category is "Move to
category…", which gives it a new id.

Typing in a form changes names and points, not the shape of the rubric; then
the rows are updated where they are, so the outline doesn't flicker or jump.
"""
from __future__ import annotations

from dataclasses import dataclass
import json

from PySide6.QtCore import QEvent, QMimeData, QPoint, Qt, Signal
from PySide6.QtGui import QDrag
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QFrame, QHBoxLayout, QLabel, QScrollArea,
    QSizePolicy, QVBoxLayout, QWidget,
)

from painter.gui.widgets import button, restyle, show_now
from painter.rubric.edit import KEEP
from painter.rubric.model import OFF_THE_TOP, fmt, to_c

SETTINGS = ("rubric",)
MIME = "application/x-painter-rubric-item"
ABOVE, BELOW, ON = (QAbstractItemView.AboveItem, QAbstractItemView.BelowItem,
                    QAbstractItemView.OnItem)


@dataclass(frozen=True)
class Suggestion:
    """What a row says about the changes suggested to it."""
    mark: str                                        # "New", "Changed", "Moves to E"…
    tip: str
    can: bool = True                                 # it can be accepted
    struck: bool = False                             # it would go from here


def rows_of(doc: dict) -> set[tuple]:
    """Every row a rubric has."""
    out = {SETTINGS}
    for cat in doc["categories"]:
        out.add(("category", cat["id"]))
        out |= {("sub", cat["id"], s["id"]) for s in cat.get("subcategories") or []}
        out |= {("code", c["code"]) for c in cat.get("codes", [])}
    return out


def _points(d: dict) -> str:
    kind = d.get("kind")
    if kind == "instructor":
        return "instr."
    p = d.get("points")
    return f"−{fmt(to_c(p))}" + (" each" if kind == "per" else "") if p is not None else ""


def _cap(value) -> str:
    return fmt(to_c(value)) if value is not None else ""


class ElideLabel(QLabel):
    """A one-line label that ends in … when there isn't room (full text on hover)."""

    def __init__(self, text: str = ""):
        super().__init__()
        self.full = ""
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setMinimumWidth(40)
        self.set(text)

    def set(self, text: str) -> None:
        self.full = text
        self.setToolTip(text)
        self._elide()

    def resizeEvent(self, event):                       # noqa: N802 (Qt name)
        super().resizeEvent(event)
        self._elide()

    def _elide(self) -> None:
        self.setText(self.fontMetrics().elidedText(self.full, Qt.ElideRight,
                                                   max(self.width(), 40)))


class Row(QFrame):
    """One line of the outline: Rubric settings, a category, a subcategory or a code."""

    def __init__(self, outline: "Outline", where: tuple, kind: str):
        super().__init__()
        self.outline, self.where, self.kind = outline, where, kind
        self.setObjectName("outrow")
        self.setProperty("kind", kind)
        self.setAcceptDrops(where != SETTINGS)
        self.setFocusPolicy(Qt.NoFocus)
        self.setCursor(Qt.PointingHandCursor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(30 if kind == "code" else 10, 6, 10, 6)
        lay.setSpacing(10)
        self.badge = QLabel()
        self.badge.setObjectName("outbadge")
        self.badge.setProperty("kind", kind)
        self.badge.setAlignment(Qt.AlignCenter)
        self.name = ElideLabel()
        self.name.setObjectName("outname")
        self.name.setProperty("kind", kind)
        self.info = QLabel()
        self.info.setObjectName("outinfo")
        self.mark = QLabel()
        self.mark.setObjectName("outmark")
        self.says = QLabel()
        self.says.setObjectName("outsays")
        self.says.setTextFormat(Qt.PlainText)
        self.yes = button("✓", "icon", lambda: outline.accepted.emit(self.where), "Accept")
        self.no = button("✕", "icon", lambda: outline.dismissed.emit(self.where), "Dismiss")
        for w in (self.badge, self.name, self.says, self.info, self.mark, self.yes, self.no):
            lay.addWidget(w)
        lay.setStretch(1, 1)
        self.suggest(None)
        self.press: QPoint | None = None

    def set(self, badge: str, name: str, info: str, mark: str | None) -> None:
        self.badge.setText(badge)
        self.badge.setVisible(bool(badge))
        self.name.set(name)
        self.info.setText(info)
        self.mark.setText({"error": "●", "warning": "▲"}.get(mark, ""))
        restyle(self.mark, kind=mark or "")
        self.mark.setToolTip("Has a problem that stops grading" if mark == "error" else
                             "Has something worth a look" if mark else "")
        self.setAccessibleName(f"{badge} {name} {info}".strip())

    def suggest(self, s: Suggestion | None) -> None:
        """Mark what a model suggests here, or nothing."""
        for w in (self.says, self.yes, self.no):
            w.setVisible(s is not None)
        self.yes.setEnabled(s is not None and s.can)
        self.says.setText(s.mark if s else "")
        self.setToolTip(s.tip if s else "")
        font = self.name.font()
        font.setStrikeOut(s is not None and s.struck)
        self.name.setFont(font)
        if s is not None:
            self.yes.setAccessibleName(f"Accept: {self.accessibleName()}, {s.mark}")
            self.no.setAccessibleName(f"Dismiss: {self.accessibleName()}, {s.mark}")
        restyle(self, suggested="true" if s else "")

    def select(self, on: bool) -> None:
        restyle(self, state="selected" if on else "")

    # ---- clicks and drags ----
    def mousePressEvent(self, event):                   # noqa: N802
        if event.button() == Qt.LeftButton:
            self.press = event.position().toPoint()
            self.outline.choose(self.where)

    def mouseMoveEvent(self, event):                    # noqa: N802
        if self.press is None or self.where == SETTINGS or self.where in self.outline.ghosts:
            return
        if (event.position().toPoint() - self.press).manhattanLength() < \
                QApplication.startDragDistance():
            return
        self.press = None
        data = QMimeData()
        data.setData(MIME, json.dumps(list(self.where)).encode())
        drag = QDrag(self)
        drag.setMimeData(data)
        drag.setPixmap(self.grab())
        drag.exec(Qt.MoveAction)

    def mouseReleaseEvent(self, event):                 # noqa: N802
        self.press = None

    def dragEnterEvent(self, event):                    # noqa: N802
        if event.mimeData().hasFormat(MIME):
            event.acceptProposedAction()

    def dragMoveEvent(self, event):                     # noqa: N802
        if not event.mimeData().hasFormat(MIME):
            return
        src = tuple(json.loads(bytes(event.mimeData().data(MIME)).decode()))
        pos = self.outline.drop_position(src, self.where, event.position().y(), self.height())
        restyle(self, drop={ABOVE: "above", BELOW: "below", ON: "on"}[pos])
        event.acceptProposedAction()

    def dragLeaveEvent(self, event):                    # noqa: N802
        restyle(self, drop="")

    def dropEvent(self, event):                         # noqa: N802
        restyle(self, drop="")
        src = tuple(json.loads(bytes(event.mimeData().data(MIME)).decode()))
        pos = self.outline.drop_position(src, self.where, event.position().y(), self.height())
        event.acceptProposedAction()
        self.outline.dropped(src, self.where, pos)


class Outline(QScrollArea):
    chosen = Signal(tuple)                           # a row was clicked
    move_requested = Signal(tuple, int, object)      # what, index, sub (or KEEP)
    refused = Signal(str)                            # why a drop wasn't done
    accepted = Signal(tuple)                         # what is suggested on a row
    dismissed = Signal(tuple)

    def __init__(self):
        super().__init__()
        self.setObjectName("rubricoutline")
        self.setAccessibleName("Rubric outline")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.inner = QWidget()
        self.inner.setObjectName("outlineinner")
        self.col = QVBoxLayout(self.inner)
        self.col.setContentsMargins(0, 0, 6, 0)
        self.col.setSpacing(12)
        self.setWidget(self.inner)
        self.items: dict[tuple, Row] = {}
        self.doc: dict = {"categories": []}
        self.shape: list = []
        self.current: tuple = SETTINGS
        self.ghosts: set[tuple] = set()              # rows for what is only suggested

    # ---- filling ----
    def fill(self, doc: dict, marks: dict[tuple, str], selected: tuple,
             shown: dict | None = None, notes: dict[tuple, Suggestion] | None = None) -> None:
        """Show the document. Rows are made again only when the rubric's shape
        changed (something added, removed or moved); otherwise their text and
        marks are updated where they are. shown: the document with what is suggested
        as new in it; notes: what is suggested, by row."""
        bar = self.verticalScrollBar()
        at, before, seen = bar.value(), self.current, self.sees(self.current)
        self.doc, shown = doc, shown or doc
        shape = self._shape(shown)
        if shape != self.shape:
            self._build(shown)
            self.shape = shape
        self.ghosts = set(self.items) - rows_of(doc)
        self._texts(shown, marks)
        for where, row in self.items.items():
            row.suggest((notes or {}).get(where))
        self._lay_out()
        bar.setValue(at)                             # rows made again: stay where it was
        chosen = tuple(selected) if tuple(selected) in self.items else SETTINGS
        there = chosen == tuple(selected)            # or it's gone: nothing to scroll to
        self.set_selected(chosen, follow=there and (seen or chosen != before))

    def _lay_out(self) -> None:
        """Place the rows now, not on a later turn of the event loop, so that scrolling
        to one goes where it will be."""
        show_now(self.inner)
        QApplication.sendPostedEvents(None, QEvent.LayoutRequest)    # a row's new height
        self.col.activate()
        QApplication.sendEvent(self, QEvent(QEvent.LayoutRequest))

    def top_of(self, where: tuple) -> int:
        """How far down the visible part a row begins."""
        return self.items[where].mapTo(self.inner, QPoint(0, 0)).y() - \
            self.verticalScrollBar().value()

    def sees(self, where: tuple) -> bool:
        """Whether a row is in the visible part."""
        return where in self.items and \
            -self.items[where].height() < self.top_of(where) < self.viewport().height()

    def bring(self, where: tuple, top: int) -> None:
        """Scroll so that a row begins there, or as near as the ends allow."""
        most = self.viewport().height() - self.items[where].height()
        bar = self.verticalScrollBar()
        bar.setValue(bar.value() + self.top_of(where) - max(0, min(top, most)))

    @staticmethod
    def _shape(doc: dict) -> list:
        out = []
        for cat in doc["categories"]:
            subs = [s["id"] for s in cat.get("subcategories") or []]
            out.append((cat["id"], tuple(subs),
                        tuple((c["code"], c.get("sub") if c.get("sub") in subs else None)
                              for c in cat.get("codes", [])),
                        cat.get("scoring")))
        return out

    def _build(self, doc: dict) -> None:
        while self.col.count():
            item = self.col.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.items = {}
        top = QFrame()
        top.setObjectName("rubriccat")
        top.setProperty("kind", "settings")
        lay = QVBoxLayout(top)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.addWidget(self._row(SETTINGS, "settings"))
        self.col.addWidget(top)
        for cat in doc["categories"]:
            self.col.addWidget(self._card(cat))
        self.col.addStretch(1)

    def _row(self, where: tuple, kind: str) -> Row:
        row = Row(self, where, kind)
        self.items[where] = row
        return row

    def _card(self, cat: dict) -> QFrame:
        """A category: a rounded border around its header, its subcategories (a thin
        line between each) and the codes straight in it."""
        cid = cat["id"]
        card = QFrame()
        card.setObjectName("rubriccat")
        card.setProperty("off", cat.get("scoring") == OFF_THE_TOP)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(1)
        lay.addWidget(self._row(("category", cid), "cat"))
        subs = cat.get("subcategories") or []
        ids = {s["id"] for s in subs}
        groups = [(("sub", cid, s["id"]), [c for c in cat.get("codes", [])
                                           if c.get("sub") == s["id"]]) for s in subs]
        straight = [c for c in cat.get("codes", []) if c.get("sub") not in ids]
        if straight:
            groups.append((None, straight))
        for head, codes in groups:
            lay.addWidget(self._divider())
            if head is not None:
                lay.addWidget(self._row(head, "sub"))
            elif subs:
                note = QLabel("In the category")
                note.setObjectName("outnote")
                lay.addWidget(note)
            for n, c in enumerate(codes):
                if n:
                    lay.addWidget(self._divider("code"))
                lay.addWidget(self._row(("code", c["code"]), "code"))
        return card

    @staticmethod
    def _divider(kind: str = "group") -> QFrame:
        """A line between groups (a subcategory and its codes), or a fainter, inset
        one between the rows of a group."""
        line = QFrame()
        line.setObjectName("rubricdivider")
        line.setProperty("kind", kind)
        line.setFixedHeight(1)
        return line

    def _texts(self, doc: dict, marks: dict) -> None:
        self.items[SETTINGS].set("⚙", "Rubric settings", "", marks.get(SETTINGS))
        for cat in doc["categories"]:
            cid = cat["id"]
            subs = cat.get("subcategories") or []
            if cat.get("scoring") == OFF_THE_TOP:
                worth = "off the top"
            else:
                worth = _cap(cat.get("cap"))
                capped = [to_c(s["cap"]) for s in subs if s.get("cap") is not None]
                if capped and sum(capped) != to_c(cat.get("cap") or 0):
                    worth += f" · subs {fmt(sum(capped))}"
            self.items[("category", cid)].set(cid, cat.get("name") or "", worth,
                                              marks.get(("category", cid)))
            for sub in subs:
                cap = _cap(sub.get("cap")) if sub.get("cap") is not None else "shares the cap"
                where = ("sub", cid, sub["id"])
                self.items[where].set("", sub.get("name") or sub["id"], cap, marks.get(where))
            for c in cat.get("codes", []):
                where = ("code", c["code"])
                self.items[where].set(c["code"], c.get("name") or "(no name)",
                                      _points(c.get("deduction") or {}), marks.get(where))

    # ---- choosing ----
    def choose(self, where: tuple) -> None:
        self.set_selected(where)
        self.chosen.emit(where)

    def set_selected(self, where: tuple, follow: bool = True) -> None:
        where = tuple(where)
        if self.current in self.items:
            self.items[self.current].select(False)
        self.current = where if where in self.items else SETTINGS
        row = self.items.get(self.current)
        if row is not None:
            row.select(True)
        if row is not None and follow:
            self.ensureWidgetVisible(row, 0, 24)

    def selected(self) -> tuple:
        return self.current

    def category_of(self, where: tuple) -> dict | None:
        if where[0] in ("category", "sub"):
            cid = where[1]
        elif where[0] == "code":
            cid = next((cat["id"] for cat in self.doc["categories"]
                        if any(c["code"] == where[1] for c in cat.get("codes", []))), None)
        else:
            return None
        return next((cat for cat in self.doc["categories"] if cat["id"] == cid), None)

    def visual_codes(self, cid: str) -> list[dict]:
        """A category's codes in the order the outline shows them."""
        order = [w[1] for w in self.items if w[0] == "code"]
        codes = {c["code"]: c for c in self.category_of(("category", cid)).get("codes", [])}
        return [codes[c] for c in order if c in codes]

    # ---- moving by keyboard ----
    def step(self, where: tuple, by: int) -> None:
        """Move the item one place up (-1) or down (+1); a code crosses into the
        next subcategory (or out of one) as a drag does."""
        if where in self.ghosts:
            return
        if where[0] == "category":
            ids = [c["id"] for c in self.doc["categories"]]
            i = ids.index(where[1]) + by
            if 0 <= i < len(ids):
                self.move_requested.emit(where, i, KEEP)
        elif where[0] == "sub":
            ids = [s["id"] for s in self.category_of(where).get("subcategories", [])]
            i = ids.index(where[2]) + by
            if 0 <= i < len(ids):
                self.move_requested.emit(where, i, KEEP)
        elif where[0] == "code":
            self._step_code(where[1], by)

    def _step_code(self, code: str, by: int) -> None:
        cat = self.category_of(("code", code))
        shown = self.visual_codes(cat["id"])
        i = next(n for n, c in enumerate(shown) if c["code"] == code)
        if not 0 <= i + by < len(shown):
            return
        other = shown[i + by]
        listed = [c["code"] for c in cat["codes"] if c["code"] != code]
        j = listed.index(other["code"]) + (1 if by > 0 else 0)
        if other.get("sub") != shown[i].get("sub"):     # over a heading: join the next group
            j = listed.index(other["code"]) + (0 if by > 0 else 1)
        self.move_requested.emit(("code", code), j, other.get("sub"))

    # ---- moving by dragging ----
    @staticmethod
    def drop_position(src: tuple, target: tuple, y: float, height: int):
        """Above or below a row of the same kind; onto a heading for a code."""
        if src[0] == "code" and target[0] in ("sub", "category"):
            return ON
        return ABOVE if y < height / 2 else BELOW

    def dropped(self, src: tuple, target: tuple, pos) -> None:
        if target == src or src == SETTINGS:
            return
        request = self._drop(src, target, pos)
        if isinstance(request, str):
            self.refused.emit(request)
        elif request:
            self.move_requested.emit(*request)

    def _drop(self, src: tuple, target: tuple, pos):
        above = pos == ABOVE
        if src[0] == "category":
            if target[0] != "category":
                return "Categories move among categories."
            ids = [c["id"] for c in self.doc["categories"] if c["id"] != src[1]]
            return src, ids.index(target[1]) + (0 if above else 1), KEEP
        if src[0] == "sub":
            if target[0] != "sub" or target[1] != src[1]:
                return "A subcategory moves within its own category."
            ids = [s["id"] for s in self.category_of(src).get("subcategories", [])
                   if s["id"] != src[2]]
            return src, ids.index(target[2]) + (0 if above else 1), KEEP
        return self._drop_code(src[1], target, above)

    def _drop_code(self, code: str, target: tuple, above: bool):
        cat = self.category_of(("code", code))
        if target == SETTINGS or self.category_of(target) is not cat:
            return ("A code stays in its category. To move it to another, use "
                    "Move to category… (it gets a new code there).")
        listed = [c for c in cat["codes"] if c["code"] != code]
        if target[0] == "code":
            j = next(n for n, c in enumerate(listed) if c["code"] == target[1])
            return ("code", code), j + (0 if above else 1), listed[j].get("sub")
        sub = target[2] if target[0] == "sub" else None
        last = max((n for n, c in enumerate(listed) if c.get("sub") == sub), default=None)
        return ("code", code), len(listed) if last is None else last + 1, sub
