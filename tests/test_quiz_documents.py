"""Quiz documents (plan phase 9): types, round trips with Canvas, checks, library."""
import copy
import json

import pytest

from painter.config import Settings, load_settings, save_settings
from painter.errors import LibraryUnavailable, QuizFileError
from painter.quiz import types
from painter.quiz.document import (
    SCHEMA, items_to_canvas, new_quiz, points_possible, quiz_from_canvas, quiz_to_canvas,
    settings_from_canvas, settings_to_canvas,
)
from painter.quiz.items import item_from_canvas, item_to_canvas, new_item, read_only
from painter.quiz.validate import blocking, card_label, check_item, check_quiz
from painter.storage.quizlib import QuizLibrary, dumps, load_quiz, save_quiz

# ---- Canvas items as the items API returns them (shapes from the API appendix) ----
CHOICE = {
    "id": "35", "position": 1, "status": "mutable", "entry_type": "Item",
    "points_possible": 2.0, "stimulus_quiz_entry_id": None,
    "entry": {
        "title": "Q1", "item_body": "<p>Who says it?</p>",
        "interaction_type_slug": "choice",
        "interaction_data": {"choices": [
            {"id": "c-b", "position": 2, "item_body": "<p>Claudius</p>"},
            {"id": "c-a", "position": 1, "item_body": "<p>Hamlet</p>"}]},
        "properties": {"shuffle_rules": {"choices": {"to_lock": [1], "shuffled": True}},
                       "vary_points_by_answer": False},
        "scoring_data": {"value": "c-a"}, "scoring_algorithm": "Equivalence",
        "feedback": {"incorrect": "<p>Re-read scene 1.</p>"},
        "answer_feedback": {"c-b": "<p>He's listening.</p>"},
        "calculator_type": "none",
        "some_new_canvas_key": {"kept": True},          # not modelled: passed through
    }}
VARY = copy.deepcopy(CHOICE)
VARY["entry"].update({
    "properties": {"shuffle_rules": {"choices": {"to_lock": [], "shuffled": False}},
                   "vary_points_by_answer": True},
    "scoring_data": {"value": "c-a", "values": [{"value": "c-b", "points": 1},
                                                {"value": "c-a", "points": 2}]},
    "scoring_algorithm": "VaryPointsByAnswer"})
MULTI = {"id": "36", "position": 2, "entry_type": "Item", "points_possible": 3,
         "entry": {"title": "Q2", "item_body": "<p>Pick all</p>",
                   "interaction_type_slug": "multi-answer",
                   "interaction_data": {"choices": [
                       {"id": "m1", "position": 1, "item_body": "A"},
                       {"id": "m2", "position": 2, "item_body": "B"},
                       {"id": "m3", "position": 3, "item_body": "C"}]},
                   "properties": {"shuffle_rules": {"choices": {"to_lock": [],
                                                                "shuffled": False}}},
                   "scoring_data": {"value": ["m1", "m3"]},
                   "scoring_algorithm": "PartialScore", "feedback": {}}}
TF = {"id": "37", "position": 3, "entry_type": "Item", "points_possible": 1,
      "entry": {"title": "", "item_body": "<p>Ophelia drowns.</p>",
                "interaction_type_slug": "true-false",
                "interaction_data": {"true_choice": "Yes", "false_choice": "No"},
                "properties": {}, "scoring_data": {"value": True},
                "scoring_algorithm": "Equivalence", "feedback": {"neutral": "<p>4.7</p>"}}}
ESSAY = {"id": "38", "position": 4, "entry_type": "Item", "points_possible": 10,
         "entry": {"title": "Soliloquy", "item_body": "<p>Discuss.</p>",
                   "interaction_type_slug": "essay",
                   "interaction_data": {"rce": True, "essay": None, "word_count": True,
                                        "file_upload": False, "spell_check": False,
                                        "word_limit_enabled": True, "word_limit_max": "500",
                                        "word_limit_min": "150"},
                   "properties": {}, "scoring_data": {"value": "<p>Look for X</p>"},
                   "scoring_algorithm": "None", "feedback": {}}}
NUMERIC = {"id": "39", "position": 5, "entry_type": "Item", "points_possible": 2,
           "entry": {"title": "", "item_body": "<p>g?</p>",
                     "interaction_type_slug": "numeric", "interaction_data": {},
                     "properties": {},
                     "scoring_data": {"value": [
                         {"id": "n1", "type": "exactResponse", "value": "9.80"},
                         {"id": "n2", "type": "marginOfError", "value": "9.8",
                          "margin": "0.1", "margin_type": "absolute"},
                         {"id": "n3", "type": "withinARange", "start": "9.7", "end": "9.9"},
                         {"id": "n4", "type": "preciseResponse", "value": "9.81",
                          "precision": "2", "precision_type": "significantDigits"}]},
                     "scoring_algorithm": "Numeric", "feedback": {}}}
# The deprecated fill-blank type: Canvas still returns it, Painter keeps it as it is.
OLD_FILL = {"id": "40", "position": 6, "entry_type": "Item", "points_possible": 4,
            "entry": {"title": "Pairs", "item_body": "<p>Match</p>",
                      "interaction_type_slug": "fill-blank",
                      "interaction_data": {"blanks": [{"id": "b", "answer_type": "openEntry"}],
                                           "stem_items": [{"type": "blank", "blank_id": "b"}]},
                      "scoring_data": {"value": [{"id": "b", "scoring_data": {"value": "y"},
                                                  "scoring_algorithm": "TextContainsAnswer"}]},
                      "scoring_algorithm": "MultipleMethods"}}
STIMULUS = {"id": "41", "position": 7, "entry_type": "Stimulus", "points_possible": None,
            "entry": {"title": "Passage", "body": "<p>Read this</p>"}}
BANK = {"id": "42", "position": 8, "entry_type": "Bank", "points_possible": 1,
        "properties": {"sample_num": 2}, "entry": {"title": "Pool", "item_entry_count": 9}}
EDITABLE = [CHOICE, VARY, MULTI, TF, ESSAY, NUMERIC]
KEPT_WHOLE = [OLD_FILL, STIMULUS, BANK]


def without_server_keys(qi):
    return {k: v for k, v in qi.items() if k not in ("id", "position", "status")}


def canonical(qi):
    """A Canvas item compared the way a round trip should keep it: server keys
    gone, empty feedback and the 'none' calculator the same as absent."""
    out = without_server_keys(copy.deepcopy(qi))
    e = out["entry"]
    e["feedback"] = {k: v for k, v in (e.get("feedback") or {}).items() if v}
    if e.get("calculator_type") == "none":
        del e["calculator_type"]
    if e.get("answer_feedback") == {}:
        del e["answer_feedback"]
    return out


# ---- the registry --------------------------------------------------------------
def test_registry_and_picker():
    assert list(types.PICKER) == ["choice", "multi-answer", "true-false", "essay", "numeric",
                                  "rich-fill-blank", "matching", "ordering", "categorization",
                                  "file-upload", "formula", "hot-spot"]
    for slug in types.PICKER:
        mod = types.get(slug)
        assert mod.SLUG == slug and mod.LABEL and mod.DESCRIPTION and mod.FIELDS
    assert types.get("fill-blank") is None and not types.editable("fill-blank")


def test_new_cards_need_filling_in():
    for slug in types.PICKER:
        item = new_item(slug)
        assert item["type"] == slug and item["points"] == 1
        wheres = {p.where for p in blocking(check_item(item))}
        assert "stem_html" in wheres, slug
    with pytest.raises(ValueError):
        new_item("fill-blank")


# ---- Canvas -> card -> Canvas --------------------------------------------------
@pytest.mark.parametrize("qi", EDITABLE, ids=lambda q: q["entry"]["interaction_type_slug"]
                         + ("-vary" if q is VARY else ""))
def test_canvas_round_trip_keeps_everything(qi):
    item = item_from_canvas(qi)
    assert not read_only(item)
    back = item_to_canvas(item)
    expect = canonical(qi)
    # choices come back in position order, numbered 1..n
    if "choices" in expect["entry"]["interaction_data"]:
        ch = sorted(expect["entry"]["interaction_data"]["choices"], key=lambda c: c["position"])
        expect["entry"]["interaction_data"]["choices"] = ch
        expect["entry"]["scoring_data"].get("values", []).sort(
            key=lambda v: [c["id"] for c in ch].index(v["value"]))
    assert back == expect


@pytest.mark.parametrize("qi", EDITABLE, ids=lambda q: q["entry"]["interaction_type_slug"])
def test_card_round_trip_is_exact(qi):
    item = item_from_canvas(qi, item_id="card-1")
    again = item_from_canvas({**item_to_canvas(item), "id": "99"}, item_id="card-1")
    assert again == item


def test_unknown_canvas_keys_are_kept_and_sent_back():
    item = item_from_canvas(CHOICE)
    assert item["canvas_extra"] == {"item": {"stimulus_quiz_entry_id": None},
                                    "entry": {"some_new_canvas_key": {"kept": True}}}
    sent = item_to_canvas(item)
    assert sent["entry"]["some_new_canvas_key"] == {"kept": True}
    assert "stimulus_quiz_entry_id" in sent and "id" not in sent and "position" not in sent


def test_what_the_cards_say():
    c = item_from_canvas(CHOICE)
    assert [(x["html"], x["correct"]) for x in c["body"]["choices"]] == \
        [("<p>Hamlet</p>", True), ("<p>Claudius</p>", False)]
    assert c["body"]["shuffle"] and c["body"]["locked"] == [1]
    assert c["body"]["choices"][1]["feedback_html"] == "<p>He's listening.</p>"
    assert c["feedback"] == {"correct": None, "incorrect": "<p>Re-read scene 1.</p>",
                             "neutral": None}
    v = item_from_canvas(VARY)["body"]
    assert v["vary_points_by_answer"] and [x["points"] for x in v["choices"]] == [2, 1]
    assert item_from_canvas(MULTI)["body"]["scoring"] == "partial"
    assert item_from_canvas(TF)["body"] == {"answer": True, "true_label": "Yes",
                                            "false_label": "No"}
    assert item_from_canvas(ESSAY)["body"]["word_limit"] == {"min": 150, "max": 500}
    kinds = [a["kind"] for a in item_from_canvas(NUMERIC)["body"]["answers"]]
    assert kinds == ["exact", "margin", "range", "precise"]
    assert item_from_canvas(NUMERIC)["body"]["answers"][0]["value"] == "9.80"
    assert item_from_canvas(NUMERIC)["body"]["answers"][3]["precision_type"] == \
        "significant_digits"


def test_camel_case_shuffle_rules_are_read():
    qi = copy.deepcopy(CHOICE)
    qi["entry"]["properties"] = {"shuffleRules": {"choices": {"toLock": [1],
                                                              "shuffled": True}}}
    body = item_from_canvas(qi)["body"]
    assert body["shuffle"] and body["locked"] == [1]
    # sent back in the documented snake_case form
    assert item_to_canvas(item_from_canvas(qi))["entry"]["properties"]["shuffle_rules"] == \
        {"choices": {"to_lock": [1], "shuffled": True}}


@pytest.mark.parametrize("qi", KEPT_WHOLE, ids=lambda q: q["entry_type"])
def test_types_painter_cannot_edit_go_back_unchanged(qi):
    item = item_from_canvas(qi)
    assert read_only(item)
    assert item_to_canvas(item) == without_server_keys(qi)
    problems = check_item(item)
    assert problems and not blocking(problems)            # a heads-up, not an error


def test_kept_whole_names():
    assert item_from_canvas(OLD_FILL)["type"] == "fill-blank"
    assert item_from_canvas(STIMULUS)["type"] == "stimulus"
    assert item_from_canvas(BANK)["type"] == "bank"


# ---- checks ----------------------------------------------------------------------
def _ok(qi):
    return item_from_canvas(qi)


def test_every_fixture_card_passes():
    for qi in EDITABLE:
        assert blocking(check_item(_ok(qi))) == [], qi["entry"]["interaction_type_slug"]


@pytest.mark.parametrize("change, where, words", [
    (lambda i: i["body"]["choices"][1].update(correct=True), "choices", "exactly one"),
    (lambda i: i["body"]["choices"].pop(), "choices", "at least 2"),
    (lambda i: i["body"]["choices"][0].update(html="<p> </p>"), "choices", "is empty"),
    (lambda i: i.update(points=0), "points", "more than 0"),
    (lambda i: i.update(stem_html="<p>&nbsp;</p>"), "stem_html", "no text"),
    (lambda i: i.update(calculator="graphing"), "calculator", "none, basic"),
])
def test_choice_problems(change, where, words):
    item = _ok(CHOICE)
    change(item)
    found = blocking(check_item(item))
    assert any(p.where == where and words in p.message for p in found), found


def test_choices_that_stay_in_place():
    from painter.quiz.types._shared import locks_after_move, locks_after_remove
    item = _ok(CHOICE)                                   # B stays in place (0-based 1)
    assert item_to_canvas(item)["entry"]["properties"]["shuffle_rules"] == \
        {"choices": {"to_lock": [1], "shuffled": True}}
    item["body"]["locked"] = [2]
    assert any("no longer exists" in p.message for p in blocking(check_item(item)))
    item["body"]["locked"] = [0, 1]
    assert any("nothing is shuffled" in p.message for p in check_item(item) if not p.blocking)
    assert locks_after_move([0, 3], 0, 1) == [1, 3]
    assert locks_after_remove([0, 2, 3], 2) == [0, 2]
    m = _ok(MULTI)
    m["body"]["locked"] = [5]
    assert any("no longer exists" in p.message for p in blocking(check_item(m)))


def test_vary_points_problems():
    item = _ok(VARY)
    item["body"]["choices"][0]["points"] = None
    assert any("needs points" in p.message for p in check_item(item))
    item = _ok(VARY)
    item["points"] = 5
    soft = [p for p in check_item(item) if not p.blocking]
    assert soft and "best choice earns 2" in soft[0].message


def test_other_type_problems():
    m = _ok(MULTI)
    for c in m["body"]["choices"]:
        c["correct"] = False
    assert any("at least one correct" in p.message for p in check_item(m))
    t = _ok(TF)
    t["body"]["true_label"] = " "
    assert any(p.where == "true_label" for p in check_item(t))
    e = _ok(ESSAY)
    e["body"]["word_limit"] = {"min": 600, "max": 500}
    assert any("more than the maximum" in p.message for p in check_item(e))
    e["body"]["word_limit"] = {"min": None, "max": None}
    assert any("no limit" in p.message for p in check_item(e))
    n = _ok(NUMERIC)
    n["body"]["answers"][2].update(start="10", end="9")
    n["body"]["answers"][0].update(value="nine")
    n["body"]["answers"][3].update(precision="two")
    msgs = " ".join(p.message for p in check_item(n))
    assert "starts after it ends" in msgs and "value is not a number" in msgs
    assert "precision is a whole number" in msgs
    n["body"]["answers"] = []
    assert any("at least one" in p.message for p in check_item(n))


def test_quiz_checks():
    doc = new_quiz("")
    found = check_quiz(doc)
    assert any(p.where == "title" for p in blocking(found))
    assert any(p.where == "items" and not p.blocking for p in found)
    doc = new_quiz("Act 3")
    doc["items"] = [_ok(CHOICE), _ok(TF)]
    assert blocking(check_quiz(doc)) == []
    doc["items"][1]["id"] = doc["items"][0]["id"]
    assert any("share an id" in p.message for p in check_quiz(doc))
    doc["schema"] = "painter.quiz/0"
    assert "not painter.quiz/1" in check_quiz(doc)[0].message
    bad = new_quiz("x")
    bad["settings"]["time_limit_minutes"] = 0
    bad["settings"]["attempts"]["allowed"] = 0
    msgs = " ".join(p.message for p in check_quiz(bad))
    assert "time limit" in msgs and "attempts allowed" in msgs
    assert card_label(3, {"title": "Pairs"}) == "Q3 'Pairs'" and card_label(1, {}) == "Q1"


# ---- quiz settings and the whole quiz ----------------------------------------------
QS = {"calculator_type": "basic", "filter_ip_address": True,
      "filters": {"ips": [["10.0.0.0", "10.255.255.255"]]}, "one_at_a_time_type": "question",
      "allow_backtracking": False, "shuffle_answers": True, "shuffle_questions": False,
      "require_student_access_code": True, "student_access_code": "elsinore",
      "has_time_limit": True, "session_time_limit_in_seconds": 1800,
      "multiple_attempts": {"multiple_attempts_enabled": True, "attempt_limit": True,
                            "max_attempts": 2, "score_to_keep": "latest",
                            "cooling_period": True, "cooling_period_seconds": 3600},
      "result_view_settings": {"result_view_restricted": True, "display_items": True}}


def test_settings_round_trip():
    s = settings_from_canvas(QS)
    assert s == {"time_limit_minutes": 30, "shuffle_questions": False,
                 "shuffle_answers": True, "one_at_a_time": "question",
                 "allow_backtracking": False, "calculator": "basic",
                 "access_code": "elsinore", "ip_filter": [["10.0.0.0", "10.255.255.255"]],
                 "attempts": {"allowed": 2, "score_to_keep": "latest", "wait_minutes": 60},
                 "results": {"result_view_restricted": True, "display_items": True}}
    assert settings_to_canvas(s) == QS
    assert settings_from_canvas(settings_to_canvas(s)) == s


@pytest.mark.parametrize("multiple, allowed", [
    ({"multiple_attempts_enabled": False}, 1),
    ({"multiple_attempts_enabled": True, "attempt_limit": False}, None),
    ({"multiple_attempts_enabled": True, "attempt_limit": True, "max_attempts": 3}, 3),
])
def test_attempts(multiple, allowed):
    s = settings_from_canvas({"multiple_attempts": multiple})
    assert s["attempts"]["allowed"] == allowed
    again = settings_to_canvas(s)["multiple_attempts"]
    assert again["multiple_attempts_enabled"] == (allowed != 1)
    assert settings_from_canvas({"multiple_attempts": again})["attempts"]["allowed"] == allowed


def test_untimed_and_unfiltered():
    s = settings_from_canvas({"has_time_limit": False, "session_time_limit_in_seconds": 600,
                              "filter_ip_address": False, "filters": {"ips": ["1.2.3.4"]}})
    assert s["time_limit_minutes"] is None and s["ip_filter"] == []
    c = settings_to_canvas(s)
    assert c["has_time_limit"] is False and c["filter_ip_address"] is False


def test_quiz_from_and_to_canvas():
    quiz = {"id": "5", "title": "Hamlet Act 3", "instructions": "<p>Go</p>",
            "assignment_id": 7003, "points_possible": 19, "grading_type": "points",
            "assignment_group_id": 44, "due_at": "2026-12-01T05:00:00Z", "published": True,
            "quiz_settings": {**QS, "brand_new_setting": 1}, "shiny": "new"}
    doc = quiz_from_canvas(quiz, [NUMERIC, CHOICE, BANK], {44: "Quizzes"})
    assert doc["schema"] == SCHEMA and doc["title"] == "Hamlet Act 3"
    assert [i["type"] for i in doc["items"]] == ["choice", "numeric", "bank"]   # by position
    assert doc["gradebook"] == {"assignment_group": "Quizzes", "grading_type": "points",
                                "target_points": None,
                                "points_possible": 19}        # differs from the item sum (5)
    assert doc["canvas_extra"] == {"quiz": {"shiny": "new"},
                                   "quiz_settings": {"brand_new_setting": 1}}
    out = quiz_to_canvas(doc, assignment_group_id=44)
    assert out["title"] == "Hamlet Act 3" and out["points_possible"] == 19
    assert out["assignment_group_id"] == 44
    assert (out["due_at"], out["unlock_at"], out["lock_at"]) == ("2026-12-01T05:00:00Z", None, None)
    assert doc["dates"]["due_at"] == "2026-12-01T05:00:00Z"
    assert out["quiz_settings"] == QS
    assert [i["position"] for i in items_to_canvas(doc)] == [1, 2, 3]
    doc["gradebook"]["points_possible"] = "auto"
    assert points_possible(doc) == 5


def test_quiz_from_canvas_reads_existing_test_fixture():
    """The thin fixtures in test_quiz.py (older item shapes) still load."""
    from test_quiz import ITEMS, QUIZ
    doc = quiz_from_canvas(QUIZ, ITEMS)
    assert [i["type"] for i in doc["items"]] == \
        ["choice", "true-false", "essay", "numeric", "ordering", "bank"]
    assert doc["settings"]["attempts"]["allowed"] == 2


# ---- the library folder ------------------------------------------------------------
def test_library_must_be_chosen_and_present(tmp_path):
    with pytest.raises(LibraryUnavailable, match="No quiz library folder"):
        QuizLibrary("")
    with pytest.raises(LibraryUnavailable, match="isn't there"):
        QuizLibrary(tmp_path / "unplugged").drafts()


def test_create_list_load_save(tmp_path):
    lib = QuizLibrary(tmp_path)
    a = lib.create("Hamlet: Act 3")
    b = lib.create("Hamlet: Act 3")
    assert a.name == "hamlet-act-3" and b.name == "hamlet-act-3-2"
    doc = load_quiz(a)
    doc["items"] = [item_from_canvas(CHOICE), item_from_canvas(ESSAY)]
    save_quiz(a, doc)
    assert load_quiz(a / "quiz.json") == doc
    (tmp_path / "_banks").mkdir()
    (tmp_path / ".hidden").mkdir()
    (tmp_path / "not-a-quiz").mkdir()
    (tmp_path / "broken").mkdir()
    (tmp_path / "broken" / "quiz.json").write_text("{nope", encoding="utf-8")
    rows = lib.drafts()
    assert [(r.folder.name, r.items, r.points) for r in rows] == \
        [("broken", 0, 0), ("hamlet-act-3", 2, 12.0), ("hamlet-act-3-2", 0, 0)]
    assert "can't be read as JSON" in rows[0].problem


def test_files_are_stable_and_readable(tmp_path):
    doc = new_quiz("Ü quiz")
    path = save_quiz(tmp_path / "q", doc)
    text = path.read_bytes().decode("utf-8")
    assert text == dumps(doc) and text.endswith("}\n") and "\r" not in text
    assert "Ü quiz" in text                                    # not \u-escaped
    assert list(json.loads(text)) == sorted(json.loads(text))  # sorted keys
    assert not list(tmp_path.rglob("*.part"))


@pytest.mark.parametrize("content, words", [
    ("[]", "not a Painter quiz"),
    ('{"schema": "other"}', "schema 'other'"),
    ('{"schema": "painter.quiz/1", "items": {}}', '"items" should be a list'),
])
def test_bad_files(tmp_path, content, words):
    (tmp_path / "quiz.json").write_text(content, encoding="utf-8")
    with pytest.raises(QuizFileError, match=words):
        load_quiz(tmp_path)
    with pytest.raises(QuizFileError, match="no such file"):
        load_quiz(tmp_path / "missing")


def test_library_setting(tmp_path):
    path = tmp_path / "settings.json"
    save_settings(Settings(quiz_library=str(tmp_path / "lib")), path)
    assert load_settings(path).quiz_library == str(tmp_path / "lib")
    path.write_text(json.dumps({"quiz_library": 7}), encoding="utf-8")
    assert load_settings(path).quiz_library == ""


# ---- painter quiz new | validate | show ------------------------------------------------
def write_export(tmp_path, items=None):
    path = tmp_path / "Hamlet_new-quiz.json"
    path.write_text(json.dumps({
        "assignment_name": "Hamlet", "course_id": 100, "assignment_id": 7003,
        "quiz": {"title": "Hamlet Act 3", "quiz_settings": {
            "has_time_limit": True, "session_time_limit_in_seconds": 1200}},
        "items": items if items is not None else [CHOICE, ESSAY, OLD_FILL]}),
        encoding="utf-8")
    return path


def test_quiz_new_blank_and_from_export(run_cli, tmp_path):
    lib = tmp_path / "lib"
    lib.mkdir()
    code, out, err = run_cli("quiz", "new", "Week 2 check", "--library", str(lib))
    assert code == 0, err and "Made" in out
    assert load_quiz(lib / "week-2-check")["title"] == "Week 2 check"
    code, out, err = run_cli("quiz", "new", "--library", str(lib),
                             "--from-export", str(write_export(tmp_path)))
    assert code == 0, err
    doc = load_quiz(lib / "hamlet-act-3")
    assert [i["type"] for i in doc["items"]] == ["choice", "essay", "fill-blank"]
    assert doc["settings"]["time_limit_minutes"] == 20


def test_quiz_new_errors(run_cli, tmp_path):
    code, _, err = run_cli("quiz", "new", "--library", str(tmp_path))
    assert code == 2 and "give a TITLE" in err
    code, _, err = run_cli("quiz", "new", "x", "--library", str(tmp_path / "gone"))
    assert code == 5 and "isn't there" in err                    # local setup
    bad = tmp_path / "bad.json"
    bad.write_text('{"quiz": 1}', encoding="utf-8")
    code, _, err = run_cli("quiz", "new", "--library", str(tmp_path), "--from-export", str(bad))
    assert code == 2 and "not a New Quiz export" in err
    code, _, err = run_cli("quiz", "new", "--library", str(tmp_path), "--base-url",
                           "https://x.instructure.com", "--from-export", str(tmp_path / "no"))
    assert code == 2 and "can't be read" in err


def test_quiz_validate_exit_status(run_cli, tmp_path):
    lib = QuizLibrary(tmp_path)
    good = lib.create("Good", {**new_quiz("Good"), "items": [item_from_canvas(CHOICE)]})
    broken = {**new_quiz("Broken"), "items": [item_from_canvas(CHOICE)]}
    broken["items"][0]["body"]["choices"][1]["correct"] = True
    bad = lib.create("Broken", broken)
    code, out, _ = run_cli("quiz", "validate", str(good))
    assert code == 0 and "0 to fix" in out
    code, out, _ = run_cli("quiz", "validate", str(good), str(bad / "quiz.json"))
    assert code == 1 and "  x Q1 · choices: mark exactly one correct choice" in out
    code, _, err = run_cli("quiz", "validate", str(good), str(tmp_path / "missing"))
    assert code == 2 and "no such file" in err


def test_quiz_show(run_cli, tmp_path):
    folder = QuizLibrary(tmp_path).create("Hamlet", quiz_from_canvas(
        {"title": "Hamlet Act 3"}, [CHOICE, ESSAY, NUMERIC, OLD_FILL]))
    code, out, _ = run_cli("quiz", "show", str(folder))
    assert code == 0
    lines = out.splitlines()
    assert lines[0] == "Hamlet Act 3  (18 points, 4 question(s))"
    assert lines[2].split()[:4] == ["Q1", "Multiple", "choice", "2"]
    assert "Q2 'Soliloquy'" in lines[3] and "Discuss." in lines[3]
    assert "fill-blank (kept as is)" in lines[5]


# ---- card operations --------------------------------------------------------------
def test_copy_insert_move():
    from painter.quiz.items import copy_item, insert_item, move_item
    a, b = item_from_canvas(CHOICE), item_from_canvas(NUMERIC)
    c = copy_item(a)
    assert c["id"] != a["id"] and c["body"]["choices"][0]["id"] != a["body"]["choices"][0]["id"]
    assert [x["html"] for x in c["body"]["choices"]] == [x["html"] for x in a["body"]["choices"]]
    assert "item" not in c["canvas_extra"] and c["canvas_extra"]["entry"]
    assert blocking(check_item(c)) == []
    assert copy_item(b)["body"]["answers"][0]["id"] != b["body"]["answers"][0]["id"]
    items = [a, b]
    assert insert_item(items, c, 2) == 2 and [i["id"] for i in items] == [a["id"], c["id"], b["id"]]
    assert insert_item(items, new_item("essay"), 99) == 4
    assert move_item(items, b["id"], 1) == 1 and items[0] is b
    assert move_item(items, b["id"], 0) == 1
    k = copy_item(item_from_canvas(OLD_FILL))
    assert read_only(k) and k["body"] == item_from_canvas(OLD_FILL)["body"]


def test_settings_canvas_cannot_take_stay_in_the_draft():
    from painter.quiz.document import default_set_in_canvas, set_in_canvas_on
    doc = new_quiz("Act 3")
    doc["items"] = [_ok(CHOICE)]
    assert doc["settings"]["set_in_canvas"] == default_set_in_canvas()
    assert not [p for p in check_quiz(doc) if "Settings tab" in p.message]
    h = doc["settings"]["set_in_canvas"]
    h.update(detect_multiple_sessions=True, allow_clear_choice=True,
             results_feedback_html="<p>Thanks!</p>",
             default_font={"family": "Arial", "size_pt": 14}, disable_document_uploads=True)
    assert set_in_canvas_on(doc["settings"]) == list(
        __import__("painter.quiz.document", fromlist=["x"]).SET_IN_CANVAS.values())
    soft = [p for p in check_quiz(doc) if "Settings tab" in p.message]
    assert len(soft) == 1 and not soft[0].blocking and "Detect multiple sessions" in \
        soft[0].message
    # never sent to Canvas, never read back
    sent = quiz_to_canvas(doc)["quiz_settings"]
    assert sent == settings_to_canvas({k: v for k, v in doc["settings"].items()
                                       if k != "set_in_canvas"})
    assert "set_in_canvas" not in settings_from_canvas(sent)
    assert quiz_from_canvas({"title": "x", "quiz_settings": sent}, [])["settings"][
        "set_in_canvas"] == default_set_in_canvas()
    from painter.cli.quiz_drafts import outline
    assert any(line.startswith("  set in Canvas by hand: Detect multiple sessions;")
               for line in outline(doc))
    h.update(default_font={"family": " ", "size_pt": 14}, results_feedback_html="<p></p>")
    msgs = " ".join(p.message for p in check_quiz(doc))
    assert "no font chosen" in msgs and "custom feedback with results is empty" in msgs
    h["default_font"] = {"family": "Arial", "size_pt": 200}
    assert any("6 to 72" in p.message for p in check_quiz(doc))


# ---- IP ranges, grading types, dates, result view --------------------------------
@pytest.mark.parametrize("typed, stored", [
    ("10.0.0.0/8", ["10.0.0.0", "10.255.255.255"]),
    ("10.0.0.0 - 10.10.0.0", ["10.0.0.0", "10.10.0.0"]),
    ("12.1.2.3", ["12.1.2.3", "12.1.2.3"]),
    (["1.1.1.1", "1.1.1.3"], ["1.1.1.1", "1.1.1.3"]),
    ("lab 3", "lab 3"),
])
def test_ip_filter_is_stored_and_sent_as_canvas_ranges(typed, stored):
    from painter.quiz.document import ip_range, ip_range_text
    assert ip_range(typed) == stored
    s = {**new_quiz("x")["settings"], "ip_filter": [typed]}
    assert settings_to_canvas(s)["filters"] == {"ips": [stored]}
    assert ip_range_text(["12.1.2.3", "12.1.2.3"]) == "12.1.2.3"


def test_ip_filter_problems():
    doc = new_quiz("x")
    doc["settings"]["ip_filter"] = ["lab 3", ["10.0.0.9", "10.0.0.1"], ["1.1.1.1", "::1"]]
    found = [p.message for p in blocking(check_quiz(doc)) if "IP filter" in p.message]
    assert len(found) == 3 and "'lab 3'" in found[0]
    # an old draft's CIDR strings are read as ranges
    doc["settings"]["ip_filter"] = ["10.0.0.0/8"]
    assert settings_to_canvas(doc["settings"])["filters"]["ips"] == [["10.0.0.0",
                                                                      "10.255.255.255"]]


def test_only_documented_grading_types():
    from painter.quiz.document import GRADING_TYPES
    assert GRADING_TYPES == ("points", "percent", "pass_fail", "letter_grade", "gpa_scale")
    doc = new_quiz("x")
    doc["gradebook"]["grading_type"] = "not_graded"
    assert any(p.where == "gradebook" for p in blocking(check_quiz(doc)))


def test_dates():
    doc = new_quiz("x")
    assert doc["dates"] == {"unlock_at": None, "due_at": None, "lock_at": None}
    doc["dates"] = {"unlock_at": "2026-12-01T13:00:00Z", "due_at": "2026-12-03T04:59:00Z",
                    "lock_at": "2026-12-05T04:59:00Z"}
    assert not [p for p in check_quiz(doc) if p.where == "dates"]
    out = quiz_to_canvas(doc)
    assert out["unlock_at"] == "2026-12-01T13:00:00Z" and out["lock_at"] == "2026-12-05T04:59:00Z"
    back = quiz_from_canvas({"title": "x", "due_at": "2026-12-02T23:59:00-05:00"}, [])
    assert back["dates"] == {"unlock_at": None, "due_at": "2026-12-03T04:59:00Z",
                             "lock_at": None}
    doc["dates"]["due_at"] = "2026-12-06T04:59:00Z"
    msgs = " ".join(p.message for p in check_quiz(doc) if p.where == "dates")
    assert "due after it closes" in msgs
    doc["dates"]["unlock_at"] = "2026-12-07T00:00:00Z"
    msgs = " ".join(p.message for p in check_quiz(doc) if p.where == "dates")
    assert "due before it is available" in msgs and "closes before it opens" in msgs
    doc["dates"]["due_at"] = "next Tuesday"
    assert any("not a date" in p.message for p in check_quiz(doc))


def test_result_view_qualifiers_and_dates():
    doc = new_quiz("x")
    r = doc["settings"]["results"] = {
        "result_view_restricted": True, "display_item_response": True,
        "display_item_response_qualifier": "once_after_last_attempt",
        "show_item_responses_at": "2026-12-10T05:00:00Z",
        "hide_item_responses_at": "2026-12-20T05:00:00Z",
        "display_item_response_correctness": True,
        "display_item_response_correctness_qualifier": "after_last_attempt"}
    assert not [p for p in check_quiz(doc) if p.where == "results"]
    assert settings_to_canvas(doc["settings"])["result_view_settings"] == r
    r["display_item_response_correctness_qualifier"] = "once_per_attempt"   # responses only
    r["hide_item_responses_at"] = "2026-12-01T05:00:00Z"
    msgs = " ".join(p.message for p in check_quiz(doc) if p.where == "results")
    assert "right and wrong is not one Canvas knows" in msgs
    assert "hidden before they are shown" in msgs


def test_access_window_helpers():
    from painter.quiz.windows import dates_problems, new_window, section_names, window_problems
    assert section_names(" A3-8, a3-8,,A4-8 ") == ["A3-8", "A4-8"]
    assert dates_problems({"unlock_at": "2026-12-02T00:00:00Z",
                           "due_at": "2026-12-01T00:00:00Z"}) == [
        "the quiz is due before it is available"]
    w = new_window(2)
    assert w["name"] == "Window 2" and w["sections"] == []
    doc = {"windows": [{**w, "sections": ["A1"], "due_at": "nope"}]}
    assert window_problems(doc) == [
        ("the due date of access window 'Window 2' is not a date and time", True)]
    assert window_problems({}) == [] and window_problems({"windows": "x"}) == []


def test_duplicating_a_draft_copies_everything_but_its_canvas_records(tmp_path):
    from painter.errors import InvalidInput
    from painter.services.quiz_authoring import duplicate_draft
    from painter.quiz.items import new_item as item
    lib = QuizLibrary(tmp_path)
    doc = new_quiz("Hamlet Act 3")
    doc["items"] = [item("essay"), item("choice")]
    doc["items"][0]["stem_html"] = '<p>Look: <img src="media/ghost.png" alt="The ghost"></p>'
    doc["settings"]["time_limit_minutes"] = 45
    src = lib.create("Hamlet Act 3", doc)
    (src / "media").mkdir()
    (src / "media" / "ghost.png").write_bytes(b"png")
    (src / ".canvas").mkdir()
    (src / ".canvas" / "host__100.json").write_text("{}")
    copy_ = duplicate_draft(tmp_path, src, "  Hamlet Act 3, section B  ")
    new, old = load_quiz(copy_), load_quiz(src)
    assert copy_.name == "hamlet-act-3-section-b" and new["title"] == "Hamlet Act 3, section B"
    assert new["id"] != old["id"]
    assert {k: v for k, v in new.items() if k not in ("id", "title")} == \
        {k: v for k, v in old.items() if k not in ("id", "title")}
    assert (copy_ / "media" / "ghost.png").read_bytes() == b"png"
    assert not (copy_ / ".canvas").exists()
    assert old["title"] == "Hamlet Act 3" and (src / ".canvas" / "host__100.json").exists()
    again = duplicate_draft(tmp_path, src, "Hamlet Act 3, section B")
    assert again.name == "hamlet-act-3-section-b-2"            # same title: its own folder
    with pytest.raises(InvalidInput):
        duplicate_draft(tmp_path, src, "  ")


def test_deleting_a_draft_removes_only_that_draft(tmp_path):
    from painter.services.quiz_authoring import delete_draft, pushed_to
    lib = QuizLibrary(tmp_path)
    keep, gone = lib.create("Keep"), lib.create("Gone")
    (gone / "media").mkdir()
    (gone / "media" / "a.png").write_bytes(b"x")
    (gone / ".canvas").mkdir()
    (gone / ".canvas" / "westpoint.instructure.com__12290.json").write_text("{}")
    assert pushed_to(gone) == ["westpoint.instructure.com, course 12290"] and pushed_to(keep) == []
    delete_draft(tmp_path, gone)
    assert not gone.exists() and (keep / "quiz.json").exists()
    (tmp_path / "_bank").mkdir()
    (tmp_path / "_bank" / "quiz.json").write_text("{}")
    outside = tmp_path.parent / "elsewhere"
    outside.mkdir(exist_ok=True)
    (outside / "quiz.json").write_text("{}")
    for folder in (tmp_path / "_bank", outside, tmp_path / "missing", tmp_path):
        with pytest.raises(QuizFileError):
            delete_draft(tmp_path, folder)
    assert (tmp_path / "_bank").exists() and outside.exists()
