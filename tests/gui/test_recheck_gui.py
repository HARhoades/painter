"""Check again on the result screen, and what an earlier run left unconfirmed."""
import json

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

import requests  # noqa: E402

from conftest import connect_window  # noqa: E402
from test_grade_jobs import review_of  # noqa: E402


def drop(*a, **k):
    raise requests.ConnectionError("dropped")


@pytest.fixture
def cut_off(window, qtbot, tmp_path, monkeypatch):
    connect_window(window, qtbot)
    window.views["home"].list.setCurrentRow(0)
    review = review_of(window, qtbot, tmp_path)
    with monkeypatch.context() as m:
        m.setattr("painter.canvas.client.Canvas.submissions_with_comments", drop)
        review.post()
        result = window.views["grades_result"]
        qtbot.waitUntil(lambda: not result.job.pending, timeout=5000)
    return result


def notes(window):
    return list(window.session.pending_dir.glob("*.json"))


def test_check_again_reads_and_settles(window, cut_off, qtbot, courses):
    assert "couldn't be checked" in cut_off.banner.title.text() and notes(window)
    sent = len(courses.posted_forms)
    cut_off.check_btn.click()
    qtbot.waitUntil(lambda: not cut_off.job.pending, timeout=5000)
    assert cut_off.h1.text() == "2 of 2 updates are on Canvas"
    assert len(courses.posted_forms) == sent and not notes(window)


def test_check_again_without_canvas_keeps_the_result(window, cut_off, qtbot, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr("painter.canvas.client.Canvas.assignment", drop)
        cut_off.check_btn.click()
        qtbot.waitUntil(lambda: not cut_off.job.pending, timeout=5000)
    assert "can't be reached" in cut_off.banner.title.text()
    assert cut_off.result.failed == 2 and notes(window)


def test_the_next_start_offers_to_check_it(window, cut_off, qtbot, courses):
    window.grade_jobs.jobs.clear()                        # as after a restart
    window._say_unfinished()
    window.go("home")
    assert window.notice.title.text() == "Posting grades for DATE Scenario wasn't confirmed"
    dict(window.messages.current.actions)["Check now"]()
    assert window.current is cut_off
    qtbot.waitUntil(lambda: not cut_off.job.pending, timeout=5000)
    assert cut_off.h1.text() == "2 of 2 updates are on Canvas" and not notes(window)


def test_a_clean_post_leaves_no_note(window, qtbot, tmp_path):
    connect_window(window, qtbot)
    window.views["home"].list.setCurrentRow(0)
    review_of(window, qtbot, tmp_path).post()
    result = window.views["grades_result"]
    qtbot.waitUntil(lambda: not result.job.pending, timeout=5000)
    assert not notes(window)


def test_an_interrupted_push_is_offered_after_connecting(window, qtbot, tmp_path, courses):
    from fake_new_quizzes import FakeNewQuizzes
    from painter.quiz.document import new_quiz
    from painter.storage.quizbind import binding_file, new_binding, save_binding
    from painter.storage.quizlib import QuizLibrary
    FakeNewQuizzes(courses)
    (tmp_path / "lib").mkdir()
    folder = QuizLibrary(tmp_path / "lib").create("Act 1", new_quiz("Act 1"))
    window.session.settings.quiz_library = str(tmp_path / "lib")
    b = new_binding("https://canvas.test", 100)
    save_binding(folder, {**b, "creating_quiz": True}, "https://canvas.test")
    assert json.loads(binding_file(folder, "https://canvas.test", 100).read_text())
    connect_window(window, qtbot)
    assert window.notice.title.text() == "Pushing Act 1 didn't finish"
    with qtbot.waitSignal(window.runner.finished, timeout=5000):
        dict(window.messages.current.actions)["Compare with Canvas"]()
    view = window.views["quiz_push"]
    assert window.current is view and view.path == folder and window.session.course.id == 100
