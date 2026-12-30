"""Pushing a draft from the window: plan, ticks, push, result."""
import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtWidgets import QLabel, QRadioButton  # noqa: E402

from conftest import connect_window  # noqa: E402
from fake_new_quizzes import FakeNewQuizzes  # noqa: E402
from painter.quiz.document import new_quiz  # noqa: E402
from painter.quiz.items import new_item  # noqa: E402
from painter.storage.quizlib import QuizLibrary, load_quiz, save_quiz  # noqa: E402


def essay(stem):
    it = new_item("essay")
    it["stem_html"], it["title"] = f"<p>{stem}</p>", stem
    return it


@pytest.fixture
def setup(window, courses, qtbot, tmp_path):
    nq = FakeNewQuizzes(courses)
    connect_window(window, qtbot)
    window.views["home"].list.setCurrentRow(0)
    (tmp_path / "lib").mkdir()
    doc = new_quiz("Act 1")
    doc["items"] = [essay("First"), essay("Second")]
    folder = QuizLibrary(tmp_path / "lib").create("Act 1", doc)
    window.session.settings.quiz_library = str(tmp_path / "lib")
    window.go("quiz_editor", path=folder)
    editor = window.views["quiz_editor"]
    editor.ask = type("A", (), {"unsaved": staticmethod(lambda parent, title: "discard")})
    view = window.views["quiz_push"]
    view.confirm = lambda parent, plan: True
    return window, nq, editor, view, folder


def pick(view, name, answer):
    return next(b for b in view.findChildren(QRadioButton)
                if name in b.accessibleName() and b.property("answer") == answer
                and b.window() is view.window() and not b.isHidden())


def checked(window, qtbot, start):
    with qtbot.waitSignal(window.runner.finished, timeout=5000):
        start()


def test_push_from_the_editor_then_nothing_to_do(setup, qtbot):
    window, nq, editor, view, folder = setup
    checked(window, qtbot, editor.push)
    assert window.current is view and view.plan is not None
    assert "3 change(s)" in view.summary.text() and view.push_btn.isEnabled()
    checked(window, qtbot, view.push)
    assert view.banner.title.text() == "Pushed and checked"
    aid = next(iter(nq.quizzes))
    assert nq.order(aid) == ["First", "Second"]
    checked(window, qtbot, view.check)
    assert "Nothing to push" in view.summary.text() and not view.push_btn.isEnabled()


def test_a_question_changed_in_canvas_is_replaced_only_when_ticked(setup, qtbot):
    window, nq, editor, view, folder = setup
    checked(window, qtbot, editor.push)
    checked(window, qtbot, view.push)
    aid = next(iter(nq.quizzes))
    first = next(i for i in nq.items[aid] if i["entry"]["title"] == "First")
    first["entry"]["item_body"] = "<p>First, edited in Canvas</p>"
    checked(window, qtbot, view.check)
    assert "Nothing chosen" in view.summary.text()
    box = pick(view, "First", "send")
    assert not box.isChecked() and pick(view, "First", "leave").isChecked()
    section = box.parentWidget().parentWidget()
    assert section.property("kind") == "canvas"
    texts = [w.text() for w in section.findChildren(QLabel)]
    assert "<b>Changed in Canvas only</b> · 1 item" in texts
    assert "the question text: “First” became “First, edited in Canvas”" in texts, texts
    assert "Since the last push, 1 question changed in Canvas only." in view.notes.text.text()
    box.setChecked(True)
    assert "1 change(s)" in view.summary.text()
    checked(window, qtbot, view.push)
    assert first["entry"]["item_body"] == "<p>First</p>"


def test_problems_in_the_draft_block_the_push(setup, qtbot):
    window, nq, editor, view, folder = setup
    doc = load_quiz(folder)
    doc["items"][0]["stem_html"] = ""
    save_quiz(folder, doc)
    view.path = folder
    checked(window, qtbot, view.check)
    assert view.banner.title.text() == "Fix the draft first"
    assert not view.push_btn.isEnabled()


def test_a_push_that_fails_can_be_checked_again(setup, qtbot, monkeypatch):
    import requests
    window, nq, editor, view, folder = setup
    checked(window, qtbot, editor.push)

    def no(*a, **k):
        raise requests.ConnectionError("dropped")
    with monkeypatch.context() as m:
        m.setattr("painter.canvas.client.Canvas.create_new_quiz", no)
        with qtbot.waitSignal(window.runner.failed, timeout=5000):
            view.push()
    assert view.again_btn.isEnabled() and "can't be reached" in view.banner.title.text()
    assert "Check again shows what's left" in view.banner.text.text()


def test_stopping_the_check_leaves_the_screen_usable(setup, qtbot, monkeypatch):
    from painter.errors import Cancelled
    window, nq, editor, view, folder = setup

    def stopped(*a, **k):
        raise Cancelled("stopped")
    monkeypatch.setattr("painter.gui.views.quiz_push.plan_push", stopped)
    with qtbot.waitSignal(window.runner.cancelled, timeout=5000):
        editor.push()
    assert view.banner.title.text() == "Stopped" and view._busy is None
    assert view.again_btn.isEnabled()


# ---- while a push is running --------------------------------------------------------
@pytest.fixture
def pushing(setup, qtbot, monkeypatch):
    """A push held open until .gate is set."""
    import threading

    from PySide6.QtWidgets import QMessageBox

    from painter.services.quiz_sync import execute_push
    window, nq, editor, view, folder = setup
    checked(window, qtbot, editor.push)
    gate = threading.Event()

    def held(canvas, plan):
        gate.wait(10)
        return execute_push(canvas, plan)
    monkeypatch.setattr("painter.gui.views.quiz_push.execute_push", held)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.No)
    view.push()
    yield gate
    gate.set()
    window.runner.wait(10)


def test_the_draft_being_pushed_cant_be_opened_or_deleted(setup, pushing, qtbot):
    window, nq, editor, view, folder = setup
    window.go("quizzes_library")
    lib = window.current
    lib.ask = type("A", (), {"delete_first": staticmethod(lambda *a: pytest.fail("asked"))})
    lib.delete(lib.rows[0][1])
    assert "being pushed" in lib.banner.title.text() and folder.exists()
    lib.open(folder)
    assert window.current is lib
    with qtbot.waitSignal(window.runner.finished, timeout=5000):
        pushing.set()
    assert window.notice.title.text() == "Pushed Act 1"          # said where the user is
    lib.open(folder)
    assert window.current is editor


@pytest.mark.parametrize("goes_well", [True, False])
def test_closing_during_a_push_waits_and_says_what_is_running(setup, pushing, qtbot, monkeypatch,
                                                              goes_well):
    from PySide6.QtWidgets import QMessageBox
    window, nq, editor, view, folder = setup
    asked = []
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *a, **k: asked.append(a[2]) or QMessageBox.Yes)
    window.show()
    assert window.close() is False and "A quiz is being pushed" in asked[0]
    if not goes_well:
        nq.fail_titles = {"Second"}
    with qtbot.waitSignal(window.runner.finished, timeout=5000):
        pushing.set()
    if goes_well:
        qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)
    else:
        qtbot.wait(50)
        assert window.isVisible() and "problems" in view.banner.title.text()


# ---- taking Canvas's version ----------------------------------------------------------
@pytest.fixture
def edited(setup, qtbot):
    """Pushed, then the first question edited in Canvas."""
    window, nq, editor, view, folder = setup
    checked(window, qtbot, editor.push)
    checked(window, qtbot, view.push)
    first = next(i for i in nq.items[next(iter(nq.quizzes))] if i["entry"]["title"] == "First")
    first["entry"]["item_body"] = "<p>First, edited in Canvas</p>"
    window.go("quiz_editor", path=folder)
    return first


def test_canvas_version_comes_into_the_draft_and_can_be_undone(setup, edited, qtbot):
    window, nq, editor, view, folder = setup
    writes = len(nq.writes)
    checked(window, qtbot, editor.compare)
    assert view.h1.text().startswith("Compare with") and not view.take_btn.isVisibleTo(view)
    pick(view, "First", "take").setChecked(True)
    assert "from Canvas to bring into your draft" in view.summary.text()
    assert view.take_btn.text() == "Update my draft (1)" and not view.push_btn.isEnabled()
    checked(window, qtbot, view.take)
    assert load_quiz(folder)["items"][0]["stem_html"] == "<p>First, edited in Canvas</p>"
    assert "Your draft was updated" in view.banner.title.text()
    assert "Nothing to push" in view.summary.text() and len(nq.writes) == writes
    window.go("quiz_editor", path=folder)
    assert editor.doc["items"][0]["stem_html"] == "<p>First, edited in Canvas</p>"
    window.go("quiz_push")
    qtbot.waitUntil(lambda: not window.runner.running)
    checked(window, qtbot, view.undo_take)
    assert load_quiz(folder)["items"][0]["stem_html"] == "<p>First</p>"
    assert pick(view, "First", "leave").isChecked()


def test_a_draft_edited_since_is_not_put_back(setup, edited, qtbot):
    window, nq, editor, view, folder = setup
    checked(window, qtbot, editor.compare)
    pick(view, "First", "take").setChecked(True)
    checked(window, qtbot, view.take)
    doc = load_quiz(folder)
    doc["title"] = "Act One"
    save_quiz(folder, doc)
    view.undo_take()
    assert "edited since" in view.banner.text.text()
    assert load_quiz(folder)["title"] == "Act One"
