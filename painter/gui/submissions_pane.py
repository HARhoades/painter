"""Rubric grading G5: the Grade screen's submissions pane.

The selected student's downloaded files as a tree (services/submission_files),
and the chosen file in a FileViewer. The folder searched is remembered per
course; it defaults to the folder the last download wrote to.
"""
from __future__ import annotations

from pathlib import Path
import zipfile

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFileDialog, QMenu, QSplitter, QToolButton, QTreeWidget,
    QTreeWidgetItem, QTreeWidgetItemIterator, QVBoxLayout, QWidget,
)

from painter.gui.file_viewers import FileViewer
from painter.gui.open_rules import OpenRulesDialog
from painter.gui.style import ICONS as ICON_DIR
from painter.gui.widgets import FlowLayout, button, hbox, label
from painter.services.submission_files import (
    RULE_KINDS, Node, OpenRule, SubmissionIndex, extract_member, index_submissions,
    other_assignments, pick_first, rule_kind_of, suggest_pattern,
)

ICONS = {"folder": "", "pdf": "PDF", "image": "IMG", "audio": "♪", "video": "▶",
         "table": "CSV", "text": "TXT", "office": "DOC", "zip": "ZIP", "other": "·"}


def canvas_id(key: str | None) -> int | None:
    """The Canvas id in a session key ("id:502"); None for a key by name."""
    if key and key.startswith("id:") and key[3:].isdigit():
        return int(key[3:])
    return None


def tree_button(icon: str, tip: str, slot) -> QToolButton:
    """A small icon-only button for moving about the file list; its words on hover."""
    b = QToolButton()
    b.setObjectName("treetool")
    b.setIcon(QIcon(str(ICON_DIR / f"tree-{icon}.svg")))
    b.setIconSize(QSize(16, 16))
    b.setToolTip(tip)
    b.setAccessibleName(tip)
    b.setCursor(Qt.PointingHandCursor)
    b.clicked.connect(slot)
    return b


def pick_folder(parent, start: str) -> str:
    return QFileDialog.getExistingDirectory(parent, "Choose the folder you downloaded to", start)


def size_text(n: int | None) -> str:
    if n is None:
        return ""
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1024
    return ""


class FilesWindow(QWidget):
    """The pane on its own, e.g. on a second screen. Closing it docks the pane again."""
    closed = Signal()

    def __init__(self, title: str):
        super().__init__(None, Qt.Window)
        self.setObjectName("page")
        self.setWindowTitle(title)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(10, 10, 10, 10)
        self.resize(900, 1000)

    def closeEvent(self, ev):                          # noqa: N802 - Qt name
        self.closed.emit()
        super().closeEvent(ev)


WIDE_FROM = 600          # pixels wide: room for the file list beside the file


class SubmissionsPane(QWidget):
    folder_chosen = Signal(str, bool)         # a folder picked; True: it holds this
                                              # assignment's own folder (a course folder)
    popout_requested = Signal()               # to its own window, or back
    rules_edited = Signal(list)               # this assignment's open-first rules, changed

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(6)
        self.refresh_btn = button("Refresh", "link", self.refresh, "Look for files again")
        self.change_btn = button("Change folder…", "link", self.choose_folder)
        self.popout_btn = button("Pop out", "link", self.popout_requested.emit,
                                 "Show the files in a window of their own")
        lay.addLayout(hbox(label("Submissions", "h2"), None, self.popout_btn, spacing=12))
        self.where = label("", "muted", wrap=True)
        lay.addWidget(self.where)
        self.top_btn = tree_button("top", "Scroll to the top of the list", self.scroll_top)
        self.bottom_btn = tree_button("bottom", "Scroll to the last file shown",
                                      self.scroll_bottom)
        self.collapse_btn = tree_button("collapse", "Collapse all folders", self.collapse_all)
        self.expand_btn = tree_button("expand", "Expand the folders shown, one level",
                                      self.expand_shown)
        self.tree_btns = (self.top_btn, self.bottom_btn, self.collapse_btn, self.expand_btn)
        # The four stay together, and wrap under the links when the pane is narrow.
        tools = QWidget()
        tools.setLayout(hbox(*self.tree_btns, spacing=2))
        row = FlowLayout(spacing=12)
        for w in (self.refresh_btn, self.change_btn, tools):
            row.addWidget(w)
        lay.addLayout(row)
        self.others = QComboBox()
        self.others.setAccessibleName("Show the submissions of another assignment")
        self.others.activated.connect(self._other_picked)
        self.others.setVisible(False)
        lay.addWidget(self.others)
        self.split = QSplitter(Qt.Vertical)
        self.split.setHandleWidth(14)
        self.tree = QTreeWidget()
        self.tree.setObjectName("filetree")
        self.tree.setHeaderHidden(True)
        self.tree.setColumnCount(2)
        self.tree.itemSelectionChanged.connect(self._picked)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        self.viewer = FileViewer()
        # The list, and under it which file opened first and why (G9).
        files = QWidget()
        col = QVBoxLayout(files)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(4)
        col.addWidget(self.tree, 1)
        self.first_note = label("", "muted", wrap=True)
        self.rules_btn = button("Open first…", "link", self.edit_rules,
                                "Which file opens first for this assignment")
        col.addWidget(self.first_note)
        col.addLayout(hbox(self.rules_btn, None))
        self.title = ""                           # the assignment's, for the rules dialog
        self.rules: list[OpenRule] = []           # this assignment's
        self.default_rules: list[OpenRule] = []   # then these
        self.split.addWidget(files)
        self.split.addWidget(self.viewer)
        self.split.setSizes([150, 500])
        lay.addWidget(self.split, 1)
        self.pick = pick_folder                 # replaced in tests
        self.index: SubmissionIndex | None = None
        self.root: Path | None = None
        self.assignment_id: int | None = None
        self.host = ""
        self.student: tuple[int | None, str] = (None, "")
        self._extracted: dict[tuple[str, str], Path] = {}
        self.wide_by_width = False
        self._tree_btns_enabled()

    def set_wide(self, wide: bool | None) -> None:
        """True (full width under the other panes): the file list beside the viewer.
        False: above it. None (the grid layout, sharing a row with the score):
        whichever fits the pane's width, now and whenever it's resized."""
        self.wide_by_width = wide is None
        self._arrange(self.width() >= WIDE_FROM if wide is None else wide)

    def _arrange(self, wide: bool) -> None:
        self.viewer.set_wide(wide)
        orientation = Qt.Horizontal if wide else Qt.Vertical
        if self.split.orientation() != orientation:
            self.split.setOrientation(orientation)
            self.split.setSizes([380, 700] if wide else [150, 500])

    def resizeEvent(self, ev):                          # noqa: N802 - Qt name
        super().resizeEvent(ev)
        wide = ev.size().width() >= WIDE_FROM
        if self.wide_by_width and wide != (self.split.orientation() == Qt.Horizontal):
            self._arrange(wide)

    # ---- the folder ---------------------------------------------------------------
    def set_root(self, root: Path | None, assignment_id: int, host: str = "") -> None:
        self.root, self.assignment_id, self.host = root, assignment_id, host
        self.refresh()

    def refresh(self) -> None:
        self.index = None
        if self.root is not None and self.assignment_id is not None:
            self.index = index_submissions(self.root, self.assignment_id)
            if not self.index.assignment_dirs:
                self.index = None
        self._offer_others()
        if self.index is None:
            self.where.setText("No downloaded files for this assignment were found"
                               + (f" in {self.root}" if self.root else "")
                               + ". Download the submissions, choose the folder they're in, "
                               + ("or pick another assignment's below." if self.others.count()
                                  else "or download them first."))
        else:
            self.where.setText(", ".join(str(d) for d in self.index.assignment_dirs))
        self.show_student(*self.student)

    def _offer_others(self) -> None:
        """Another assignment's downloads, when this one has none in the folder (a
        grading assignment separate from the one students submitted to)."""
        found = other_assignments(self.root) if self.index is None else []
        self.others.clear()
        if found:
            self.others.addItem("Show the submissions of another assignment…", None)
            for name, folder in found:
                self.others.addItem(name, str(folder))
        self.others.setVisible(bool(found))

    def _other_picked(self, i: int) -> None:
        folder = self.others.itemData(i)
        if folder:
            self.root = Path(folder)
            self.refresh()
            self.folder_chosen.emit(folder, False)

    def choose_folder(self) -> None:
        chosen = self.pick(self, str(self.root or ""))
        if chosen:
            self.root = Path(chosen)
            self.refresh()
            if self.index is not None:            # remembered only if it had files
                self.folder_chosen.emit(chosen, self.index.matched)

    # ---- moving about the list ------------------------------------------------------
    def _tree_btns_enabled(self) -> None:
        for b in self.tree_btns:
            b.setEnabled(self.tree.topLevelItemCount() > 0)

    def scroll_top(self) -> None:
        """To the top of the list, where the student's top folder is."""
        self.tree.scrollToTop()

    def scroll_bottom(self) -> None:
        """To the last row shown: inside open folders, not closed ones."""
        self.tree.scrollToBottom()

    def collapse_all(self) -> None:
        self.tree.collapseAll()

    def expand_shown(self) -> None:
        """Open each closed folder that can be seen now, one level only: the folders
        inside them stay as they were."""
        shown = []
        it = QTreeWidgetItemIterator(self.tree)
        while it.value() is not None:
            item = it.value()
            if item.childCount() and not item.isExpanded() and self._shown(item):
                shown.append(item)
            it += 1
        for item in shown:                  # after the walk: nothing it opens counts
            item.setExpanded(True)

    @staticmethod
    def _shown(item: QTreeWidgetItem) -> bool:
        """Not hidden, and every folder above it open."""
        if item.isHidden():
            return False
        parent = item.parent()
        while parent is not None:
            if not parent.isExpanded() or parent.isHidden():
                return False
            parent = parent.parent()
        return True

    # ---- the student --------------------------------------------------------------
    def show_student(self, cid: int | None, name: str) -> None:
        self.student = (cid, name)
        self.tree.blockSignals(True)
        self.tree.clear()
        self.tree.blockSignals(False)
        self._tree_btns_enabled()
        if self.index is None:
            self.viewer.show_message("No files to show.")
            return
        if cid is None:
            self.viewer.show_message(f"{name} has no Canvas ID in the grade file, so their "
                                     "files can't be matched.")
            return
        files = self.index.for_student(cid)
        if not files.nodes:
            self.viewer.show_message(f"No files for {name}: nothing submitted, or not "
                                     "downloaded yet.")
            return
        for node in files.nodes:
            self.tree.addTopLevelItem(self._item(node))
        self._tree_btns_enabled()
        self.tree.expandAll()
        self.tree.resizeColumnToContents(0)
        self.open_first()

    # ---- which file opens first (G9) ----------------------------------------------
    def set_rules(self, rules: list[OpenRule], default: list[OpenRule]) -> None:
        self.rules, self.default_rules = list(rules), list(default)

    def open_first(self) -> None:
        """Open the file the rules choose (this assignment's, then the default), else
        the first in the list; say which and why under the list."""
        nodes = self.index.for_student(self.student[0]).nodes if self.index else []
        node, rule = pick_first(nodes, self.rules + self.default_rules)
        item = self._item_for(node) if node is not None else None
        if item is None:
            item, rule = self._first_file(self.tree.invisibleRootItem()), None
        if item is not None:
            self.tree.setCurrentItem(item)
        name = item.data(0, Qt.UserRole).name if item is not None else ""
        self.first_note.setText(f"Opened first: {name} (rule: {rule.describe()})" if rule
                                else "")
        self.first_note.setVisible(bool(rule))

    def _item_for(self, node: Node) -> QTreeWidgetItem | None:
        it = QTreeWidgetItemIterator(self.tree)
        while it.value() is not None:
            if it.value().data(0, Qt.UserRole) is node:
                return it.value()
            it += 1
        return None

    def rule_choices(self, node: Node) -> list[OpenRule]:
        """What "Open files like this first" offers for a file: its type, its name
        pattern, and both together (as far as each can be told)."""
        kind = rule_kind_of(node.name)
        kind = kind if kind in RULE_KINDS else None
        pattern = suggest_pattern(node.name, self.student[1])
        out = [OpenRule(kind=kind)] if kind else []
        if pattern:
            out.append(OpenRule(pattern=pattern))
            if kind:
                out.append(OpenRule(kind=kind, pattern=pattern))
        return out

    def add_rule(self, rule: OpenRule) -> None:
        """A rule from the right-click menu: tried first for this assignment."""
        self.rules = [rule] + [r for r in self.rules if r != rule]
        self.rules_edited.emit(list(self.rules))
        self.open_first()

    def _tree_menu(self, pos) -> None:
        item = self.tree.itemAt(pos)
        node: Node | None = item.data(0, Qt.UserRole) if item is not None else None
        if node is None or node.is_dir or (node.kind == "zip" and node.member is None):
            return
        menu = QMenu(self)
        sub = menu.addMenu("Open files like this first")
        for rule in self.rule_choices(node):
            sub.addAction(rule.describe()).triggered.connect(
                lambda _=False, r=rule: self.add_rule(r))
        menu.addAction("Open first…").triggered.connect(self.edit_rules)
        menu.popup(self.tree.viewport().mapToGlobal(pos))

    def edit_rules(self) -> None:
        dlg = OpenRulesDialog(self, self.title or "this assignment", self.rules,
                              self.default_rules)
        if self.ask_rules(dlg):
            self.rules = dlg.editor.rules()
            self.rules_edited.emit(list(self.rules))
            self.open_first()

    @staticmethod
    def ask_rules(dlg: QDialog) -> bool:                # replaced in tests
        return dlg.exec() == QDialog.Accepted

    def _item(self, node: Node) -> QTreeWidgetItem:
        mark = ICONS.get(node.kind, "·")
        item = QTreeWidgetItem([f"{mark}  {node.name}" if mark else node.name,
                                size_text(node.size)])
        item.setData(0, Qt.UserRole, node)
        item.setToolTip(0, str(node.path) + (f" › {node.member}" if node.member else ""))
        for child in node.children:
            item.addChild(self._item(child))
        return item

    def _first_file(self, parent: QTreeWidgetItem) -> QTreeWidgetItem | None:
        for i in range(parent.childCount()):
            item = parent.child(i)
            node: Node = item.data(0, Qt.UserRole)
            if not node.is_dir and node.kind != "zip":
                return item
            found = self._first_file(item)
            if found is not None:
                return found
        return None

    def _picked(self) -> None:
        items = self.tree.selectedItems()
        if not items:
            return
        node: Node = items[0].data(0, Qt.UserRole)
        if node.is_dir:
            self.viewer.show_message(f"{node.name}: a folder. Choose a file inside it.",
                                     node.path)
        elif node.kind == "zip" and node.member is None:
            self.viewer.show_message(f"{node.name}: an archive that wasn't unpacked. "
                                     "Choose a file inside it to open a copy.", node.path)
        elif node.member is not None:
            self._show_member(node)
        else:
            self.viewer.show_file(node.path, node.name)

    def _show_member(self, node: Node) -> None:
        key = (str(node.path), node.member)
        try:
            if key not in self._extracted or not self._extracted[key].exists():
                self._extracted[key] = extract_member(node.path, node.member, self.host)
        except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
            self.viewer.show_message(f"Painter couldn't take {node.member} out of "
                                     f"{node.path.name}: {exc}", node.path)
            return
        self.viewer.show_file(self._extracted[key], node.member)
