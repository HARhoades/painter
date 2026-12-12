"""Rubric grading G6: Settings › Saved grading (services/saved_grading.py)."""
from __future__ import annotations

from datetime import datetime
import json

from painter.services.grading_records import write_record
from painter.services.grading_session import open_session, save_session, SessionRequest
from painter.services.saved_grading import (
    delete_records_older_than, delete_sessions, saved_grading, size_text,
)
import painter.storage.grading_store as store
from tests.test_grading_session import (  # noqa: F401  (fixtures and helpers)
    POSTED, RUBRIC, grade_file, opened, post_rows, posted_session, setup,
)


def second_section(tmp_path, root):
    """Another grade file (section 13), graded but never posted."""
    folder = tmp_path / "other"
    folder.mkdir()
    gf = grade_file(folder)
    gf.write_text(gf.read_text(encoding="utf-8").replace("id=12", "id=13"), encoding="utf-8")
    s = open_session(SessionRequest(gf, RUBRIC, course_id=100, root=root)).session
    s.state("id:501").sel = {"C1": 1}
    save_session(s)
    return s


def test_what_is_kept_and_which_sessions_are_posted(setup, tmp_path):
    s = posted_session(setup)
    s.updated = "2026-12-10T11:00:00"                 # graded, then posted at noon
    store.write_json(s.path, json.loads(s.path.read_text(encoding="utf-8")) | {"updated": s.updated})
    write_record(s, post_rows(s), POSTED)
    other = second_section(tmp_path, s.root)
    sg = saved_grading(s.root)
    assert sg.sessions.files == 2 and sg.sessions.bytes > 0
    assert sg.records.files == 1 and sg.rubrics.files == 1
    assert sg.oldest_record == "2026-12-10T12:00:00"
    posted = {x.path: x.posted for x in sg.saved}
    assert posted == {s.path: True, other.path: False}
    assert [x.section for x in sg.posted_sessions] == ["A2-8"]


def test_a_session_changed_after_its_post_is_not_posted(setup):
    s = posted_session(setup)
    write_record(s, post_rows(s), POSTED)
    s.state("id:504").sel = {"C1": 1}
    save_session(s)                                   # updated now, after the noon post
    assert [x.posted for x in saved_grading(s.root).saved] == [False]


def test_deleting_posted_sessions_keeps_the_rest(setup, tmp_path):
    s = posted_session(setup)
    s.updated = "2026-12-10T11:00:00"
    store.write_json(s.path, json.loads(s.path.read_text(encoding="utf-8")) | {"updated": s.updated})
    write_record(s, post_rows(s), POSTED)
    other = second_section(tmp_path, s.root)
    assert delete_sessions(s.root) == 1
    assert not s.path.exists() and other.path.exists()
    assert saved_grading(s.root).records.files == 1          # the record stays
    assert delete_sessions(s.root, posted_only=False) == 1
    assert saved_grading(s.root).sessions.files == 0


def test_deleting_old_records_and_their_rubric_copies(setup):
    s = posted_session(setup)
    write_record(s, post_rows(s), datetime(2025, 1, 5, 9, 0))
    write_record(s, post_rows(s), POSTED)
    now = datetime(2026, 12, 12)
    assert delete_records_older_than(s.root, 365, now) == 1
    sg = saved_grading(s.root)
    assert sg.records.files == 1 and sg.rubrics.files == 1
    assert delete_records_older_than(s.root, None, now) == 1
    sg = saved_grading(s.root)
    assert sg.records.files == 0 and sg.rubrics.files == 0     # no record uses it


def test_nothing_saved_yet(tmp_path):
    sg = saved_grading(tmp_path / "grades")
    assert (sg.sessions.files, sg.records.files, sg.saved, sg.oldest_record) == (0, 0, [], "")
    assert delete_sessions(tmp_path / "grades", posted_only=False) == 0


def test_a_damaged_session_file_is_reported_not_deleted(setup):
    s = posted_session(setup)
    bad = store.sessions_dir(s.root) / "broken.json"
    bad.write_text("{not json", encoding="utf-8")
    sg = saved_grading(s.root)
    assert any("broken.json" in w for w in sg.warnings)
    delete_sessions(s.root, posted_only=False)
    assert bad.exists()


def test_sizes():
    assert [size_text(n) for n in (512, 2048, 3 * 1024 * 1024)] == ["512 bytes", "2 KB", "3.0 MB"]
