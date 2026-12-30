"""A conversation beside a screen: what is open there goes as it is now, each answer is
judged by the version it was given, and an empty conversation isn't kept."""
from __future__ import annotations

from painter.llm import conversation as cv
from painter.llm import model as m
from painter.llm.connections import Model
from painter.services import ai_categories as cats
from painter.services import ai_chat as chat
from painter.services import ai_replies as rep
from painter.storage.chats import ChatStore
from test_ai_replies import rubric

ANY = Model("m")


def beside() -> cv.Conversation:
    c = cv.start(about="rubric:p2")
    cats.choose(c, cats.RUBRIC)
    return c


def say(c, text="Change it", reply="Fine.") -> cv.Exchange:
    x = chat.next_exchange(c, text)
    x.id = cv.new_id()
    c.waiting = []
    x.answers = [cv.Answer(cv.now(), text=reply)]
    c.exchanges.append(x)
    return x


def goes(c) -> str:
    return chat.request_text(c, ANY, "Next")


def as_text(title) -> str:
    return rep.as_given(rep.read_rubric(__import__("json").dumps(rubric(title))).doc)


def test_only_the_newest_state_goes_and_each_answer_knows_its_own():
    c = beside()
    assert chat.offer(c, "Mine.json", as_text("One")) and not chat.offer(
        c, "Mine.json", as_text("One"))
    a = say(c)
    chat.offer(c, "Mine.json", as_text("Two"))
    assert '"One"' not in goes(c) and '"Two"' in goes(c)
    b = say(c)
    assert (rep.given(c, a)["title"], rep.given(c, b)["title"]) == ("One", "Two")
    chat.offer(c, "Mine.json", as_text("Three"))
    chat.offer(c, "Mine.json", as_text("Two"))               # changed, and changed back
    assert c.waiting == [] and goes(c).count('"Two"') == 1


def test_left_out_it_stays_left_out_and_the_header_doesnt_mention_it():
    c = beside()
    chat.offer(c, "Mine.json", as_text("One"))
    assert 'in the file "Mine.json"' in cats.header(c)
    c.waiting[0].included = False
    chat.offer(c, "Mine.json", as_text("Two"))
    assert not c.waiting[0].included and "Mine.json" not in goes(c)


def test_without_the_open_rubric_there_is_nothing_to_judge_by():
    c = beside()
    x = say(c)
    assert rep.given(c, x) is None
    x.files.append(cv.Attachment("f", "Mine.json", m.FILE_TEXT, "{broken", role=cats.OPEN))
    assert rep.given(c, x) is None


def test_the_model_isnt_sent_test_cases_or_where_it_was_copied_from():
    text = rep.as_given({**rubric(), "tests": [{"name": "Try one"}],
                         "derived_from": {"id": "last-term"}})
    assert "Try one" not in text and "last-term" not in text and "Doesn't run" in text


def test_it_isnt_kept_until_there_is_something_of_yours_in_it(tmp_path):
    c = beside()
    chat.offer(c, "Mine.json", as_text("One"))
    assert c.empty
    c.waiting.append(cv.Attachment(cv.new_id(), "task.md", m.FILE_TEXT, "Write."))
    assert not c.empty
    store = ChatStore(tmp_path)
    store.save(c)
    assert store.list()[0].about == "rubric:p2" and store.load(c.id) == c


def test_starting_fresh_stays_about_the_same_rubric():
    c = beside()
    chat.offer(c, "Mine.json", as_text("One"))
    say(c)
    new = chat.fresh(c)
    assert new.about == c.about and [f.role for f in new.files].count(cats.OPEN) == 1
    chat.offer(new, "Mine.json", as_text("Two"))
    assert '"One"' not in goes(new)
