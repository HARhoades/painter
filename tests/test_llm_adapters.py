"""Every request format behaves the same from above, whatever goes wrong.

Real HTTP to a fake service on this computer (fake_model_service.py)."""
from __future__ import annotations

import time

import pytest

from fake_model_service import FORMATS, TEXT, FakeService
from painter.errors import Cancelled
from painter.llm import errors as e
from painter.llm import model as m
from painter.llm.adapters import ADAPTERS, adapter
from painter.llm.connections import SAVED_KEY, Connection
from painter.llm.errors import ModelError
from painter.llm.http import Link

KEY = "sk-made-up-key-0123456789"


def test_every_adapter_has_a_fake_service():
    assert set(ADAPTERS) == set(FORMATS)


@pytest.fixture(params=sorted(ADAPTERS))
def fmt(request):
    return request.param


@pytest.fixture
def service(fmt):
    s = FakeService(fmt)
    yield s
    s.close()


def connection(service, fmt="openai-chat", **kw) -> Connection:
    return Connection("c1", "Test", service.address, fmt,
                      **{"sign_in": SAVED_KEY, "wait": 10, **kw})


def link(service, fmt="openai-chat", cancelled=None, **kw) -> Link:
    out = Link(connection(service, fmt, **kw), KEY, cancelled)
    out.slept = []
    out.sleep = out.slept.append
    return out


def ask(service, fmt, on_text=None, cancelled=None, **kw) -> m.ChatReply:
    return adapter(fmt).send(link(service, fmt, cancelled),
                             m.ChatRequest("small", (m.said(m.USER, "Hello"),), **kw), on_text)


# ---- a good answer -----------------------------------------------------------------
@pytest.mark.parametrize("how", ["stream", "stream_plain", "whole"])
def test_an_answer_comes_back_the_same_however_it_is_sent(service, fmt, how):
    service.how, seen = how, []
    reply = ask(service, fmt, seen.append)
    assert reply == m.ChatReply(TEXT, m.ENDED, m.Usage(40, 9, 32, 4), "small-2026",
                                request_id="req-7")
    assert "".join(seen) == TEXT and len(seen) == (1 if how == "whole" else 5)
    assert reply.complete


def test_text_arrives_while_the_answer_is_being_written(service, fmt):
    service.how, seen = "slow", []

    def on_text(piece):
        if not seen:                              # the rest hasn't been sent yet
            service.go_on.set()
        seen.append(piece)
    assert ask(service, fmt, on_text).text == TEXT


def test_tokens_are_worked_out_when_the_service_does_not_say(service, fmt):
    service.how = "no_usage"
    usage = ask(service, fmt).usage
    assert usage == m.Usage(2, (len(TEXT) + 3) // 4, reported=False)


def test_the_list_of_models(service, fmt):
    assert adapter(fmt).list_models(link(service, fmt)) == [
        m.ModelInfo("asleep"), m.ModelInfo("Big"), m.ModelInfo("small", 32000)]


def test_files_are_named_and_kept_apart(service, fmt):
    parts = (m.Part(m.FILE_TEXT, "a,b", name="one.csv"), m.Part(m.TEXT, "Compare them."))
    adapter(fmt).send(link(service, fmt), m.ChatRequest("small", (m.Message(m.USER, parts),)))
    sent = str(service.got[-1]["body"])
    assert "--- File: one.csv ---" in sent and "--- End of one.csv ---" in sent


# ---- an answer that isn't whole --------------------------------------------------------
@pytest.mark.parametrize("how, stop", [("cut_off", m.CUT_OFF), ("dropped", m.DROPPED)])
def test_a_broken_off_answer_is_kept_and_says_so(service, fmt, how, stop):
    service.how = how
    reply = ask(service, fmt)
    assert reply.stop == stop and not reply.complete
    assert TEXT.startswith(reply.text) and reply.text


def test_stopping_part_way_keeps_what_came(service, fmt):
    service.how, seen = "slow", []
    began = time.monotonic()
    with pytest.raises(Cancelled) as stop:
        ask(service, fmt, seen.append, cancelled=lambda: bool(seen))
    assert stop.value.result.stop == m.STOPPED
    assert stop.value.result.text and TEXT.startswith(stop.value.result.text)
    assert time.monotonic() - began < 3


def test_stopping_works_before_the_model_has_said_anything(service, fmt):
    service.how = "silent"
    began = time.monotonic()
    with pytest.raises(Cancelled) as stop:
        ask(service, fmt, cancelled=lambda: time.monotonic() - began > 0.3)
    assert stop.value.result.text == "" and time.monotonic() - began < 3


# ---- no answer ----------------------------------------------------------------------------
@pytest.mark.parametrize("how, kind", [
    ("bad_key", e.KEY_REFUSED), ("forbidden", e.FORBIDDEN), ("no_model", e.NO_MODEL),
    ("no_service", e.NO_SERVICE), ("too_large", e.TOO_LARGE), ("odd", e.REFUSED),
    ("broken", e.SERVER), ("error_inside", e.SERVER), ("web_page", e.WEB_PAGE),
    ("not_json", e.BAD_REPLY), ("other_json", e.BAD_REPLY), ("hang_up", e.LOST),
])
def test_each_failure_has_its_own_words_and_is_not_sent_again(service, fmt, how, kind):
    service.how = how
    with pytest.raises(ModelError) as bad:
        ask(service, fmt)
    assert bad.value.kind == kind and bad.value.title
    assert KEY not in str(bad.value)                 # bad_key's answer repeats it
    assert len(service.got) == 1


def test_a_busy_service_is_tried_again_after_the_wait_it_asks_for(service, fmt):
    service.plan = ["busy", "busy"]
    line = link(service, fmt)
    told = []
    line.on_wait = lambda reason, seconds: told.append(seconds)
    reply = adapter(fmt).send(line, m.ChatRequest("small", (m.said(m.USER, "Hello"),)))
    assert reply.text == TEXT and told == [3.0, 3.0] and sum(line.slept) == 6.0


def test_a_service_that_stays_busy_is_given_up_on(service, fmt):
    service.how = "busy"
    with pytest.raises(ModelError) as bad:
        ask(service, fmt)
    assert bad.value.kind == e.BUSY and len(service.got) == 4


def test_nothing_there(fmt, service):
    service.close()
    with pytest.raises(ModelError) as bad:
        ask(service, fmt)
    assert bad.value.kind == e.UNREACHABLE


def test_a_model_that_takes_too_long(service, fmt):
    service.how = "silent"
    line = link(service, fmt)
    line.conn = connection(service, fmt, wait=10)
    object.__setattr__(line.conn, "wait", 0.4)
    with pytest.raises(ModelError) as bad:
        adapter(fmt).send(line, m.ChatRequest("small", (m.said(m.USER, "Hello"),)))
    assert bad.value.kind == e.TIMED_OUT


# ---- chat completions only --------------------------------------------------------------
@pytest.fixture
def chat():
    s = FakeService("openai-chat")
    yield s
    s.close()


def test_chat_a_setting_the_service_refuses_is_changed_once(chat, monkeypatch):
    said = ["Unsupported parameter: 'max_tokens'. Use 'max_completion_tokens' instead.",
            "unknown field stream_options"]
    chat.plan = ["refuse", "refuse"]
    chat._refuse = lambda h: chat._json(h, 400, chat.format.error(said.pop(0)))
    assert ask(chat, "openai-chat", longest_reply=50).text == TEXT
    first, second, third = (g["body"] for g in chat.got)
    assert first["max_tokens"] == second["max_completion_tokens"] == 50
    assert "max_tokens" not in second and "stream_options" in second
    assert "stream_options" not in third


def test_chat_plain_text_goes_as_text_and_pictures_as_parts(chat):
    line = link(chat)
    send = adapter("openai-chat").send
    send(line, m.ChatRequest("small", (m.said(m.SYSTEM, "Be brief."), m.said(m.USER, "Hi"))))
    assert chat.got[-1]["body"]["messages"] == [
        {"role": "system", "content": "Be brief."}, {"role": "user", "content": "Hi"}]
    parts = (m.Part(m.TEXT, "What is this?"), m.Part(m.IMAGE, data=b"png", media_type="image/png"),
             m.Part(m.PDF, data=b"%PDF", name="a.pdf"))
    send(line, m.ChatRequest("small", (m.Message(m.USER, parts),)))
    text, image, pdf = chat.got[-1]["body"]["messages"][0]["content"]
    assert text == {"type": "text", "text": "What is this?"}
    assert image["image_url"]["url"] == "data:image/png;base64,cG5n"
    assert pdf["file"] == {"filename": "a.pdf",
                           "file_data": "data:application/pdf;base64,JVBERg=="}
