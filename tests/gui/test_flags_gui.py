"""The yellow flags in the window, and one meaning per colour."""
import json

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from conftest import connect_window  # noqa: E402
from painter.gui.style import PAINTER, build_qss  # noqa: E402
from painter.gui.views.grades_review import ConfirmDialog, PlanCard  # noqa: E402
from painter.gui.widgets import Banner  # noqa: E402
from test_grade_jobs import review_of  # noqa: E402
from test_grade_screen import rubrics, setup, start  # noqa: E402,F401


def rule(selector):
    qss = build_qss()
    return qss[qss.index(selector):].split("}", 1)[0]


@pytest.mark.parametrize("what", ['QFrame#banner[kind="{}"]', 'QLabel#pill[kind="{}"]'])
def test_one_meaning_per_colour(what):
    bad = "error" if "banner" in what else "bad"
    check = "attention" if "banner" in what else "check"
    for kind, colour in (("ok", PAINTER.secondary), (check, PAINTER.primary),
                         (bad, PAINTER.highlight)):
        others = {PAINTER.secondary, PAINTER.primary, PAINTER.highlight} - {colour}
        text = rule(what.format(kind))
        assert colour in text and not any(o in text for o in others), kind
    assert not any(c in rule('QFrame#banner[kind="info"]')
                   for c in (PAINTER.secondary, PAINTER.primary, PAINTER.highlight))


def test_review_and_the_confirm_window_show_the_flags(window, qtbot, tmp_path, courses):
    next(a for a in courses.assignments if a["id"] == 7001)["points_possible"] = 5
    connect_window(window, qtbot)
    window.views["home"].list.setCurrentRow(0)
    review = review_of(window, qtbot, tmp_path)
    plans = review.plans
    plans.plans[0].checks.append("the rubric is out of 20, the assignment out of 5")
    card = PlanCard(plans.plans[0])
    qtbot.addWidget(card)
    assert any(b.title.text() == "Check this before posting" and
               b.property("kind") == "attention" for b in card.findChildren(Banner))
    dlg = ConfirmDialog(review, plans)
    qtbot.addWidget(dlg)
    text = " ".join(w.text() for w in dlg.findChildren(type(review.blocked)))
    assert "above points possible (5)" in text and "out of 20" in text


def scale(window, monkeypatch, points, gtype="points"):
    monkeypatch.setattr(type(window.session), "assignment_scale",
                        lambda self, c, a: (gtype, points))


def test_grade_setup_flags_a_rubric_out_of_something_else(window, setup, monkeypatch):  # noqa: F811
    v, gf = setup
    scale(window, monkeypatch, 100)
    v.pick_file(gf)
    v.pick_rubric(next(p for p in (gf.parents[1] / "Rubrics").glob("synthetic.json")))
    assert v.scale.property("kind") == "attention"
    assert "out of 20, the assignment out of 100" in v.scale.text.text()
    scale(window, monkeypatch, 20)
    v._show_scale()
    assert v.scale.isHidden()


def test_the_grade_screen_flags_a_total_above_the_assignment(window, setup, monkeypatch):  # noqa: F811
    scale(window, monkeypatch, 15)
    g = start(window, setup)
    assert g.warnings.property("kind") == "attention"
    assert "Above the assignment's points: 20 of 15" in g.warnings.text.text()


def test_the_scale_comes_from_the_saved_assignment_list(window):
    s = window.session
    assert s.assignment_scale(100, 7001) is None
    s.remember("assignments", 100, {"tz": "", "items": [
        {"id": 7001, "points_possible": 10.0, "grading_type": "percent"}, {"id": 7002}]})
    assert s.assignment_scale(100, 7001) == ("percent", 10.0)
    assert s.assignment_scale(100, 7002) is None and s.assignment_scale(None, 7001) is None
    json.dumps(s.cached("assignments", 100).data)


def test_preview_flags_what_can_be_told_offline(qtbot, painter_qapp):
    from painter.gui.views.grades_preview import StudentCard
    from painter.services.grade_files import GradeEntry
    entry = GradeEntry(1, "Roe, Rick", "502", "95", "")
    card, plain = StudentCard(entry, ("percent", 10.0)), StudentCard(entry)
    qtbot.addWidget(card)
    qtbot.addWidget(plain)
    assert "Meant 95%?" in card.problem.text() and not plain.problem.text()


def test_points_taken_off_by_canvas_are_never_a_tick(window, qtbot, tmp_path, courses):
    connect_window(window, qtbot)
    window.views["home"].list.setCurrentRow(0)
    courses.submissions[7001][502]["points_deducted"] = 2
    review_of(window, qtbot, tmp_path).post()
    result = window.views["grades_result"]
    qtbot.waitUntil(lambda: not result.job.pending, timeout=5000)
    pills = [w for w in result.findChildren(type(result.h1)) if w.objectName() == "pill"
             and not w.isHidden()]
    assert "check" in [p.property("kind") for p in pills]
    assert any("took off 2 points" in w.text() for w in result.findChildren(type(result.h1)))
