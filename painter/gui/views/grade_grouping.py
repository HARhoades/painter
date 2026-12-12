"""Rubric grading G4 in the window: making and changing groups on the Grade screen.

A mixin for GradeSessionView (views/grade_session.py), kept apart so that file
stays readable. The rules are in services/grading_groups.py; this only asks,
calls them, saves and redraws.

- Students pane: "Group students…" switches the list to picking (tick boxes;
  a click on a row ticks it), then "Make group" or "Cancel".
- Score pane, for a group member: the group card with Rename and Ungroup, and
  each member with a link to go to them and Remove.
- After a rebuild that found likely groups: "Regroup" on the banner.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QAbstractItemView, QInputDialog, QListWidgetItem, QMessageBox

from painter.gui.widgets import button, hbox, label
from painter.rubric import fmt_grade
from painter.services.grading_groups import (
    GroupError, create_group, regroup, remove_member, rename_group, ungroup, with_work,
)
from painter.services.grading_actions import GROUP
from painter.services.grading_session import result_for


def choose(parent, title: str, text: str, options: list[tuple[str, object]]):
    """One of the options' values, or None if the box is closed or cancelled."""
    box = QMessageBox(QMessageBox.Question, title, text, parent=parent)
    buttons = [(box.addButton(lbl, QMessageBox.AcceptRole), value) for lbl, value in options]
    box.addButton("Cancel", QMessageBox.RejectRole)
    box.exec()
    return next((v for b, v in buttons if box.clickedButton() is b), None)


def get_text(parent, title: str, prompt: str, value: str) -> str | None:
    text, ok = QInputDialog.getText(parent, title, prompt, text=value)
    return text if ok else None


BLANK = "blank"


class GroupingMixin:
    """Needs from the view: self.s, self.key, self.scope, self.list, self.banner,
    self.ask, self.tell, refresh_list(), show_student(), go_to(), save_now()."""

    # ---- building ----------------------------------------------------------------------
    def _grouping_controls(self, lay) -> None:
        self.choose, self.get_text = choose, get_text           # replaced in tests
        self.picking = False
        self.group_btn = button("Group students…", "secondary", self.start_picking,
                                "Grade several students as one group")
        self.pick_hint = label("Tick the students to group.", "muted", wrap=True)
        self.make_btn = button("Make group", "primary", self.make_group)
        self.cancel_pick = button("Cancel", "link", self.stop_picking)
        lay.addWidget(self.group_btn)
        lay.addWidget(self.pick_hint)
        lay.addLayout(hbox(self.make_btn, self.cancel_pick, None, spacing=10))
        self.list.itemClicked.connect(self._pick_clicked)
        self.list.itemChanged.connect(lambda _item: self._pick_count())
        self._show_picking()

    def _show_picking(self) -> None:
        self.group_btn.setVisible(not self.picking)
        for w in (self.pick_hint, self.make_btn, self.cancel_pick):
            w.setVisible(self.picking)

    # ---- picking -------------------------------------------------------------------------
    def start_picking(self) -> None:
        if self.s is None:
            return
        self.picking = True
        self.list.setSelectionMode(QAbstractItemView.NoSelection)
        first = self.key if self.key and self.s.group_of(self.key) is None else None
        self.list.blockSignals(True)
        for row, key in enumerate(self.s.keys):
            item = self.list.item(row)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if key == first else Qt.Unchecked)
        self.list.blockSignals(False)
        self._show_picking()
        self._pick_count()

    def stop_picking(self) -> None:
        self.picking = False
        self.list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.refresh_list()                                       # plain rows again
        self._show_picking()

    def picked(self) -> list[str]:
        if not self.picking:
            return []
        return [k for row, k in enumerate(self.s.keys)
                if self.list.item(row).checkState() == Qt.Checked]

    def _pick_clicked(self, item: QListWidgetItem) -> None:
        if self.picking:
            item.setCheckState(Qt.Unchecked if item.checkState() == Qt.Checked else Qt.Checked)

    def _pick_count(self) -> None:
        if self.picking:
            n = len(self.picked())
            self.make_btn.setText(f"Make group ({n})" if n else "Make group")
            self.make_btn.setEnabled(n >= 2 or (n >= 1 and self._picks_a_group()))

    def _picks_a_group(self) -> bool:
        keys = self.picked()
        return any(self.s.group_of(k) for k in keys) and any(
            self.s.group_of(k) is None for k in keys)

    # ---- making a group -------------------------------------------------------------------
    def make_group(self) -> None:
        keys = self.picked()
        start = None
        if not any(self.s.group_of(k) for k in keys):
            work = with_work(self.s, keys)
            if len(work) == 1:
                start = work[0]
            elif len(work) > 1:
                start = self.choose(
                    self, "Start the group from whose grading?",
                    f"{len(work)} of these students already have codes or notes. The group "
                    "shares one set, so pick which to start from. Point adjustments stay "
                    "with each student.",
                    [(self.s.name_of(k), k) for k in work] + [("Start blank", BLANK)])
                if start is None:
                    return
                start = None if start == BLANK else start
        try:
            change = create_group(self.s, keys, start)
        except GroupError as exc:
            self.banner.set("attention", str(exc))
            return
        self._after_change(change, change.added[0] if change.added else None)

    # ---- changing a group -----------------------------------------------------------------
    def _group_box_controls(self, g) -> None:
        """Rename and Ungroup under the group's name; each member with Remove."""
        self.group_members.addLayout(hbox(
            button("Rename", "link", lambda: self.rename_current_group()),
            button("Ungroup", "link", lambda: self.ungroup_current()), None, spacing=12))
        for m in g.members:
            go = button(f"{self.s.name_of(m)}   {fmt_grade(result_for(self.s, m).total_c)}",
                        "link", lambda _=False, k=m: self.go_to(k))
            rm = button("Remove", "link", lambda _=False, k=m: self.remove_from_group(k),
                        f"Take {self.s.name_of(m)} out of {g.name}")
            self.group_members.addLayout(hbox(go, None, rm, spacing=8))

    def rename_current_group(self) -> None:
        g = self.s.group_of(self.key) if self.key else None
        if g is None:
            return
        name = self.get_text(self, "Rename group", "Group name", g.name)
        if name is None:
            return
        try:
            self._after_change(rename_group(self.s, g.id, name), self.key)
        except GroupError as exc:
            self.banner.set("attention", str(exc))

    def remove_from_group(self, key: str) -> None:
        g = self.s.group_of(key)
        if g is None:
            return
        last = len(g.members) <= 2
        if not self.ask(self, f"Remove {self.s.name_of(key)} from {g.name}?",
                        f"{self.s.name_of(key)} keeps the group's codes and comment plus "
                        "their own, and is graded on their own from now on."
                        + (f" That leaves one student, so {g.name} will be ungrouped."
                           if last else ""), "Remove", "Cancel"):
            return
        self._after_change(remove_member(self.s, key), key)

    def ungroup_current(self) -> None:
        g = self.s.group_of(self.key) if self.key else None
        if g is None or not self.ask(
                self, f"Ungroup {g.name}?",
                "Each student keeps the group's codes and comment plus their own, and is "
                "graded on their own from now on. They'll need marking done again.",
                "Ungroup", "Cancel"):
            return
        self._after_change(ungroup(self.s, g.id), self.key)

    # ---- regrouping after a rebuild -------------------------------------------------------
    def offer_regroup(self, likely: list[list[str]]) -> None:
        self.likely_groups = [list(g) for g in likely]
        if likely:
            self.banner.add_action(button("Regroup", "secondary", self.regroup_likely,
                                          "Grade the students with the same codes as groups "
                                          "again"))

    def regroup_likely(self) -> None:
        made, refused = [], []
        for keys in getattr(self, "likely_groups", []):
            try:
                made.append(regroup(self.s, keys).group.name)
            except GroupError as exc:
                refused.append(str(exc))
        self.likely_groups = []
        self.banner.clear_actions()
        text = (f"Regrouped as {', '.join(made)}." if made else "") + \
            ("\n" + "\n".join(refused) if refused else "")
        self.banner.set("attention" if refused else "info", "Regroup", text.strip())
        self._after_change(None, self.key, quiet=True)

    # ---- after any change -----------------------------------------------------------------
    def _after_change(self, change, focus: str | None, quiet: bool = False) -> None:
        if self.picking:
            self.picking = False
            self.list.setSelectionMode(QAbstractItemView.SingleSelection)
            self._show_picking()
        if change is not None and not quiet:
            self.banner.set("info", change.message)
        self.scope = GROUP
        self.save_now()
        self.refresh_list()
        if focus and focus in self.s.keys and focus != self.key:
            self.go_to(focus)
        else:
            self.show_student()
