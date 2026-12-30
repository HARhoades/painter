"""Saved prompts, groups, and earlier versions of a conversation: without the window."""
from __future__ import annotations

import json

import pytest

from painter.errors import InvalidInput, LibraryUnavailable
from painter.llm import conversation as cv
from painter.llm import model as m
from painter.services import ai_chat as chat
from painter.services import ai_prompts as ap
from painter.services.ai_categories import CATEGORIES
from painter.storage import promptlib as lib
from painter.storage.chats import ChatStore
from painter.storage.promptlib import Prompt

PLACE = {"course_id": 100, "course": "AI105", "assignment_id": 7, "assignment": "Lab {points}",
         "points": 50.0}


# ---- prompts ------------------------------------------------------------------------------
def test_a_prompt_comes_back_as_it_was_saved(tmp_path):
    p = Prompt("Tone check: polite?", "Line one\n\n---\nstill the text {course}", "rubric",
               ("instructions",))
    path = lib.save(tmp_path, p)
    got, = lib.saved(tmp_path)
    assert (got.name, got.text, got.category, got.attach, got.path) == \
        (p.name, p.text, p.category, p.attach, path)
    assert path.parent == tmp_path and path.suffix == ".md"


def test_the_one_that_ships_asks_for_what_a_draft_needs():
    p, = [p for p in lib.shipped() if p.name == "Draft a rubric"]
    assert p.category in CATEGORIES and ap.asks_for_assignment(p) and p.path is None
    assert ap.to_fill(p.text) == ["{assignment}", "{course}", "{points}"]
    text = ap.fill(p.text, PLACE)
    assert text.startswith("Draft a rubric for Lab {points} in AI105, worth 50 points.")


def test_yours_takes_the_place_of_one_that_ships(tmp_path):
    lib.save(tmp_path, Prompt("draft a RUBRIC", "Mine"))
    assert [p.text for p in lib.every(tmp_path) if p.name.casefold() == "draft a rubric"] == ["Mine"]
    assert lib.every("") == lib.shipped()


def test_a_name_is_used_once_unless_replaced(tmp_path):
    a = lib.save(tmp_path, Prompt("Check", "One"))
    a.write_text(a.read_text().replace("name:", "owner: me\nname:"), encoding="utf-8")
    with pytest.raises(lib.PromptExists):
        lib.save(tmp_path, Prompt("check", "Two"))
    assert lib.save(tmp_path, Prompt("check", "Two"), replace=True) == a
    assert "owner: me" in a.read_text() and lib.saved(tmp_path)[0].text == "Two"
    b = lib.save(tmp_path, Prompt("Check?", "Three"))
    assert b != a and len(lib.saved(tmp_path)) == 2


def test_other_files_arent_listed_and_bad_ones_say_why(tmp_path):
    (tmp_path / "README.md").write_text("# Our prompts")
    (tmp_path / "rule.md").write_text("---\ntitle: x\n---\nHello")
    (tmp_path / "new.md").write_text("---\nformat: painter.prompt/2\n---\nHello")
    (tmp_path / "empty.md").write_text("---\nformat: painter.prompt/1\n---\n")
    (tmp_path / "odd.md").write_bytes(b"\xff\xfe\x00")
    (tmp_path / "typed.md").write_bytes(
        "\ufeff---\r\nFormat: painter.prompt/1\r\n---\r\nHello\r\n".encode())
    got = {p.name: p.problem for p in lib.saved(tmp_path)}
    assert set(got) == {"new", "empty", "odd", "typed"} and got["typed"] == ""
    assert "newer" in got["new"] and "no message" in got["empty"]


def test_no_folder_no_name_no_text(tmp_path):
    with pytest.raises(LibraryUnavailable):
        lib.saved(tmp_path / "gone")
    for p in (Prompt("  ", "x"), Prompt("x", " \n")):
        with pytest.raises(InvalidInput):
            lib.save(tmp_path, p)
    assert lib.save(tmp_path, Prompt("../../x", "y")).parent == tmp_path


def test_what_isnt_known_stays_to_be_seen():
    assert ap.fill("{assignment} {points} {other}", {"assignment": "Lab"}) == \
        "Lab {points} {other}"
    assert ap.fill("{points}", {"points": 0.0}) == "0"


# ---- groups ---------------------------------------------------------------------------------
def talk(store, group=None, sent=0, **kw):
    c = cv.start(title="T", group=group or {}, **kw)
    x = cv.Exchange(cv.new_id(), cv.now(), "Hi")
    x.answers = [cv.Answer(cv.now(), shown="M", text="Yes", usage=m.Usage(sent, 5))]
    c.exchanges = [x]
    store.save(c)
    return c


def test_a_groups_totals_and_moving_between_groups(tmp_path):
    store = ChatStore(tmp_path)
    g = ap.new_group("P2", PLACE)
    a, b = talk(store, g, 100), talk(store, g, 200)
    c = talk(store, None, 1000)
    assert ap.totals(store.list(), "P2") == (300, 10)
    store.put_in_group(c.id, g)
    store.put_in_group(a.id, {})
    assert ap.totals(store.list(), "P2") == (1200, 10) and store.load(c.id).group == g
    assert list(ap.groups(store.list())) == ["P2"] and store.load(b.id) == b


def test_the_assignments_group_is_suggested_else_a_new_one():
    mine = ap.new_group("Project work", PLACE)
    assert ap.suggested(PLACE, {}, {"Project work": mine}) == mine
    assert ap.suggested(PLACE, {}, {})["name"] == "Lab {points}"
    other = {"name": "Lab {points}", "course_id": 5, "assignment_id": 1}
    assert ap.suggested(PLACE, {}, {other["name"]: other})["name"] == "Lab {points} (AI105)"
    assert ap.suggested(PLACE, mine, {}) == {} == ap.suggested({}, {}, {})


def test_odd_data_in_a_file_doesnt_break_the_list(tmp_path):
    store = ChatStore(tmp_path)
    c = talk(store, None, 10)
    path = tmp_path / c.id / "conversation.json"
    d = json.loads(path.read_text())
    d.update(group="x", replaced=7)
    d["exchanges"].append({"answers": [{"usage": {"sent": "many"}}, 3]})
    path.write_text(json.dumps(d))
    s, = store.list()
    assert s.group == {} and s.sent == 10


# ---- edit and resend ---------------------------------------------------------------------------
def asked(c, text, reply="Fine.", files=(), approved=True, shown="M"):
    x = chat.next_exchange(c, text)
    x.id, x.files = cv.new_id(), list(c.waiting) + list(files)
    c.waiting = []
    x.answers = [cv.Answer(cv.now(), model="m", shown=shown, approved=approved, text=reply,
                           usage=m.Usage(10, 2))]
    c.exchanges.append(x)
    return x


def text_file(name, text):
    return cv.Attachment(cv.new_id(), name, m.FILE_TEXT, text)


def test_a_changed_message_keeps_its_files_and_the_old_version(tmp_path):
    c = cv.start()
    a = asked(c, "First")
    b = asked(c, "Second", files=[text_file("b.txt", "BBB")])
    asked(c, "Third", files=[text_file("c.txt", "CCC")], approved=False, shown="Bad one")
    cv.rewind(c, b)
    assert [x.text for x in c.exchanges] == ["First"] and [f.name for f in c.waiting] == ["b.txt"]
    asked(c, "Second, better")
    old, = c.versions
    assert [x.text for x in cv.version_of(c, old)] == ["First", "Second", "Third"]
    store = ChatStore(tmp_path)
    store.save(c)
    again = store.load(c.id)
    assert again == c
    assert [f.text for f in again.replaced[-1].files] == ["CCC"]          # its file is kept
    assert store.list()[0].sent == 40 and c.totals[0] == 40               # it was sent too
    assert c.unapproved() == ["Bad one"]                                  # and received
    sent = chat.request_text(c, None, "Next")
    assert "Third" not in sent and "CCC" not in sent and sent.count("BBB") == 1
    assert c.exchanges[0] is a


def test_going_back_swaps_the_two_and_nothing_is_lost(tmp_path):
    c = cv.start()
    one = asked(c, "One")
    cv.rewind(c, one)
    asked(c, "One, changed")
    asked(c, "Two")
    cv.go_back(c, c.versions[0])
    assert [x.text for x in c.exchanges] == ["One"]
    assert [[x.text for x in cv.version_of(c, v)] for v in c.versions] == [["One, changed", "Two"]]
    cv.go_back(c, c.versions[0])
    assert [x.text for x in c.exchanges] == ["One, changed", "Two"] and len(c.replaced) == 1


def test_every_version_stays_readable_however_often_one_is_changed():
    c = cv.start()
    for word in "ABCD":
        asked(c, word)
    cv.rewind(c, c.exchanges[2])
    asked(c, "C2")
    cv.rewind(c, c.exchanges[0])
    asked(c, "A2")
    assert [[x.text for x in cv.version_of(c, v)] for v in c.versions] == \
        [["A", "B", "C", "D"], ["A", "B", "C2"]]
    assert "===== You =====\nC2" in cv.as_read(cv.version_of(c, c.versions[1]))


def test_the_open_rubric_still_goes_after_changing_an_earlier_message():
    c = cv.start(about="rubric:p2")
    chat.offer(c, "Mine.json", "state one")
    a = asked(c, "A")
    chat.offer(c, "Mine.json", "state two")
    asked(c, "B")
    chat.offer(c, "Mine.json", "state three")
    cv.rewind(c, a)
    chat.offer(c, "Mine.json", "state three")
    sent = chat.request_text(c, None, "A2")
    assert "state three" in sent and "state one" not in sent and len(c.waiting) == 1
    asked(c, "A2")
    cv.go_back(c, c.versions[0])
    chat.offer(c, "Mine.json", "state two")
    sent = chat.request_text(c, None, "C")
    assert sent.count("state two") == 1 and "state one" not in sent and "state three" not in sent
