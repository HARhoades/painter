"""Pushing a draft to Canvas: plan, execute, verify, and pushing again."""
import json

import pytest

from conftest import BASE
from fake_new_quizzes import FakeNewQuizzes
from painter.canvas.client import Canvas
from painter.quiz.document import new_quiz
from painter.quiz.items import new_item
from painter.quiz.sync import ADD, CANVAS_CHANGED, CANVAS_ONLY, CHANGE, CONFLICT, DELETE
from painter.services.quiz_sync import PushRequest, execute_push, plan_lines, plan_push
from painter.storage.quizbind import binding_file, load_binding
from painter.storage.quizlib import QuizLibrary, load_quiz, save_quiz


def card(slug, stem, title=""):
    it = new_item(slug)
    it["stem_html"], it["title"] = f"<p>{stem}</p>", title or stem
    if slug == "choice":
        for n, c in enumerate(it["body"]["choices"]):
            c["html"] = f"<p>{stem} {n}</p>"
    if slug == "true-false":
        it["body"]["answer"] = True
    return it


@pytest.fixture
def nq(fake_canvas):
    return FakeNewQuizzes(fake_canvas)


@pytest.fixture
def canvas(fake_canvas):
    return Canvas(BASE, "test-token")


@pytest.fixture
def draft(tmp_path):
    doc = new_quiz("Hamlet Act 3")
    doc["gradebook"]["assignment_group"] = "Quizzes"
    doc["items"] = [card("choice", "Who says it"), card("true-false", "Ophelia drowns"),
                    card("essay", "Discuss")]
    (tmp_path / "lib").mkdir()
    return QuizLibrary(tmp_path / "lib").create("Hamlet Act 3", doc)


def push(canvas, draft, **kw):
    plan = plan_push(canvas, PushRequest(draft, 100, **kw))
    assert not plan.errors, plan.errors
    return plan, execute_push(canvas, plan)


def test_first_push_makes_the_quiz_group_and_questions(canvas, nq, draft):
    plan = plan_push(canvas, PushRequest(draft, 100))
    assert plan.diff.quiz == ADD and [d.state for d in plan.diff.items] == [ADD] * 3
    assert plan.group_to_create == "Quizzes" and plan.total == 5
    assert "  + make gradebook group 'Quizzes'" in plan_lines(plan)
    result = execute_push(canvas, plan)
    assert result.ok, result.failed + result.unverified
    aid = str(result.assignment_id)
    assert nq.order(aid) == ["Who says it", "Ophelia drowns", "Discuss"]
    assert nq.quizzes[aid]["assignment_group_id"] == 32           # the new group
    assert nq.quizzes[aid]["points_possible"] == 3
    assert nq.assignment(aid)["published"] is False               # never published
    b = load_binding(draft, BASE, 100)
    assert b["assignment_id"] == int(aid) and len(b["items"]) == 3
    assert all(s["remote"] for s in b["items"].values())          # verified snapshot
    # pushing again: nothing to do
    again = plan_push(canvas, PushRequest(draft, 100))
    assert again.diff.same and again.total == 0, plan_lines(again)


def test_edits_moves_and_removals_push_as_patches(canvas, nq, draft):
    _, first = push(canvas, draft)
    aid = str(first.assignment_id)
    doc = load_quiz(draft)
    doc["items"][0]["stem_html"] = "<p>Who says it now</p>"
    doc["items"].insert(0, doc["items"].pop(2))                    # essay first
    removed = doc["items"].pop(2)                                  # true/false out
    doc["items"].append(card("numeric", "How many acts", "Acts"))
    doc["items"][-1]["body"]["answers"][0]["value"] = "5"
    save_quiz(draft, doc)
    plan = plan_push(canvas, PushRequest(draft, 100))
    states = {d.label: d.state for d in plan.diff.items}
    assert states["Q2 'Who says it'"] == CHANGE and states["Q3 'Acts'"] == ADD
    assert any(s == DELETE for s in states.values()) and plan.diff.moved
    writes = len(nq.writes)
    result = execute_push(canvas, plan)
    assert result.ok, result.failed + result.unverified
    assert nq.order(aid) == ["Discuss", "Who says it", "Acts"]
    assert ("POST", f"/api/quiz/v1/courses/100/quizzes/{aid}") not in nq.writes[writes:]
    assert removed["id"] not in load_binding(draft, BASE, 100)["items"]
    assert plan_push(canvas, PushRequest(draft, 100)).total == 0


def test_changes_made_in_canvas_are_not_overwritten(canvas, nq, draft):
    _, first = push(canvas, draft)
    aid = str(first.assignment_id)
    ess = next(i for i in nq.items[aid] if i["entry"]["title"] == "Discuss")
    ess["entry"]["item_body"] = "<p>Discuss, colleague's wording</p>"
    tf = next(i for i in nq.items[aid] if i["entry"]["title"] == "Ophelia drowns")
    tf["points_possible"] = 4
    nq.add_item(nq.items[aid], {"entry_type": "Stimulus", "entry": {"title": "Passage"},
                                "position": 1})
    doc = load_quiz(draft)
    doc["items"][1]["stem_html"] = "<p>Ophelia drowns, act 4</p>"   # the same question
    save_quiz(draft, doc)
    plan = plan_push(canvas, PushRequest(draft, 100))
    states = {d.label: d.state for d in plan.diff.items}
    assert states["Q3 'Discuss'"] == CANVAS_CHANGED
    assert states["Q2 'Ophelia drowns'"] == CONFLICT
    assert any(s == CANVAS_ONLY for s in states.values())
    assert plan.total == 0 and any("Left as they are" in n for n in plan.notes)
    plan = plan_push(canvas, PushRequest(draft, 100, overwrite_canvas_changes=True))
    result = execute_push(canvas, plan)
    assert result.ok
    assert tf["points_possible"] == 1                               # the draft won
    assert tf["entry"]["item_body"] == "<p>Ophelia drowns, act 4</p>"
    assert ess["entry"]["item_body"] == "<p>Discuss</p>"      # changed only in Canvas: too
    assert nq.order(aid)[-1] == "Passage"                           # Canvas-only goes last


def test_images_are_uploaded_once_and_linked(canvas, nq, draft, tmp_path):
    folder = draft
    (folder / "media").mkdir()
    (folder / "media" / "skull.png").write_bytes(b"\x89PNG skull")
    (folder / "media" / "castle.png").write_bytes(b"\x89PNG castle")
    doc = load_quiz(draft)
    doc["items"][0]["stem_html"] = '<p>Whose? <img src="media/skull.png" alt="A skull"></p>'
    spot = card("hot-spot", "Click the keep", "Keep")
    spot["body"].update(image_file="media/castle.png", shape="square",
                        points=[{"x": .1, "y": .1}, {"x": .5, "y": .5}])
    doc["items"].append(spot)
    save_quiz(draft, doc)
    plan, result = push(canvas, draft)
    assert plan.uploads == ["media/skull.png"] and plan.hot_uploads == ["media/castle.png"]
    assert result.ok, result.failed + result.unverified
    aid = str(result.assignment_id)
    stem = next(i for i in nq.items[aid] if i["entry"]["title"] == "Who says it")
    assert f'src="{BASE}/courses/100/files/701/preview"' in stem["entry"]["item_body"]
    assert nq.files[0]["folder"] == "Quiz images/Hamlet-Act-3"
    hot = next(i for i in nq.items[aid] if i["entry"]["title"] == "Keep")
    assert hot["entry"]["interaction_data"]["image_url"] == "https://files.test/up/hot.png"
    assert load_quiz(draft)["items"][0]["stem_html"].count("media/skull.png") == 1  # draft kept
    assert plan_push(canvas, PushRequest(draft, 100)).total == 0     # not uploaded again
    (folder / "media" / "skull.png").write_bytes(b"\x89PNG a better skull")
    again = plan_push(canvas, PushRequest(draft, 100))
    assert again.uploads == ["media/skull.png"]
    assert [d.state for d in again.diff.items if d.state != "unchanged"] == [CHANGE]


def test_a_published_quiz_is_published_again(canvas, nq, draft):
    _, first = push(canvas, draft)
    aid = str(first.assignment_id)
    nq.assignment(aid)["published"] = True
    nq.unpublish_on_update = True
    doc = load_quiz(draft)
    doc["settings"]["time_limit_minutes"] = 20
    save_quiz(draft, doc)
    plan, result = push(canvas, draft)
    assert plan.diff.quiz == CHANGE and "quiz_settings" in plan.diff.quiz_fields
    assert nq.assignment(aid)["published"] is True
    assert any("published it again" in n for n in result.notes)
    assert nq.quizzes[aid]["quiz_settings"]["session_time_limit_in_seconds"] == 1200


def test_attempts_hold_back_removals(canvas, nq, draft):
    _, first = push(canvas, draft)
    nq.assignment(str(first.assignment_id))["has_submitted_submissions"] = True
    doc = load_quiz(draft)
    doc["items"].pop()
    save_quiz(draft, doc)
    plan = plan_push(canvas, PushRequest(draft, 100))
    gone = next(d for d in plan.diff.items if d.state == DELETE)
    assert not gone.selected and any("already taken" in n for n in plan.notes)
    plan = plan_push(canvas, PushRequest(draft, 100, delete_with_attempts=True))
    assert next(d for d in plan.diff.items if d.state == DELETE).selected


def test_problems_block_and_a_deleted_quiz_is_made_again(canvas, nq, draft):
    _, first = push(canvas, draft)
    doc = load_quiz(draft)
    doc["items"][0]["stem_html"] = ""
    save_quiz(draft, doc)
    plan = plan_push(canvas, PushRequest(draft, 100))
    assert plan.errors and any("no text" in e for e in plan.errors)
    with pytest.raises(Exception):
        execute_push(canvas, plan)
    doc["items"][0]["stem_html"] = "<p>Back</p>"
    save_quiz(draft, doc)
    del nq.quizzes[str(first.assignment_id)]
    plan = plan_push(canvas, PushRequest(draft, 100))
    assert plan.diff.quiz == ADD and any("gone from Canvas" in n for n in plan.notes)


def test_cli_diff_and_push(run_cli, nq, draft):
    code, out, err = run_cli("quiz", "diff", str(draft), "--base-url", BASE, "--course", "100")
    assert code == 1 and "+ make the quiz" in out
    code, out, err = run_cli("quiz", "push", str(draft), "--base-url", BASE, "--course", "100",
                             "--dry-run")
    assert code == 0 and "Dry run" in out and not nq.quizzes
    code, out, err = run_cli("quiz", "push", str(draft), "--base-url", BASE, "--course", "100")
    assert code == 2 and "--yes" in err
    code, out, err = run_cli("quiz", "push", str(draft), "--base-url", BASE, "--course", "100",
                             "--yes")
    assert code == 0 and "0 failed, 0 not verified" in out, out + err
    assert binding_file(draft, BASE, 100).exists()
    assert json.loads(binding_file(draft, BASE, 100).read_text())["assignment_id"]
    code, out, err = run_cli("quiz", "diff", str(draft), "--base-url", BASE, "--course", "100")
    assert code == 0 and "Canvas matches" in out


def test_canvas_rewrites_are_reported_and_failures_dont_stop_the_rest(canvas, nq, draft):
    def tidy(item):
        if item["entry"].get("title") == "Discuss":
            body = item["entry"]["item_body"]
            item["entry"]["item_body"] = body.replace("<p>", '<p dir="ltr">')
    nq.rewrite = tidy
    nq.fail_titles = {"Ophelia drowns"}
    plan, result = push(canvas, draft)
    assert len(result.failed) == 1 and "Ophelia drowns" in result.failed[0]
    assert any("entry.item_body" in u for u in result.unverified)
    assert not result.ok
    b = load_binding(draft, BASE, 100)
    assert len(b["items"]) == 2                     # the others were made and recorded
    nq.fail_titles = set()
    again = plan_push(canvas, PushRequest(draft, 100))
    assert [d.state for d in again.diff.items if d.state != "unchanged"] == [ADD]
    result = execute_push(canvas, again)
    assert result.ok and nq.order(str(result.assignment_id)) == \
        ["Who says it", "Ophelia drowns", "Discuss"]
    # the rewritten essay is Canvas's version now, not a change on either side
    assert plan_push(canvas, PushRequest(draft, 100)).total == 0


def test_an_add_canvas_made_despite_an_error_is_recorded_not_repeated(canvas, nq, draft):
    nq.fail_titles, nq.fail_after_making = {"Discuss"}, True
    plan, result = push(canvas, draft)
    assert result.ok and any("had made it" in d for d in result.done)
    aid = str(result.assignment_id)
    assert nq.order(aid).count("Discuss") == 1
    nq.fail_titles = set()
    assert plan_push(canvas, PushRequest(draft, 100)).total == 0
