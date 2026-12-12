"""Rubric grading G6 in the window: Settings › Saved grading."""
from __future__ import annotations

from datetime import datetime
import json

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from painter.services.grading_records import write_record  # noqa: E402
from painter.services.grading_session import (  # noqa: E402
    SessionRequest, export_grades, mark_done, open_session, save_session,
)
import painter.storage.grading_store as store  # noqa: E402
from tests.test_grading_session import RUBRIC, grade_file, post_rows  # noqa: E402


def graded(root, folder, section=12, posted_at=None):
    folder.mkdir(parents=True, exist_ok=True)
    gf = grade_file(folder)
    gf.write_text(gf.read_text(encoding="utf-8").replace("id=12", f"id={section}"),
                  encoding="utf-8")
    s = open_session(SessionRequest(gf, RUBRIC, course_id=100, root=root)).session
    s.state("id:501").sel = {"C1": 1}
    assert mark_done(s, "id:501") == []
    save_session(s)
    if posted_at:
        export_grades(s)
        data = json.loads(s.path.read_text(encoding="utf-8"))
        store.write_json(s.path, data | {"updated": "2025-01-01T00:00:00"})
        write_record(s, post_rows(s), posted_at)
    return s


@pytest.fixture
def card(window, tmp_path):
    root = window.session.grades_root
    posted = graded(root, tmp_path / "a", 12, datetime(2025, 1, 5, 9, 0))
    open_one = graded(root, tmp_path / "b", 13)
    c = window.views["connect"].saved_grading
    c.load()
    return c, posted, open_one


def test_it_lists_sessions_and_records(card):
    c, _, _ = card
    assert "2 sessions" in c.sessions_text.text() and "1 already posted" in c.sessions_text.text()
    assert "1 record" in c.records_text.text() and "05 Jan 2025" in c.records_text.text()
    assert c.del_posted.isEnabled() and c.del_all.isEnabled() and c.del_records.isEnabled()


def test_delete_posted_sessions_asks_and_keeps_the_others(card):
    c, posted, open_one = card
    asked = []
    c.ask = lambda _p, title, text, yes: asked.append(text) or False
    c.del_posted.click()
    assert posted.path.exists() and "Their grading records stay" in asked[0]
    c.ask = lambda *a: True
    c.del_posted.click()
    assert not posted.path.exists() and open_one.path.exists()
    assert c.result.text() == "Deleted 1 session." and not c.del_posted.isEnabled()


def test_delete_all_sessions_warns_about_grading_never_posted(card):
    c, posted, open_one = card
    asked = []
    c.ask = lambda _p, title, text, yes: asked.append(text) or True
    c.del_all.click()
    assert "1 session has grading that was never posted" in asked[0]
    assert not posted.path.exists() and not open_one.path.exists()
    assert "0 sessions" in c.sessions_text.text() and not c.del_all.isEnabled()


def test_delete_records_by_age(card):
    c, _, _ = card
    c.ask = lambda *a: True
    c.age.setCurrentIndex(2)                       # older than 30 days
    c.del_records.click()
    assert c.result.text() == "Deleted 1 record." and "0 records" in c.records_text.text()
    assert not c.del_records.isEnabled()
