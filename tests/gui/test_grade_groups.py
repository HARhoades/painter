"""Rubric grading G4 in the window: picking students into a group, renaming,
removing a member, ungrouping, and regrouping after a rebuild."""
from __future__ import annotations

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QPushButton  # noqa: E402

from painter.services.grading_session import comment_for, is_done  # noqa: E402
from tests.gui.test_grade_screen import (  # noqa: E402,F401
    rubrics, setup, start, write_grade_file,
)

ROE, ANA = "id:502", "id:503"


def pick(g, *keys):
    g.start_picking()
    for row, key in enumerate(g.s.keys):
        item = g.list.item(row)
        if (item.checkState() == Qt.Checked) != (key in keys):
            g._pick_clicked(item)


def buttons(widget, text):
    return [b for b in widget.findChildren(QPushButton) if b.text() == text and b.isVisibleTo(widget)]


def test_pick_students_and_make_a_group(window, setup):
    g = start(window, setup)
    assert g.group_btn.isVisibleTo(g) and not g.make_btn.isVisibleTo(g)
    g.start_picking()
    assert g.picked() == [ROE]                     # starts with the current student
    assert not g.make_btn.isEnabled()
    g._pick_clicked(g.list.item(1))
    assert g.picked() == [ROE, ANA] and g.make_btn.text() == "Make group (2)"
    g.list.setCurrentRow(1)                        # a click while picking doesn't move
    assert g.key == ROE
    g.make_btn.click()
    grp = g.s.group_of(ROE)
    assert grp.name == "Group 1" and grp.members == [ROE, ANA]
    assert "Made Group 1 with 2 students" in g.banner.title.text()
    assert not g.picking and g.group_btn.isVisibleTo(g)
    assert "Group 1" in g.list.item(0).text() and "Group 1" in g.list.item(1).text()
    assert g.scope_bar.isVisibleTo(g) and g.group_box.isVisibleTo(g)
    assert len(buttons(g.group_box, "Remove")) == 2


def test_codes_ticked_for_the_group_apply_to_both(window, setup):
    g = start(window, setup)
    pick(g, ROE, ANA)
    g.make_group()
    g.quick.setText("B2")
    g.apply_quick()
    assert g.s.group_of(ROE).sel == {"B2": 1}
    assert comment_for(g.s, ANA) == comment_for(g.s, ROE)
    g.done_next()
    assert is_done(g.s, ROE) and is_done(g.s, ANA)


def test_whose_grading_the_group_starts_from(window, setup):
    g = start(window, setup)
    g.s.state(ROE).sel = {"C1": 1}
    g.s.state(ANA).sel = {"B2": 1}
    asked = []
    g.choose = lambda _p, title, text, options: asked.append(options) or None   # cancel
    pick(g, ROE, ANA)
    g.make_group()
    assert g.s.groups == {} and g.picking                    # nothing changed
    assert [lbl for lbl, _ in asked[0]] == ["Roe, Rick", "De La Cruz, Ana", "Start blank"]
    g.choose = lambda *a: ANA
    g.make_group()
    assert g.s.group_of(ROE).sel == {"B2": 1}
    assert "starting from De La Cruz, Ana's grading" in g.banner.title.text()


def test_rename_remove_and_ungroup(window, setup):
    g = start(window, setup)
    pick(g, ROE, ANA)
    g.make_group()
    g.get_text = lambda *a: "Falcons"
    buttons(g.group_box, "Rename")[0].click()
    assert g.s.group_of(ROE).name == "Falcons" and g.group_title.text() == "Falcons"
    g.ask = lambda _p, title, *a: (asked.append(title), False)[1]
    asked = []
    buttons(g.group_box, "Remove")[1].click()                 # Cancel: nothing happens
    assert asked == ["Remove De La Cruz, Ana from Falcons?"] and g.s.group_of(ANA)
    g.ask = lambda *a: True
    g.quick.setText("B2")
    g.apply_quick()
    buttons(g.group_box, "Remove")[1].click()                 # two left one: ungrouped
    assert g.s.groups == {} and g.s.state(ANA).sel == {"B2": 1}
    assert "it was ungrouped" in g.banner.title.text()
    assert not g.group_box.isVisibleTo(g)
    pick(g, ROE, ANA)
    g.choose = lambda *a: "blank"
    g.make_group()
    buttons(g.group_box, "Ungroup")[0].click()
    assert g.s.groups == {} and "ungrouped" in g.banner.title.text()


def test_regroup_after_a_rebuild(window, setup):
    write_grade_file(window.session.grades_root, filled={
        502: ("18", "Score: 18/20\nB2 Wrong: -2.00"),
        503: ("18", "Score: 18/20\nB2 Wrong: -2.00")})
    g = start(window, setup)
    assert "Likely a group (same codes): Roe, Rick, De La Cruz, Ana." in g.banner.text.text()
    regroup_btn = buttons(g.banner, "Regroup")
    assert regroup_btn
    before = {k: comment_for(g.s, k) for k in (ROE, ANA)}
    regroup_btn[0].click()
    grp = g.s.group_of(ROE)
    assert grp and grp.members == [ROE, ANA] and grp.done
    assert {k: comment_for(g.s, k) for k in (ROE, ANA)} == before
    assert "Regrouped as Group 1" in g.banner.text.text() and not buttons(g.banner, "Regroup")
