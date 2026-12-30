"""The deletion list: its tab, its four buttons, adding by hand, and the reminder."""
from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt  # noqa: E402

from painter.llm import conversation as cv  # noqa: E402
from painter.llm import model as m  # noqa: E402


def make(store, title, listed=True) -> cv.Conversation:
    c = cv.start(title=title)
    c.exchanges.append(cv.Exchange(cv.new_id(), cv.now(), "Hello", [
        cv.Attachment(cv.new_id(), "a.txt", m.FILE_TEXT, "AAA")]))
    if listed:
        c.to_delete = cv.now()
    store.save(c)
    return c


@pytest.fixture
def three(window):
    store = window.session.chats
    return [make(store, "One"), make(store, "Two"), make(store, "Keep", listed=False)]


@pytest.fixture
def tab(window, three):
    window.show()
    window.go("ask_model", deletion=True)
    d = window.views["ask_model"].deletion
    d.asked = []
    d.confirm = lambda parent, n: d.asked.append(n) or True
    return d


def names(window):
    return sorted(s.name for s in window.session.chats.list())


def tick(d, *titles):
    for r, s in enumerate(d.rows):
        d.table.item(r, 0).setCheckState(Qt.Checked if s.name in titles else Qt.Unchecked)


def shown(d):
    return [d.table.item(r, 0).text() for r in range(d.table.rowCount())]


# ---- the four buttons ------------------------------------------------------------------
def test_the_tab_shows_only_what_was_put_there(window, tab):
    v = window.views["ask_model"]
    assert sorted(shown(tab)) == ["One", "Two"] and tab.isVisible()
    assert v.delete_tab.text() == "Deletion list (2)"
    assert not tab.delete_some.isEnabled() and tab.delete_all.isEnabled()


def test_delete_selected_removes_its_files_and_nothing_else(window, tab, three):
    root = window.session.chats.root
    tick(tab, "One")
    tab.delete_some.click()
    assert tab.asked == [1] and names(window) == ["Keep", "Two"]
    assert sorted(p.name for p in root.iterdir()) == sorted([three[1].id, three[2].id])
    assert shown(tab) == ["Two"] and "1 conversation deleted" in tab.banner.title.text()


def test_delete_all_means_the_list_not_every_conversation(window, tab):
    tab.delete_all.click()
    assert tab.asked == [2] and names(window) == ["Keep"]
    assert shown(tab) == [] and tab.empty.isVisible() and not tab.delete_all.isEnabled()


def test_nothing_is_deleted_without_a_yes(window, tab):
    tab.confirm = lambda parent, n: False
    tab.delete_all.click()
    assert names(window) == ["Keep", "One", "Two"] and len(shown(tab)) == 2


def test_clear_takes_them_off_and_keeps_them(window, tab):
    tick(tab, "One")
    tab.clear_some.click()
    assert shown(tab) == ["Two"]
    tab.clear_all.click()
    assert shown(tab) == [] and names(window) == ["Keep", "One", "Two"] and tab.asked == []


def test_one_that_cant_be_removed_stays_with_the_reason(window, tab, three, monkeypatch):
    real = Path.rename

    def rename(self, target):
        if self.name == three[0].id:
            raise PermissionError(13, "The file is in use")
        return real(self, target)
    monkeypatch.setattr(Path, "rename", rename)
    tab.delete_all.click()
    assert names(window) == ["Keep", "One"] and shown(tab) == ["One"]
    assert "1 deleted, 1 couldn't be" in tab.banner.title.text()
    assert "The file is in use" in tab.table.item(0, 3).text()


def test_the_open_conversation_isnt_written_back_after_deleting_it(window, tab, three):
    v = window.views["ask_model"]
    v.open_id(three[0].id)
    v.show_tab(True)
    tab.delete_all.click()
    v.show_tab(False)
    assert v.pane.conv.id != three[0].id and v.pane.conv.exchanges == []
    window.go("connect")
    assert names(window) == ["Keep"]


def test_one_being_answered_has_to_wait(window, tab, three):
    tab.busy = lambda: three[1].id
    tab.delete_all.click()
    assert names(window) == ["Keep", "Two"] and "still answering" in tab.table.item(0, 3).text()


# ---- getting on it, and off ----------------------------------------------------------------
def test_adding_the_open_one_by_hand_and_changing_your_mind(window, tab, three):
    v = window.views["ask_model"]
    v._open_listed(three[2].id)
    assert v.stack.currentIndex() == 0 and v.list_btn.text() == "Delete later"
    v.list_btn.click()
    assert v.delete_tab.text() == "Deletion list (3)" and v.list_btn.text() == "Don't delete"
    v.pane.box.setPlainText("a draft")
    v.pane.keep()                                            # saving doesn't undo it
    assert window.session.chats.load(three[2].id).to_delete
    v.show_tab(True)
    tick(tab, "Keep")
    tab.clear_some.click()
    v.pane.keep()                                            # nor does it put it back
    assert not window.session.chats.load(three[2].id).to_delete
    v.show_tab(False)
    assert v.list_btn.text() == "Delete later"


def test_one_used_after_it_was_added_says_so(window, tab, three):
    three[0].used = "2099-01-01T00:00:00+00:00"
    window.session.chats.save(three[0])
    window.views["ask_model"].refresh()
    row = shown(tab).index("One")
    assert "Used since it was added" in tab.table.item(row, 3).text()


def test_one_that_cant_be_read_can_still_be_deleted(window, tab):
    bad = window.session.chats.root / cv.new_id()
    bad.mkdir()
    (bad / "conversation.json").write_text('{"schema": "painter.conversation/9"}')
    v = window.views["ask_model"]
    v.set_listed(bad.name, True)
    assert "newer Painter" in tab.table.item(shown(tab).index("Can't be read"), 3).text()
    assert (bad / "conversation.json").read_text() == '{"schema": "painter.conversation/9"}'
    v.set_listed(bad.name, False)
    assert len(shown(tab)) == 2
    v.set_listed(bad.name, True)
    tick(tab, "Can't be read")
    tab.delete_some.click()
    assert not bad.exists()


# ---- the reminder -----------------------------------------------------------------------------
def reopened(window, qtbot):
    from painter.gui.app import MainWindow
    from painter.gui.session import Session
    w = MainWindow(Session(window.session.settings_path, env={}, store=window.session.store))
    qtbot.addWidget(w)
    w.show()
    return w


def test_opening_painter_says_how_many_are_waiting(window, three, qtbot):
    assert "chats-waiting" not in window.messages            # none when it opened
    w = reopened(window, qtbot)
    assert w.session.canvas is None and w.notice.title.text() == \
        "2 model conversations are waiting to be deleted"
    w.messages.current.actions[0][1]()                       # Open the deletion list
    d = w.views["ask_model"].deletion
    assert w.current.name == "ask_model" and d.isVisible()
    tick(d, "One")
    d.confirm = lambda parent, n: True
    d.delete_some.click()
    assert w.notice.title.text() == "1 model conversation is waiting to be deleted"
    d.clear_all.click()
    assert "chats-waiting" not in w.messages


def test_a_closed_reminder_stays_closed_until_the_next_time(window, three, qtbot):
    w = reopened(window, qtbot)
    w.close_notice()
    w.go("ask_model")
    assert "chats-waiting" not in w.messages
    assert "chats-waiting" in reopened(w, qtbot).messages


def test_no_reminder_for_an_empty_list(window, qtbot):
    make(window.session.chats, "Keep", listed=False)
    assert "chats-waiting" not in reopened(window, qtbot).messages
