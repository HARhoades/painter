"""The rubric editor (rubric authoring R2, R3): the outline on the left; on the right
the chosen item's form, or Try it (gui/rubric_tryit.py), a pretend student graded with
the rubric as it is; the problems underneath. In a narrow window the outline is above.
With Model assistance beside it, a model's version is marked in the outline, to accept
or not (gui/rubric_review.py). Offline, apart from that; saving writes the
rubric file only (and keeps its saved notes in step).

The screen holds the rubric as a Painter-format document and changes it only
through painter.rubric.edit, so every change is checked the way grading checks
it. Undo and redo are whole-document snapshots (quiz_picker.History).
"""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QEvent, QRect, QSize, Qt
from PySide6.QtGui import QBrush, QColor, QIcon, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import (
    QGridLayout, QInputDialog, QListWidget, QListWidgetItem, QMessageBox, QScrollArea,
    QSplitter, QStackedWidget, QStyledItemDelegate, QVBoxLayout, QWidget,
)

from painter.errors import InvalidInput, LibraryUnavailable, RubricFileError
from painter.gui.assist import Assist, Item
from painter.gui.quiz_picker import History
from painter.gui.rubric_forms import CategoryForm, CodeForm, RubricForm, SubForm
from painter.gui.grade_panes import scroller
from painter.gui.rubric_outline import SETTINGS, Outline
from painter.gui.rubric_review import OnlySuggested, Review, SuggestionCard
from painter.gui.rubric_tryit import TryIt
from painter.gui.style import ICONS, PAINTER
from painter.gui.views import View
from painter.gui.widgets import Banner, Card, button, hbox, heading, label, restyle, show_now
from painter.rubric import edit
from painter.rubric.lint import lint
from painter.rubric.load import load_rubric, rubric_hash
from painter.services.ai_replies import as_given, given
from painter.services.rubric_authoring import (
    SaveRequest, adopt_converted, close_gaps, duplicate_rubric, open_rubric, save_rubric,
)
from painter.services.rubric_usage import Usage, grades_roots, same_file, scan_usage
from painter.storage.notebank import notes_path, read_notes
from painter.storage.rubriclib import has_gaps

OUTLINE_MIN, FORM_MIN = 420, 320
HANDLE = 14
SIDE_BY_SIDE, STACKED = 520, 1000  # the least height of the outline and the form
# kind: (row tint, text, stripe down the left edge)
PROBLEM_COLORS = {"error": (PAINTER.highlight_tint, PAINTER.ink, PAINTER.highlight),
                  "warning": (PAINTER.primary_tint, PAINTER.ink, PAINTER.primary),
                  "ok": (PAINTER.secondary_tint, PAINTER.ink, PAINTER.secondary)}


class ProblemStripe(QStyledItemDelegate):
    """Draws a problem line as usual, then a band of its colour down the left edge."""

    def paint(self, painter: QPainter, option, index) -> None:
        opt = option.__class__(option)
        opt.rect = option.rect.adjusted(8, 0, 0, 0)
        painter.save()
        tint = index.data(Qt.BackgroundRole)
        if tint is not None:
            painter.fillRect(option.rect, tint)
        super().paint(painter, opt, index)
        kind = index.data(Qt.UserRole + 1)
        if kind in PROBLEM_COLORS:
            r = option.rect
            painter.fillRect(QRect(r.left(), r.top() + 1, 5, r.height() - 2),
                             QColor(PROBLEM_COLORS[kind][2]))
        painter.restore()
QWIDGETSIZE_MAX = (1 << 24) - 1
FORM_SHARE = 3                     # the form takes at most a third of the row
TRY_SHARE, OUTLINE_MIN_TRYING = 2, 340      # Try it at most half, the outline giving way
EDIT, TRY = "edit", "try"


class Ask:
    """The questions this screen asks; tests replace them."""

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

    @staticmethod
    def confirm(parent, title: str, text: str, yes: str) -> bool:
        box = QMessageBox(QMessageBox.Question, title, text, parent=parent)
        y = box.addButton(yes, QMessageBox.AcceptRole)
        box.addButton(QMessageBox.Cancel)
        box.exec()
        return box.clickedButton() is y

    @staticmethod
    def pick(parent, title: str, text: str, choices: list[str]) -> str | None:
        value, ok = QInputDialog.getItem(parent, title, text, choices, 0, False)
        return value if ok else None


def item_of(where: tuple) -> tuple:
    """The outline item a problem belongs to."""
    kind = where[0] if where else "rubric"
    if kind in ("category", "rule"):
        return ("category", where[1])
    if kind == "sub":
        return tuple(where[:3])
    if kind == "code":
        return ("code", where[1])
    return SETTINGS


class RubricEditorView(View):
    name = "rubric_editor"
    section = "rubrics"
    title = "Rubric editor"
    needs_canvas = False

    def __init__(self, win):
        super().__init__(win)
        self.ask = Ask
        self.path: Path | None = None
        self.doc: dict | None = None
        self.form = None
        self.problems: list = []
        self.usage = Usage()
        self.review: Review | None = None          # a model's version, being looked at
        self._review_says: tuple | None = None
        self.back_to = None
        self._build_top()
        self._build_body()
        self.page.addWidget(self._problems_card())
        for keys, slot in ((QKeySequence.Save, self.save), (QKeySequence.Undo, self.undo),
                           (QKeySequence.Redo, self.redo)):
            QShortcut(keys, self, slot, context=Qt.WidgetWithChildrenShortcut)
        for keys, slot in (("Alt+Up", lambda: self.select_step(-1)),
                           ("Alt+Down", lambda: self.select_step(1)),
                           ("Alt+Shift+Up", lambda: self.step(-1)),
                           ("Alt+Shift+Down", lambda: self.step(1))):
            QShortcut(QKeySequence(keys), self, slot, context=Qt.WidgetWithChildrenShortcut)
        QShortcut(QKeySequence.Delete, self.outline, self.delete,
                  context=Qt.WidgetWithChildrenShortcut)

    # ---- layout ----
    def _build_top(self) -> None:
        head, self.h1, self.sub = heading("Rubric", "")
        self.page.addWidget(head)
        self.status = label("", "muted")
        self.state = label("", "muted")
        self.undo_btn = button("↶ Undo", "", self.undo, "Undo (Ctrl+Z)")
        self.redo_btn = button("↷ Redo", "", self.redo, "Redo (Ctrl+Y)")
        self.save_btn = button("Save", "primary", self.save, "Save the rubric (Ctrl+S)")
        self.back_btn = button("← Rubrics", "", self.back)
        self.page.addLayout(hbox(self.back_btn, self.status, None, self.state,
                                 self.undo_btn, self.redo_btn, self.save_btn))
        self.in_use = Banner()
        self.page.addWidget(self.in_use)
        self.banner = Banner()
        self.page.addWidget(self.banner)
        self.suggested = Banner()
        self.page.addWidget(self.suggested)
        self.totals = label("", "muted", wrap=True)
        self.page.addWidget(self.totals)

    def _build_body(self) -> None:
        left = Card()
        left.setMinimumWidth(OUTLINE_MIN)
        self.outline_card = left
        self.outline = Outline()
        self.outline.setMinimumHeight(420)
        self.outline.setFocusPolicy(Qt.StrongFocus)
        self.outline.chosen.connect(self._outline_chosen)
        self.outline.move_requested.connect(self.moved)
        self.outline.accepted.connect(self.accept_row)
        self.outline.dismissed.connect(self.dismiss_row)
        self.outline.refused.connect(lambda why: self.banner.set("attention", "Not moved", why))
        left.body.addWidget(label("<b>Outline</b> · drag, or Alt+Shift+↑/↓, to reorder",
                                  "muted", wrap=True))
        left.body.addWidget(self.outline, 1)
        left.body.addLayout(self._actions())
        self.form_card = Card("secondary", padding=18)
        self.suggest_box = QVBoxLayout()
        self.form_card.body.addLayout(self.suggest_box)
        self.suggestion: SuggestionCard | None = None
        self.form_box = QVBoxLayout()
        self.form_card.body.addLayout(self.form_box)
        self.form_card.body.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.form_card)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.form_scroll = scroll
        self.side = self._side(scroll)
        split = QSplitter(Qt.Horizontal)
        split.setObjectName("gradepanes")
        split.setHandleWidth(HANDLE)
        split.addWidget(left)
        split.addWidget(self.side)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 0)
        split.setChildrenCollapsible(False)
        split.setSizes([2 * 1000, 1000])
        split.setMinimumHeight(SIDE_BY_SIDE)
        self._form_w = 0                   # the right side's width once dragged; 0 = its share
        self.split = split
        split.splitterMoved.connect(self._dragged)
        split.installEventFilter(self)
        self.area.viewport().installEventFilter(self)
        self.page.addWidget(split, 1)

    def _side(self, form_scroll: QScrollArea) -> QWidget:
        """The right side: Edit (the chosen item's form) and Try it, a tab each."""
        side = QWidget()
        side.setMinimumWidth(FORM_MIN)
        self.tabs = {EDIT: button("Edit", "chip", lambda: self.show_side(EDIT)),
                     TRY: button("Try it", "chip", lambda: self.show_side(TRY),
                                 "Grade a pretend student with the rubric as it is now")}
        for b in self.tabs.values():
            b.setCheckable(True)
        self.tryit = TryIt()
        self.tryit.scored.connect(self._scored)
        self.tryit.save_case.connect(self.save_case)
        self.tryit.accept_case.connect(self.accept_case)
        self.tryit.delete_case.connect(lambda name: self.run(edit.delete_case, name))
        self.try_scroll = scroller(self.tryit)
        self.stack = QStackedWidget()
        self.stack.addWidget(form_scroll)
        self.stack.addWidget(self.try_scroll)
        col = QVBoxLayout(side)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)
        col.addLayout(hbox(*self.tabs.values(), None, spacing=8))
        col.addWidget(self.stack, 1)
        self.tabs[EDIT].setChecked(True)
        return side

    def show_side(self, which: str) -> None:
        """Edit or Try it. Try it needs more room: up to half the row while it's open."""
        changed = (self.stack.currentWidget() is self.try_scroll) != (which == TRY)
        self.stack.setCurrentWidget(self.try_scroll if which == TRY else self.form_scroll)
        for name, b in self.tabs.items():
            b.setChecked(name == which)
        if changed:
            self._form_w = 0
            self._fit_side()

    @property
    def trying(self) -> bool:
        return self.stack.currentWidget() is self.try_scroll

    def _scored(self, text: str) -> None:
        """The pretend student's score on the tab, so an edit's effect shows from Edit."""
        self.tabs[TRY].setText(f"Try it · {text}" if text else "Try it")

    def _dragged(self, *_) -> None:
        if not self.stacked:
            self._form_w = self.split.sizes()[1]

    @property
    def stacked(self) -> bool:
        return self.split.orientation() == Qt.Vertical

    def _stack(self) -> None:
        """The form under the outline when there isn't room for both (the side panel is
        open, say); the screen scrolls."""
        edges = self.page.contentsMargins()
        room = self.area.viewport().width() - edges.left() - edges.right()
        narrow = room < OUTLINE_MIN + HANDLE + FORM_MIN
        if narrow != self.stacked:
            self.split.setOrientation(Qt.Vertical if narrow else Qt.Horizontal)
            self.split.setMinimumHeight(STACKED if narrow else SIDE_BY_SIDE)
            self._fit_side()

    def _fit_side(self) -> None:
        if self.stacked:
            self.side.setMaximumWidth(QWIDGETSIZE_MAX)
            self.split.setSizes([STACKED // 2, STACKED // 2])
            return
        whole = self.split.width() - self.split.handleWidth()
        self.outline_card.setMinimumWidth(OUTLINE_MIN_TRYING if self.trying else OUTLINE_MIN)
        cap = max(FORM_MIN, self.split.width() // (TRY_SHARE if self.trying else FORM_SHARE))
        self.side.setMaximumWidth(cap)
        width = min(self._form_w or cap, cap)
        self.split.setSizes([whole - width, width])

    def _actions(self) -> QGridLayout:
        """The outline's buttons, icon and word like the side bar's."""
        grid = QGridLayout()
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(6)
        specs = (("add_cat_btn", "Category", "category", self.add_category, "Add a category"),
                 ("add_sub_btn", "Subcategory", "sub", self.add_sub,
                  "Add a subcategory to the chosen category"),
                 ("add_code_btn", "Code", "code", self.add_code,
                  "Add a code to the chosen category or subcategory"),
                 ("dup_btn", "Duplicate", "duplicate", self.duplicate_code, "Duplicate the code"),
                 ("move_btn", "Move to…", "move", self.move_to_category,
                  "Move the code to another category"),
                 ("del_btn", "Delete", "delete", self.delete, "Delete (Del)"))
        heads = (label("ADD", "outactionhead"), label("CHOSEN ITEM", "outactionhead"))
        grid.addWidget(heads[0], 0, 0, 1, 3)
        grid.addWidget(heads[1], 2, 0, 1, 3)
        for n, (attr, text, icon, slot, tip) in enumerate(specs):
            b = button(text, "primary" if attr == "add_code_btn" else "", slot, tip)
            b.setObjectName("outaction")
            b.setIcon(QIcon(str(ICONS / f"outline-{icon}.svg")))
            b.setIconSize(QSize(18, 18))
            b.setAccessibleName(tip)
            setattr(self, attr, b)
            grid.addWidget(b, 1 if n < 3 else 3, n % 3)
        for col in range(3):
            grid.setColumnStretch(col, 1)
        return grid

    def eventFilter(self, obj, event):                  # noqa: N802 (Qt name)
        """Keep the right side to its share of the row as the window is resized;
        the outline takes the rest."""
        if event.type() == QEvent.Resize and obj is self.area.viewport():
            self._stack()
        elif event.type() == QEvent.Resize and obj is self.split and not self.stacked:
            self._fit_side()
        return super().eventFilter(obj, event)

    def _problems_card(self) -> Card:
        card = Card()
        self.problem_head = label("", "h2")
        card.body.addWidget(self.problem_head)
        self.problem_list = QListWidget()
        self.problem_list.setObjectName("problems")
        self.problem_list.setAccessibleName("Problems")
        self.problem_list.setItemDelegate(ProblemStripe(self.problem_list))
        self.problem_list.setMaximumHeight(150)
        self.problem_list.itemActivated.connect(self._problem_clicked)
        self.problem_list.itemClicked.connect(self._problem_clicked)
        card.body.addWidget(self.problem_list)
        return card

    # ---- opening ----
    def enter(self, path=None, back=None, **kw):
        if back is not None:
            self.back_to = back
            self.back_btn.setText("← Rubrics" if back[0] == "rubrics_library" else
                                  "← Ask a model" if back[0] == "ask_model" else "← Back")
        if path is None or (self.path is not None and same_file(self.path, path)
                            and self.doc is not None):
            return
        self.open(Path(path))

    @property
    def folder(self) -> Path:
        lib = self.session.settings.rubric_library
        return Path(lib) if lib else (self.path.parent if self.path else Path.cwd())

    def open(self, path: Path) -> None:
        s = self.session.settings
        index = scan_usage(s, grades_roots(s, self.session.grades_root))
        try:
            opened = open_rubric(path, index, self.folder)
        except (RubricFileError, OSError) as exc:
            self.win.go("rubrics_library", message=("error", "The rubric can't be opened",
                                                    str(exc)))
            return
        self.path, self.doc = Path(path), opened.doc
        self.opened = opened
        self.usage, self.mtime = opened.usage, opened.mtime
        self.original_id = opened.doc["id"]
        self.saved = json.dumps(self.doc, sort_keys=True)
        self.history = History(self.doc)
        self.selected = SETTINGS
        self.review = None
        self.tryit.reset()
        self.show_side(EDIT)
        self.banner.clear_actions()
        self.banner.set("info")
        if opened.converted:
            self.banner.set("info", "In the browser grader's format",
                            "Saving writes it in Painter's format as a new file beside it; "
                            "the original is left as it is.")
        if opened.same_id:
            self.banner.set("attention", "Another rubric file has the same id",
                            "They would share grading sessions and saved notes: "
                            + ", ".join(p.name for p in opened.same_id)
                            + ". Change this one's id, unless it's in use.")
        self._show_usage()
        self._rebuild()

    def _show_usage(self) -> None:
        self.in_use.clear_actions()
        if not self.usage.in_use:
            self.in_use.set("info")
            return
        self.in_use.set("info", f"In use: {self.usage.text().lower()}",
                        "Grades already given don't change; sessions offer the new version "
                        "when it changes. The id, closing gaps in code numbers, moving codes "
                        "between categories and deleting categories are locked.")
        self.in_use.add_action(button("Duplicate instead", "secondary", self.duplicate_rubric))

    # ---- what's shown ----
    @property
    def dirty(self) -> bool:
        return self.doc is not None and json.dumps(self.doc, sort_keys=True) != self.saved

    def _rebuild(self) -> None:
        self._check()
        self._fill()
        self.selected = self.outline.selected()
        self._show_form()
        self._after_change(fill=False)

    def _check(self) -> None:
        check = load_rubric(self.doc)
        self.check = check
        self.problems = check.problems + (lint(check.rubric) if check.rubric else [])
        if self.review is not None:
            self.review.look(self.doc, self.usage.in_use)
        self.marks = {}
        for p in self.problems:
            key = item_of(p.where)
            if self.marks.get(key) != "error":
                self.marks[key] = p.level

    def _fill(self) -> None:
        r = self.review
        self.outline.fill(self.doc, self.marks, self.selected,
                          r.shown if r else None, r.notes() if r else None)
        self._show_review()

    def _show_form(self) -> None:
        self._show_suggestion()
        old, self.form = self.form, None
        if old is not None:
            old.hide()
            self.form_box.removeWidget(old)
            old.setParent(None)
            old.deleteLater()
        self.form = self._form_for(self.selected)
        self.form.changed.connect(self._edited)
        self.form.action.connect(self._action)
        self.form_box.addWidget(self.form)
        on_item = self.here != SETTINGS
        code = self.here[0] == "code"
        locked = self.usage.in_use
        self.dup_btn.setEnabled(code)
        self.move_btn.setEnabled(code and not locked)
        self.move_btn.setToolTip("Not while the rubric is in use" if locked else
                                 "The code gets the next code there; its old code still reads "
                                 "in old comments")
        self.del_btn.setEnabled(on_item and not (self.selected[0] == "category" and locked))
        self.add_sub_btn.setEnabled(bool(self.doc["categories"]))
        self.add_code_btn.setEnabled(bool(self.doc["categories"]))

    @property
    def here(self) -> tuple:
        """The chosen item, if it's in the rubric: what is only suggested can't be edited."""
        return SETTINGS if self.selected in self.outline.ghosts else self.selected

    def _form_for(self, where: tuple):
        if where in self.outline.ghosts:
            return OnlySuggested()
        if where[0] == "category":
            return CategoryForm(self._cat(where[1]))
        if where[0] == "sub":
            cat = self._cat(where[1])
            return SubForm(where[1], next(s for s in cat["subcategories"] if s["id"] == where[2]))
        if where[0] == "code":
            cat = self.outline.category_of(where)
            code = next(c for c in cat["codes"] if c["code"] == where[1])
            return CodeForm(code, cat, self._saved_notes(where[1]))
        return RubricForm(self.doc, self.usage.text().lower() if self.usage.in_use else "")

    def _saved_notes(self, code: str) -> list[str]:
        try:
            notes = read_notes(notes_path(self.path, self.doc["id"]), self.doc["id"])
        except OSError:
            return []
        return [n.get("text", "") for n in notes["codes"].get(code, []) if isinstance(n, dict)]

    def _cat(self, cid: str) -> dict:
        return next(c for c in self.doc["categories"] if c["id"] == cid)

    def _after_change(self, fill: bool = True) -> None:
        """Checks, outline marks, the form's problems, status and buttons."""
        if fill:
            self._check()
            self._fill()
            self._show_suggestion()
        self.form.show_problems([p for p in self.problems if item_of(p.where) == self.selected])
        self._show_problems()
        self.tryit.set_rubric(self.check.rubric, not self.check.errors)
        r = self.check.rubric
        self.h1.setText(self.doc.get("title") or "Untitled rubric")
        self.sub.setText(str(self.path))
        errors = len(self.check.errors)
        ready = "● Ready" if not errors else f"✕ Can't grade with yet: {errors} problem(s)"
        version = f"version {rubric_hash(r)[:7]}" if r else ""
        self.state.setText(" · ".join(x for x in (ready, "In use" if self.usage.in_use else "",
                                                   version) if x))
        total = self.doc.get("total_points")
        adds = r.max_c / 100 if r else 0
        self.totals.setText(f"Total {total if total is not None else '—'} · categories add up "
                            f"to {adds:g}" + (" ✓" if total is not None and adds == total else "")
                            + f" · {len(r.codes) if r else 0} codes")
        dirty = self.dirty
        self.status.setText("● Unsaved changes" if dirty else "✓ Saved")
        restyle(self.status, kind="dirty" if dirty else "")
        self.save_btn.setEnabled(dirty or self.opened.converted)
        self.undo_btn.setEnabled(self.history.can_undo())
        self.redo_btn.setEnabled(self.history.can_redo())
        self.assist_changed.emit()

    def _show_problems(self) -> None:
        """Red for what stops grading, yellow for what is worth a look, green when
        there is nothing of that kind."""
        self.problem_list.clear()
        errors = [p for p in self.problems if p.level == "error"]
        warnings = [p for p in self.problems if p.level != "error"]
        self.problem_head.setText(f"Problems: {len(errors)} that stop grading, "
                                  f"{len(warnings)} worth a look")
        lines = [("error", "✕  " + p.text, item_of(p.where)) for p in errors]
        if not errors:
            lines.append(("ok", "✓  Ready to grade with: nothing stops grading.", None))
        lines += [("warning", "▲  " + p.text, item_of(p.where)) for p in warnings]
        if not warnings:
            lines.append(("ok", "✓  Nothing else to look at.", None))
        for kind, text, where in lines:
            item = QListWidgetItem(text)
            tint, ink, _ = PROBLEM_COLORS[kind]
            item.setBackground(QBrush(QColor(tint)))
            item.setForeground(QBrush(QColor(ink)))
            item.setData(Qt.UserRole, where)
            item.setData(Qt.UserRole + 1, kind)
            self.problem_list.addItem(item)

    def _problem_clicked(self, item) -> None:
        if item.data(Qt.UserRole):
            self.show_side(EDIT)
            self.select(tuple(item.data(Qt.UserRole)))

    # ---- Model assistance ----
    def assist(self) -> Assist | None:
        if self.doc is None:
            return None
        return Assist(
            pane="rubrics", about=f"rubric:{self.original_id}", category="rubric",
            student_info=False,
            items=lambda _: [Item("This rubric, as it stands.json", as_given(self.doc))],
            hint="Ask about this rubric, or for a change to it. Enter sends it, Shift+Enter "
                 "starts a new line.",
            about_it="Ask about this rubric, or for a change to it. What the model suggests is "
                     "marked in the outline, and nothing changes until you accept it.",
            show=self.show_version, showing=self._showing,
            shown=self.review.source if self.review else None)

    def _showing(self, conv, x, f) -> bool:
        return self.review is not None and self.review.source == (conv.id, x.id, f.key)

    def show_version(self, conv, x, f) -> None:
        """Mark what a version of the rubric in a model's answer would change."""
        self.review = Review((conv.id, x.id, f.key), f.rubric.doc, given(conv, x))
        self._rebuild()
        first = next((w for w in self.outline.items if w in self.review.rows), None)
        if first is not None and not self.outline.sees(first):
            self.outline.bring(first, 0)           # the chosen row stays: it may be in use

    def _show_review(self) -> None:
        r = self.review
        says = (*r.words(), bool(r.open_ones)) if r else None
        if says == self._review_says:              # typing in a form doesn't make it blink
            return
        self._review_says = says
        self.suggested.clear_actions()
        if r is None:
            self.suggested.set("info")
            return
        self.suggested.set(*says[:3])
        if r.open_ones:
            self.suggested.add_action(button("Accept all", "primary", lambda: self.accept()))
        self.suggested.add_action(button("Discard" if r.open_ones else "Close", "",
                                         self.close_review))
        show_now(self.suggested)

    def _show_suggestion(self) -> None:
        """The chosen row's changes, above its form."""
        old, self.suggestion = self.suggestion, None
        if old is not None:
            old.hide()
            self.suggest_box.removeWidget(old)
            old.deleteLater()
        changes = self.review.rows.get(self.selected) if self.review else None
        if changes:
            self.suggestion = card = SuggestionCard(changes)
            card.accept.connect(lambda: self.accept_row(self.selected, True))
            card.dismiss.connect(lambda: self.dismiss_row(self.selected, True))
            self.suggest_box.addWidget(card)
            card.show()

    def accept(self, where: tuple | None = None) -> None:
        """Take in what is suggested on a row, or all of it: one step for Undo."""
        try:
            got = self.review.accept(where)
        except edit.EditError as exc:
            self.banner.set("attention", "Not accepted", str(exc))
            return
        if got.doc == self.doc:
            self.banner.set("info", "Nothing to change yet",
                            "It is about something else the model suggests. Accept that first.")
            return
        self.banner.set("info")
        self.apply(edit.EditResult(got.doc), got.made.get(
            self.review.keys(where)[0]) if where is not None else None)

    def accept_row(self, where: tuple, on_card: bool = False) -> None:
        self._decide(where, self.accept, "yes", on_card)

    def dismiss_row(self, where: tuple, on_card: bool = False) -> None:
        self._decide(where, self.dismiss, "no", on_card)

    def _decide(self, where: tuple, decide, pressed: str, on_card: bool) -> None:
        """Accept or dismiss a row, and go on to the next suggestion. It comes to where
        this one was, so the mouse is on the same button again."""
        out, review = self.outline, self.review
        top = out.top_of(where) if out.sees(where) else None
        coming = review.after(where, list(out.items))
        out.setFocus()                             # the button goes; Qt would pick another
        doc, left = self.doc, len(review.left)     # widget, and scroll the page to it
        decide(where)
        if self.doc is doc and len(review.left) == left:
            return                                 # it couldn't be done; the banner says why
        to = review.row_of(coming)
        if to is None:
            return
        self.select(to)
        if top is not None:
            out.bring(to, top)
        self.form_scroll.verticalScrollBar().setValue(0)
        at = self.suggestion if on_card else out.items[to]
        if not on_card:
            self.area.ensureWidgetVisible(at, 0, 8)
        at = getattr(at, pressed)
        if at.isEnabled():
            at.setFocus()

    def dismiss(self, where: tuple) -> None:
        """Not that one. The rubric stays as it is."""
        self.review.dismiss(where)
        self._rebuild()

    def close_review(self) -> None:
        self.review = None
        self._rebuild()

    # ---- choosing ----
    def select(self, where: tuple) -> None:
        if where not in self.outline.items:
            return
        self.selected = where
        self.outline.set_selected(where)
        self._show_form()
        self._after_change(fill=False)

    def _outline_chosen(self, where: tuple) -> None:
        self.outline.setFocus()
        self.select(where)

    def select_step(self, by: int) -> None:
        """Alt+↑/↓: the item above or below in the outline."""
        order = list(self.outline.items)
        i = order.index(self.selected) + by if self.selected in order else 0
        if 0 <= i < len(order):
            self.select(order[i])

    # ---- changing ----
    def apply(self, result: edit.EditResult, selected: tuple | None = None,
              key: str = "") -> None:
        """Take an edit's document, record it for undo, show it."""
        self.doc = result.doc
        self.history.record(self.doc, key)
        if selected is not None:
            self.selected = selected
        if key:
            self._after_change()
        else:
            self._rebuild()
        messages = [m for m in result.messages if m]
        if messages and not key:
            self.banner.set("info", messages[0], " ".join(messages[1:]))

    def run(self, fn, *args, selected=None, key: str = "", **kw) -> bool:
        try:
            result = fn(self.doc, *args, **kw)
        except edit.EditError as exc:
            self.banner.set("attention", "Not done", str(exc))
            return False
        self.apply(result, selected if selected is not None else
                   (("code", result.made) if fn in (edit.add_code,) else None), key)
        return True

    def _edited(self, field: str, value) -> None:
        where = self.here
        target = where if where != SETTINGS else ("rubric",)
        structural = field in ("scoring", "sub") or (where[0] == "sub" and field == "cap")
        if field == "id" and self.usage.in_use:
            return
        self.run(edit.set_field, target, field, value,
                 key="" if structural else f"{where}:{field}")

    def _action(self, name: str) -> None:
        if name == "renumber":
            self.renumber()

    # ---- test cases (in the document: Save and Undo cover them) ----
    def save_case(self, name: str, sel: dict, adjustments: list) -> None:
        if any(t.name == name for t in self.check.rubric.tests) and not self.ask.confirm(
                self, "Replace the test case?", f"There is a test case called “{name}”. "
                "Replace it with what is ticked now?", "Replace"):
            return
        self.run(edit.save_case, name, sel, adjustments)

    def accept_case(self, name: str) -> None:
        """What the case scores now is right: keep that as what it should score."""
        case = next((t for t in self.check.rubric.tests if t.name == name), None)
        if case is not None:
            self.run(edit.save_case, name, case.sel, case.adjustments)

    def add_category(self) -> None:
        self.show_side(EDIT)
        try:
            res = edit.add_category(self.doc, "")
        except edit.EditError as exc:
            self.banner.set("attention", "Not done", str(exc))
            return
        self.apply(res, ("category", res.made))

    def add_sub(self) -> None:
        self.show_side(EDIT)
        cat = self.outline.category_of(self.here) or self.doc["categories"][0]
        n = len(cat.get("subcategories") or []) + 1
        try:
            res = edit.add_subcategory(self.doc, cat["id"], f"Subcategory {n}")
        except edit.EditError as exc:
            self.banner.set("attention", "Not done", str(exc))
            return
        self.apply(res, ("sub", cat["id"], res.made))

    def add_code(self) -> None:
        """A new code under what's chosen: after a chosen code, in a chosen
        subcategory, or straight in a chosen category."""
        self.show_side(EDIT)
        where = self.here
        cat = self.outline.category_of(where) or self.doc["categories"][0]
        sub, index = None, None
        if where[0] == "sub":
            sub = where[2]
        elif where[0] == "code":
            codes = [c["code"] for c in cat["codes"]]
            index = codes.index(where[1]) + 1
            sub = cat["codes"][index - 1].get("sub")
        self.run(edit.add_code, cat["id"], "", None, sub=sub, index=index)

    def duplicate_code(self) -> None:
        if self.here[0] != "code":
            return
        cat = self.outline.category_of(self.selected)
        codes = [c["code"] for c in cat["codes"]]
        i = codes.index(self.selected[1])
        c = cat["codes"][i]
        extra = {k: c[k] for k in ("covers", "zeroes_category", "review_flag", "desc",
                                   "example", "note", "tags", "objective") if k in c}
        self.run(edit.add_code, cat["id"], f"{c.get('name', '')} (copy)", c["deduction"],
                 sub=c.get("sub"), index=i + 1, **extra)

    def delete(self) -> None:
        where = self.here
        if where[0] == "code":
            cat = self.outline.category_of(where)
            codes = [c["code"] for c in cat["codes"]]
            i = codes.index(where[1])
            after = codes[i + 1] if i + 1 < len(codes) else codes[i - 1] if i else None
            self.run(edit.delete_code, where[1],
                     selected=("code", after) if after else ("category", cat["id"]))
        elif where[0] == "sub":
            self.run(edit.delete_subcategory, where[1], where[2],
                     selected=("category", where[1]))
        elif where[0] == "category" and not self.usage.in_use:
            self.run(edit.delete_category, where[1], selected=SETTINGS)

    def move_to_category(self) -> None:
        if self.here[0] != "code" or self.usage.in_use:
            return
        here = self.outline.category_of(self.selected)["id"]
        choices = [f"{c['id']}  {c.get('name', '')}" for c in self.doc["categories"]
                   if c["id"] != here]
        if not choices:
            self.banner.set("info", "There's no other category to move it to")
            return
        picked = self.ask.pick(self, "Move to category", f"Move {self.selected[1]} to:", choices)
        if picked:
            to = picked.split()[0]
            try:
                res = edit.move_to_category(self.doc, self.selected[1], to)
            except edit.EditError as exc:
                self.banner.set("attention", "Not moved", str(exc))
                return
            self.apply(res, ("code", res.made))

    def moved(self, where: tuple, index: int, sub) -> None:
        """A drag or Alt+Shift+↑/↓ from the outline."""
        self.run(edit.move, where, index, sub=sub, selected=where)

    def step(self, by: int) -> None:
        if self.selected != SETTINGS:
            self.outline.step(self.selected, by)

    def undo(self) -> None:
        if self.doc is not None and self.history.can_undo():
            self._restore(self.history.undo())

    def redo(self) -> None:
        if self.doc is not None and self.history.can_redo():
            self._restore(self.history.redo())

    def _restore(self, doc: dict) -> None:
        before = {x.key for x in self.review.left} if self.review else set()
        self.doc = doc
        self._rebuild()
        back = [x.key for x in self.review.left if x.key not in before] if self.review else []
        if back:                                   # a suggestion that was accepted is open again
            self.select(self.review.row_of(back))

    # ---- renumbering (saved at once) ----
    def renumber(self) -> None:
        if self.usage.in_use:
            self.banner.set("info", "Not while the rubric is in use",
                            "Duplicate it and close the gaps in the copy.")
            return
        if not has_gaps(self.doc):
            self.banner.set("info", "No gaps to close", "Every category's codes are numbered "
                            "1, 2, 3… in outline order.")
            return
        plan = edit.renumber(self.doc).plan
        lines = ", ".join(f"{a} → {b}" for a, b in plan.items())
        if not self.ask.confirm(self, "Close the gaps in code numbers?",
                                f"{lines}.\n\nThe rubric is saved straight away, with its "
                                "saved notes; retired and former codes are cleared.", "Renumber"):
            return
        if not self.save():
            return
        try:
            close_gaps(self.path, self.usage)
        except (InvalidInput, RubricFileError, OSError) as exc:
            self.banner.set("error", "Not renumbered", str(exc))
            return
        self.doc = None
        self.open(self.path)
        self.banner.set("ok", "Codes renumbered", lines)

    # ---- saving and leaving ----
    def save(self) -> bool:
        if self.doc is None or not (self.dirty or self.opened.converted):
            return True
        req = SaveRequest(self.path, self.doc, self.mtime, self.original_id, self.usage)
        try:
            saved = save_rubric(req)
        except RubricFileError as exc:
            if "changed by another program" not in str(exc):
                self.banner.set("error", "The rubric wasn't saved", str(exc))
                return False
            choice = self.ask.changed_on_disk(self, self.path.name)
            if choice == "reload":
                self.doc = None
                self.open(self.path)
                self.banner.set("info", "Reloaded from disk", "Your changes were dropped.")
                return False
            if choice != "overwrite":
                return False
            req.opened_mtime = None
            saved = save_rubric(req)
        except (InvalidInput, OSError) as exc:
            self.banner.set("error", "The rubric wasn't saved", str(exc))
            return False
        self._saved(saved)
        return True

    def _saved(self, saved) -> None:
        if saved.converted_from is not None:
            self._adopt(saved.converted_from, saved.path)
        self.path = saved.path
        self.saved = json.dumps(self.doc, sort_keys=True)
        self.mtime = saved.path.stat().st_mtime
        self.original_id = self.doc["id"]
        self.opened.converted = False
        moved = saved.moved
        self.banner.clear_actions()
        if moved:
            self.banner.set("attention", f"{len(moved)} test case(s) changed",
                            "; ".join(f"{c.name}: {c.reason}" for c in moved))
            self.banner.add_action(button("Review in Try it", "link",
                                          lambda: self.show_side(TRY)))
        else:
            self.banner.set("ok", "Saved", str(saved.path))
        self._after_change()

    def _adopt(self, original: Path, new: Path) -> None:
        s = self.session.settings
        chosen = [a for a, f in (s.rubric_choices or {}).items() if same_file(f, original)]
        if chosen and self.ask.confirm(
                self, "Use the new file for grading?",
                f"Saved as {new.name}. {len(chosen)} assignment(s) are set to grade with "
                f"{original.name}. Grade them with {new.name} instead, and move "
                f"{original.name} to _deleted?", "Use the new file"):
            try:
                adopt_converted(s, original, new, self.folder)
            except (LibraryUnavailable, OSError) as exc:
                self.banner.set("error", "The original wasn't moved", str(exc))
            self.session.save()

    def duplicate_rubric(self) -> None:
        if not self.unsaved_ok():
            return
        try:
            new = duplicate_rubric(self.path, self.folder,
                                   f"{self.doc.get('title') or 'Rubric'} (copy)")
        except (RubricFileError, LibraryUnavailable, OSError, InvalidInput) as exc:
            self.banner.set("error", "Not copied", str(exc))
            return
        self.doc = None
        self.open(new)
        self.banner.set("ok", "This is a copy", "Its id and title are new; change them in "
                        "Rubric settings. The original is unchanged.")

    def unsaved_ok(self, closing: bool = False) -> bool:
        if self.doc is None or not self.dirty:
            return True
        choice = self.ask.unsaved(self, self.doc.get("title") or "This rubric")
        if choice == "save":
            return self.save()
        if choice == "discard":
            self.doc, self.path = None, None              # opened afresh next time
            return True
        return False

    def back(self) -> None:
        target, kw = self.back_to or ("rubrics_library", {})
        if self.unsaved_ok():
            self.back_to = None
            self.doc, self.path = None, None
            self.win.go(target, **kw)
