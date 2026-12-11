"""Grade posting refuses New Quiz assignments unless the user allows it for the run.

A grade posted through the API replaces the score New Quizzes calculated; see
NEW_QUIZ_REFUSED in painter/services/grading.py and the plan, section 5.4.
"""
import csv
from datetime import datetime
import json
from pathlib import Path

import pytest

from conftest import BASE
from golden.scenarios import GRADES
from painter.canvas.client import Canvas
from painter.config import Settings
from painter.errors import InvalidInput
from painter.services.grading import (
    NEW_QUIZ_ALLOWED, PostResult, plan_grades, post_grade_plans, replan_failed,
)

COMMON = ("--base-url", BASE, "--course", "100")


def make_new_quiz(fake, aid=7001):
    a = next(a for a in fake.assignments if a["id"] == aid)
    a["is_quiz_lti_assignment"] = True
    a["submission_types"] = ["external_tool"]


def grade_file(tmp_path, text=GRADES, name="A2-DATE_Grading-27-1.txt") -> Path:
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def canvas() -> Canvas:
    return Canvas(BASE, "test-token")


# ---- planning --------------------------------------------------------------------
def test_planning_refuses_a_new_quiz(fake_canvas, tmp_path):
    make_new_quiz(fake_canvas)
    plans = plan_grades(canvas(), [grade_file(tmp_path)])
    assert len(plans.errors) == 1
    assert "'DATE Scenario' is a New Quiz" in plans.errors[0]
    assert "SpeedGrader" in plans.errors[0]
    assert [p.new_quiz for p in plans.plans] == [True]
    assert plans.new_quizzes_refused == plans.plans
    assert not plans.allow_new_quiz


def test_allowing_turns_the_error_into_a_note(fake_canvas, tmp_path):
    make_new_quiz(fake_canvas)
    plans = plan_grades(canvas(), [grade_file(tmp_path)], allow_new_quiz=True)
    assert plans.errors == []
    assert NEW_QUIZ_ALLOWED in plans.plans[0].notes
    assert plans.allow_new_quiz and plans.new_quizzes_refused == []


def test_other_assignments_are_unaffected(fake_canvas, tmp_path):
    plans = plan_grades(canvas(), [grade_file(tmp_path)])
    assert plans.errors == [] and not plans.plans[0].new_quiz
    assert NEW_QUIZ_ALLOWED not in plans.plans[0].notes


def test_post_refuses_a_plan_set_that_was_not_allowed(fake_canvas, tmp_path):
    """Belt and braces: even a plan set with its error removed is refused."""
    make_new_quiz(fake_canvas)
    plans = plan_grades(canvas(), [grade_file(tmp_path)])
    plans.errors.clear()
    with pytest.raises(InvalidInput, match="New Quiz"):
        post_grade_plans(canvas(), plans, tmp_path, datetime.now())
    assert fake_canvas.posted_forms == []


def test_post_again_keeps_the_choice(fake_canvas, tmp_path):
    make_new_quiz(fake_canvas)
    c = canvas()
    plans = plan_grades(c, [grade_file(tmp_path)], allow_new_quiz=True)
    rows = [{"file": plans.plans[0].source.path.name, "user_id": 503, "problems": "x"}]
    fresh = replan_failed(c, plans, PostResult(rows, None, 1))
    assert fresh.allow_new_quiz and fresh.errors == []


# ---- command line ----------------------------------------------------------------
def test_cli_refuses_even_with_yes(fake_canvas, run_cli, tmp_path):
    make_new_quiz(fake_canvas)
    code, out, err = run_cli("--base-url", BASE, "--post-grades",
                             str(grade_file(tmp_path)), "--yes")
    assert code == 2                                        # bad input
    assert "Errors (nothing was posted):" in err and "is a New Quiz" in err
    assert "rerun with --unsafe-allow-new-quiz" in err
    assert fake_canvas.posted_forms == []
    assert not list(tmp_path.glob("grade_post_log_*.csv"))


def test_cli_dry_run_also_refuses(fake_canvas, run_cli, tmp_path):
    make_new_quiz(fake_canvas)
    code, _, err = run_cli("grades", "post", str(grade_file(tmp_path)),
                           "--base-url", BASE, "--dry-run")
    assert code == 2 and "is a New Quiz" in err


def test_cli_posts_with_the_unsafe_flag_and_logs_it(fake_canvas, run_cli, tmp_path):
    make_new_quiz(fake_canvas)
    code, out, err = run_cli("grades", "post", str(grade_file(tmp_path)),
                             "--base-url", BASE, "--yes", "--unsafe-allow-new-quiz")
    assert code == 0, err
    assert f"note: {NEW_QUIZ_ALLOWED}" in out
    assert len(fake_canvas.posted_forms) == 1
    (log,) = tmp_path.glob("grade_post_log_*.csv")
    assert {r["new_quiz_override"] for r in read_csv(log)} == {"yes"}


def test_cli_log_column_is_blank_for_other_assignments(fake_canvas, run_cli, tmp_path):
    code, _, err = run_cli("grades", "post", str(grade_file(tmp_path)),
                           "--base-url", BASE, "--yes")
    assert code == 0, err
    (log,) = tmp_path.glob("grade_post_log_*.csv")
    assert {r["new_quiz_override"] for r in read_csv(log)} == {""}


def test_cli_mixed_files_post_nothing_without_the_flag(fake_canvas, run_cli, tmp_path):
    """Any error blocks the whole run, as for every other error."""
    fake_canvas.assignments.append({**fake_canvas.assignments[0], "id": 7003,
                                    "name": "Quiz 1", "is_quiz_lti_assignment": True,
                                    "submission_types": ["external_tool"]})
    fake_canvas.submissions[7003] = fake_canvas.submissions[7001]
    classic = grade_file(tmp_path)
    quiz = grade_file(tmp_path, GRADES.replace("id=7001", "id=7003")
                      .replace("title=DATE Scenario", "title=Quiz 1"), "quiz.txt")
    code, _, err = run_cli("grades", "post", str(classic), str(quiz),
                           "--base-url", BASE, "--yes")
    assert code == 2 and "'Quiz 1' is a New Quiz" in err
    assert "DATE Scenario" not in err
    assert fake_canvas.posted_forms == []


def test_flag_is_only_on_grades_post(run_cli):
    code, _, err = run_cli("grades", "new", "--unsafe-allow-new-quiz")
    assert code == 2 and "unrecognized arguments" in err


# ---- grades new ------------------------------------------------------------------
def test_grades_new_warns_for_a_new_quiz(fake_canvas, run_cli, tmp_path):
    make_new_quiz(fake_canvas)
    code, out, err = run_cli(*COMMON, "--make-grade-files", "--assignment", "7001",
                             "--grade-file-dir", str(tmp_path))
    assert code == 0, err
    assert "DATE Scenario is a New Quiz: posting these files is refused" in out + err
    assert list(tmp_path.glob("*.txt"))                    # files are still written


def test_grades_new_is_quiet_for_other_assignments(fake_canvas, run_cli, tmp_path):
    code, out, err = run_cli(*COMMON, "--make-grade-files", "--assignment", "7001",
                             "--grade-file-dir", str(tmp_path))
    assert code == 0 and "New Quiz" not in out + err


# ---- never a saved choice --------------------------------------------------------
def test_no_setting_can_allow_new_quizzes():
    # Quiz settings that have nothing to do with posting are listed here by
    # name, so a new one has to be looked at before this test passes.
    unrelated = {"quiz_library"}            # where quiz drafts are kept
    names = set(Settings.__dataclass_fields__)
    assert {n for n in names if "quiz" in n.casefold()} <= unrelated
    # an old or hand-edited settings file can't sneak one in either: unknown
    # keys only land in .extra, which nothing reads for posting
    src = (Path(__file__).resolve().parents[1] / "painter" / "services" / "grading.py")
    text = src.read_text(encoding="utf-8")
    assert "painter.config" not in text and "load_settings" not in text
