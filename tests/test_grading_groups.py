"""Rubric grading G4: making and changing groups (services/grading_groups.py).

Done when: a team graded as a group, with one student's own adjustment, comments
exactly as the browser grader does for the same input; the grading record
restores the groups; a group the rebuild couldn't see comes back with Regroup.
"""
from __future__ import annotations

import json

import pytest

from painter.services.grading_groups import (
    GroupError, create_group, next_group_name, regroup, remove_member, rename_group, ungroup,
    with_work,
)
from painter.services.grading_rebuild import rebuild_session
from painter.services.grading_records import write_record
from painter.services.grading_session import (
    comment_for, delete_session, export_grades, is_done, mark_done, open_session, result_for,
    SessionRequest,
)
from tests.test_rubric_parity import painter_items
from tests.test_grading_session import (  # noqa: F401  (fixtures and helpers)
    GOLD, POSTED, RUBRIC, fresh, grade_file, opened, post_rows, posted_session, setup,
)

K = ["id:501", "id:502", "id:503", "id:504"]


def test_a_new_group_starts_blank_named_group_1(setup):
    s = opened(setup[0])
    change = create_group(s, ["id:503", "id:502"])
    g = change.group
    assert g.name == "Group 1" and g.members == ["id:502", "id:503"]   # the file's order
    assert g.sel == {} and not g.done
    assert next_group_name(s) == "Group 2"
    assert "Made Group 1 with 2 students" in change.message


def test_a_group_starts_from_one_student_s_grading(setup):
    s = opened(setup[0])
    s.state("id:501").sel = {"B2": 1}
    s.state("id:501").note = "Start here."
    s.state("id:502").sel = {"C1": 1}
    assert with_work(s, K) == ["id:501", "id:502"]
    g = create_group(s, ["id:501", "id:502"], start="id:501").group
    assert g.sel == {"B2": 1} and g.note == "Start here."
    assert comment_for(s, "id:502") == comment_for(s, "id:501")       # both share it now
    with pytest.raises(GroupError):
        create_group(s, ["id:503", "id:504"], start="id:501")         # not one of them


def test_picking_a_member_adds_the_others_to_their_group(setup):
    s = opened(setup[0])
    g = create_group(s, ["id:501", "id:502"]).group
    g.sel = {"B2": 1}
    assert mark_done(s, "id:501") == [] and g.done
    change = create_group(s, ["id:502", "id:504"])
    assert change.group is g and g.members == ["id:501", "id:502", "id:504"]
    assert change.added == ["id:504"] and not g.done              # needs marking done again
    assert comment_for(s, "id:504") == comment_for(s, "id:501")


def test_what_can_t_be_grouped(setup):
    s = opened(setup[0])
    create_group(s, ["id:501", "id:502"])
    create_group(s, ["id:503", "id:504"])
    with pytest.raises(GroupError, match="at most one existing group"):
        create_group(s, ["id:501", "id:503"])
    with pytest.raises(GroupError, match="already in this group"):
        create_group(s, ["id:501", "id:502"])
    t = opened(setup[0])
    with pytest.raises(GroupError, match="at least two"):
        create_group(t, ["id:501"])


def test_removing_a_member_keeps_their_grading_and_two_leave_no_group(setup):
    s = opened(setup[0])
    g = create_group(s, ["id:501", "id:502", "id:503"]).group
    g.sel, g.note = {"B2": 1, "C1": 1}, "Team note."
    s.state("id:503").individual = {"C1": 1, "C2": True}
    s.state("id:503").own_note = "Ana: nice slides."
    s.state("id:503").adjustments = [{"points": "-0.5", "reason": "Late"}]
    before = result_for(s, "id:503").total_c
    assert mark_done(s, "id:501") == []
    remove_member(s, "id:503")
    ana = s.state("id:503")
    assert s.group_of("id:503") is None and not is_done(s, "id:503")
    assert ana.sel == {"B2": 1, "C1": 2, "C2": True}                  # per-code counts added
    assert ana.note == "Team note.\nAna: nice slides." and ana.individual == {}
    assert result_for(s, "id:503").total_c == before                  # same score on her own
    assert g.members == ["id:501", "id:502"] and is_done(s, "id:501")
    change = remove_member(s, "id:502")                              # one left: ungrouped
    assert change.group is None and s.groups == {}
    assert s.state("id:501").sel == {"B2": 1, "C1": 1}
    assert not is_done(s, "id:501")


def test_ungroup_and_rename(setup):
    s = opened(setup[0])
    g = create_group(s, ["id:501", "id:502"]).group
    g.sel = {"B2": 1}
    assert rename_group(s, g.id, "  Team   Falcon ").group.name == "Team Falcon"
    with pytest.raises(GroupError):
        rename_group(s, g.id, "   ")
    ungroup(s, g.id)
    assert s.groups == {}
    assert s.state("id:501").sel == {"B2": 1} == s.state("id:502").sel


def test_a_team_comments_exactly_as_the_page_does(tmp_path):
    """The page's group cases, entered through create_group: shared codes, a
    member's own codes, adjustments and notes."""
    cases = [c for c in json.loads((GOLD / "page" / "synthetic-page.cases.json")
                                   .read_text(encoding="utf-8"))
             if c["group"] and not c["expect"]["errors"]][:20]
    roster = [(f"Student {i}", 501 + i) for i in range(2 * len(cases))]
    gf = grade_file(tmp_path, students=roster)
    s = open_session(SessionRequest(gf, RUBRIC, root=tmp_path / "g")).session
    for i, case in enumerate(cases):
        me, mate = f"id:{501 + 2 * i}", f"id:{502 + 2 * i}"
        g = create_group(s, [me, mate]).group
        group_note, own_note = (list(case["notes"]) + ["", ""])[:2]
        g.sel, g.note = dict(case["shared"]), group_note or ""
        st = s.state(me)
        st.individual = dict(case["individual"] or {})
        st.adjustments = painter_items(case["items"])     # the page's points are taken off
        st.own_note = own_note or ""
        assert comment_for(s, me) == case["expect"]["comment"], i
        assert result_for(s, me).total_c == case["expect"]["total_c"], i


def test_the_record_restores_groups_made_here(setup):
    s = opened(setup[0])
    g = create_group(s, ["id:502", "id:503"]).group
    rename_group(s, g.id, "Falcons")
    g.sel, g.note = {"B2": 1}, "Team note."
    s.state("id:503").adjustments = [{"points": "-1", "reason": "Missed a meeting"}]
    assert mark_done(s, "id:502") == []
    export_grades(s)
    write_record(s, post_rows(s), POSTED)
    delete_session(s)
    t = fresh(setup)
    rebuild_session(t)
    back = t.group_of("id:502")
    assert back.name == "Falcons" and back.members == ["id:502", "id:503"] and back.done
    for key in ("id:502", "id:503"):
        assert comment_for(t, key) == comment_for(s, key)


def test_regroup_brings_back_a_group_the_file_couldn_t_show(setup):
    s = posted_session(setup)              # Roe and Ana graded as a group, Ana with her own code
    delete_session(s)
    t = fresh(setup)
    report = rebuild_session(t)
    assert report.likely_groups == [["id:502", "id:503"]]
    change = regroup(t, report.likely_groups[0])
    g = change.group
    assert g.members == ["id:502", "id:503"] and g.sel == {"B2": 1} and g.done
    assert t.state("id:503").individual == {"C2": True}
    for key in ("id:502", "id:503"):
        assert comment_for(t, key) == comment_for(s, key) and is_done(t, key)


def test_regroup_is_refused_and_undone_if_a_comment_would_change(setup):
    s = posted_session(setup)
    delete_session(s)
    t = fresh(setup)
    rebuild_session(t)
    t.state("id:502").sel = {"C1": 1}                    # no longer the same codes
    groups = dict(t.groups)
    with pytest.raises(GroupError, match="same codes"):
        regroup(t, ["id:502", "id:503"])
    assert t.groups == groups and t.group_of("id:503").members == ["id:503"]


def test_time_left_counts_a_group_once(setup):
    """G7: a group is graded at once, so it's one unit, its members' time added up."""
    from painter.services.grading_session import grading_units
    s = opened(setup[0])
    g = create_group(s, ["id:501", "id:502"]).group
    for k, secs in zip(K, (100.0, 100.0, 300.0, 50.0)):
        s.state(k).active_seconds = secs
    assert grading_units(s) == ([], 3)                         # the group, 503, 504
    g.done = True
    s.state("id:503").done = True
    assert grading_units(s) == ([200.0, 300.0], 1)            # the group took 100 + 100
