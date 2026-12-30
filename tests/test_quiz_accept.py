"""Taking changes made in Canvas into the draft: afterwards nothing differs, what only
the draft has is kept, and it can be undone."""
import pytest

from conftest import BASE
from painter.errors import InvalidInput
from painter.quiz.items import new_item
from painter.quiz.sync import CANVAS_CHANGED, CANVAS_ONLY, CONFLICT, DELETED_IN_CANVAS
from painter.services.quiz_accept import accept_changes, undo
from painter.services.quiz_sync import (
    PushRequest, answer, choose, execute_push, plan_lines, plan_push, plan_sections,
)
from painter.storage.quizbind import binding_file
from painter.storage.quizlib import load_quiz, save_quiz
from test_quiz_push import canvas, card, draft, nq, push  # noqa: F401


def compare(canvas, draft):
    return plan_push(canvas, PushRequest(draft, 100))


def take(plan, *labels):
    """Choose Canvas's side for the entries whose label contains one of these."""
    hit = 0
    for sec in plan_sections(plan):
        for e in sec.entries:
            if any(x in e.label for x in labels):
                assert e.accept, e.label
                choose(plan, e, "take")
                assert answer(plan, e) == "take"
                hit += 1
    assert hit == len(labels)
    return accept_changes(plan)


@pytest.fixture
def pushed(canvas, nq, draft):  # noqa: F811
    _, res = push(canvas, draft)
    return str(res.assignment_id)


def item(nq, aid, title):
    return next(i for i in nq.items[aid] if i["entry"].get("title") == title)


def test_a_question_changed_in_canvas(canvas, nq, draft, pushed):  # noqa: F811
    doc = load_quiz(draft)
    doc["items"][2]["category"], doc["items"][2]["from_bank"] = "Themes", {"bank": "b", "id": "x"}
    save_quiz(draft, doc)
    ess = item(nq, pushed, "Discuss")
    ess["entry"]["item_body"], ess["points_possible"] = "<p>Discuss, in 200 words</p>", 5
    plan = compare(canvas, draft)
    writes = len(nq.writes)
    done = take(plan, "Discuss")
    assert done.done == ["Q3 'Discuss' is now as in Canvas"] and len(nq.writes) == writes
    got = load_quiz(draft)["items"][2]
    assert (got["stem_html"], got["points"], got["id"]) == (
        "<p>Discuss, in 200 words</p>", 5, doc["items"][2]["id"])
    assert got["category"] == "Themes" and got["from_bank"] == {"bank": "b", "id": "x"}
    assert all(d.state == "unchanged" for d in compare(canvas, draft).diff.items)


def test_a_conflict_takes_canvas_and_drops_the_drafts_edit(canvas, nq, draft, pushed):  # noqa: F811
    doc = load_quiz(draft)
    doc["items"][1]["stem_html"] = "<p>mine</p>"
    save_quiz(draft, doc)
    item(nq, pushed, "Ophelia drowns")["entry"]["item_body"] = "<p>theirs</p>"
    plan = compare(canvas, draft)
    assert CONFLICT in [d.state for d in plan.diff.items]
    take(plan, "Ophelia")
    assert load_quiz(draft)["items"][1]["stem_html"] == "<p>theirs</p>"
    assert compare(canvas, draft).diff.same


def test_settings_with_the_group_and_what_canvas_cant_hold(canvas, nq, draft, pushed):  # noqa: F811
    doc = load_quiz(draft)
    doc["settings"]["set_in_canvas"]["detect_multiple_sessions"] = True
    save_quiz(draft, doc)
    q = nq.quizzes[pushed]
    q.update(title="Hamlet, Act III", due_at="2026-12-09T05:00:00Z", assignment_group_id=31)
    q["quiz_settings"].update(has_time_limit=True, session_time_limit_in_seconds=1800)
    plan = compare(canvas, draft)
    assert plan.diff.quiz == CANVAS_CHANGED
    take(plan, "Quiz settings")
    got = load_quiz(draft)
    assert got["title"] == "Hamlet, Act III" and got["dates"]["due_at"] == "2026-12-09T05:00:00Z"
    assert got["gradebook"]["assignment_group"] == "Assignments"
    assert got["settings"]["time_limit_minutes"] == 30
    assert got["settings"]["set_in_canvas"]["detect_multiple_sessions"] is True
    again = compare(canvas, draft)
    assert again.diff.same and again.total == 0, plan_lines(again)


def test_added_deleted_and_reordered_in_canvas(canvas, nq, draft, pushed):  # noqa: F811
    from painter.quiz.items import item_to_canvas
    items = nq.items[pushed]
    items.remove(item(nq, pushed, "Ophelia drowns"))
    nq.renumber(items)
    nq.add_item(items, {**item_to_canvas(card("essay", "From Canvas")), "position": 2})
    plan = compare(canvas, draft)
    states = [d.state for d in plan.diff.items]
    assert DELETED_IN_CANVAS in states and CANVAS_ONLY in states and plan.total == 0
    take(plan, "Ophelia", "From Canvas")
    assert [i["title"] for i in load_quiz(draft)["items"]] == ["Who says it", "From Canvas",
                                                               "Discuss"]
    assert compare(canvas, draft).total == 0

    nq.move(items, item(nq, pushed, "Discuss"), 1)
    plan = compare(canvas, draft)
    assert plan.diff.moved_in_canvas and plan.total == 0        # not put back unasked
    take(plan, "The questions' order")
    assert [i["title"] for i in load_quiz(draft)["items"]] == ["Discuss", "Who says it",
                                                               "From Canvas"]
    assert compare(canvas, draft).diff.same


def test_an_order_changed_in_canvas_survives_another_change(canvas, nq, draft, pushed):  # noqa: F811
    nq.move(nq.items[pushed], item(nq, pushed, "Discuss"), 1)
    doc = load_quiz(draft)
    doc["items"][0]["stem_html"] = "<p>Who says it now</p>"
    save_quiz(draft, doc)
    plan = compare(canvas, draft)
    assert plan.total == 1 and execute_push(canvas, plan).ok
    assert nq.order(pushed)[0] == "Discuss"
    plan = compare(canvas, draft)
    entry = next(e for s in plan_sections(plan) for e in s.entries if e.what == "order")
    choose(plan, entry, "send")
    assert plan.total == 1 and execute_push(canvas, plan).ok
    assert nq.order(pushed) == ["Who says it", "Ophelia drowns", "Discuss"]


def test_images_stay_the_drafts_own_files(canvas, nq, draft):  # noqa: F811
    (draft / "media").mkdir()
    (draft / "media" / "skull.png").write_bytes(b"skull")
    (draft / "media" / "castle.png").write_bytes(b"castle")
    doc = load_quiz(draft)
    doc["items"][0]["stem_html"] = '<p>Whose? <img src="media/skull.png" alt="A skull"></p>'
    spot = new_item("hot-spot")
    spot.update(stem_html="<p>Click</p>", title="Keep")
    spot["body"].update(image_file="media/castle.png", shape="square",
                        points=[{"x": .1, "y": .1}, {"x": .5, "y": .5}])
    doc["items"].append(spot)
    save_quiz(draft, doc)
    _, res = push(canvas, draft)
    aid = str(res.assignment_id)
    a, b = item(nq, aid, "Who says it"), item(nq, aid, "Keep")
    a["entry"]["item_body"] = a["entry"]["item_body"].replace("Whose?", "Whose skull?").replace(
        "/preview", "/preview?verifier=abc")                   # Canvas adds to addresses
    b["points_possible"] = 3
    take(compare(canvas, draft), "Who says it", "Keep")
    got = load_quiz(draft)["items"]
    assert got[0]["stem_html"] == '<p>Whose skull? <img src="media/skull.png" alt="A skull"></p>'
    assert got[3]["body"]["image_file"] == "media/castle.png" and got[3]["points"] == 3
    again = compare(canvas, draft)
    assert all(d.state == "unchanged" for d in again.diff.items), plan_lines(again)
    assert again.total == 1 and "from 4 to 6" in "\n".join(plan_lines(again))   # the quiz's total
    assert not again.uploads and not again.hot_uploads


def test_a_points_split_that_would_undo_it_is_turned_off(canvas, nq, draft):  # noqa: F811
    doc = load_quiz(draft)
    doc["point_plan"] = {"auto_split": True, "categories": [{"name": "All", "points": 3}]}
    for it in doc["items"]:
        it["category"] = "All"
    save_quiz(draft, doc)
    _, res = push(canvas, draft)
    item(nq, str(res.assignment_id), "Discuss")["points_possible"] = 5
    done = take(compare(canvas, draft), "Discuss")
    got = load_quiz(draft)
    assert got["items"][2]["points"] == 5 and got["point_plan"]["auto_split"] is False
    assert any("was turned off" in n for n in done.notes)


def test_undo_puts_the_draft_and_its_record_back(canvas, nq, draft, pushed):  # noqa: F811
    item(nq, pushed, "Discuss")["entry"]["item_body"] = "<p>changed</p>"
    before = load_quiz(draft)
    undo(take(compare(canvas, draft), "Discuss"))
    assert load_quiz(draft) == before
    assert CANVAS_CHANGED in [d.state for d in compare(canvas, draft).diff.items]


def test_a_draft_changed_since_the_comparison_is_left_alone(canvas, nq, draft, pushed):  # noqa: F811
    item(nq, pushed, "Discuss")["entry"]["item_body"] = "<p>changed</p>"
    plan = compare(canvas, draft)
    doc = load_quiz(draft)
    doc["title"] = "Edited meanwhile"
    save_quiz(draft, doc)
    record = binding_file(draft, BASE, 100).read_text(encoding="utf-8")
    with pytest.raises(InvalidInput, match="Check again"):
        take(plan, "Discuss")
    assert load_quiz(draft) == doc
    assert binding_file(draft, BASE, 100).read_text(encoding="utf-8") == record


def test_the_same_change_on_both_sides_is_no_conflict(canvas, nq, draft, pushed):  # noqa: F811
    doc = load_quiz(draft)
    doc["items"][2]["stem_html"] = "<p>Discuss it</p>"
    save_quiz(draft, doc)
    item(nq, pushed, "Discuss")["entry"]["item_body"] = "<p>Discuss it</p>"
    assert compare(canvas, draft).diff.same
    doc["instructions_html"] = ""
    nq.quizzes[pushed]["instructions"] = "<p>Bring a pen</p>"   # there, not here
    doc["title"] = "New title"
    save_quiz(draft, doc)
    nq.quizzes[pushed]["title"] = "New title"
    assert compare(canvas, draft).diff.quiz == CONFLICT
