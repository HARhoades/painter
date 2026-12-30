"""The quiz editor: question cards on the left, the chosen card's form on the
right, a live preview and live checks. Offline: saving writes quiz.json only."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRect, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QFont, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QFrame, QListWidget, QListWidgetItem, QMessageBox,
    QStyledItemDelegate, QTextBrowser, QVBoxLayout, QWidget,
)

from painter.errors import QuizFileError
from painter.gui.quiz_card import CardForm
from painter.gui.quiz_picker import History, TypePicker
from painter.gui.quiz_preview import item_preview_html
from painter.gui.quiz_settings_form import SettingsForm
from painter.gui.style import PAINTER
from painter.gui.views import View
from painter.gui.widgets import Banner, Card, button, hbox, heading, label, restyle
from painter.qti.builder import strip_html
from painter.quiz import points, types
from painter.quiz.document import points_possible
from painter.quiz.items import copy_item, insert_item, move_item, new_item, read_only
from painter.quiz.validate import card_label, check_quiz
from painter.services.quiz_authoring import media_checker
from painter.storage.quizlib import dumps, load_quiz, quiz_file, save_quiz

SETTINGS = "settings"          # the "Quiz settings" entry, not a card
GROUP_ROLE = Qt.UserRole + 1   # a category heading in the question list
LIST_MIN_HEIGHT = 620


class GroupHeadings(QStyledItemDelegate):
    """Paints a category heading in the question list on a sage band with a stripe
    down its left edge (the stylesheet would otherwise paint it like a question)."""

    def paint(self, painter, option, index) -> None:
        if index.data(GROUP_ROLE) is None:
            super().paint(painter, option, index)
            return
        r = option.rect
        painter.save()
        painter.fillRect(r, QColor(PAINTER.secondary_tint))
        painter.fillRect(QRect(r.left(), r.top() + 2, 4, r.height() - 4),
                         QColor(PAINTER.secondary))
        font = QFont(option.font)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor(PAINTER.ink))
        painter.drawText(r.adjusted(12, 0, -6, 0), Qt.AlignVCenter | Qt.TextSingleLine,
                         str(index.data(Qt.DisplayRole) or ""))
        painter.restore()


class Ask:
    """The questions this screen asks; tests replace them."""
    pick_type = staticmethod(TypePicker.ask)

    @staticmethod
    def delete(parent, what: str) -> bool:
        return QMessageBox.question(parent, "Delete the question?", f"Delete {what}? "
                                    "Undo brings it back until you leave this screen.",
                                    QMessageBox.Yes | QMessageBox.Cancel,
                                    QMessageBox.Cancel) == QMessageBox.Yes

    @staticmethod
    def unsaved(parent, title: str) -> str:
        """'save', 'discard' or 'cancel'."""
        box = QMessageBox(QMessageBox.Question, "Unsaved changes",
                          f"{title} has changes that aren't saved.", parent=parent)
        save = box.addButton("Save", QMessageBox.AcceptRole)
        discard = box.addButton("Discard changes", QMessageBox.DestructiveRole)
        box.addButton(QMessageBox.Cancel)
        box.exec()
        return {save: "save", discard: "discard"}.get(box.clickedButton(), "cancel")

    @staticmethod
    def changed_on_disk(parent, name: str) -> str:
        """'reload', 'overwrite' or 'cancel'."""
        box = QMessageBox(QMessageBox.Warning, "The file changed",
                          f"{name} was changed by another program after Painter opened it.",
                          parent=parent)
        reload = box.addButton("Reload it (lose my changes)", QMessageBox.RejectRole)
        over = box.addButton("Save mine over it", QMessageBox.AcceptRole)
        box.addButton(QMessageBox.Cancel)
        box.exec()
        return {reload: "reload", over: "overwrite"}.get(box.clickedButton(), "cancel")


def _stamp(path: Path):
    try:
        st = quiz_file(path).stat()
        return st.st_mtime_ns, st.st_size
    except OSError:
        return None


class QuizEditorView(View):
    name = "quiz_editor"
    section = "quizzes"
    title = "Quiz editor"
    needs_canvas = False

    def __init__(self, win):
        super().__init__(win)
        self.ask = Ask
        self.path: Path | None = None
        self.doc: dict | None = None
        self.selected = SETTINGS
        self.form = None
        self.problems: list = []
        self._build_top()
        self._build_body()
        self.page.addStretch(1)
        self._preview_timer = QTimer(self, singleShot=True, interval=250)
        self._preview_timer.timeout.connect(self._preview)
        QShortcut(QKeySequence.Save, self, self.save, context=Qt.WidgetWithChildrenShortcut)
        QShortcut(QKeySequence.Undo, self, self.undo, context=Qt.WidgetWithChildrenShortcut)
        QShortcut(QKeySequence.Redo, self, self.redo, context=Qt.WidgetWithChildrenShortcut)

    # ---- layout ----
    def _build_top(self) -> None:
        head, self.h1, self.sub = heading("Quiz", "")
        self.page.addWidget(head)
        self.status = label("", "muted")
        self.undo_btn = button("↶ Undo", "", self.undo, "Undo (Ctrl+Z)")
        self.redo_btn = button("↷ Redo", "", self.redo, "Redo (Ctrl+Y)")
        self.save_btn = button("Save", "primary", self.save, "Save quiz.json (Ctrl+S)")
        self.push_btn = button("Push to Canvas…", "secondary", self.push,
                               "Save, then compare with the chosen course and push")
        self.compare_btn = button("Compare with Canvas", "", self.compare,
                                  "Save, then see what differs in the chosen course. Nothing "
                                  "is sent.")
        self.page.addLayout(hbox(button("← All quizzes", "", self.back), self.status, None,
                                 self.undo_btn, self.redo_btn, self.save_btn, self.compare_btn,
                                 self.push_btn))
        self.banner = Banner()
        self.page.addWidget(self.banner)
        self.points_bar = QFrame()
        self.points_bar.setObjectName("pointsbar")
        self.points_text = label("")
        self.points_text.setObjectName("pointstext")
        self.points_text.setAccessibleName("Points allocated")
        self.points_bar.setLayout(hbox(self.points_text, None, margins=(14, 6, 14, 6)))
        self.summary = label("", "muted", wrap=True)
        self.page.addLayout(hbox(self.points_bar, self.summary, None, spacing=14))

    def _build_body(self) -> None:
        left = Card()
        left.setFixedWidth(330)
        self.settings_btn = button("⚙  Quiz settings", "chip", lambda: self.select(SETTINGS))
        self.settings_btn.setCheckable(True)
        left.body.addWidget(self.settings_btn)
        left.body.addWidget(label("<b>Questions</b> · drag to reorder", "muted"))
        self.cards = QListWidget()
        self.cards.setObjectName("questions")
        self.cards.setAccessibleName("Questions")
        self.cards.setDragDropMode(QAbstractItemView.InternalMove)
        self.cards.setMinimumHeight(LIST_MIN_HEIGHT)
        self.cards.setItemDelegate(GroupHeadings(self.cards))
        self.cards.setWordWrap(True)
        self.cards.currentItemChanged.connect(self._list_selected)
        self.cards.model().rowsMoved.connect(lambda *_: self._dragged())
        left.body.addWidget(self.cards, 1)
        self.add_btn = button("＋ Question", "primary", self.add)
        self.up_btn = button("↑", "icon", lambda: self.move(-1), "Move the question up")
        self.down_btn = button("↓", "icon", lambda: self.move(1), "Move the question down")
        self.dup_btn = button("Duplicate", "", self.duplicate)
        self.del_btn = button("Delete", "", self.delete)
        left.body.addLayout(hbox(self.add_btn, None, self.up_btn, self.down_btn))
        left.body.addLayout(hbox(self.dup_btn, self.del_btn, None))
        self.form_card = Card("secondary", padding=22)
        self.form_box = QVBoxLayout()
        self.form_card.body.addLayout(self.form_box)
        right = QWidget()
        col = QVBoxLayout(right)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(16)
        col.addWidget(self.form_card)
        col.addWidget(self._preview_card())
        col.addStretch(1)
        row = hbox(left, right, spacing=18)              # the list as tall as the form
        row.setStretch(1, 1)
        self.page.addLayout(row)

    def _preview_card(self) -> Card:
        card = Card()
        self.answers = QCheckBox("Show the answers")
        self.answers.toggled.connect(lambda _: self._preview())
        card.body.addLayout(hbox(label("Preview", "h2"), None, self.answers))
        card.body.addWidget(label("Roughly as students will see it.", "muted"))
        self.preview = QTextBrowser()
        self.preview.setOpenLinks(False)
        self.preview.setMinimumHeight(220)
        self.preview.setAccessibleName("Preview")
        card.body.addWidget(self.preview)
        self.preview_card = card
        return card

    # ---- opening ----
    def enter(self, path=None, **kw):
        if path is None or (self.path == Path(path) and self.doc is not None):
            return
        try:
            doc = load_quiz(path)
        except QuizFileError as exc:
            self.win.go("quizzes_library", message=("error", "The draft can't be opened",
                                                    str(exc)))
            return
        self.path, self.doc = Path(path), doc
        self.saved = dumps(doc)
        self.stamp = _stamp(self.path)
        self.history = History(doc)
        self.selected = SETTINGS if not doc["items"] else doc["items"][0]["id"]
        self.banner.set("info")
        self._rebuild()

    # ---- what's shown ----
    @property
    def dirty(self) -> bool:
        return self.doc is not None and dumps(self.doc) != self.saved

    def _items(self) -> list[dict]:
        return self.doc["items"]

    def _index(self, item_id: str) -> int:
        return next((n for n, it in enumerate(self._items()) if it["id"] == item_id), -1)

    def _rebuild(self) -> None:
        """Everything from self.doc: the list, the form, checks, preview."""
        self._fill_list()
        self._show_form()
        self._after_change()
        self._preview()

    def _list_text(self, n: int, item: dict) -> str:
        mod = None if read_only(item) else types.get(item.get("type") or "")
        kind = mod.LABEL if mod else f"{item.get('type')} (kept as is)"
        pts = item.get("points")
        stem = " ".join(strip_html(item.get("stem_html") or "").split())
        stem = (stem[:54] + "…") if len(stem) > 55 else stem or "(no text yet)"
        mine = [p for p in self.problems if p.item == item["id"] and p.blocking]
        flag = f"   ✕ {len(mine)} to fix" if mine else ""
        pt = f" · {pts:g} pt" if isinstance(pts, (int, float)) else ""
        return f"{card_label(n, item)} · {kind}{pt}{flag}\n{stem}"

    def _rows(self) -> list[tuple]:
        """What the list shows, top to bottom: ("item", n, item) for a question
        (n: its number in the quiz) and, once any question has a category,
        ("group", name, items) before each category's questions. Groups follow
        the point plan's order, then categories only used on questions, then
        the questions with none. Within a group, questions keep quiz order."""
        numbered = list(enumerate(self._items(), start=1))
        if not any(it.get("category") for _, it in numbered):
            return [("item", n, it) for n, it in numbered]
        out = []
        for name in points.category_names(self.doc) + [None]:
            mine = [(n, it) for n, it in numbered if (it.get("category") or None) == name]
            if mine:
                out.append(("group", name, [it for _, it in mine]))
                out += [("item", n, it) for n, it in mine]
        return out

    def _group_text(self, name, items) -> str:
        pts = sum(it["points"] for it in items if isinstance(it.get("points"), (int, float)))
        n = len(items)
        return f"{name or 'No category'}  ·  {n} question{'s' * (n != 1)} · {pts:g} pt"

    def _fill_list(self) -> None:
        self.cards.blockSignals(True)
        self.cards.clear()
        self._shape = []
        for kind, a, b in self._rows():
            if kind == "group":
                row = QListWidgetItem(self._group_text(a, b))
                row.setFlags(Qt.ItemIsEnabled)          # a heading: not chosen, not dragged
                row.setData(GROUP_ROLE, a or "")
                font = row.font()
                font.setBold(True)
                row.setFont(font)
                self._shape.append(("group", a))
            else:
                row = QListWidgetItem(self._list_text(a, b))
                row.setData(Qt.UserRole, b["id"])
                self._shape.append(("item", b["id"]))
            self.cards.addItem(row)
            if kind == "item" and b["id"] == self.selected:
                self.cards.setCurrentItem(row)
        self.cards.blockSignals(False)
        self.settings_btn.setChecked(self.selected == SETTINGS)

    def _refresh_list(self) -> None:
        """New labels; rebuilt when the grouping changed (a category set or cleared)."""
        rows = self._rows()
        shape = [(k, a if k == "group" else c["id"]) for k, a, c in rows]
        if shape != getattr(self, "_shape", None):
            # e.g. a question dragged under another heading goes back under its own:
            # a drag reorders the quiz, it never changes a category
            if getattr(self, "_dropping", False):
                QTimer.singleShot(0, self._fill_list)
            else:
                self._fill_list()
            return
        for n, (kind, a, b) in enumerate(rows):
            self.cards.item(n).setText(self._group_text(a, b) if kind == "group"
                                       else self._list_text(a, b))

    def _show_form(self) -> None:
        old, self.form = self.form, None
        if old is not None:                  # gone now, not at the next event loop
            old.hide()
            self.form_box.removeWidget(old)
            old.setParent(None)
            old.deleteLater()
        if self.selected == SETTINGS or self._index(self.selected) < 0:
            self.selected = SETTINGS
            self.form = SettingsForm(self.doc, quiz_file(self.path).parent)
            self.cards.clearSelection()
        else:
            i = self._index(self.selected)
            item = self._items()[i]
            self.form = CardForm(item, i + 1, quiz_file(self.path).parent,
                                 points.managed(self.doc, item))
        self.form.changed.connect(self._edited)
        self.form_box.addWidget(self.form)
        self.settings_btn.setChecked(self.selected == SETTINGS)
        self.preview_card.setVisible(self.selected != SETTINGS)
        on_card = self.selected != SETTINGS
        for b in (self.up_btn, self.down_btn, self.dup_btn, self.del_btn):
            b.setEnabled(on_card)

    def _after_change(self) -> None:
        """Checks, list labels, status, buttons; the preview a moment later."""
        self.problems = check_quiz(self.doc, media_checker(self.path))
        self._refresh_list()
        mine = [p for p in self.problems
                if p.item == (None if self.selected == SETTINGS else self.selected)]
        self.form.show_problems(mine)
        fix = sum(p.blocking for p in self.problems)
        n = len(self._items())
        self._show_points()
        self.summary.setText(f"{n} question{'s' * (n != 1)} · Canvas total "
                             f"{points_possible(self.doc):g} · " +
                             (f"<b>✕ {fix} to fix before it can go to Canvas</b>" if fix
                              else "✓ Nothing to fix"))
        self.h1.setText(self.doc.get("title") or "Untitled quiz")
        self.sub.setText(str(quiz_file(self.path)))
        dirty = self.dirty
        self.status.setText("● Unsaved changes" if dirty else "✓ Saved")
        restyle(self.status, kind="dirty" if dirty else "")
        self.save_btn.setEnabled(dirty)
        self.undo_btn.setEnabled(self.history.can_undo())
        self.redo_btn.setEnabled(self.history.can_redo())
        self._preview_timer.start()

    def _show_points(self) -> None:
        """The points bar: the questions' points over the proposed total."""
        state, have, want = points.tally(self.doc)
        if state == "none":
            text = f"<b>{have:g}</b> points allocated · no total proposed"
        else:
            gap = {"ok": "✓ all allocated", "under": f"{want - have:g} to go",
                   "over": f"{have - want:g} over"}[state]
            text = f"Points <b>{have:g} / {want:g}</b> · {gap}"
        self.points_text.setText(text)
        restyle(self.points_bar, kind=state)
        restyle(self.points_text, kind=state)

    def _split(self) -> None:
        """Category splits follow every change (a question added, moved into a
        category...); the open card shows its points as they now are."""
        points.apply_split(self.doc)
        if isinstance(self.form, CardForm) and "points" in self.form.inputs:
            item = self.form.item
            self.form.set_points(item.get("points"), points.managed(self.doc, item))

    def _preview(self) -> None:
        if self.doc is None or self.path is None or self.selected == SETTINGS:
            return
        i = self._index(self.selected)
        if i >= 0:
            folder = quiz_file(self.path).parent
            self.preview.document().setBaseUrl(QUrl.fromLocalFile(str(folder) + "/"))
            self.preview.setHtml(item_preview_html(self._items()[i], i + 1,
                                                   self.answers.isChecked()))

    # ---- editing ----
    def _edited(self, where: str) -> None:
        self._split()
        self.history.record(self.doc, f"{self.selected}:{where}")
        self._after_change()

    def _changed(self) -> None:
        """A change to the list itself (add, move, delete): a step of its own."""
        points.apply_split(self.doc)
        self.history.record(self.doc)
        self._rebuild()

    def select(self, item_id: str) -> None:
        self.selected = item_id
        self._fill_list()
        self._show_form()
        self._after_change()
        self._preview()

    def _list_selected(self, current, _previous) -> None:
        if current is not None:
            self.select(current.data(Qt.UserRole))

    def _dragged(self) -> None:
        rows = [self.cards.item(n) for n in range(self.cards.count())]
        order = [r.data(Qt.UserRole) for r in rows]
        by_id = {it["id"]: it for it in self._items()}
        self.doc["items"] = [by_id[i] for i in order if i]      # headings carry no id
        self._shape = [("item", i) if i else ("group", r.data(GROUP_ROLE) or None)
                       for i, r in zip(order, rows)]
        self._dropping = True        # inside Qt's drop: rebuild the list after it
        try:
            self._changed()
        finally:
            self._dropping = False

    def add(self) -> None:
        at = self._index(self.selected) + 2 if self.selected != SETTINGS else \
            len(self._items()) + 1
        picked = self.ask.pick_type(self, at, len(self._items()) + 1)
        if not picked:
            return
        slug, pos = picked
        item = new_item(slug)
        insert_item(self._items(), item, pos)
        self.selected = item["id"]
        self._changed()

    def duplicate(self) -> None:
        i = self._index(self.selected)
        if i < 0:
            return
        item = copy_item(self._items()[i])
        insert_item(self._items(), item, i + 2)
        self.selected = item["id"]
        self._changed()

    def delete(self) -> None:
        i = self._index(self.selected)
        if i < 0 or not self.ask.delete(self, card_label(i + 1, self._items()[i])):
            return
        del self._items()[i]
        items = self._items()
        self.selected = items[min(i, len(items) - 1)]["id"] if items else SETTINGS
        self._changed()

    def move(self, step: int) -> None:
        i = self._index(self.selected)
        if i >= 0:
            move_item(self._items(), self.selected, i + 1 + step)
            self._changed()

    def undo(self) -> None:
        if self.doc is not None and self.history.can_undo():
            self._restore(self.history.undo())

    def redo(self) -> None:
        if self.doc is not None and self.history.can_redo():
            self._restore(self.history.redo())

    def _restore(self, doc: dict) -> None:
        self.doc = doc
        if self.selected != SETTINGS and self._index(self.selected) < 0:
            self.selected = SETTINGS
        self._rebuild()

    # ---- saving and leaving ----
    def save(self) -> bool:
        if self.doc is None or not self.dirty:
            return True
        if _stamp(self.path) != self.stamp:
            choice = self.ask.changed_on_disk(self, quiz_file(self.path).name)
            if choice == "reload":
                self.doc = None
                self.enter(path=self.path)
                self.banner.set("info", "Reloaded from disk", "Your changes were dropped.")
                return False
            if choice != "overwrite":
                return False
        try:
            save_quiz(self.path, self.doc)
        except (OSError, QuizFileError) as exc:
            self.banner.set("error", "The quiz wasn't saved", str(exc))
            return False
        self.saved, self.stamp = dumps(self.doc), _stamp(self.path)
        self.banner.set("info")
        self._after_change()
        return True

    def unsaved_ok(self, closing: bool = False) -> bool:
        if self.win.current is not self or not self.dirty:
            return True
        choice = self.ask.unsaved(self, self.doc.get("title") or "This quiz")
        if choice == "save":
            return self.save()
        if choice == "discard":
            self.doc = load_quiz(self.path) if quiz_file(self.path).exists() else self.doc
            self.saved = dumps(self.doc)
            self.history = History(self.doc)
            self.path = None                     # opened afresh next time
            return True
        return False

    def back(self) -> None:
        self.win.go("quizzes_library")

    def compare(self) -> None:
        if self.doc is not None and self.save():
            self.win.go("quiz_push", path=self.path, compare=True)

    def push(self) -> None:
        """Save first: the push reads the draft from disk."""
        if self.doc is not None and self.save():
            self.win.go("quiz_push", path=self.path)
