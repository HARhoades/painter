"""Grading G10: saved notes, kept by rubric and code beside the rubric file."""
from __future__ import annotations

import json

import pytest

from painter.services.saved_notes import ADJUSTMENTS, NoteBank, SavedNote, names_in
from painter.storage.notebank import notes_path


def test_notes_live_beside_the_rubric_by_its_id(tmp_path):
    rubric = tmp_path / "Rubrics" / "si105.json"
    assert notes_path(rubric, "SI105 AY27/1") == tmp_path / "Rubrics" / "_notes" / "SI105-AY27-1.json"
    assert notes_path(rubric, "") == tmp_path / "Rubrics" / "_notes" / "si105.json"


def test_save_use_and_order_most_used_first(tmp_path):
    bank = NoteBank(tmp_path / "r.json", "R1")
    bank.save_note("C3", "  Video under 2 minutes ", "1.5")
    bank.save_note("C3", "No narration", "1")
    bank.save_note("C3", "", "1")                                  # empty: ignored
    bank.use_note("C3", "No narration")
    assert bank.notes_for("C3") == [SavedNote("No narration", "1", 1),
                                    SavedNote("Video under 2 minutes", "1.5", 0)]
    bank.save_note("C3", "No narration", "2")                       # saved again: new points
    assert bank.notes_for("C3")[0] == SavedNote("No narration", "2", 1)
    bank.save_note(ADJUSTMENTS, "Formatting", "-0.5")
    assert bank.notes_for(ADJUSTMENTS) == [SavedNote("Formatting", "-0.5", 0)]
    assert bank.notes_for("A1") == [] and bank.has("C3", "No narration")


def test_edit_and_delete(tmp_path):
    bank = NoteBank(tmp_path / "r.json", "R1")
    bank.save_note("C3", "Short", "1")
    bank.edit_note("C3", "Short", "Too short", "1.25")
    assert bank.notes_for("C3") == [SavedNote("Too short", "1.25", 0)]
    bank.delete_note("C3", "Too short")
    assert bank.notes_for("C3") == []
    assert "C3" not in json.loads(bank.path.read_text(encoding="utf-8"))["codes"]


def test_two_writers_keep_each_other_s_notes(tmp_path):
    """Two windows (or two computers on OneDrive): each write merges with the file."""
    one, two = NoteBank(tmp_path / "r.json", "R1"), NoteBank(tmp_path / "r.json", "R1")
    one.save_note("C3", "From section A2")
    two.save_note("C3", "From section B1")
    two.save_note("D1", "Missing slide")
    assert {n.text for n in one.notes_for("C3")} == {"From section A2", "From section B1"}
    assert one.notes_for("D1")[0].text == "Missing slide"


def test_the_rubric_file_is_never_touched(tmp_path):
    rubric = tmp_path / "r.json"
    rubric.write_text('{"schema": "painter.rubric/1"}', encoding="utf-8")
    before = rubric.read_bytes()
    NoteBank(rubric, "R1").save_note("C3", "Anything")
    assert rubric.read_bytes() == before                           # the version doesn't change


def test_an_unreadable_notes_file_is_left_as_it_is(tmp_path):
    bank = NoteBank(tmp_path / "r.json", "R1")
    bank.path.parent.mkdir()
    bank.path.write_text("{ not json", encoding="utf-8")
    assert bank.notes_for("C3") == []
    with pytest.raises(OSError):
        bank.save_note("C3", "x")
    assert bank.path.read_text(encoding="utf-8") == "{ not json"


def test_a_note_naming_a_student_is_caught():
    people = [("Roe, Rick", "502"), ("De La Cruz, Ana", "503"), ("Ng, Al", "504")]
    assert names_in("Rick forgot the narration", people) == ["Rick"]
    assert names_in("See 503's file", people) == ["503"]
    assert names_in("Ana and roe both", people) == ["Roe", "Ana"]
    assert names_in("No narration at all", people) == []           # "Al", "Ng": too short
