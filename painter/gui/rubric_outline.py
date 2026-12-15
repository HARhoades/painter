"""The rubric editor's outline (rubric authoring R2): Rubric settings, then
categories → subcategories → codes, with each one's points and a mark for
problems.

The outline never moves items itself. A drag (or Alt+Shift+↑/↓) becomes a move
request, (what, index in its own list, subcategory for a code), which the editor
applies with painter.rubric.edit.move and then shows the document again.
Codes stay in their category: moving one to another category is "Move to
category…", which gives it a new id.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QAbstractItemView, QTreeWidget, QTreeWidgetItem

from painter.rubric.edit import KEEP
from painter.rubric.model import OFF_THE_TOP, fmt, to_c

SETTINGS = ("rubric",)
ROLE = Qt.UserRole


def _points(d: dict) -> str:
    kind = d.get("kind")
    if kind == "instructor":
        return "instr."
    p = d.get("points")
    return f"−{fmt(to_c(p))}" + (" each" if kind == "per" else "") if p is not None else ""


def _cap(value) -> str:
    return fmt(to_c(value)) if value is not None else ""


class Outline(QTreeWidget):
    move_requested = Signal(tuple, int, object)      # what, index, sub (or KEEP)
    refused = Signal(str)                            # why a drop wasn't done

    def __init__(self):
        super().__init__()
        self.setObjectName("rubricoutline")
        self.setAccessibleName("Rubric outline")
        self.setHeaderHidden(True)
        self.setColumnCount(1)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.items: dict[tuple, QTreeWidgetItem] = {}
        self.doc: dict = {}

    # ---- filling ----
    def fill(self, doc: dict, marks: dict[tuple, str], selected: tuple) -> None:
        """Everything again from the document; marks: item -> "error" | "warning"."""
        self.blockSignals(True)
        self.doc = doc
        self.clear()
        self.items = {}
        self._add(None, SETTINGS, "⚙  Rubric settings", marks)
        for cat in doc["categories"]:
            self._category(cat, marks)
        self.expandAll()
        item = self.items.get(tuple(selected)) or self.items[SETTINGS]
        self.setCurrentItem(item)
        self.blockSignals(False)

    def _add(self, parent, where: tuple, text: str, marks) -> QTreeWidgetItem:
        mark = {"error": "● ", "warning": "▲ "}.get(marks.get(where), "")
        item = QTreeWidgetItem([mark + text])
        item.setData(0, ROLE, where)
        if marks.get(where):
            item.setToolTip(0, "Has a problem that stops grading" if marks[where] == "error"
                            else "Has something worth a look")
        flags = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        if where != SETTINGS:
            flags |= Qt.ItemIsDragEnabled
        if where[0] in ("category", "sub"):
            flags |= Qt.ItemIsDropEnabled
        item.setFlags(flags)
        (parent.addChild(item) if parent is not None else self.addTopLevelItem(item))
        self.items[where] = item
        return item

    def _category(self, cat: dict, marks) -> None:
        cid = cat["id"]
        subs = cat.get("subcategories") or []
        if cat.get("scoring") == OFF_THE_TOP:
            worth = "off the top"
        else:
            caps = sum(to_c(s["cap"]) for s in subs if s.get("cap") is not None)
            worth = _cap(cat.get("cap")) + (f"   · subcaps {fmt(caps)} of {_cap(cat.get('cap'))}"
                                             if any(s.get("cap") is not None for s in subs)
                                             else "")
        top = self._add(None, ("category", cid), f"{cid}  {cat.get('name') or ''}   {worth}",
                        marks)
        for sub in subs:
            cap = _cap(sub.get("cap")) if sub.get("cap") is not None else "shares the cap"
            node = self._add(top, ("sub", cid, sub["id"]), f"{sub.get('name') or sub['id']}   "
                             f"{cap}", marks)
            for c in cat.get("codes", []):
                if c.get("sub") == sub["id"]:
                    self._code(node, c, marks)
        for c in cat.get("codes", []):
            if not c.get("sub") or not any(s["id"] == c["sub"] for s in subs):
                self._code(top, c, marks)

    def _code(self, parent, c: dict, marks) -> None:
        self._add(parent, ("code", c["code"]),
                  f"{c['code']}  {c.get('name') or '(no name)'}   {_points(c.get('deduction') or {})}",
                  marks)

    # ---- what's where ----
    def where_of(self, item) -> tuple | None:
        return tuple(item.data(0, ROLE)) if item is not None else None

    def selected(self) -> tuple:
        return self.where_of(self.currentItem()) or SETTINGS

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
        top = self.items[("category", cid)]
        out = []
        for i in range(top.childCount()):
            child = top.child(i)
            w = self.where_of(child)
            if w[0] == "code":
                out.append(w[1])
            else:
                out += [self.where_of(child.child(j))[1] for j in range(child.childCount())]
        codes = {c["code"]: c for c in self.category_of(("category", cid)).get("codes", [])}
        return [codes[c] for c in out]

    # ---- moving by keyboard ----
    def step(self, where: tuple, by: int) -> None:
        """Move the item one place up (-1) or down (+1); a code crosses into the
        next subcategory (or out of one) as a drag does."""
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
        mine = shown[i].get("sub")
        if other.get("sub") != mine:                    # over a heading: join the next group
            j = listed.index(other["code"]) + (0 if by > 0 else 1)
        self.move_requested.emit(("code", code), j, other.get("sub"))

    # ---- moving by dragging ----
    def dropEvent(self, event):                         # noqa: N802 (Qt name)
        src = self.selected()
        target = self.where_of(self.itemAt(event.position().toPoint()))
        pos = self.dropIndicatorPosition()
        event.setDropAction(Qt.IgnoreAction)
        event.accept()
        if target is None or src == SETTINGS or target == src:
            return
        request = self._drop(src, target, pos)
        if isinstance(request, str):
            self.refused.emit(request)
        elif request:
            self.move_requested.emit(*request)

    def _drop(self, src: tuple, target: tuple, pos):
        above = pos == QAbstractItemView.AboveItem
        on = pos == QAbstractItemView.OnItem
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
        return self._drop_code(src[1], target, above, on)

    def _drop_code(self, code: str, target: tuple, above: bool, on: bool):
        cat = self.category_of(("code", code))
        if self.category_of(target) is not cat or target == SETTINGS:
            return ("A code stays in its category. To move it to another, use "
                    "Move to category… (it gets a new code there).")
        listed = [c for c in cat["codes"] if c["code"] != code]
        if target[0] == "code":
            j = next(n for n, c in enumerate(listed) if c["code"] == target[1])
            return ("code", code), j + (0 if above else 1), listed[j].get("sub")
        sub = target[2] if target[0] == "sub" else None
        last = max((n for n, c in enumerate(listed) if c.get("sub") == sub), default=None)
        return ("code", code), len(listed) if last is None else last + 1, sub
