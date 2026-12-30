"""Pushing a draft to Canvas: plan, execute, verify, and pushing again."""
import json

import pytest

from conftest import BASE
from fake_new_quizzes import FakeNewQuizzes
from painter.canvas.client import Canvas
from painter.quiz.document import new_quiz
from painter.quiz.items import new_item
from painter.quiz.sync import ADD, CANVAS_CHANGED, CANVAS_ONLY, CHANGE, CONFLICT, DELETE
from painter.services.quiz_sync import (
    PushRequest, execute_push, plan_lines, plan_push, plan_sections,
)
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
    assert plan.total == 0
    assert any(n.startswith("Since the last push, 1 question changed in Canvas only; "
                            "1 question changed in both Canvas and Painter.")
               for n in plan.notes), plan.notes

    # the sections say which side changed what, in words
    secs = {sec.key: sec for sec in plan_sections(plan)}
    assert [sec.key for sec in plan_sections(plan)] == ["both", "canvas", "canvas-only"]
    assert secs["canvas"].title == "Changed in Canvas only"
    (only,) = secs["canvas"].entries
    assert only.label == "Q3 'Discuss'" and only.lines == [
        "the question text: “Discuss” became “Discuss, colleague's wording”"]
    (both,) = secs["both"].entries
    assert both.lines == ["In Painter: the question text: “Ophelia drowns” became "
                          "“Ophelia drowns, act 4”",
                          "In Canvas: the points: from 1 to 4"], both.lines
    assert both.choice == "send the draft's version"
    text = "\n".join(plan_lines(plan))
    assert "  CHANGED IN BOTH PAINTER AND CANVAS (1)\n  [ ] Q2 'Ophelia drowns' — kept as " \
           "Canvas has it\n        In Painter: the question text" in text
    assert "entry." not in text and "item_body" not in text and "points_possible" not in text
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
    assert code == 1 and "NEW IN PAINTER" in out and "+ The quiz itself" in out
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
    assert "Q3 'Discuss': Canvas holds a different question text from what was sent" in \
        result.unverified, result.unverified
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


# ---- access windows ------------------------------------------------------------------
def _windows(draft, *wins):
    doc = load_quiz(draft)
    doc["windows"] = [{"id": f"w{n}", "name": name, "sections": secs, "unlock_at": un,
                       "due_at": None, "lock_at": lock}
                      for n, (name, secs, un, lock) in enumerate(wins, start=1)]
    save_quiz(draft, doc)


def test_access_windows_become_one_override_per_section(canvas, nq, draft):
    _windows(draft, ("Second window", ["A2-8", "Z9-9"], "2026-12-02T13:00:00Z",
                     "2026-12-02T15:00:00Z"))
    plan = plan_push(canvas, PushRequest(draft, 100))
    assert [a.kind for a in plan.windows.actions] == ["create"]
    assert any("'Z9-9', which this course doesn't have" in n for n in plan.notes)
    assert any(line.startswith("  + give A2-8 access window 'Second window'")
               for line in plan_lines(plan))
    result = execute_push(canvas, plan)
    assert result.ok, result.failed + result.unverified
    aid = str(result.assignment_id)
    (o,) = nq.overrides[aid]
    assert (o["course_section_id"], o["unlock_at"], o["lock_at"], o["due_at"]) == (
        12, "2026-12-02T13:00:00Z", "2026-12-02T15:00:00Z", None)
    binding = load_binding(draft, BASE, 100)
    assert binding["overrides"] == {"12": str(o["id"])}
    assert not plan_push(canvas, PushRequest(draft, 100)).windows.actions   # nothing to do

    # new dates are a change; dropping the window removes Painter's override only
    _windows(draft, ("Second window", ["A2-8"], "2026-12-03T13:00:00Z", None))
    plan, result = push(canvas, draft)
    assert [a.kind for a in plan.windows.actions] == ["update"] and result.ok
    assert nq.overrides[aid][0]["unlock_at"] == "2026-12-03T13:00:00Z"
    assert nq.overrides[aid][0]["lock_at"] is None
    hand = {"id": 77, "course_section_id": 11, "title": "A1-8", "due_at": "2026-12-09T00:00:00Z"}
    nq.overrides[aid].append(hand)                       # made in Canvas by hand: left alone
    _windows(draft)
    plan, result = push(canvas, draft)
    assert [a.kind for a in plan.windows.actions] == ["delete"] and result.ok
    assert nq.overrides[aid] == [hand] and load_binding(draft, BASE, 100)["overrides"] == {}


def test_an_override_made_in_canvas_for_a_windows_section_is_taken_over(canvas, nq, draft):
    plan, result = push(canvas, draft)
    aid = str(result.assignment_id)
    nq.overrides[aid] = [{"id": 88, "course_section_id": 11, "title": "A1-8",
                          "due_at": "2026-12-09T00:00:00Z"}]
    _windows(draft, ("Early", ["a1-8"], "2026-12-01T08:00:00Z", None))
    plan = plan_push(canvas, PushRequest(draft, 100))
    (a,) = plan.windows.actions
    assert a.kind == "update" and a.adopted and any("replaced" in n for n in plan.notes)
    assert execute_push(canvas, plan).ok
    assert nq.overrides[aid][0]["unlock_at"] == "2026-12-01T08:00:00Z"
    assert nq.overrides[aid][0]["due_at"] is None
    assert load_binding(draft, BASE, 100)["overrides"] == {"11": "88"}


def test_window_problems_block_the_push(canvas, nq, draft):
    _windows(draft, ("One", ["A1-8"], "2026-12-02T13:00:00Z", "2026-12-01T13:00:00Z"),
             ("Two", [], None, None), ("Three", ["A1-8"], "2026-12-05T13:00:00Z", None))
    errors = " | ".join(plan_push(canvas, PushRequest(draft, 100)).errors)
    assert "access window 'One' closes before it opens" in errors
    assert "access window 'Two' names no sections" in errors
    assert "access window 'Two' has no dates" in errors
    assert "section 'A1-8' is in two access windows ('One' and 'Three')" in errors


def test_canvas_writing_characters_as_references_is_not_a_difference(canvas, nq, draft):
    """Canvas stores a non-breaking space Painter sent as &nbsp; (seen 15 Dec on
    westpoint, question body ending "companies. \\xa0 </li>"); that verified as
    "Canvas has different entry.item_body" on every push."""
    doc = load_quiz(draft)
    doc["items"][0]["stem_html"] = ("<ul><li>Part A: clean the values. \xa0 </li></ul>"
                                    "<p>It’s due <strong>today</strong>.</p>")
    save_quiz(draft, doc)

    def canvas_style(item):
        body = item["entry"]["item_body"]
        item["entry"]["item_body"] = body.replace("\xa0", "&nbsp;").replace("’", "&rsquo;")
    nq.rewrite = canvas_style
    plan, result = push(canvas, draft)
    assert result.ok, result.unverified
    stored = next(iter(nq.items.values()))[0]["entry"]["item_body"]
    assert "&nbsp;" in stored and "&rsquo;" in stored           # Canvas did rewrite it
    again = plan_push(canvas, PushRequest(draft, 100))
    assert again.total == 0, plan_lines(again)                  # and nothing to push again


# ---- a push that's interrupted -------------------------------------------------------
class Cut:
    """The connection drops at a chosen call: before Canvas gets it, or after."""

    def __init__(self, monkeypatch, canvas):
        self.mp, self.canvas = monkeypatch, canvas

    def at(self, name, nth=1, after=False, stay_down=False):
        import requests
        real, calls = getattr(self.canvas, name), []

        def cut(*a, **k):
            calls.append(a)
            if len(calls) == nth or (stay_down and len(calls) > nth):
                if after and len(calls) == nth:
                    real(*a, **k)
                if stay_down:
                    self.down()
                raise requests.ConnectionError("dropped")
            return real(*a, **k)
        self.mp.setattr(self.canvas, name, cut)

    def down(self):
        import requests

        def no(*a, **k):
            raise requests.ConnectionError("still down")
        self.mp.setattr(self.canvas, "assignment", no)
        self.mp.setattr(self.canvas, "new_quiz_items", no)
        self.mp.setattr(self.canvas, "set_assignment_published", no)

    def back(self):
        self.mp.undo()


@pytest.fixture
def cut(monkeypatch, canvas):
    with monkeypatch.context() as m:
        yield Cut(m, canvas)


def published_with_an_edit(canvas, nq, draft):
    _, first = push(canvas, draft)
    aid = str(first.assignment_id)
    nq.assignment(aid)["published"] = True
    nq.unpublish_on_update = True
    doc = load_quiz(draft)
    doc["settings"]["time_limit_minutes"] = 20
    doc["items"][0]["stem_html"] = "<p>Who says it now</p>"
    save_quiz(draft, doc)
    return aid


@pytest.mark.parametrize("step", ["new_quiz_items", "new_quiz"])
def test_a_later_step_failing_still_publishes_the_quiz_again(canvas, nq, draft, cut, step):
    aid = published_with_an_edit(canvas, nq, draft)
    plan = plan_push(canvas, PushRequest(draft, 100))
    cut.at(step)
    result = execute_push(canvas, plan)
    assert nq.assignment(aid)["published"] is True
    assert not result.ok and "the push stopped here" in result.failed[0]
    assert any("settings updated" in d for d in result.done)
    cut.back()
    again = plan_push(canvas, PushRequest(draft, 100))
    assert again.total == 0 and not again.republish, plan_lines(again)


def test_unpublished_and_out_of_reach_the_next_push_publishes_it(canvas, nq, draft, cut):
    aid = published_with_an_edit(canvas, nq, draft)
    plan = plan_push(canvas, PushRequest(draft, 100))
    cut.at("new_quiz_items", stay_down=True)
    result = execute_push(canvas, plan)
    assert nq.assignment(aid)["published"] is False
    assert any("may have unpublished it" in n for n in result.notes)
    cut.back()
    again = plan_push(canvas, PushRequest(draft, 100))
    assert again.republish and again.total == 1
    assert any("publish the quiz again" in x for x in plan_lines(again))
    assert execute_push(canvas, again).ok and nq.assignment(aid)["published"] is True
    last = plan_push(canvas, PushRequest(draft, 100))
    assert last.total == 0 and "republish" not in load_binding(draft, BASE, 100)


def test_published_by_hand_meanwhile_is_not_remembered_forever(canvas, nq, draft, cut):
    aid = published_with_an_edit(canvas, nq, draft)
    plan = plan_push(canvas, PushRequest(draft, 100))
    cut.at("new_quiz_items", stay_down=True)
    execute_push(canvas, plan)
    cut.back()
    nq.assignment(aid)["published"] = True
    assert not plan_push(canvas, PushRequest(draft, 100)).republish
    nq.assignment(aid)["published"] = False                    # unpublished on purpose
    assert not plan_push(canvas, PushRequest(draft, 100)).republish


def test_sent_but_not_read_back_is_not_called_an_edit_in_canvas(canvas, nq, draft, cut):
    plan = plan_push(canvas, PushRequest(draft, 100))
    cut.at("new_quiz")                                          # everything sent, none checked
    assert not execute_push(canvas, plan).ok
    cut.back()
    again = plan_push(canvas, PushRequest(draft, 100))
    assert again.total == 0 and again.diff.same and not again.notes, plan_lines(again)
    aid = str(again.binding["assignment_id"])
    nq.items[aid][0]["points_possible"] = 9                     # and later edits still are
    states = [d.state for d in plan_push(canvas, PushRequest(draft, 100)).diff.items]
    assert states.count(CANVAS_CHANGED) == 1


@pytest.mark.parametrize("arrived", [True, False])
def test_an_update_whose_answer_was_lost(canvas, nq, draft, cut, arrived):
    push(canvas, draft)
    doc = load_quiz(draft)
    doc["items"][0]["stem_html"] = "<p>Who says it now</p>"
    save_quiz(draft, doc)
    plan = plan_push(canvas, PushRequest(draft, 100))
    cut.at("update_quiz_item", after=arrived)
    execute_push(canvas, plan)
    cut.back()
    again = plan_push(canvas, PushRequest(draft, 100))
    changed = [d.state for d in again.diff.items if d.state != "unchanged"]
    assert changed == ([] if arrived else [CHANGE]), plan_lines(again)


def test_a_question_whose_answer_was_lost_is_not_made_twice(canvas, nq, draft, cut):
    plan = plan_push(canvas, PushRequest(draft, 100))
    cut.at("create_quiz_item", nth=2, after=True, stay_down=True)
    execute_push(canvas, plan)
    cut.back()
    again = plan_push(canvas, PushRequest(draft, 100))
    aid = str(again.binding["assignment_id"])
    assert nq.order(aid) == ["Who says it", "Ophelia drowns"]
    assert [d.state for d in again.diff.items] == ["unchanged", "unchanged", ADD]
    assert execute_push(canvas, again).ok
    assert nq.order(aid) == ["Who says it", "Ophelia drowns", "Discuss"]


def test_text_canvas_tidied_after_an_interrupted_push_is_the_users_choice(canvas, nq, draft,
                                                                          cut):
    from painter.quiz.sync import UNVERIFIED

    def tidy(item):
        if item["entry"].get("title") == "Discuss":
            item["entry"]["item_body"] = '<p dir="ltr">Discuss</p>'
    nq.rewrite = tidy
    plan = plan_push(canvas, PushRequest(draft, 100))
    cut.at("new_quiz")
    execute_push(canvas, plan)
    cut.back()
    again = plan_push(canvas, PushRequest(draft, 100))
    (d,) = [d for d in again.diff.items if d.state != "unchanged"]
    assert d.state == UNVERIFIED and not d.selected and again.total == 0
    (sec,) = plan_sections(again)
    assert sec.title == "Sent, but not checked" and sec.entries[0].choice
    d.selected = True
    assert execute_push(canvas, again).ok
    assert plan_push(canvas, PushRequest(draft, 100)).diff.same


def test_a_lost_answer_while_making_the_quiz_warns_about_a_second_copy(canvas, nq, draft, cut):
    import requests
    doc = load_quiz(draft)
    doc["gradebook"]["assignment_group"] = ""
    save_quiz(draft, doc)
    plan = plan_push(canvas, PushRequest(draft, 100))
    cut.at("create_new_quiz", after=True)
    with pytest.raises(requests.ConnectionError):               # nothing done: say why
        execute_push(canvas, plan)
    cut.back()
    assert any("delete that copy" in n for n in plan_push(canvas, PushRequest(draft, 100)).notes)


def test_a_record_from_before_unverified_is_settled_the_same_way(canvas, nq, draft):
    push(canvas, draft)
    f = binding_file(draft, BASE, 100)
    data = json.loads(f.read_text(encoding="utf-8"))
    data["quiz"]["remote"] = None
    for s in data["items"].values():
        s["remote"] = None
    f.write_text(json.dumps(data), encoding="utf-8")
    assert plan_push(canvas, PushRequest(draft, 100)).diff.same


def test_an_answer_with_a_leading_zero_is_not_the_same_number(canvas, nq, draft):
    from painter.quiz.sync import canon
    assert canon("0101") != canon("101") and canon("101") == canon(101) and canon("0") == 0
    assert canon("\u00b2") == "\u00b2"
