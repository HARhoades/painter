"""What changed, in words (quiz.changes): the push plan's descriptions."""
from datetime import datetime

from painter.quiz.changes import changes, name_of, text_change


def local(iso: str) -> str:
    d = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone()
    return d.strftime("%a %d %b %Y, %H:%M").replace(" 0", " ", 1)


def test_names_are_words_not_payload_paths():
    assert name_of("entry.item_body") == "the question text"
    assert name_of("entry.interaction_data.choices.0.item_body") == "the answer options"
    assert name_of("quiz_settings.result_view_settings.display_items") == \
        "what students see after submitting"
    assert name_of("points_possible") == "the points"
    assert name_of("entry.some_new_canvas_key") == "“some new canvas key” (a detail Canvas keeps)"


def test_simple_values_dates_and_the_time_limit():
    old = {"title": "Week 2", "due_at": "2026-12-01T04:59:00Z", "points_possible": 10.0,
           "quiz_settings": {"shuffle_questions": False, "has_time_limit": False,
                             "session_time_limit_in_seconds": None}}
    new = {"title": "Week 2 quiz", "due_at": "2026-12-02T04:59:00Z", "points_possible": 12,
           "quiz_settings": {"shuffle_questions": True, "has_time_limit": True,
                             "session_time_limit_in_seconds": 2700}}
    assert changes(new, old) == [
        f"the due date: from {local('2026-12-01T04:59:00Z')} to {local('2026-12-02T04:59:00Z')}",
        "the points: from 10 to 12",
        "the time limit: from no limit to 45 min",     # said once, not for both keys
        "shuffling the questions: from off to on",
        "the title: from “Week 2” to “Week 2 quiz”",
    ]
    assert changes({"due_at": None}, {"due_at": "2026-12-01T04:59:00Z"}) == [
        f"the due date: from {local('2026-12-01T04:59:00Z')} to none"]
    assert changes({"quiz_settings": {"session_time_limit_in_seconds": 1800}},
                   {"quiz_settings": {"session_time_limit_in_seconds": 2700}}) == [
        "the time limit: from 45 min to 30 min"]


def test_text_changes_show_the_words_that_changed():
    old = "<p>Download Q2_Ver_1.xlsx. Complete the three tasks on their worksheets.</p>"
    assert text_change(old, old.replace("three", "four")) == \
        "“…Q2_Ver_1.xlsx. Complete the three” became “…Q2_Ver_1.xlsx. Complete the four”"
    assert text_change(old, old.replace("<p>", "<p><strong>").replace("</p>",
                                                                       "</strong></p>")) \
        == "formatting only (the words are the same)"
    assert text_change("<p>A b c</p>", "<p>A b c d</p>") == "added “d” after “A b c”"
    assert text_change("<p>A b c d</p>", "<p>A b c</p>") == "removed “d” after “A b c”"
    assert text_change("<p>x y</p>", "<p>New x y</p>") == "added “New” at the start"
    assert text_change("<p>a b c d e f</p>", "<p>a b c d e f g</p>") == \
        "added “g” after “…d e f”"
    many = text_change("<p>one two three four five six seven eight</p>",
                       "<p>ONE two three four five six seven EIGHT</p>")
    assert many == "“one” became “ONE”, and 1 other place"
    long = text_change("<p>x</p>", "<p>" + " ".join(f"w{n}" for n in range(30)) + "</p>")
    assert long.startswith("“x” became “w0 w1") and long.endswith("w9…”")


def test_answer_options_name_the_choice_that_changed():
    old = {"entry": {"interaction_data": {"choices": [
        {"id": "a1b2c3d4-0001", "item_body": "<p>Hamlet</p>"},
        {"id": "a1b2c3d4-0002", "item_body": "<p>Claudius</p>"}]}}}
    new = {"entry": {"interaction_data": {"choices": [
        {"id": "a1b2c3d4-0001", "item_body": "<p>Hamlet</p>"},
        {"id": "a1b2c3d4-0002", "item_body": "<p>Polonius</p>"}]}}}
    assert changes(new, old) == ["the answer options: “Claudius” became “Polonius”"]
    added = {"entry": {"interaction_data": {"choices": old["entry"]["interaction_data"][
        "choices"] + [{"id": "a1b2c3d4-0003", "item_body": "<p>Laertes</p>"}]}}}
    assert changes(added, old) == ["the answer options: added “Laertes”"]
    key_only = {"entry": {"scoring_data": {"value": "a1b2c3d4-0002"}}}
    assert changes(key_only, {"entry": {"scoring_data": {"value": "a1b2c3d4-0001"}}}) == [
        "the correct answer: changed (settings, not wording)"]
