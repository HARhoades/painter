"""Matching, ordering, categorization, file upload, formula and hot spot."""
import copy

import pytest

from painter.quiz import types
from painter.quiz.items import copy_item, item_from_canvas, item_to_canvas, new_item, read_only
from painter.quiz.types import formula as fm
from painter.quiz.validate import blocking, check_item
from test_quiz_documents import canonical


def qi(n, slug, entry, points=2):
    return {"id": str(n), "position": n, "entry_type": "Item", "points_possible": points,
            "entry": {"title": "", "item_body": f"<p>Question {n}</p>",
                      "interaction_type_slug": slug, "feedback": {}, **entry}}


# Shapes from the New Quiz Items API appendix.
MATCHING = qi(1, "matching", {
    "interaction_data": {"questions": [{"id": "q1", "item_body": "<p>Hamlet</p>"},
                                       {"id": "q2", "item_body": "<p>Ophelia</p>"}],
                         "answers": ["Denmark", "Drowns", "Norway"]},
    "properties": {"shuffle_rules": {"questions": {"shuffled": True}}},
    "scoring_data": {"value": {"q1": "Denmark", "q2": "Drowns"},
                     "edit_data": {"matches": [
                         {"answer_body": "Denmark", "question_id": "q1",
                          "question_body": "<p>Hamlet</p>"},
                         {"answer_body": "Drowns", "question_id": "q2",
                          "question_body": "<p>Ophelia</p>"}],
                         "distractors": ["Norway"]}},
    "scoring_algorithm": "PartialDeep"})
ORDERING = qi(2, "ordering", {
    "interaction_data": {"choices": {"c2": {"id": "c2", "item_body": "<p>Act 2</p>"},
                                     "c1": {"id": "c1", "item_body": "<p>Act 1</p>"}}},
    "properties": {"top_label": "first", "bottom_label": "last", "shuffle_rules": None,
                   "include_labels": True, "display_answers_paragraph": False},
    "scoring_data": {"value": ["c1", "c2"]}, "scoring_algorithm": "DeepEquals"})
ORDERING_SORTED = copy.deepcopy(ORDERING)       # Painter sends choices in the right order
ORDERING_SORTED["entry"]["interaction_data"]["choices"] = {
    "c1": {"id": "c1", "item_body": "<p>Act 1</p>"},
    "c2": {"id": "c2", "item_body": "<p>Act 2</p>"}}
CATEGORIZATION = qi(3, "categorization", {
    "interaction_data": {
        "categories": {"k1": {"id": "k1", "item_body": "Fish"},
                       "k2": {"id": "k2", "item_body": "Birds"}},
        "distractors": {"a1": {"id": "a1", "item_body": "Trout"},
                        "a2": {"id": "a2", "item_body": "Robin"},
                        "a3": {"id": "a3", "item_body": "Granite"}},
        "category_order": ["k1", "k2"]},
    "properties": {"shuffle_rules": {"questions": {"shuffled": False}}},
    "scoring_data": {"value": [
        {"id": "k1", "scoring_data": {"value": ["a1"]}, "scoring_algorithm": "AllOrNothing"},
        {"id": "k2", "scoring_data": {"value": ["a2"]}, "scoring_algorithm": "AllOrNothing"}],
        "score_method": "all_or_nothing"},
    "scoring_algorithm": "Categorization"})
FILE_UPLOAD = qi(4, "file-upload", {
    "interaction_data": {"files_count": "3", "restrict_count": True},
    "properties": {"allowed_types": ".png,.jpg", "restrict_types": True},
    "scoring_data": {"value": ""}, "scoring_algorithm": "None"})
FORMULA = qi(5, "formula", {
    "interaction_data": {}, "properties": {},
    "scoring_data": {"value": {
        "formula": "2 + y",
        "numeric": {"type": "marginOfError", "margin": "0", "margin_type": "absolute"},
        "variables": [{"name": "y", "min": "-100", "max": "100", "precision": 0}],
        "answer_count": "2",
        "generated_solutions": [{"inputs": [{"name": "y", "value": "-95"}], "output": "-93"},
                                {"inputs": [{"name": "y", "value": "4"}], "output": "6"}]}},
    "scoring_algorithm": "Numeric"})
HOT_SPOT = qi(6, "hot-spot", {
    "interaction_data": {"image_url": "https://canvas.example/media/castle.png"},
    "properties": {},
    "scoring_data": {"value": {"type": "square", "coordinates": [{"x": 0.1, "y": 0.2},
                                                                 {"x": 0.4, "y": 0.5}]}},
    "scoring_algorithm": "HotSpot"})
ALL = [MATCHING, ORDERING_SORTED, CATEGORIZATION, FILE_UPLOAD, FORMULA, HOT_SPOT]


def test_every_canvas_type_is_in_the_picker():
    assert set(types.PICKER) == {"choice", "multi-answer", "true-false", "essay", "numeric",
                                 "rich-fill-blank", "matching", "ordering", "categorization",
                                 "file-upload", "formula", "hot-spot"}
    for slug in types.PICKER:
        item = new_item(slug)
        assert not read_only(item)
        assert blocking(check_item(item)), slug          # a new card needs filling in


@pytest.mark.parametrize("q", ALL, ids=lambda q: q["entry"]["interaction_type_slug"])
def test_round_trips(q):
    item = item_from_canvas(q)
    assert not read_only(item)
    assert item_to_canvas(item) == canonical(q)
    assert item_from_canvas({**item_to_canvas(item), "id": "9"}, item_id=item["id"]) == item
    assert blocking(check_item(item)) == [], [p.message for p in check_item(item)]


def test_what_the_cards_say():
    m = item_from_canvas(MATCHING)["body"]
    assert [(p["question_html"], p["answer"]) for p in m["pairs"]] == \
        [("<p>Hamlet</p>", "Denmark"), ("<p>Ophelia</p>", "Drowns")]
    assert m["distractors"] == ["Norway"] and m["shuffle"] and m["scoring"] == "partial"
    o = item_from_canvas(ORDERING)["body"]                 # read in the right order
    assert [i["html"] for i in o["items"]] == ["<p>Act 1</p>", "<p>Act 2</p>"]
    assert o["include_labels"] and o["top_label"] == "first" and not o["paragraph"]
    c = item_from_canvas(CATEGORIZATION)["body"]
    assert [(k["text"], [x["text"] for x in k["members"]]) for k in c["categories"]] == \
        [("Fish", ["Trout"]), ("Birds", ["Robin"])]
    assert c["distractors"] == [{"id": "a3", "text": "Granite"}]
    f = item_from_canvas(FILE_UPLOAD)["body"]
    assert f == {"limit_count": True, "files_count": 3, "limit_types": True,
                 "allowed_types": ".png,.jpg"}
    h = item_from_canvas(HOT_SPOT)["body"]
    assert h["shape"] == "square" and h["image_url"].endswith("castle.png")


@pytest.mark.parametrize("q, change, words", [
    (MATCHING, lambda b: b["pairs"][0].update(answer=" "), "has no answer"),
    (MATCHING, lambda b: b["pairs"][1].update(question_html="<p></p>"), "is empty"),
    (MATCHING, lambda b: b.update(pairs=[]), "at least one pair"),
    (ORDERING_SORTED, lambda b: b["items"].pop(), "at least 2 items"),
    (ORDERING_SORTED, lambda b: b.update(top_label=""), "label for the top is empty"),
    (CATEGORIZATION, lambda b: b["categories"][1].update(members=[]), "has no answers"),
    (CATEGORIZATION, lambda b: b["categories"][1].update(text="fish"), "same name"),
    (CATEGORIZATION, lambda b: b["distractors"][0].update(text=""), "an answer is empty"),
    (FILE_UPLOAD, lambda b: b.update(files_count=0), "1 or more"),
    (FILE_UPLOAD, lambda b: b.update(allowed_types="pdf"), "not a file ending"),
    (FORMULA, lambda b: b.update(formula="2 + z"), "aren't variables: z"),
    (FORMULA, lambda b: b.update(formula="system('ls')"), "function Painter doesn't know"),
    (FORMULA, lambda b: b.update(formula="2 +"), "can't be read"),
    (FORMULA, lambda b: b["variables"][0].update(min="5", max="1"), "minimum is more"),
    (FORMULA, lambda b: b["variables"][0].update(name="sqrt"), "not a function's name"),
    (FORMULA, lambda b: b.update(answer_count=3), "generate them again"),
    (FORMULA, lambda b: b.update(margin="-1"), "0 or more"),
    (HOT_SPOT, lambda b: b.update(image_url=None), "choose an image"),
    (HOT_SPOT, lambda b: b["points"].pop(), "needs 2 clicks"),
    (HOT_SPOT, lambda b: b.update(shape="polygon"), "3 corners"),
    (HOT_SPOT, lambda b: b["points"][1].update(x=1.4), "outside the image"),
    (HOT_SPOT, lambda b: b["points"].reverse(), "no area"),
])
def test_problems(q, change, words):
    item = item_from_canvas(q)
    change(item["body"])
    found = blocking(check_item(item))
    assert any(words in p.message for p in found), [p.message for p in found]


def test_formula_solutions_are_generated_safely():
    body = fm.default_body()
    body.update(formula="2 * x ^ 2 + sqrt(y) / 4",
                variables=[{"name": "x", "min": "1", "max": "5", "precision": 1},
                           {"name": "y", "min": "0", "max": "16", "precision": 0}],
                answer_count=5)
    fm.regenerate(body, seed=1)
    assert len(body["solutions"]) == 5 and body["solutions_for"] == fm.fingerprint(body)
    s = body["solutions"][0]
    x, y = (float(i["value"]) for i in s["inputs"])
    assert "." in s["inputs"][0]["value"] and "." not in s["inputs"][1]["value"]
    assert float(s["output"]) == pytest.approx(2 * x ** 2 + y ** 0.5 / 4, rel=1e-9)
    item = new_item("formula")
    item.update(stem_html="<p>x is [x], y is [y]</p>", body=body)
    assert blocking(check_item(item)) == []
    # draws with no answer are skipped; a formula with none at all is refused
    some = fm.generate_solutions({**body, "formula": "1 / (x - 3)", "answer_count": 20,
                                  "variables": body["variables"][:1]}, seed=2)
    assert len(some) == 20 and all(s["inputs"][0]["value"] != "3.0" for s in some)
    with pytest.raises(ValueError, match="no answer"):
        fm.generate_solutions({**body, "formula": "1 / (x - x)"}, seed=1)
    with pytest.raises(ValueError):
        fm.evaluate("__import__('os')", {})
    assert fm.number_text(6.0) == "6" and fm.number_text(2.5) == "2.5"


def _row_ids(b):
    return {r["id"] for k in ("pairs", "items", "categories", "distractors")
            for r in b.get(k) or [] if isinstance(r, dict)} | \
        {m["id"] for c in b.get("categories") or [] for m in c["members"]}


def test_duplicates_get_new_row_ids():
    ids = _row_ids
    for q in (MATCHING, ORDERING_SORTED, CATEGORIZATION):
        item = item_from_canvas(q)
        dup = copy_item(item)
        assert ids(item["body"]) and not ids(item["body"]) & ids(dup["body"])
        assert blocking(check_item(dup)) == []
