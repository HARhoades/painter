"""Points planning: proposed total, categories, the even split, the tally."""
import pytest

from painter.quiz import points
from painter.quiz.document import new_quiz, quiz_to_canvas, items_to_canvas
from painter.quiz.items import item_from_canvas, new_item
from painter.quiz.validate import blocking, check_quiz
from test_quiz_documents import OLD_FILL


@pytest.mark.parametrize("total, n, shares", [
    (10, 3, [4, 3, 3]), (9, 3, [3, 3, 3]), (5, 1, [5]), (2, 4, [1, 1, 0, 0]), (7, 0, []),
])
def test_whole_points_remainder_to_the_first(total, n, shares):
    assert points.distribute(total, n) == shares and sum(shares) == (total if n else 0)


def quiz(*cats):
    doc = new_quiz("Act 3")
    doc["items"] = [new_item("essay") for _ in range(5)]
    for it, cat in zip(doc["items"], cats):
        it["category"] = cat
    return doc


def test_split_sets_each_categorys_questions():
    doc = quiz("A", "A", "A", "B", None)
    doc["items"][4]["points"] = 7
    doc["point_plan"] = {"auto_split": True,
                         "categories": [{"name": "A", "points": 10}, {"name": "B", "points": 5},
                                        {"name": "C", "points": None}]}
    changed = points.apply_split(doc)
    assert [it["points"] for it in doc["items"]] == [4, 3, 3, 5, 7]
    assert len(changed) == 4 and points.apply_split(doc) == []
    assert points.managed(doc, doc["items"][0]) and not points.managed(doc, doc["items"][4])
    doc["point_plan"]["auto_split"] = False
    doc["items"][0]["points"] = 1
    assert points.apply_split(doc) == [] and not points.managed(doc, doc["items"][0])


def test_read_only_cards_keep_their_points():
    doc = quiz("A", "A")
    kept = item_from_canvas(OLD_FILL)
    kept["category"] = "A"
    doc["items"].append(kept)
    doc["point_plan"] = {"auto_split": True, "categories": [{"name": "A", "points": 9}]}
    points.apply_split(doc)
    assert [it["points"] for it in doc["items"][:2]] == [5, 4] and kept["points"] == 4


def test_tally_and_the_bar_states():
    doc = quiz()                                        # 5 essays, 1 point each
    assert points.tally(doc) == ("none", 5, None)
    doc["gradebook"]["target_points"] = 5
    assert points.tally(doc)[0] == "ok"
    doc["gradebook"]["target_points"] = 20
    assert points.tally(doc) == ("under", 5, 20)
    doc["gradebook"]["target_points"] = 4
    assert points.tally(doc)[0] == "over"


def test_point_checks():
    doc = quiz("A", "A", "A")
    doc["gradebook"]["target_points"] = 20
    soft = [p.message for p in check_quiz(doc) if not p.blocking]
    assert "the questions add up to 5 of the 20 points proposed (15 to go)" in soft
    doc["point_plan"] = {"auto_split": True, "categories": [
        {"name": "A", "points": 2}, {"name": "a", "points": 30}, {"name": "", "points": 2.5}]}
    msgs = " ".join(p.message for p in blocking(check_quiz(doc)))
    assert "can't give each of its 3 questions at least 1" in msgs
    assert "same name" in msgs and "has no name" in msgs and "whole number" in msgs
    soft = " ".join(p.message for p in check_quiz(doc) if not p.blocking)
    assert "'a' has no questions yet" in soft and "more than the proposed total" in soft
    doc["gradebook"]["target_points"] = -3
    assert any("proposed total is a number" in p.message for p in blocking(check_quiz(doc)))


def test_nothing_about_planning_goes_to_canvas():
    doc = quiz("A")
    doc["gradebook"]["target_points"] = 50
    doc["point_plan"] = {"auto_split": True, "categories": [{"name": "A", "points": 6}]}
    points.apply_split(doc)
    out = quiz_to_canvas(doc)
    assert "target_points" not in out and "point_plan" not in str(out)
    assert out["points_possible"] == 10                  # 6 + four 1-point essays
    assert all("category" not in it and "category" not in it["entry"]
               for it in items_to_canvas(doc))
    # a draft without a plan isn't changed by reading it
    bare = new_quiz("x")
    del bare["point_plan"]
    check_quiz(bare)
    points.tally(bare)
    assert "point_plan" not in bare
