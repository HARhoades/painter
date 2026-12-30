"""Ask a model: a conversation from the first message to a restart, against a
simulated service over real HTTP."""
from __future__ import annotations

import requests
import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import QUrl, Qt  # noqa: E402
from PySide6.QtGui import QTextDocument  # noqa: E402
from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QPushButton  # noqa: E402

from fake_model_service import TEXT, FakeService  # noqa: E402
from painter.gui.chat_text import ReplyText, SentDialog  # noqa: E402
from painter.llm import conversation as cv  # noqa: E402
from painter.llm.connections import Connection, Model  # noqa: E402
from painter.services import ai_chat as chat  # noqa: E402
from painter.services import model_connections as mc  # noqa: E402
from test_formats import example  # noqa: E402

REAL_REQUEST = requests.Session.request


@pytest.fixture
def service():
    s = FakeService()
    yield s
    s.close()


class Answers:
    def __init__(self):
        self.yes, self.asked, self.paths, self.save = True, [], [], ""

    def confirm(self, parent, title, text, yes):
        self.asked.append(title)
        return self.yes

    def files(self, parent):
        return self.paths

    def save_as(self, parent, name):
        self.offered = name
        return self.save


@pytest.fixture
def view(window, service, monkeypatch):
    fake = requests.Session.request

    def request(self, method, url, **kw):
        real = url.startswith("http://localhost:")
        return (REAL_REQUEST if real else fake)(self, method, url, **kw)
    monkeypatch.setattr(requests.Session, "request", request)
    here = Connection("c1", "Here", service.address, "openai-chat")
    mc.put(window.session.settings, Connection(
        "c1", "Here", service.address, "openai-chat", wait=20, models=(
            Model("yes", "Approved one", True, here.origin, window=1000),
            Model("no", "Other one", False, here.origin))))
    window.show()
    window.go("ask_model")
    v = window.views["ask_model"]
    v.pane.ask = Answers()
    return v


def use(v, name):
    v.pane.choose(chat.pick(v.session.settings, "c1", name))


def say(v, qtbot, text="Hello", wait=True):
    v.pane.box.setPlainText(text)
    qtbot.mouseClick(v.pane.send_btn, Qt.LeftButton)
    if wait:
        done(v, qtbot)


def done(v, qtbot):
    qtbot.waitUntil(lambda: v.pane.job is None, timeout=8000)


def words(w) -> str:
    return " | ".join(x.text() for x in w.findChildren(QLabel) if x.isVisibleTo(w))


def press(w, text) -> QPushButton:
    b = next(b for b in w.findChildren(QPushButton) if b.text() == text and b.isVisibleTo(w))
    b.click()
    return b


def replies(v) -> list[str]:
    return [r.toPlainText() for r in v.pane.findChildren(ReplyText) if r.isVisibleTo(v.pane)]


def listed(v) -> list[str]:
    return [v.chats.item(i).text() for i in range(v.chats.count())]


# ---- a conversation ---------------------------------------------------------------------
def test_ask_a_model_is_a_task_that_works_offline(window, view):
    assert window.session.canvas is None and window.current is view
    assert window.nav["ask"].isChecked()
    assert not view.pane.send_btn.isEnabled() and "Choose a model" in view.pane.why.text()
    assert not window.session.chats.root.exists()           # nothing kept until there is


def test_without_a_model_it_says_where_to_add_one(window):
    window.show()
    window.go("ask_model")
    v = window.views["ask_model"]
    assert "Settings › Models" in v.pane.why.text() and v.side.setup.isVisible()


def test_a_conversation_about_a_file_survives_a_restart(window, view, service, qtbot, tmp_path):
    (tmp_path / "plan.txt").write_text("Week one: loops.")
    use(view, "yes")
    view.pane.ask.paths = [str(tmp_path / "plan.txt")]
    press(view.pane, "Add files…")
    say(view, qtbot, "What is in week one?")
    say(view, qtbot, "And after that?")
    body = service.got[-1]["body"]
    assert [x["role"] for x in body["messages"]] == ["user", "assistant", "user"]
    assert "Week one: loops." in str(body["messages"][0]) and str(tmp_path) not in str(body)
    assert replies(view) == [TEXT, TEXT]
    assert "40 sent · 9 received" in words(view.pane)
    assert "80 sent, 18 received" in view.side.totals.text()
    view.pane.box.setPlainText("a draft")
    assert window.close()

    from painter.gui.app import MainWindow
    from painter.gui.session import Session
    again = MainWindow(Session(window.session.settings_path, env={}, store=window.store))
    qtbot.addWidget(again)
    again.show()
    again.go("ask_model")
    v = again.views["ask_model"]
    assert v.chats.item(0).toolTip() == "What is in week one?"
    v._clicked(v.chats.item(0))
    assert replies(v) == [TEXT, TEXT] and v.pane.box.toPlainText() == "a draft"
    assert v.pane.model[1].name == "yes"
    say(v, qtbot, "Still there?")
    assert "Week one: loops." in str(service.got[-1]["body"]) and len(replies(v)) == 3


def test_the_answer_appears_as_it_comes_and_stop_keeps_it(view, service, qtbot):
    service.how = "slow"
    use(view, "yes")
    say(view, qtbot, wait=False)
    qtbot.waitUntil(lambda: replies(view) == ["Here is "], timeout=5000)
    assert view.pane.stop_btn.isVisible() and not view.pane.send_btn.isVisible()
    view.pane.stop_btn.click()
    done(view, qtbot)
    assert replies(view) == ["Here is"] or replies(view) == ["Here is "]
    assert "Stopped before it was complete" in words(view.pane)
    assert view.session.chats.load(view.pane.conv.id).exchanges[0].answers[0].text == "Here is "
    service.go_on.set()
    service.how = "stream"
    press(view.pane, "Try again")
    done(view, qtbot)
    assert replies(view)[-1] == TEXT and len(view.pane.conv.exchanges) == 1
    assert "Earlier try, not sent again" in words(view.pane)
    assert len(service.got[-1]["body"]["messages"]) == 1


def test_continue_asks_for_the_rest(view, service, qtbot):
    use(view, "yes")
    service.how = "cut_off"
    say(view, qtbot)
    assert "length limit" in words(view.pane)
    service.how = "stream"
    view.pane.box.setPlainText("typed meanwhile")
    press(view.pane, "Continue")
    done(view, qtbot)
    got = service.got[-1]["body"]["messages"]
    assert got[1]["role"] == "assistant" and "Continue" in str(got[2])
    assert view.pane.box.toPlainText() == "typed meanwhile"
    assert not [b for b in view.pane.findChildren(QPushButton)
                if b.text() in ("Continue", "Try again") and b.isVisibleTo(view.pane)]


def test_a_failed_message_says_why_and_is_kept(view, service, qtbot):
    use(view, "yes")
    service.how = "broken"
    say(view, qtbot, "Hello")
    assert "No answer" in words(view.pane)
    assert view.session.chats.load(view.pane.conv.id).exchanges[0].text == "Hello"
    assert view.pane.box.toPlainText() == ""


def test_a_message_that_cant_be_saved_isnt_sent(view, service, qtbot, monkeypatch):
    use(view, "yes")

    def full(conv):
        raise OSError("disk full")
    monkeypatch.setattr(view.session.chats, "save", full)
    say(view, qtbot, "Keep me", wait=False)
    assert service.got == [] and view.pane.box.toPlainText() == "Keep me"
    assert view.pane.conv.exchanges == [] and "couldn't be saved" in words(view.pane)


def test_another_conversation_can_be_read_while_one_answers(view, service, qtbot):
    use(view, "yes")
    say(view, qtbot, "First")
    first = view.pane.conv.id
    view.new()
    use(view, "yes")
    service.how = "slow"
    say(view, qtbot, "Second", wait=False)
    second = view.pane.conv.id
    view.open_id(first)
    view.pane.box.setPlainText("More")
    assert not view.pane.send_btn.isEnabled() and "another conversation" in view.pane.why.text()
    service.go_on.set()
    done(view, qtbot)
    assert replies(view) == [TEXT] and view.pane.send_btn.isEnabled()
    view.open_id(second)
    assert replies(view) == [TEXT] and view.pane.conv.exchanges[0].text == "Second"


def test_closing_while_a_model_answers_asks_and_keeps_what_came(window, view, service, qtbot):
    service.how = "slow"
    use(view, "yes")
    say(view, qtbot, wait=False)
    qtbot.waitUntil(lambda: replies(view) == ["Here is "], timeout=5000)
    view.pane.ask.yes = False
    assert not window.close() and view.pane.job is not None
    view.pane.ask.yes = True
    assert window.close()
    assert view.session.chats.load(view.pane.conv.id).exchanges[0].answers[0].text == "Here is "


# ---- student information --------------------------------------------------------------------
def test_student_information_cant_go_to_a_model_not_approved(view, service, qtbot):
    use(view, "no")
    chat.remember_model(view.session.settings, "ask", *view.pane.model)
    press(view, "Contains student information")
    assert view.pane.model[1].name == "yes"                 # the remembered one isn't kept
    item = view.side.picker.model().item(2)
    assert "not approved for PII" in item.text() and not item.isEnabled()
    use(view, "no")                                         # even if it got here somehow
    view.pane.box.setPlainText("A student's name")
    assert not view.pane.send_btn.isEnabled() and "isn't approved" in view.pane.why.text()
    view.pane.send()
    assert service.got == []


def test_a_grade_file_turns_the_mark_on_and_says_why(view, tmp_path):
    (tmp_path / "A1.txt").write_text(example("grade-file"), encoding="utf-8")
    view.pane.add_paths([tmp_path / "A1.txt"])
    assert view.student_btn.isChecked() and "A1.txt" in view.student_why.text()
    assert listed(view)[0].splitlines()[1].startswith("Student info")
    assert "student information" in words(view.side)


def test_turning_it_on_late_names_who_already_has_it(view, qtbot):
    use(view, "no")
    say(view, qtbot)
    press(view, "Contains student information")
    assert "Other one already received some of this" in words(view.pane)


def test_turning_it_off_asks_first(view):
    press(view, "Contains student information")
    view.pane.ask.yes = False
    press(view, "✓ Contains student information")
    assert view.pane.conv.student_info and view.student_btn.isChecked()
    view.pane.ask.yes = True
    press(view, "✓ Contains student information")
    assert not view.pane.conv.student_info and len(view.pane.ask.asked) == 2


def test_an_approval_withdrawn_in_settings_counts_at_once(window, view):
    press(view, "Contains student information")
    conn = mc.find(view.session.settings, "c1")
    mc.put(view.session.settings, conn.with_model(Model("yes", "Approved one", False,
                                                        conn.origin)))
    view.settings_closed({"model_connections"})
    assert view.pane.model is None and "No model is approved for PII" in view.pane.why.text()


# ---- what goes, and how much -------------------------------------------------------------------
def test_files_stay_ticked_and_can_be_left_out(view, service, qtbot, tmp_path):
    (tmp_path / "a.txt").write_text("AAAA")
    use(view, "yes")
    view.pane.add_paths([tmp_path / "a.txt"])
    say(view, qtbot, "One")
    tick = next(c for c in view.side.findChildren(QCheckBox) if c.isVisibleTo(view.side))
    tick.setChecked(False)
    say(view, qtbot, "Two")
    assert "AAAA" not in str(service.got[-1]["body"])
    (tmp_path / "a.txt").write_text("BBBBB")
    view.pane.tick(view.pane.conv.files[0], True)
    assert "Changed on disk since" in words(view.side)
    press(view.side, "Use the new one")
    assert [(f.text, f.included) for f in view.pane.conv.files] == [("AAAA", False),
                                                                  ("BBBBB", True)]
    view.pane.add_paths([tmp_path / "a.txt"])
    assert "already in this conversation" in words(view.pane)


def test_a_message_can_be_left_out(view, service, qtbot):
    use(view, "yes")
    say(view, qtbot, "Forget this")
    press(view.pane, "Leave out")
    say(view, qtbot, "Now")
    assert [x["role"] for x in service.got[-1]["body"]["messages"]] == ["user"]
    assert "Left out" in words(view.pane) and len(replies(view)) == 2


def test_the_warning_comes_just_above_80_percent(view):
    use(view, "yes")                                        # a window of 1,000
    view.pane.box.setPlainText("x" * 3200)
    view.side.refresh()
    assert view.pane.context().tokens == 800 and not view.side.warning.isVisible()
    view.pane.box.setPlainText("x" * 3204)
    view.side.refresh()
    assert view.side.warning.isVisible() and view.pane.send_btn.isEnabled()
    view.pane.box.setPlainText("x" * 4100)
    view.side.refresh()
    assert not view.pane.send_btn.isEnabled() and "more than the model" in view.pane.why.text()
    use(view, "no")                                         # its size isn't known
    assert not view.side.warning.isVisible() and view.side.size_link.isVisible()
    assert view.pane.send_btn.isEnabled()


def test_start_fresh_keeps_the_files_and_the_old_conversation(view, qtbot, tmp_path):
    (tmp_path / "a.txt").write_text("A" * 3000)
    use(view, "yes")
    view.pane.add_paths([tmp_path / "a.txt"])
    say(view, qtbot, "One")
    old = view.pane.conv.id
    view.pane.box.setPlainText("y" * 400)
    view.side.refresh()
    press(view.side, "Start fresh")
    assert view.pane.conv.id != old and [f.name for f in view.pane.conv.files] == ["a.txt"]
    assert view.pane.box.toPlainText() == "y" * 400 and view.pane.conv.exchanges == []
    assert len(view.session.chats.list()) == 2
    assert view.session.chats.load(old).draft == ""


def test_what_will_be_sent_is_what_is_sent(view, service, qtbot, tmp_path):
    (tmp_path / "a.txt").write_text("The file.")
    use(view, "yes")
    view.pane.add_paths([tmp_path / "a.txt"])
    view.pane.box.setPlainText("The question.")
    press(view.side, "See what will be sent")
    assert isinstance(view.side.dialog, SentDialog)
    shown = view.side.dialog.text.toPlainText()
    view.side.dialog.accept()
    view.pane.send()
    done(view, qtbot)
    for part in service.got[-1]["body"]["messages"][0]["content"].split("\n"):
        assert part in shown


def test_files_that_cant_be_used_are_named(view, tmp_path):
    (tmp_path / "x.exe").write_bytes(b"MZ\x00")
    (tmp_path / "ok.txt").write_text("fine")
    view.pane.add_paths([tmp_path / "x.exe", tmp_path / "ok.txt"])
    assert "1 file not added" in words(view.pane) and "x.exe" in words(view.pane)
    assert [f.name for f in view.pane.conv.files] == ["ok.txt"]


def test_a_pdf_gives_its_text(tmp_path, painter_qapp):
    pytest.importorskip("PySide6.QtPdf")
    from PySide6.QtGui import QPainter, QPdfWriter
    from painter.gui.chat_pane import pdf_text
    writer = QPdfWriter(str(tmp_path / "a.pdf"))
    p = QPainter(writer)
    p.drawText(300, 300, "Rubric for lab four")
    p.end()
    assert "Rubric for lab four" in " ".join(pdf_text(tmp_path / "a.pdf").split())
    (tmp_path / "bad.pdf").write_bytes(b"%PDF nonsense")
    assert pdf_text(tmp_path / "bad.pdf") == ""


# ---- an answer is somebody else's text ------------------------------------------------------------
def test_nothing_in_an_answer_is_fetched_or_read_as_html(painter_qapp, tmp_path):
    from PySide6.QtGui import QPixmap
    pic = tmp_path / "p.png"
    QPixmap(5, 5).save(str(pic))
    r = ReplyText(f"**bold** <script>x</script> <b>tag</b> ![pic]({pic.as_uri()}) "
                  "[link](https://example.com)")
    assert not r.loadResource(QTextDocument.ImageResource, QUrl.fromLocalFile(str(pic)))
    assert not r.openLinks() and not r.openExternalLinks()
    assert "bold" in r.toPlainText() and "**" not in r.toPlainText()
    assert "<b>tag</b>" in r.toPlainText()


def test_copy_and_save_give_the_answer_as_written(view, qtbot, tmp_path):
    use(view, "yes")
    say(view, qtbot, "Plan: week 1/2?")
    press(view.pane, "Copy")
    assert QApplication.clipboard().text() == TEXT
    view.pane.ask.save = str(tmp_path / "out.md")
    press(view.pane, "Save…")
    assert view.pane.ask.offered == "Plan week 12.md"
    assert (tmp_path / "out.md").read_text(encoding="utf-8") == TEXT


# ---- the list -------------------------------------------------------------------------------------
def test_title_search_and_a_damaged_conversation(view, qtbot):
    use(view, "yes")
    say(view, qtbot, "One")
    retitle(view, qtbot, "My <b>plan</b>")
    assert listed(view)[0].startswith("My <b>plan</b>") and view.title_box.text() == \
        "My <b>plan</b>"
    bad = view.session.chats.root / cv.new_id()
    bad.mkdir()
    (bad / "conversation.json").write_text("{")
    view.refresh()
    assert len(listed(view)) == 2
    view._clicked(view.chats.item(1))
    assert "can't be opened" in words(view.pane) and (bad / "conversation.json").exists()
    view.search.setText("plan")
    assert [view.chats.item(i).isHidden() for i in range(2)] == [False, True]


def test_the_model_is_remembered_once_it_has_been_used(window, view, qtbot):
    use(view, "yes")
    view.new()
    assert view.pane.model is None
    use(view, "yes")
    say(view, qtbot)
    view.new()
    assert view.pane.model[1].name == "yes"


def retitle(v, qtbot, text, key=Qt.Key_Return):
    v.title_box.setFocus()
    v.title_box.selectAll()
    qtbot.keyClicks(v.title_box, text)
    qtbot.keyClick(v.title_box, key)


def test_a_conversation_can_be_titled_before_it_starts(view, qtbot):
    view.activateWindow()
    retitle(view, qtbot, "Lab 4 ideas")
    assert view.pane.conv.title == "Lab 4 ideas" and view.pane.box.hasFocus()
    assert listed(view)[0].startswith("Lab 4 ideas")         # titled, so it's kept
    use(view, "yes")
    say(view, qtbot, "Something else")
    assert view.title_box.text() == "Lab 4 ideas"
    retitle(view, qtbot, "No", Qt.Key_Escape)
    assert view.pane.conv.title == view.title_box.text() == "Lab 4 ideas"
    view.title_box.setFocus()
    view.title_box.clear()
    qtbot.keyClick(view.title_box, Qt.Key_Return)            # back to the first words
    assert view.title_box.text() == "Something else"
    assert view.session.chats.load(view.pane.conv.id).title == "Something else"


def test_a_title_being_typed_isnt_lost_when_another_is_opened(view, qtbot):
    use(view, "yes")
    say(view, qtbot, "One")
    first = view.pane.conv.id
    view.new()
    say(view, qtbot, "Two")
    view.title_box.setFocus()
    view.title_box.setText("Second")
    view._clicked(next(view.chats.item(i) for i in range(2)
                       if view.chats.item(i).toolTip() == "One"))
    assert view.pane.conv.id == first and view.title_box.text() == "One"
    assert sorted(s.name for s in view.session.chats.list()) == ["One", "Second"]


def three(view, qtbot):
    for text in ("One", "Two", "Three"):
        view.new()
        use(view, "yes")
        say(view, qtbot, text)
    return {s.name: s.id for s in view.session.chats.list()}


def shown(view):
    items = [view.chats.item(i) for i in range(view.chats.count())]
    return [i.text().splitlines()[0] for i in items if not i.isHidden()]


def test_pinned_ones_are_first_and_one_click_shows_only_them(view, qtbot):
    ids = three(view, qtbot)
    qtbot.mouseClick(view.pinned_btn, Qt.LeftButton)
    assert shown(view) == [] and "None are pinned yet" in view.none.text()
    qtbot.mouseClick(view.pinned_btn, Qt.LeftButton)
    view.open_id(ids["One"])
    press(view, "Pin")
    assert shown(view)[0] == "One" and len(shown(view)) == 3 and view.pin_btn.text() == "Unpin"
    assert not view.chats.item(0).icon().isNull() and view.chats.item(1).icon().isNull()
    qtbot.mouseClick(view.pinned_btn, Qt.LeftButton)
    assert shown(view) == ["One"]
    view.pane.keep()                                         # saving doesn't unpin it
    assert view.session.chats.load(ids["One"]).pinned
    view.set_pinned(ids["Two"], True)                        # from the list's menu
    assert sorted(shown(view)) == ["One", "Two"]
    view.search.setText("tw")
    assert shown(view) == ["Two"]
    view.search.clear()
    press(view, "Unpin")
    assert shown(view) == ["Two"] and not view.session.chats.load(ids["One"]).pinned
    view.new()
    assert len(shown(view)) == 3


def test_a_pin_survives_an_answer_that_was_on_its_way(view, service, qtbot):
    use(view, "yes")
    service.how = "slow"
    say(view, qtbot, "One", wait=False)
    waiting = view.pane.conv.id
    view.new()
    view.set_pinned(waiting, True)
    service.go_on.set()
    done(view, qtbot)
    assert view.session.chats.load(waiting).pinned


# ---- the keys, as in Claude and ChatGPT ------------------------------------------------------
def test_enter_sends_and_shift_enter_starts_a_new_line(view, service, qtbot):
    use(view, "yes")
    box = view.pane.box
    qtbot.keyClicks(box, "one")
    qtbot.keyClick(box, Qt.Key_Return, Qt.ShiftModifier)
    qtbot.keyClicks(box, "two")
    assert box.toPlainText() == "one\ntwo" and service.got == []
    qtbot.keyClick(box, Qt.Key_Return)
    done(view, qtbot)
    assert service.got[-1]["body"]["messages"][0]["content"] == "one\ntwo"
    assert box.toPlainText() == ""
    qtbot.keyClick(box, Qt.Key_Return)                       # nothing typed: nothing happens
    assert box.toPlainText() == "" and len(service.got) == 1
    for key, mod in ((Qt.Key_Enter, Qt.KeypadModifier), (Qt.Key_Return, Qt.ControlModifier)):
        qtbot.keyClicks(box, "more")
        qtbot.keyClick(box, key, mod)
        done(view, qtbot)
        assert box.toPlainText() == ""
    assert len(service.got) == 3


def test_enter_leaves_the_text_alone_when_it_cant_be_sent(view, service, qtbot):
    box = view.pane.box
    qtbot.keyClicks(box, "hello")
    qtbot.keyClick(box, Qt.Key_Return)                       # no model chosen
    assert box.toPlainText() == "hello" and service.got == []
    use(view, "yes")
    service.how = "slow"
    qtbot.keyClick(box, Qt.Key_Return)
    qtbot.keyClicks(box, "next")
    qtbot.keyClick(box, Qt.Key_Return)                       # an answer is still coming
    assert box.toPlainText() == "next" and len(view.pane.conv.exchanges) == 1
    service.go_on.set()
    done(view, qtbot)
