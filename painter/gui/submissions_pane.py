"""Rubric grading G5: the Grade screen's submissions pane.

The selected student's downloaded files as a tree (services/submission_files),
and the chosen file in a FileViewer. The folder searched is remembered per
course; it defaults to the folder the last download wrote to.
"""
from __future__ import annotations

from pathlib import Path
import zipfile

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QSplitter, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from painter.gui.file_viewers import FileViewer
from painter.gui.widgets import button, hbox, label
from painter.services.submission_files import (
    Node, SubmissionIndex, extract_member, index_submissions, other_assignments,
)

ICONS = {"folder": "", "pdf": "PDF", "image": "IMG", "audio": "♪", "video": "▶",
         "table": "CSV", "text": "TXT", "office": "DOC", "zip": "ZIP", "other": "·"}


def canvas_id(key: str | None) -> int | None:
    """The Canvas id in a session key ("id:502"); None for a key by name."""
    if key and key.startswith("id:") and key[3:].isdigit():
        return int(key[3:])
    return None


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
        lay.addLayout(hbox(self.refresh_btn, self.change_btn, None, spacing=12))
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
        self.viewer = FileViewer()
        self.split.addWidget(self.tree)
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

    # ---- the student --------------------------------------------------------------
    def show_student(self, cid: int | None, name: str) -> None:
        self.student = (cid, name)
        self.tree.blockSignals(True)
        self.tree.clear()
        self.tree.blockSignals(False)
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
        self.tree.expandAll()
        self.tree.resizeColumnToContents(0)
        first = self._first_file(self.tree.invisibleRootItem())
        if first is not None:
            self.tree.setCurrentItem(first)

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
