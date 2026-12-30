"""What comes back from a model: finding files in it, reading a rubric, saving it as
a new one, and sending only the newest version on. And the instructions from Canvas."""
from __future__ import annotations

import json

import pytest

from painter.canvas.client import Canvas
from painter.domain.html_text import html_to_text
from painter.llm import conversation as cv
from painter.llm import model as m
from painter.llm.connections import Model
from painter.llm.replies import find_files, joined
from painter.rubric.edit import new_rubric as blank
from painter.services import ai_categories as cats
from painter.services import ai_chat as chat
from painter.services import ai_replies as rep
from painter.services.assignment_text import instructions
from painter.services.rubric_authoring import add_draft
from painter.storage.rubricfile import read_rubric_file
from test_formats import example

ANY = Model("m")


def rubric(title="Project 2", points=100, **kw) -> dict:
    return {"schema": "painter.rubric/1", "id": "made-up", "title": title,
            "total_points": points, "categories": [
                {"id": "A", "name": "Code", "scoring": "capped", "cap": 100, "codes": [
                    {"code": "A1", "name": "Doesn't run", "desc": "It stops with an error.",
                     "deduction": {"kind": "fixed", "points": 10}}]}], **kw}


def fenced(doc, before="Here it is.", after="Anything else?") -> str:
    return f"{before}\n\n```json\n{json.dumps(doc, indent=2)}\n```\n\n{after}"


def asked(c, text, reply, category="rubric", stop=m.ENDED, **kw) -> cv.Exchange:
    x = cv.Exchange(cv.new_id(), cv.now(), text, answers=[
        cv.Answer(cv.now(), text=reply, stop=stop)], category=category, **kw)
    c.exchanges.append(x)
    return x


def one(c, x):
    f, = rep.files_in(c, x)
    return f


# ---- finding files -------------------------------------------------------------------
def test_fenced_blocks_are_found_with_their_place():
    text = "a\n```json\n{\"x\": 1}\n```\nb\n~~~\nplain\n~~~\n"
    one_, two = find_files(text)
    assert (one_.text, one_.kind, one_.closed) == ('{"x": 1}', "json", True)
    assert text[one_.start:one_.end] == "```json\n{\"x\": 1}\n```\n" and two.text == "plain"


@pytest.mark.parametrize("text, name", [
    ("```json project-2.json\n{}\n```", "project-2.json"),
    ("```json title=\"C:\\x\\plan.json\"\n{}\n```", "plan.json"),
    ("**lab-4.json**\n\n```json\n{}\n```", "lab-4.json"),
    ("Save this as `../../lab.csv`:\n```\na,b\n```", "lab.csv"),
    ("I changed A1. See http://x.test/a.html:\n```\nx\n```", ""),
    ("It no longer mentions old.json. Then more words follow here\n```\nx\n```", "")])
def test_a_files_name_comes_from_the_fence_or_the_line_above(text, name):
    assert find_files(text)[0].name == name


def test_a_longer_fence_can_hold_a_shorter_one():
    f, = find_files("````markdown\n```json\n{}\n```\n````")
    assert f.text == "```json\n{}\n```"


def test_json_without_a_fence_and_a_block_that_never_ended():
    f, = find_files('Sure:\n{"a": {"b": 2}}\nDone.')
    assert f.text == '{"a": {"b": 2}}' and f.closed
    assert find_files("No {json} here, only {words}.") == []
    f, = find_files('```json\n{"a": ')
    assert not f.closed and f.text == '{"a": '


def test_joining_drops_a_fence_opened_again():
    assert joined("```json\n{\"a\":", "```json\n1}\n```") == ("```json\n{\"a\":1}\n```", 8)
    assert joined("```json\n{\"a\":", " 1}\n```") == ("```json\n{\"a\": 1}\n```", 0)
    assert joined("whole", "```json\n1\n```")[1] == 0


# ---- reading a rubric --------------------------------------------------------------------
def test_a_good_rubric_is_ready():
    r = rep.read_rubric(example("rubric"))
    assert r.state == rep.READY and r.errors == () and r.doc["categories"]


def test_problems_are_said_and_nothing_is_changed():
    r = rep.read_rubric(json.dumps(rubric(points=90)))
    assert r.state == rep.PROBLEMS and "100.00" in r.errors[0] and "90.00" in r.errors[0]
    assert r.doc["total_points"] == 90 and r.doc["categories"][0]["cap"] == 100
    asks = rep.fix_message(r)
    assert r.errors[0] in asks and "same code numbers" in asks


def test_a_misspelled_key_is_named():
    doc = rubric(titel="x")
    code = doc["categories"][0]["codes"][0]
    code["descr"] = code.pop("desc")
    code["deduction"]["max_pts"] = 3
    r = rep.read_rubric(json.dumps(doc))
    notes = " ".join(r.notes)
    assert '"titel" isn\'t a key Painter knows' in notes and 'Was "title" meant?' in notes
    assert 'A1: "descr"' in notes and 'A1: deduction: "max_pts"' in notes


def test_keys_only_painter_writes_are_dropped_and_said():
    doc = rubric(derived_from={"id": "x", "hash": "y"}, tests=[{"name": "t"}])
    doc["categories"][0]["retired"] = ["A9"]
    doc["categories"][0]["codes"][0]["aliases"] = ["Z1"]
    r = rep.read_rubric(json.dumps(doc))
    assert r.state == rep.READY
    assert not {"derived_from", "tests"} & set(r.doc) and "retired" not in r.doc["categories"][0]
    assert "aliases" not in r.doc["categories"][0]["codes"][0]
    assert sum("only Painter writes it" in n for n in r.notes) == 4


@pytest.mark.parametrize("text, why", [
    ("{\"a\": 1,}", "isn't valid JSON"), ("{\"a\": 1}", "no list of categories"),
    ("[1]", "no list of categories"), ("{\"categories\": [1]}", "isn't a rubric"),
    ("{\"schema\": \"painter.rubric/9\", \"categories\": []}", "newer format"),
    ("[" * 100000, "isn't valid JSON")])
def test_what_isnt_a_rubric_says_why(text, why):
    r = rep.read_rubric(text)
    assert r.state == rep.NOT_ONE and why in r.why and "whole rubric" in rep.fix_message(r)


# ---- the files in an answer ------------------------------------------------------------------
def test_an_answer_in_general_isnt_read_as_a_rubric_until_asked():
    c = cv.start()
    x = asked(c, "Hi", fenced(rubric()), category="")
    assert one(c, x).rubric is None
    x.read_as = "rubric"
    assert one(c, x).rubric.state == rep.READY


def test_small_snippets_get_no_card_in_general():
    c = cv.start()
    assert rep.files_in(c, asked(c, "Hi", "```\nx = 1\n```", category="")) == []


def test_the_text_shown_has_a_line_where_the_file_was():
    c = cv.start()
    x = asked(c, "Hi", fenced(rubric()))
    shown = rep.shown_text(x, rep.files_in(c, x))
    assert "Here it is." in shown and "Anything else?" in shown and "below" in shown
    assert "categories" not in shown


def halves(again=""):
    whole = fenced(rubric())
    at = whole.index('"cap"')
    return whole[:at], again + whole[at:]


@pytest.mark.parametrize("again", ["", "```json\n"])
def test_a_rubric_cut_in_two_is_read_once_the_rest_has_come(again):
    c = cv.start()
    a, b = halves(again)
    first = asked(c, "Draft", a, stop=m.CUT_OFF)
    assert not one(c, first).found.closed and not one(c, first).is_version
    second = asked(c, "Continue", b, continues=True)
    f = one(c, second)
    assert f.rubric.state == rep.READY and f.joined
    assert rep.versions(c) == [(second, f)]


def test_a_continuation_that_starts_over_is_read_by_itself():
    c = cv.start()
    asked(c, "Draft", halves()[0], stop=m.CUT_OFF)
    second = asked(c, "Continue", fenced(rubric("Again")), continues=True)
    assert one(c, second).rubric.doc["title"] == "Again" and not one(c, second).joined


# ---- only the newest goes on ----------------------------------------------------------------------
def sent(c, text="Next"):
    x = chat.next_exchange(c, text)
    return cv.messages(c, ANY, x, rep.trim(c))


def test_earlier_versions_are_left_out_of_what_is_sent():
    c = cv.start()
    asked(c, "Draft", fenced(rubric("First")))
    asked(c, "Again", fenced(rubric("Second"), after="Changed the title."))
    got = [x.text for x in sent(c)]
    assert "First" not in str(got) and "Here it is." in got[1] and "Anything else?" in got[1]
    assert "earlier version of the rubric" in got[1]
    assert '"title": "Second"' in got[3]
    assert "First" in c.exchanges[0].answers[0].text               # the history keeps it
    c.newest_only = False
    assert "First" in str([x.text for x in sent(c)])


def test_an_earlier_version_in_two_halves_is_left_out_of_both():
    c = cv.start()
    a, b = halves("```json\n")
    asked(c, "Draft", a, stop=m.CUT_OFF)
    asked(c, "Continue", b, continues=True)
    assert "It stops with an error" in str(sent(c))                # it's the newest so far
    asked(c, "Again", fenced(rubric("Second")))
    got = [x.text for x in sent(c)]
    assert got[1].startswith("Here it is.") and "painter.rubric/1" not in got[1]
    assert "Doesn't run" not in got[3] and got[3].endswith("Anything else?")
    assert "```" not in got[1] + got[3]


def test_the_newest_goes_even_when_its_message_is_left_out():
    c = cv.start()
    asked(c, "Draft", fenced(rubric("First"))).included = False
    got = sent(c)
    assert len(got) == 1 and '"title": "First"' in got[0].text and "Newest" in got[0].text


def test_two_suggestions_in_the_newest_answer_both_go():
    c = cv.start()
    asked(c, "Two", fenced(rubric("Strict")) + "\n" + fenced(rubric("Kind")))
    assert len(rep.versions(c)) == 2
    assert "Strict" in str(sent(c)) and "Kind" in str(sent(c))


def test_starting_fresh_takes_the_newest_version_until_there_is_a_newer():
    c = cv.start(category="rubric")
    cats.choose(c, "rubric")
    asked(c, "Draft", fenced(rubric("First")))
    asked(c, "Again", fenced(rubric("Second")))
    new = chat.fresh(c)
    assert [f.role for f in new.waiting] == ["format", "newest"] and new.category == "rubric"
    assert "Second" in sent(new)[0].text and "First" not in sent(new)[0].text
    x = asked(new, "Go", fenced(rubric("Third")))
    x.files, new.waiting = new.waiting, []
    assert "Second" not in str(sent(new)) and "Third" in str(sent(new))
    assert len([f for f in chat.fresh(new).waiting if f.role == "newest"]) == 1


# ---- the category ------------------------------------------------------------------------------------
def test_general_adds_nothing_to_the_message():
    c = cv.start()
    assert sent(c, "Hello")[0].text == "Hello"


def test_the_rubric_category_brings_its_format_and_a_header():
    c = cv.start()
    cats.choose(c, "rubric")
    cats.choose(c, "rubric")
    assert [f.role for f in c.waiting] == ["format"]
    text = sent(c, "Draft one")[0].text
    assert "# Painter rubric format" in text and "Rules that are easy to miss" in text
    head = text[text.index("Category: "):]
    assert head.splitlines()[:3] == ["Category: Rubric", "Format: painter.rubric/1",
                                     "Files: Painter rubric format.md"]
    assert head.endswith("---\nDraft one")
    assert [i.role for i in cats.missing(c)] == ["instructions", "older"]
    cats.choose(c, "")
    assert c.waiting == [] and cats.missing(c) == []


def test_choosing_it_again_ticks_the_document_that_went_before():
    c = cv.start()
    cats.choose(c, "rubric")
    x = asked(c, "Draft", "ok")
    x.files, c.waiting = c.waiting, []
    x.files[0].included = False
    cats.choose(c, "")
    cats.choose(c, "rubric")
    assert c.waiting == [] and x.files[0].included


def test_a_category_from_a_later_painter_is_general():
    assert cats.category("poem").name == "" and rep.files_in(
        cv.start(), cv.Exchange("1", "", "", category="poem")) == []


# ---- into the rubric folder -----------------------------------------------------------------------------
def test_a_draft_becomes_a_new_file_with_an_id_of_its_own(tmp_path):
    doc = rep.read_rubric(json.dumps(rubric(points=90))).doc
    a = add_draft(tmp_path, doc, "SI105-AY27-2")
    b = add_draft(tmp_path, doc, "SI105-AY27-2")
    ids = [read_rubric_file(p).rubric.id for p in (a, b)]
    assert ids == ["SI105-AY27-2-project-2", "SI105-AY27-2-project-2-2"] and a != b
    assert doc["id"] == "made-up"
    assert read_rubric_file(a).errors                              # problems and all


def test_without_a_course_the_id_keeps_the_drafts_own_course_and_term(tmp_path):
    doc = {**blank("SI105-AY27-2-x", "Lab 4").doc}
    assert read_rubric_file(add_draft(tmp_path, doc)).rubric.id == "SI105-AY27-2-lab-4"
    long = {**blank("x", "word " * 40).doc}
    ids = [read_rubric_file(add_draft(tmp_path, long)).rubric.id for _ in range(3)]
    assert len(set(ids)) == 3 and all(len(i) <= 60 for i in ids)


# ---- the instructions from Canvas ------------------------------------------------------------------------
def test_a_page_becomes_text_a_model_can_follow():
    text, links = html_to_text(
        "<h2>Task</h2><p>Write a&nbsp;<b>program</b>.<br>Then test it.</p><ol><li>Plan<ul>"
        "<li>why</li></ul></li><li>Code</li></ol><table><tr><th>Part</th><th>Points</th></tr>"
        "<tr><td>Code</td><td>50</td></tr></table><script>bad()</script><style>x{}</style>"
        "<p>See <a href='https://x.test/courses/1/files/22'>the data</a> "
        "<img src='a.png' alt='A chart'></p>")
    assert text.startswith("Task\n\nWrite a program.\nThen test it.")
    assert "1. Plan\n  - why\n2. Code" in text and "Part | Points\n" in text
    assert "Code | 50" in text and "bad" not in text and "x{}" not in text
    assert "the data (https://x.test/courses/1/files/22)" in text and "[Picture: A chart]" in text
    assert links == [("the data", "https://x.test/courses/1/files/22")]
    assert html_to_text("") == ("", []) and html_to_text("plain & simple")[0] == "plain & simple"


def test_instructions_have_the_points_and_no_dates_or_students(fake_canvas):
    fake_canvas.assignments[0]["description"] = (
        "<p>Write an essay. <a href='/courses/100/files/9'>Data</a></p>")
    got = instructions(Canvas("https://canvas.test", "t"), 100, 7001)
    assert got.text == ("Assignment: DATE Scenario\nPoints: 10\n\nWrite an essay. "
                        "Data (/courses/100/files/9)")
    assert got.linked_files == ("Data",) and "2026" not in got.text
    assert instructions(Canvas("https://canvas.test", "t"), 100, 7002).text == ""
