"""Grade posts confirm in the background: the window stays free, the
verification screen shows where Canvas is, a banner reports the outcome, and
the same assignment can't be posted again until Canvas has confirmed."""
import threading

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtWidgets import QLabel, QMessageBox  # noqa: E402

from conftest import connect_window, make_response  # noqa: E402
from golden.scenarios import GRADES  # noqa: E402


@pytest.fixture(autouse=True)
def keep_open(monkeypatch):
    """The test window is closed before fixtures end: don't wait on a dialog."""
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.No)


@pytest.fixture
def slow_job(courses):
    """Canvas answers update_grades with a queued job that stays queued until
    the returned event is set (as a busy Canvas does for minutes)."""
    gate = threading.Event()
    real = courses.handle

    def handle(session, method, url, **kw):
        if url.endswith("/submissions/update_grades"):
            real(session, method, url, **kw)                # applies the grades
            return make_response(url, 200, {"id": 1, "workflow_state": "queued",
                                            "completion": 0, "url": url.split("/api/")[0]
                                            + "/api/v1/progress/1"})
        if url.endswith("/progress/1") and not gate.is_set():
            gate.wait(0.05)
            return make_response(url, 200, {"id": 1, "workflow_state": "running",
                                            "completion": 40})
        return real(session, method, url, **kw)
    courses.handle = handle
    yield gate
    gate.set()


def review_of(window, qtbot, tmp_path, name="A2-DATE_Grading-27-1.txt"):
    p = tmp_path / name
    p.write_text(GRADES, encoding="utf-8")
    pick = window.views["grades_pick"]
    window.go("grades_pick")
    pick.files.clear()
    pick.add([str(p)])
    pick.check()
    with qtbot.waitSignal(window.runner.finished, timeout=5000):
        window.views["grades_preview"].check()
    review = window.views["grades_review"]
    review.confirm = lambda parent, plans: True
    return review


@pytest.fixture
def posting(window, qtbot, tmp_path, slow_job):
    connect_window(window, qtbot)
    window.views["home"].list.setCurrentRow(0)
    review_of(window, qtbot, tmp_path).post()
    result = window.views["grades_result"]
    qtbot.waitUntil(lambda: result.job.phase == "confirming", timeout=5000)
    yield result
    slow_job.set()                       # let it finish before the window closes
    window.grade_jobs.wait_all(5)


def test_verification_screen_shows_canvas_is_confirming(window, posting, qtbot):
    assert window.current is posting
    assert posting.h1.text() == "Waiting for Canvas to confirm"
    assert posting.status.isVisibleTo(posting)
    qtbot.waitUntil(lambda: "Canvas says: running, 40%" in posting.status.text(), timeout=3000)
    assert "You can leave this page" in posting.banner.title.text()


def test_window_is_free_while_canvas_confirms(window, posting, qtbot):
    assert not window.runner.running                 # downloads and checks can start
    assert all(b.isEnabled() for b in window.nav.values())
    assert window.course_btn.isEnabled() and window.settings_btn.isEnabled()
    window.go("home")
    assert window.current is window.views["home"]
    assert window.notice_wrap.isVisibleTo(window)
    assert window.notice.title.text().startswith("Posting grades for")


def test_banner_reports_the_outcome_and_closes(window, posting, qtbot, slow_job):
    window.go("home")
    slow_job.set()
    qtbot.waitUntil(lambda: not posting.job.pending, timeout=5000)
    assert window.notice.title.text().startswith("Canvas confirmed the grades for")
    assert "2 of 2 updates on Canvas" in window.notice.text.text()
    window.close_notice()
    assert not window.notice_wrap.isVisibleTo(window) and posting.job.seen
    window.show_grade_job(posting.job)
    assert window.current is posting
    assert posting.h1.text() == "2 of 2 updates are on Canvas"


def test_no_banner_when_the_result_is_on_screen(window, posting, qtbot, slow_job):
    slow_job.set()
    qtbot.waitUntil(lambda: not posting.job.pending, timeout=5000)
    assert not window.notice_wrap.isVisibleTo(window)
    assert posting.h1.text() == "2 of 2 updates are on Canvas"


def test_same_assignment_waits_for_confirmation(window, posting, qtbot, tmp_path, courses,
                                                slow_job):
    review = review_of(window, qtbot, tmp_path, "again.txt")
    assert not review.post_btn.isVisibleTo(review)
    assert "still confirming" in review.blocked.text()
    review.post()
    assert window.current is review and len(courses.posted_forms) == 1
    slow_job.set()
    qtbot.waitUntil(lambda: not posting.job.pending, timeout=5000)
    assert "check again" in review.blocked.text()     # checked against old values
    review.post()
    assert len(courses.posted_forms) == 1


def test_closing_waits_for_canvas_then_closes(window, posting, qtbot, monkeypatch, slow_job):
    asked = []
    monkeypatch.setattr(QMessageBox, "question",
                        lambda *a, **k: asked.append(a[2]) or QMessageBox.Yes)
    window.show()
    assert window.close() is False                   # not yet
    assert "hasn't confirmed them yet" in asked[0]
    slow_job.set()
    qtbot.waitUntil(lambda: not window.isVisible(), timeout=5000)


def test_course_rows_do_not_overlap(window, qtbot):
    connect_window(window, qtbot)
    window.show()
    home = window.views["home"]
    window.go("home")
    qtbot.wait(50)
    row = home.list.itemWidget(home.list.item(0))
    labels = [w for w in row.findChildren(QLabel) if w.text()]
    name = next(w for w in labels if w.text().startswith("<b>"))
    code = next(w for w in labels if "section" in w.text())
    assert name.height() >= name.sizeHint().height()
    assert code.height() >= code.sizeHint().height()
    assert name.geometry().bottom() < code.geometry().top()
