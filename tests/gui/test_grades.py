"""Grades: pick, review, confirm, result, post again (phase 5, steps 12-13)."""
import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from conftest import connect_window  # noqa: E402
from golden.scenarios import GRADES  # noqa: E402


@pytest.fixture
def pick(window, qtbot, tmp_path):
    connect_window(window, qtbot)
    window.views["home"].list.setCurrentRow(0)
    window.go("grades_pick")
    return window.views["grades_pick"]


def gfile(tmp_path, text=GRADES, name="A2-DATE_Grading-27-1.txt"):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def check(window, pick, qtbot):
    pick.check()                                   # Files -> Preview and edit
    preview = window.views["grades_preview"]
    assert window.current is preview
    with qtbot.waitSignal(window.runner.finished, timeout=5000):
        preview.check()                            # Preview -> Review (reads Canvas)
    return window.views["grades_review"]


def settled(result, qtbot):
    """Wait for the post (or re-check) the result screen shows to stop."""
    qtbot.waitUntil(lambda: result.job is not None and not result.job.runner.running,
                    timeout=5000)


def test_unreadable_file_blocks_checking(pick, tmp_path):
    good = gfile(tmp_path)
    bad = gfile(tmp_path, GRADES.replace("grade=8.5", "grade=8.5\ngrade=9"), "A3.txt")
    pick.add([str(good), str(bad)])
    assert pick.count.text() == "2 files"
    pick.check()
    assert "Remove or fix A3.txt first" in pick.banner.text.text()
    pick.remove(bad)
    assert pick.missing() == ""


def test_review_shows_a_card_per_file_and_warnings(window, pick, qtbot, tmp_path):
    pick.add([str(gfile(tmp_path))])
    review = check(window, pick, qtbot)
    assert window.current is review and review.cards.count() == 1
    assert review.post_btn.text() == "Post 2 updates…" and review.post_btn.isVisibleTo(review)
    card = review.cards.itemAt(0).widget()
    texts = [w.text() for row in card.rows for w in row]
    assert "Already on Canvas, not re-sent" in texts           # Rick's comment is there already
    assert any("EXCUSED" in t for t in texts)


def test_errors_block_posting(window, pick, qtbot, tmp_path):
    pick.add([str(gfile(tmp_path, GRADES.replace("id=502", "id=999")))])
    review = check(window, pick, qtbot)
    assert "error" in review.errors.title.text() and not review.post_btn.isVisibleTo(review)
    review.post()
    assert window.current is review


def test_confirm_post_verify(window, pick, qtbot, tmp_path, courses):
    pick.add([str(gfile(tmp_path))])
    review = check(window, pick, qtbot)
    seen = []
    review.confirm = lambda parent, plans: seen.append(plans.total) or True
    result = window.views["grades_result"]
    review.post()
    settled(result, qtbot)
    assert seen == [2] and window.current is result
    assert result.h1.text() == "2 of 2 updates are on Canvas"
    assert result.banner.title.text() == "Every update is on Canvas"
    assert list(tmp_path.glob("grade_post_log_*.csv"))
    assert courses.posted_forms


def test_cancelled_confirm_posts_nothing(window, pick, qtbot, tmp_path, courses):
    pick.add([str(gfile(tmp_path))])
    review = check(window, pick, qtbot)
    review.confirm = lambda parent, plans: False
    review.post()
    assert window.current is review and not courses.posted_forms


def test_post_again_only_the_failed_row(window, pick, qtbot, tmp_path, courses):
    real, dropped = courses._apply_grades, []

    def lose_ana_comment(aid, form):
        if not dropped:
            dropped.append(form.pop("grade_data[503][text_comment]", None))
        real(aid, form)
    courses._apply_grades = lose_ana_comment
    pick.add([str(gfile(tmp_path))])
    review = check(window, pick, qtbot)
    review.confirm = lambda parent, plans: True
    result = window.views["grades_result"]
    review.post()
    settled(result, qtbot)
    assert result.h1.text() == "1 of 2 updates are on Canvas"
    assert "1 update failed" in result.banner.title.text()
    asked = []
    result.confirm = lambda parent, plans: asked.append([i.user_id for p in plans.plans
                                                         for i in p.to_send]) or True
    first = result.job
    result.post_again(None)                                          # re-plan, confirm, post
    qtbot.waitUntil(lambda: result.job is not first and result._phase is None, timeout=5000)
    assert asked == [[503]]
    assert result.h1.text() == "1 of 1 update is on Canvas"
    assert len(courses.posted_forms) == 2


# ---- New Quizzes: refused unless the box is ticked (plan, section 5.4) ----
def make_new_quiz(fake):
    a = next(a for a in fake.assignments if a["id"] == 7001)
    a["is_quiz_lti_assignment"] = True
    a["submission_types"] = ["external_tool"]


def test_new_quiz_is_refused_with_an_unticked_box(window, pick, qtbot, tmp_path, courses):
    make_new_quiz(courses)
    pick.add([str(gfile(tmp_path))])
    review = check(window, pick, qtbot)
    assert "error" in review.errors.title.text()
    assert "is a New Quiz" in review.errors.text.text()
    assert review.new_quiz.isVisibleTo(review)
    assert not review.new_quiz_box.isChecked()
    assert not review.post_btn.isVisibleTo(review)
    card = review.cards.itemAt(0).widget()
    assert any(getattr(w, "title", None) is not None and w.title.text() == "New Quiz"
               for w in card.findChildren(type(review.errors)))
    review.post()
    assert window.current is review and not courses.posted_forms


def test_box_is_hidden_for_other_assignments(window, pick, qtbot, tmp_path):
    pick.add([str(gfile(tmp_path))])
    review = check(window, pick, qtbot)
    assert not review.new_quiz.isVisibleTo(review)


def test_ticking_the_box_checks_again_and_allows_posting(window, pick, qtbot, tmp_path,
                                                         courses):
    make_new_quiz(courses)
    pick.add([str(gfile(tmp_path))])
    review = check(window, pick, qtbot)
    with qtbot.waitSignal(window.runner.finished, timeout=5000):
        review.new_quiz_box.setChecked(True)        # a user's click: toggled fires
    qtbot.waitUntil(lambda: not review._checking, timeout=5000)
    assert review.plans.allow_new_quiz and not review.plans.errors
    assert review.new_quiz_box.isChecked() and review.post_btn.isVisibleTo(review)

    seen = []
    review.confirm = lambda parent, plans: seen.append(plans.allow_new_quiz) or True
    with qtbot.waitSignal(window.grade_jobs.done, timeout=5000):   # posts run beside the window
        review.post()
    assert seen == [True] and courses.posted_forms
    (log,) = tmp_path.glob("grade_post_log_*.csv")
    assert "new_quiz_override" in log.read_text(encoding="utf-8-sig")
    assert ",yes," in log.read_text(encoding="utf-8-sig")


def test_unticking_checks_again_and_refuses(window, pick, qtbot, tmp_path, courses):
    make_new_quiz(courses)
    pick.add([str(gfile(tmp_path))])
    review = check(window, pick, qtbot)
    with qtbot.waitSignal(window.runner.finished, timeout=5000):
        review.new_quiz_box.setChecked(True)
    qtbot.waitUntil(lambda: not review._checking, timeout=5000)
    with qtbot.waitSignal(window.runner.finished, timeout=5000):
        review.new_quiz_box.setChecked(False)
    qtbot.waitUntil(lambda: not review._checking, timeout=5000)
    assert not review.plans.allow_new_quiz and review.plans.errors
    assert not review.post_btn.isVisibleTo(review)


def test_box_starts_unticked_every_time(window, pick, qtbot, tmp_path, courses):
    make_new_quiz(courses)
    pick.add([str(gfile(tmp_path))])
    review = check(window, pick, qtbot)
    with qtbot.waitSignal(window.runner.finished, timeout=5000):
        review.new_quiz_box.setChecked(True)
    qtbot.waitUntil(lambda: not review._checking, timeout=5000)
    window.go("grades_preview")                      # Back, then check again
    preview = window.views["grades_preview"]
    with qtbot.waitSignal(window.runner.finished, timeout=5000):
        preview.check()
    assert window.current is review
    assert not review.new_quiz_box.isChecked() and review.plans.errors
    assert "quiz" not in "".join(window.session.settings.extra).casefold()


def test_confirm_repeats_the_warning(window, pick, qtbot, tmp_path, courses):
    from painter.gui.views.grades_review import ConfirmDialog
    from painter.gui.widgets import label
    make_new_quiz(courses)
    pick.add([str(gfile(tmp_path))])
    review = check(window, pick, qtbot)
    with qtbot.waitSignal(window.runner.finished, timeout=5000):
        review.new_quiz_box.setChecked(True)
    qtbot.waitUntil(lambda: not review._checking, timeout=5000)
    dlg = ConfirmDialog(review, review.plans)
    texts = " ".join(w.text() for w in dlg.findChildren(type(label(""))))
    assert "New Quiz: DATE Scenario" in texts
