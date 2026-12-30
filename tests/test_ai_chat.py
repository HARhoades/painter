"""Conversations with a model, without a screen: what is sent, who may get it, how
big it is, and what is kept on disk."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import zipfile

import pytest

from fake_model_service import TEXT, FakeService
from painter.config import Settings, load_settings, save_settings
from painter.errors import InvalidInput
from painter.events import RecordingReporter
from painter.llm import conversation as cv
from painter.llm import model as m
from painter.llm.connections import Connection, Model
from painter.services import ai_chat as chat
from painter.services import ai_sources as src
from painter.services import model_connections as mc
from painter.storage.chats import ChatError, ChatStore

PKG = Path(__file__).resolve().parent.parent / "painter"
HOME = "https://models.test"
YES = Model("yes", pii=True, pii_at=HOME, window=10000)
NO = Model("no", pii=False, pii_at=HOME)
CONN = Connection("c1", "Work", HOME + "/v1", "openai-chat", models=(YES, NO))


def text_file(name="notes.txt", text="Some notes.", **kw) -> cv.Attachment:
    return cv.Attachment(cv.new_id(), name, m.FILE_TEXT, text, **kw)


def answer(text="Fine.", sent=100, estimate=0, **kw) -> cv.Answer:
    kw = {"approved": True, "model": "yes", "shown": "yes", "connection": "c1", **kw}
    return cv.Answer(cv.now(), text=text, usage=m.Usage(sent, 10), estimate=estimate, **kw)


def asked(conv, text, *files, reply="Fine.", **kw) -> cv.Exchange:
    x = cv.Exchange(cv.new_id(), cv.now(), text, list(files),
                    [answer(reply, **kw)] if reply is not None else [])
    conv.exchanges.append(x)
    return x


def sent(conv, model=YES, text="Next") -> list[tuple[str, str]]:
    return [(msg.role, msg.text) for msg in cv.messages(conv, model, cv.next_exchange(conv, text))]


# ---- what a message sends ------------------------------------------------------------
def test_every_message_sends_the_whole_conversation():
    c = cv.start()
    asked(c, "One", text_file("a.txt", "AAA"))
    asked(c, "Two", reply="Second.")
    assert sent(c) == [
        ("user", "--- File: a.txt ---\nAAA\n--- End of a.txt ---\n\nOne"),
        ("assistant", "Fine."), ("user", "Two"), ("assistant", "Second."), ("user", "Next")]


def test_a_left_out_message_goes_with_its_answer_but_its_ticked_file_stays():
    c = cv.start()
    first = asked(c, "One", text_file("a.txt", "AAA"), text_file("b.txt", "BBB", included=False))
    asked(c, "Two", reply="Second.")
    first.included = False
    got = sent(c)
    assert [r for r, _ in got] == ["user", "assistant", "user"]
    assert "AAA" in got[0][1] and "Two" in got[0][1] and "One" not in got[0][1]
    assert "BBB" not in str(got)
    first.files[0].included = False
    assert sent(c)[0] == ("user", "Two")


def test_questions_without_an_answer_are_joined_so_the_roles_alternate():
    c = cv.start()
    asked(c, "One", reply=None)
    asked(c, "Two", reply="")
    assert sent(c) == [("user", "One\n\nTwo\n\nNext")]


def test_the_latest_answer_with_text_counts():
    x = asked(cv.start(), "One")
    x.answers += [answer("Better."), answer("", error="It failed")]
    assert x.answer.text == "Better." and x.needs_answer
    x.answers.append(answer("Best."))
    assert x.answer.text == "Best." and not x.needs_answer


def test_a_pdf_goes_as_the_model_takes_it():
    pdf = cv.Attachment("1", "a.pdf", m.PDF, "words", b"%PDF")
    scan = cv.Attachment("2", "scan.pdf", m.PDF, "", b"%PDF")
    picture = cv.Attachment("3", "p.png", m.IMAGE, data=b"x", media_type="image/png")
    reads_all = Model("x", images=True, pdfs=True)
    assert pdf.part(YES).kind == m.FILE_TEXT and pdf.part(reads_all).kind == m.PDF
    assert scan.part(YES) is None and scan.part(reads_all).kind == m.PDF
    c = cv.start(waiting=[pdf, scan, picture])
    assert cv.unreadable(c, YES) == [scan, picture] and cv.unreadable(c, reads_all) == []
    with pytest.raises(InvalidInput, match="scan.pdf has no text.*Untick it"):
        chat.prepare(c, CONN, YES, cv.next_exchange(c, "Hi"))


def test_what_will_be_sent_can_be_read_first():
    c = cv.start(waiting=[text_file("a.txt", "AAA"), cv.Attachment(
        "3", "p.png", m.IMAGE, data=b"x" * 2048, media_type="image/png")])
    text = cv.as_sent(cv.messages(c, Model("x", images=True), cv.next_exchange(c, "Look")))
    assert "===== You =====" in text and "AAA" in text and "Look" in text
    assert "[Picture: p.png, 2 KB]" in text


# ---- how big it is ----------------------------------------------------------------------
def test_the_context_is_what_the_next_message_sends_not_the_running_total():
    c = cv.start()
    assert cv.context(c, YES, cv.next_exchange(c, "")).tokens == 0
    asked(c, "x" * 4000, sent=1000, estimate=1000)
    asked(c, "y" * 4000, sent=2010, estimate=2010)
    now = cv.context(c, YES, cv.next_exchange(c, "")).tokens
    assert 1990 < now < 2050 and c.totals == (3010, 20, True)
    c.exchanges[0].included = False
    assert cv.context(c, YES, cv.next_exchange(c, "")).tokens < now / 1.8


def test_the_services_own_count_corrects_the_estimate():
    c = cv.start()
    asked(c, "x" * 8000, sent=3000, estimate=2000)            # this text costs more
    assert cv.context(c, YES, cv.next_exchange(c, "")).tokens == pytest.approx(3000, abs=20)


def test_a_count_far_too_low_means_input_was_dropped():
    c = cv.start()
    x = asked(c, "x" * 40000, sent=4096, estimate=10000)
    assert x.last.cut_input and cv.context(c, YES, cv.next_exchange(c, "")).tokens > 9900
    assert not answer(sent=9000, estimate=10000).cut_input
    assert not answer(sent=5, estimate=100).cut_input          # too small to tell


@pytest.mark.parametrize("tokens, reply, high, over", [
    (8000, 0, False, False), (8001, 0, True, False), (10000, 0, True, False),
    (10001, 0, True, True), (7000, 1500, True, False)])
def test_the_warning_is_above_80_percent(tokens, reply, high, over):
    c = cv.Context(tokens, 10000, reply)
    assert (c.high, c.over) == (high, over)


def test_without_a_known_window_there_is_no_warning():
    c = cv.Context(10**7, None)
    assert c.share is None and not c.high and not c.over


def test_start_fresh_keeps_the_files_and_the_mark():
    c = cv.start(student_info=True, connection="c1", model="yes")
    asked(c, "One", text_file("a.txt"), text_file("b.txt", included=False))
    new = cv.fresh(c, "typed")
    assert [f.name for f in new.waiting] == ["a.txt"] and new.exchanges == []
    assert new.student_info and new.draft == "typed" and new.id != c.id
    assert new.waiting[0].id != c.files[0].id


@pytest.mark.parametrize("text, title", [
    ("Short one", "Short one"), ("  a\n b  ", "a b"),
    ("Please draft a rubric with four categories, planning, code, testing and reflection",
     "Please draft a rubric with four categories, planning, code…")])
def test_titles_come_from_the_first_words(text, title):
    assert cv.title_from(text) == title


# ---- who may get it ---------------------------------------------------------------------------
def test_student_information_is_never_prepared_for_a_model_not_approved():
    c = cv.start(student_info=True)
    x = cv.next_exchange(c, "Hello")
    away = Connection("c1", "Work", "https://other.test/v1", "openai-chat", models=(YES,))
    for conn, model in ((CONN, NO), (CONN, Model("new")), (away, YES)):
        with pytest.raises(chat.NotApproved):
            chat.prepare(c, conn, model, x)
    assert chat.prepare(c, CONN, YES, x).request.model == "yes"
    c.student_info = False
    assert chat.prepare(c, CONN, NO, x)


def test_adding_a_students_file_marks_the_conversation_and_says_why():
    c = cv.start()
    chat.add_file(c, text_file(), "")
    assert not c.student_info
    chat.add_file(c, text_file("A1.txt"), src.GRADES)
    assert c.student_info and "A1.txt" in c.student_why and "grade file" in c.student_why


def test_marking_late_says_which_models_already_have_it():
    c = cv.start()
    asked(c, "One", approved=False, shown="Local")
    asked(c, "Two", approved=True, shown="Work")
    asked(c, "Three", reply="", approved=False, shown="Away", reached=False, error="no")
    assert chat.mark(c) == ["Local"]


def test_only_a_prepared_request_is_ever_sent():
    """ask() takes what prepare() made, and nothing else in Painter sends."""
    senders = [p.relative_to(PKG).as_posix() for p in PKG.rglob("*.py")
               if ").send(" in p.read_text(encoding="utf-8")]
    assert sorted(senders) == ["services/ai_chat.py", "services/model_connections.py"]
    makers = [p.relative_to(PKG).as_posix() for p in PKG.rglob("*.py")
              if "Prepared(" in p.read_text(encoding="utf-8")]
    assert makers == ["services/ai_chat.py"]


# ---- which model -----------------------------------------------------------------------------------
@pytest.fixture
def settings():
    s = Settings()
    mc.put(s, CONN)
    return s


def names(hit):
    return hit and hit[1].name


def test_each_pane_remembers_its_last_model(settings, tmp_path):
    assert chat.model_for(settings, "ask", cv.start()) is None            # two: ask
    chat.remember_model(settings, "ask", CONN, NO)
    chat.remember_model(settings, "rubrics", CONN, YES)
    save_settings(settings, tmp_path / "s.json")
    s = load_settings(tmp_path / "s.json")
    assert names(chat.model_for(s, "ask", cv.start())) == "no"
    assert names(chat.model_for(s, "rubrics", cv.start())) == "yes"


def test_with_student_information_only_an_approved_model_is_picked(settings):
    chat.remember_model(settings, "ask", CONN, NO)
    marked = cv.start(student_info=True)
    assert names(chat.model_for(settings, "ask", marked)) == "yes"        # the only one
    assert names(chat.model_for(settings, "ask", cv.start(
        student_info=True, connection="c1", model="no"))) == "yes"
    settings.model_connections[0]["address"] = "https://moved.test"
    assert chat.model_for(settings, "ask", marked) is None


def test_a_reopened_conversation_keeps_its_model(settings):
    chat.remember_model(settings, "ask", CONN, YES)
    assert names(chat.model_for(settings, "ask", cv.start(connection="c1", model="no"))) == "no"
    assert names(chat.model_for(settings, "ask", cv.start(connection="gone", model="x"))) == "yes"


# ---- a turn, over the wire ----------------------------------------------------------------------------
@pytest.fixture
def service():
    s = FakeService()
    yield s
    s.close()


def turn(service, conv=None, reporter=None, **kw):
    conn = Connection("c1", "Here", service.address, "openai-chat", wait=10)
    conv = conv or cv.start()
    ready = chat.prepare(conv, conn, Model("small", "Small", **kw), cv.next_exchange(conv, "Hi"))
    return chat.ask(ready, "", reporter or RecordingReporter())


def test_an_answer_records_who_gave_it_and_what_it_cost(service):
    rec = RecordingReporter()
    a = turn(service, reporter=rec, longest_reply=50)
    assert (a.text, a.model, a.shown, a.approved, a.complete) == (TEXT, "small", "Small", False,
                                                                  True)
    assert (a.usage.sent, a.usage.received, a.estimate) == (40, 9, 1)
    assert "".join(ev.text for ev in rec.events) == TEXT
    assert service.got[0]["body"]["max_tokens"] == 50


def test_a_stopped_answer_and_a_failed_one_come_back_too(service):
    service.how = "slow"
    a = turn(service, reporter=RecordingReporter(cancel_after=3))
    assert a.stop == m.STOPPED and not a.complete and not a.error
    service.go_on.set()
    service.how = "too_large"
    a = turn(service)
    assert "more than the model can take in" in a.error and a.reached and not a.complete
    service.close()
    a = turn(service)
    assert "can't be reached" in a.error and not a.reached


# ---- reading files --------------------------------------------------------------------------------------
W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
A = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'


def office(path: Path, **parts) -> Path:
    with zipfile.ZipFile(path, "w") as z:
        for name, xml in parts.items():
            z.writestr(name.replace("__", "/") + ".xml", xml)
    return path


def test_a_word_file_reads_in_order_with_tables_and_without_deleted_text(tmp_path):
    p = office(tmp_path / "a.docx", word__document=(
        f"<w:document {W}><w:body><w:p><w:r><w:t>Title</w:t></w:r></w:p>"
        "<w:p><w:r><w:t>One</w:t><w:tab/><w:t>two</w:t></w:r><w:del><w:r><w:delText>gone"
        "</w:delText></w:r></w:del></w:p><w:tbl><w:tr><w:tc><w:p><w:r><w:t>a</w:t></w:r></w:p>"
        "</w:tc><w:tc><w:p><w:r><w:t>b</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
        "</w:body></w:document>"))
    f, why = src.read_file(p)
    assert (f.kind, f.text, why) == (m.FILE_TEXT, "Title\nOne\ttwo\na | b", "")


def test_slides_and_workbooks(tmp_path):
    slide = "<p:sld xmlns:p='p' {}><a:p><a:t>{}</a:t></a:p></p:sld>"
    p = office(tmp_path / "a.pptx", ppt__slides__slide10=slide.format(A, "last"),
               ppt__slides__slide2=slide.format(A, "first"))
    assert src.read_file(p)[0].text == "Slide 1\nfirst\n\nSlide 2\nlast"
    openpyxl = pytest.importorskip("openpyxl")
    book = openpyxl.Workbook()
    book.active.title = "Marks"
    book.active.append(["Part", "Points", None])
    book.active.append(["Code", 7.5])
    book.save(tmp_path / "a.xlsx")
    assert src.read_file(tmp_path / "a.xlsx")[0].text == "Sheet: Marks\nPart\tPoints\nCode\t7.5"


@pytest.mark.parametrize("name, content, says", [
    ("a.exe", b"MZ\x00\x01", "isn't a kind of file"), ("a.txt", b"  \n", "no text"),
    ("a.docx", b"not a zip", "damaged or have a password"), ("a.doc", b"x", "Save it as .docx"),
    ("a.xlsx", b"not a zip", "damaged")])
def test_a_file_that_cant_be_used_says_why(tmp_path, name, content, says):
    (tmp_path / name).write_bytes(content)
    with pytest.raises(InvalidInput, match=says) as bad:
        src.read_file(tmp_path / name)
    assert name in str(bad.value)


def test_text_in_the_encodings_windows_uses(tmp_path):
    for enc in ("utf-8", "utf-8-sig", "cp1252", "utf-16"):
        (tmp_path / "a.txt").write_bytes("caf\u00e9".encode(enc))
        assert src.read_file(tmp_path / "a.txt")[0].text == "caf\u00e9", enc


def test_a_pdf_keeps_itself_and_its_text(tmp_path):
    (tmp_path / "a.pdf").write_bytes(b"%PDF-1.4")
    f, _ = src.read_file(tmp_path / "a.pdf", lambda p: " words ")
    assert (f.kind, f.text, f.data) == (m.PDF, "words", b"%PDF-1.4")
    assert src.read_file(tmp_path / "a.pdf")[0].text == ""        # a scan: only itself


def test_files_with_students_in_them_are_noticed(tmp_path):
    from test_formats import example
    for name, doc, why in (("A1.txt", "grade-file", src.GRADES),
                           ("roster.csv", "class-list", src.CLASS_LIST)):
        (tmp_path / name).write_text(example(doc), encoding="utf-8")
        f, got = src.read_file(tmp_path / name)
        assert got == why and f.student_info
    (tmp_path / "work").mkdir()
    (tmp_path / "work" / "essay.md").write_text("An essay.")
    assert src.read_file(tmp_path / "work" / "essay.md",
                         student_folders=[tmp_path / "work"])[1] == src.STUDENT_FOLDER
    for name, text in (("notes.txt", "Nothing."), ("plan.csv", "week,topic\n1,loops\n"),
                       ("odd.csv", '"')):
        (tmp_path / name).write_text(text)
        assert src.read_file(tmp_path / name, student_folders=[tmp_path / "work"])[1] == ""


def test_a_changed_file_is_noticed_and_a_missing_one_is_not_a_change(tmp_path):
    p = tmp_path / "a.txt"
    p.write_text("one")
    f, _ = src.read_file(p)
    assert not src.changed(f)
    p.write_text("another")
    assert src.changed(f)
    p.unlink()
    assert not src.changed(f)


# ---- on disk ------------------------------------------------------------------------------------------------
@pytest.fixture
def store(tmp_path):
    return ChatStore(tmp_path / "chats")


def a_conversation() -> cv.Conversation:
    c = cv.start(title="Rubric", student_info=True, draft="more", extra={"later": 1})
    asked(c, "Caf\u00e9?", text_file("a.txt", "AAA"),
          cv.Attachment(cv.new_id(), "p.pdf", m.PDF, "words", b"%PDF", included=False),
          sent=40, estimate=39)
    c.exchanges[0].answers.append(answer("", error="It failed", stop=m.DROPPED))
    c.waiting.append(text_file("b.txt", "BBB", student_info=True))
    return c


def test_a_conversation_comes_back_whole(store):
    c = a_conversation()
    store.save(c)
    assert store.load(c.id) == c
    assert [(s.id, s.name, s.student_info) for s in store.list()] == [(c.id, "Rubric", True)]


def test_a_removed_files_contents_go_with_the_next_save(store):
    c = a_conversation()
    store.save(c)
    files = store.root / c.id / "files"
    assert len(list(files.iterdir())) == 4
    c.waiting.clear()
    store.save(c)
    assert len(list(files.iterdir())) == 3 and store.load(c.id) == c


@pytest.mark.parametrize("text, says", [
    ("{", "damaged"), ("[]", "damaged"), ('{"schema": "painter.conversation/2"}', "newer"),
    ('{"schema": "painter.conversation/1", "title": 3}', "damaged"),
    ('{"schema": "painter.conversation/1", "id": "x", "exchanges": [1]}', "damaged")])
def test_a_conversation_that_cant_be_read_is_said_and_left_alone(store, text, says):
    folder = store.root / cv.new_id()
    folder.mkdir(parents=True)
    (folder / "conversation.json").write_text(text)
    with pytest.raises(ChatError, match=says):
        store.load(folder.name)
    assert len(store.list()) == 1 and (folder / "conversation.json").read_text() == text


def test_lost_contents_untick_the_file_rather_than_send_it_empty(store):
    c = a_conversation()
    store.save(c)
    (store.root / c.id / "files" / f"{c.files[0].id}.txt").unlink()
    assert store.load(c.id).files[0].included is False


def test_the_deletion_list_is_a_mark_on_the_conversation(store):
    c = a_conversation()
    store.save(c)
    before = json.loads((store.root / c.id / "conversation.json").read_text(encoding="utf-8"))
    store.mark(c.id, "2026-12-29T00:00:00+00:00")
    assert store.list()[0].to_delete
    store.mark(c.id, "")
    after = json.loads((store.root / c.id / "conversation.json").read_text(encoding="utf-8"))
    assert after == before and before["later"] == 1


def test_deleting_removes_that_conversation_and_nothing_else(store, tmp_path):
    keep, go = a_conversation(), a_conversation()
    store.save(keep)
    store.save(go)
    (store.root / "mine.txt").write_text("not Painter's")
    store.delete(go.id)
    assert sorted(p.name for p in store.root.iterdir()) == sorted([keep.id, "mine.txt"])
    assert store.load(keep.id) == keep
    store.delete(go.id)                                      # already gone: fine


@pytest.mark.parametrize("bad", ["", ".", "..", "../x", "a/b", "C:\\x", "abc", "A" * 32])
def test_only_a_conversations_own_folder_can_be_touched(store, bad):
    store.root.mkdir(parents=True)
    for act in (store.delete, store.load, lambda i: store.mark(i, "x")):
        with pytest.raises(ChatError):
            act(bad)
    assert store.root.is_dir()


@pytest.mark.skipif(sys.platform == "win32", reason="links need rights on Windows")
def test_a_link_out_of_the_folder_is_not_followed(store, tmp_path):
    other = tmp_path / "important"
    other.mkdir()
    (other / "conversation.json").write_text("{}")
    store.root.mkdir(parents=True)
    link = store.root / cv.new_id()
    os.symlink(other, link)
    with pytest.raises(ChatError):
        store.delete(link.name)
    assert (other / "conversation.json").exists()


def test_a_delete_that_fails_leaves_the_conversation_listed(store, monkeypatch):
    c = a_conversation()
    store.save(c)
    real = Path.rename

    def busy(self, target):
        raise PermissionError("in use")
    monkeypatch.setattr(Path, "rename", busy)
    with pytest.raises(OSError):
        store.delete(c.id)
    assert store.load(c.id) == c
    monkeypatch.setattr(Path, "rename", real)

    def cant(path, *a, **kw):
        raise PermissionError("in use")
    monkeypatch.setattr("painter.storage.chats.shutil.rmtree", cant)
    with pytest.raises(OSError):
        store.delete(c.id)
    assert [s.id for s in store.list()] == [c.id]


def test_a_delete_cut_short_is_finished_next_time(store):
    c = a_conversation()
    store.save(c)
    (store.root / c.id).rename(store.root / f"_deleting-{c.id}")
    assert store.list() == []
    store.finish_deleting()
    assert list(store.root.iterdir()) == []
