"""Yellow "check this" flags: how Canvas will read a grade, where that may surprise."""
import pytest

from conftest import BASE
from golden.scenarios import GRADES
from painter.canvas.client import Canvas
from painter.services.grade_flags import grade_flags, rubric_flags, rubric_total, total_flag
from painter.services.grading import plan_grades


@pytest.mark.parametrize("grade, gtype, points, says", [
    ("95", "percent", 10, "will post as 95 points of 10 (950%). Meant 95%?"),
    ("95", "percent", None, "will post as 95 points. Meant 95%?"),
    ("95%", "points", 10, "95% will post as 9.5 of 10"),
    ("105%", "percent", 10, "above 100%"),
    ("12", "points", 10, "above points possible (10)"),
    ("88", "letter_grade", 100, "isn't a letter grade: it will post as 88 points of 100"),
    ("pass", "letter_grade", 100, "full points or none"),
    ("90%", "gpa_scale", 4, "isn't a grade on the GPA scale")])
def test_flagged(grade, gtype, points, says):
    assert says in " ".join(grade_flags(grade, gtype, points))


@pytest.mark.parametrize("grade, gtype, points", [
    ("9", "points", 10), ("95%", "percent", 10), ("95", "percent", 100), ("B+", "letter_grade", 100),
    ("3.7", "gpa_scale", 4), ("pass", "pass_fail", 5), ("", "points", 10), ("EX", "points", 10),
    ("9", "points", None)])
def test_not_flagged(grade, gtype, points):
    assert grade_flags(grade, gtype, points) == []


def test_a_rubric_out_of_something_else():
    assert rubric_total("Score: 66/75\nA1 x: -9") == 75 and rubric_total("Nice work") is None
    assert "66" not in total_flag(100, "points", 100) and total_flag(75, "points", None) == ""
    (flag,) = rubric_flags(["Score: 66/75", "Score: 70/75", "ok"], "points", 100)
    assert flag.startswith("the rubric is out of 75, the assignment out of 100")


def plan(tmp_path, text):
    p = tmp_path / "A2.txt"
    p.write_text(text, encoding="utf-8")
    return plan_grades(Canvas(BASE, "t"), [p]).plans[0]


def test_the_plan_carries_them(fake_canvas, tmp_path):
    a = next(a for a in fake_canvas.assignments if a["id"] == 7001)
    a["points_possible"] = 10
    p = plan(tmp_path, GRADES.replace("grade=8.5", "grade=12").replace(
        "Already said this.", "Score: 12/20"))
    assert p.checks == ["the rubric is out of 20, the assignment out of 10: a score of 20 "
                        "will post as 20 of 10"]
    assert any("above points possible (10)" in w for w in p.items[0].warnings)


@pytest.mark.parametrize("on, late, flagged", [(True, True, True), (False, True, False),
                                               (True, False, False)])
def test_late_students_when_canvas_deducts(fake_canvas, tmp_path, monkeypatch, on, late, flagged):
    asked = []
    monkeypatch.setattr(Canvas, "late_policy", lambda self, cid: asked.append(cid) or
                        {"late_submission_deduction_enabled": on})
    for s in fake_canvas.submissions[7001].values():
        s.update(late=late, late_policy_status="late" if late else None)
    p = plan(tmp_path, GRADES)
    assert any("Canvas may take points off" in w for w in p.items[0].warnings) is flagged
    assert not p.items[1].warnings                        # excused: nothing to take off
    assert bool(asked) is late                            # not asked when nobody is late
