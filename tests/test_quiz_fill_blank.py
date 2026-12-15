"""Fill in the blank (rich-fill-blank): typed answers and dropdowns."""
import copy

import pytest

from painter.quiz import types
from painter.quiz.items import copy_item, item_from_canvas, item_to_canvas, new_item, read_only
from painter.quiz.types import rich_fill_blank as rfb
from painter.quiz.validate import blocking, check_item
from test_quiz_documents import canonical, without_server_keys

# Shapes from the New Quiz Items API appendix (rich-fill-blank). item_body's
# blank spans are Painter's reading; the appendix doesn't show item_body.
FILL = {
    "id": "50", "position": 1, "status": "mutable", "entry_type": "Item",
    "points_possible": 3, "stimulus_quiz_entry_id": None,
    "entry": {
        "title": "Colours", "interaction_type_slug": "rich-fill-blank",
        "item_body": '<p>Roses are <span id="blank_f1"></span>, violets are '
                     '<span id="blank_f2"></span>; Hamlet is the prince of '
                     '<span id="blank_f3"></span>.</p>',
        "interaction_data": {
            "blanks": [
                {"id": "f1", "answer_type": "openEntry"},
                {"id": "f2", "answer_type": "openEntry"},
                {"id": "f3", "answer_type": "dropdown", "choices": [
                    {"id": "d1", "position": 1, "item_body": "Denmark"},
                    {"id": "d2", "position": 2, "item_body": "Norway"}]}],
            "word_bank_choices": [], "reuse_word_bank_choices": False},
        "properties": {"shuffle_rules": {"blanks": {"children": {
            "0": {"children": None}, "1": {"children": None},
            "2": {"children": {"choices": {"shuffled": True}}}}}}},
        "scoring_data": {
            "value": [
                {"id": "f1", "scoring_data": {"value": ["red", "crimson"], "blank_text": "red"},
                 "scoring_algorithm": "TextInChoices"},
                {"id": "f2", "scoring_data": {"value": "blue", "blank_text": "blue",
                                              "ignore_case": True, "edit_distance": "1"},
                 "scoring_algorithm": "TextCloseEnough"},
                {"id": "f3", "scoring_data": {"value": "d1", "blank_text": "Denmark"},
                 "scoring_algorithm": "Equivalence"}],
            "working_item_body": "<p>Roses are `red`, violets are `blue`; Hamlet is the "
                                 "prince of `Denmark`.</p>"},
        "scoring_algorithm": "MultipleMethods",
        "feedback": {"correct": "<p>Yes.</p>"},
    }}

WORD_BANK = copy.deepcopy(FILL)
WORD_BANK["entry"]["interaction_data"]["blanks"][0] = {"id": "f1", "answer_type": "wordbank",
                                                       "choices": None}
WORD_BANK["entry"]["interaction_data"]["word_bank_choices"] = [
    {"id": "w1", "item_body": "red"}, {"id": "w2", "item_body": "green"}]
WORD_BANK["entry"]["properties"]["shuffle_rules"]["blanks"]["children"]["0"] = \
    {"children": {"choices": {"shuffled": False}}}
WORD_BANK["entry"]["scoring_data"]["value"][0] = {
    "id": "f1", "scoring_data": {"value": "red", "blank_text": "red", "choice_id": "w1"},
    "scoring_algorithm": "TextEquivalence"}


def test_one_picker_entry_with_every_blank_kind():
    assert types.editable("rich-fill-blank") and "rich-fill-blank" in types.PICKER
    assert not [k for k in types.PICKER if ":" in k]
    assert new_item("rich-fill-blank")["body"] == {"blanks": [], "word_bank": [],
                                                   "reuse_word_bank": False}


def test_what_the_card_says():
    item = item_from_canvas(FILL)
    assert item["stem_html"] == ("<p>Roses are [[red]], violets are [[blue]]; Hamlet is "
                                 "the prince of [[Denmark]].</p>")
    b1, b2, b3 = item["body"]["blanks"]
    assert (b1["kind"], b1["match"], b1["answers"]) == ("open", "exact", ["red", "crimson"])
    assert (b2["match"], b2["answers"], b2["ignore_case"]) == ("close", ["blue"], True)
    assert b3["kind"] == "dropdown" and b3["shuffle"]
    assert [(c["text"], c["correct"]) for c in b3["choices"]] == \
        [("Denmark", True), ("Norway", False)]
    assert blocking(check_item(item)) == []


@pytest.mark.parametrize("qi", [FILL, WORD_BANK], ids=["typed-dropdown", "word-bank"])
def test_canvas_round_trip_keeps_everything(qi):
    item = item_from_canvas(qi)
    assert not read_only(item)
    assert item_to_canvas(item) == canonical(qi)
    again = item_from_canvas({**item_to_canvas(item), "id": "9"}, item_id=item["id"])
    assert again == item


def test_word_bank_card():
    item = item_from_canvas(WORD_BANK)
    body = item["body"]
    assert body["word_bank"] == [{"id": "w1", "text": "red"}, {"id": "w2", "text": "green"}]
    assert body["blanks"][0] == {"id": "f1", "kind": "wordbank", "answer": "w1",
                                 "shuffle": False}
    assert blocking(check_item(item)) == []
    body["word_bank"].pop()                                   # green was the only wrong word
    assert any("giveaway" in p.message for p in check_item(item) if not p.blocking)
    body["word_bank"].append({"id": "w3", "text": "Red"})
    assert any("same word twice" in p.message for p in blocking(check_item(item)))
    body["blanks"][0]["answer"] = "gone"
    assert any("choose its answer from the word bank" in p.message
               for p in blocking(check_item(item)))


def test_two_blanks_sharing_a_word_need_reuse():
    item = new_item("rich-fill-blank")
    item["stem_html"] = "<p>[[to]] be or not [[to]] be</p>"
    bank = item["body"]["word_bank"]
    a = rfb.new_blank("wordbank", "to", bank)
    b = rfb.new_blank("wordbank", "to", bank, taken={a["answer"]})
    assert a["answer"] != b["answer"] and len(bank) == 2       # two "to"s: allowed
    assert any("same word twice" in p.message for p in blocking(check_item(
        {**item, "body": {**item["body"], "blanks": [a, b]}})))
    b["answer"] = a["answer"]
    bank.pop()
    bank.append({"id": "x", "text": "is"})
    item["body"]["blanks"] = [a, b]
    assert any("use the same word" in p.message for p in blocking(check_item(item)))
    item["body"]["reuse_word_bank"] = True
    assert blocking(check_item(item)) == []
    entry = item_to_canvas(item)["entry"]
    assert entry["interaction_data"]["reuse_word_bank_choices"] is True
    assert entry["interaction_data"]["word_bank_choices"] == [
        {"id": a["answer"], "item_body": "to"}, {"id": "x", "item_body": "is"}]
    assert entry["scoring_data"]["value"][1]["scoring_data"] == {
        "value": "to", "choice_id": a["answer"], "blank_text": "to"}
    assert entry["interaction_data"]["blanks"][1] == {"id": b["id"], "answer_type": "wordbank",
                                                      "choices": None}


def test_unknown_keys_in_a_blank_are_kept():
    qi = copy.deepcopy(FILL)
    qi["entry"]["interaction_data"]["blanks"][0]["future"] = 1
    qi["entry"]["scoring_data"]["value"][1]["scoring_data"]["new_flag"] = True
    sent = item_to_canvas(item_from_canvas(qi))["entry"]
    assert sent["interaction_data"]["blanks"][0]["future"] == 1
    assert sent["scoring_data"]["value"][1]["scoring_data"]["new_flag"] is True


def test_text_equivalence_open_blank_goes_back_as_it_came():
    qi = copy.deepcopy(FILL)
    qi["entry"]["scoring_data"]["value"][0] = {
        "id": "f1", "scoring_data": {"value": "red", "blank_text": "red"},
        "scoring_algorithm": "TextEquivalence"}
    item = item_from_canvas(qi)
    assert item["body"]["blanks"][0]["answers"] == ["red"]
    assert item_to_canvas(item) == canonical(qi)


@pytest.mark.parametrize("change", [
    lambda e: e.update(copy.deepcopy(WORD_BANK["entry"]),                      # answer not
                       interaction_data={**WORD_BANK["entry"]["interaction_data"],  # in bank
                                         "word_bank_choices": []}),
    lambda e: e["scoring_data"]["value"][0].update(scoring_algorithm="Formula"),
    lambda e: e["scoring_data"].update(working_item_body="<p>`only one`</p>"),
    lambda e: e["interaction_data"].update(blanks=[]),
])
def test_what_painter_cannot_edit_is_kept_whole(change):
    qi = copy.deepcopy(FILL)
    change(qi["entry"])
    item = item_from_canvas(qi)
    assert read_only(item) and item["type"] == "rich-fill-blank"
    assert item_to_canvas(item) == without_server_keys(qi)


def test_a_new_card_built_in_painter():
    item = new_item("rich-fill-blank")
    item["stem_html"] = "<p>The [[cat]] sat on the [[mat]].</p>"
    item["body"]["blanks"] = rfb.sync_blanks(item["stem_html"], [], "open")
    item["body"]["blanks"][1] = rfb.new_blank("dropdown", "mat")
    item["body"]["blanks"][1]["choices"][1]["text"] = "hat"
    assert blocking(check_item(item)) == []
    entry = item_to_canvas(item)["entry"]
    a, b = item["body"]["blanks"]
    assert entry["item_body"] == (f'<p>The <span id="blank_{a["id"]}"></span> sat on the '
                                  f'<span id="blank_{b["id"]}"></span>.</p>')
    assert entry["scoring_data"]["working_item_body"] == "<p>The `cat` sat on the `mat`.</p>"
    assert entry["scoring_algorithm"] == "MultipleMethods"
    s1, s2 = entry["scoring_data"]["value"]
    assert s1["scoring_algorithm"] == "TextInChoices" and s1["scoring_data"]["value"] == ["cat"]
    assert s2 == {"id": b["id"], "scoring_algorithm": "Equivalence",
                  "scoring_data": {"value": b["choices"][0]["id"], "blank_text": "mat"}}
    assert entry["interaction_data"]["blanks"][1]["choices"][1] == \
        {"id": b["choices"][1]["id"], "position": 2, "item_body": "hat"}
    assert entry["properties"]["shuffle_rules"]["blanks"]["children"] == {
        "0": {"children": None}, "1": {"children": {"choices": {"shuffled": True}}}}


def test_blanks_follow_the_question_text():
    stem = "<p>[[red]] and [[blue]]</p>"
    blanks = rfb.sync_blanks(stem, [])
    assert [b["kind"] for b in blanks] == ["open", "open"]
    red, blue = rfb.new_blank("dropdown", "red"), rfb.new_blank("wordbank", "blue", bank := [])
    blanks = [red, blue]
    # swapped in the text: each blank follows its word (a word bank blank's word too)
    assert rfb.sync_blanks("<p>[[blue]] and [[red]]</p>", blanks, bank) == [blue, red]
    # a marker's text edited: the blank in that place keeps its settings
    assert rfb.sync_blanks("<p>[[red]] and [[navy]]</p>", blanks)[1] is blue
    # one removed, one added
    out = rfb.sync_blanks("<p>[[blue]] [[green]] [[x]]</p>", blanks, bank)
    assert out[0] is blue and out[1] is red and out[2]["kind"] == "open"
    assert rfb.sync_blanks("<p>no blanks</p>", blanks) == []


@pytest.mark.parametrize("change, words", [
    (lambda i: i.update(stem_html="<p>No blanks here</p>"), "no blanks yet"),
    (lambda i: i["body"]["blanks"].pop(), "has 3 blank(s) but 2"),
    (lambda i: i.update(stem_html=i["stem_html"].replace("[[red]]", "[[<b>red</b>]]")),
     "formatting inside"),
    (lambda i: i.update(stem_html=i["stem_html"].replace("[[red]]", "[[ ]]")), "is empty"),
    (lambda i: i.update(stem_html=i["stem_html"] + "<p>`x`</p>"), "Canvas uses `"),
    (lambda i: i["body"]["blanks"][0].update(answers=[]), "needs an accepted answer"),
    (lambda i: i["body"]["blanks"][1].update(edit_distance=-2), "letters allowed off"),
    (lambda i: i["body"]["blanks"][2]["choices"].pop(), "at least 2 choices"),
    (lambda i: i["body"]["blanks"][2]["choices"][1].update(correct=True), "exactly one"),
    (lambda i: i["body"]["blanks"][2]["choices"][1].update(text="denmark"), "the same"),
    (lambda i: i["body"]["blanks"][2]["choices"][1].update(text=" "), "choice is empty"),
])
def test_problems(change, words):
    item = item_from_canvas(FILL)
    change(item)
    found = blocking(check_item(item))
    assert any(words in p.message for p in found), [p.message for p in found]


def test_heads_ups():
    item = item_from_canvas(FILL)
    item["body"]["blanks"][1]["answers"] = ["blue", "azure"]
    item["body"]["blanks"][2]["choices"][0]["correct"] = False
    item["body"]["blanks"][2]["choices"][1]["correct"] = True
    soft = [p.message for p in check_item(item) if not p.blocking]
    assert any("only the first answer" in m for m in soft)
    assert any('shows [[Denmark]] but the answer is "Norway"' in m for m in soft)
    assert blocking(check_item(item)) == []


def test_duplicate_gets_new_blank_and_choice_ids():
    item = item_from_canvas(FILL)
    dup = copy_item(item)
    old = {b["id"] for b in item["body"]["blanks"]} | \
        {c["id"] for c in item["body"]["blanks"][2]["choices"]}
    new = {b["id"] for b in dup["body"]["blanks"]} | \
        {c["id"] for c in dup["body"]["blanks"][2]["choices"]}
    assert not old & new and len(new) == 5
    entry = item_to_canvas(dup)["entry"]
    assert entry["scoring_data"]["value"][2]["scoring_data"]["value"] == \
        dup["body"]["blanks"][2]["choices"][0]["id"]
