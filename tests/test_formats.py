"""The format documents (painter/formats/*.md) agree with the code.

They are what people, and models asked to write a file, go by: so every example
has to load, every key the code reads has to be described, and the versions
have to match.
"""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path
import re

import pytest

from painter.cli.main import main
from painter.formats import FORMATS
from painter.quiz import types
from painter.quiz.document import (
    CORRECTNESS_QUALIFIERS, GRADING_TYPES, RESPONSE_QUALIFIERS, RESULT_DATES, SCORE_TO_KEEP,
    new_quiz,
)
from painter.quiz.items import new_item
from painter.quiz.types import numeric, rich_fill_blank
from painter.quiz.validate import check_item, check_quiz
from painter.quiz.windows import new_window
from painter.rubric.lint import lint
from painter.rubric.load import load_rubric, rubric_to_data
from painter.rubric.model import KINDS
from painter.services.grade_edits import refusal
from painter.services.grade_files import GRADE_FILE_KEYS, parse_grade_file
from painter.services.organize import read_roster_csv
from painter.services.roster_export import ROSTER_CSV_COLUMNS
from painter.services.rubric_tryit import try_codes

ROOT = Path(__file__).resolve().parent.parent
FOLDER = ROOT / "painter" / "formats"
GOLDEN = ROOT / "tests" / "golden" / "rubrics" / "authoring" / "every-feature.painter.json"


def fences(text: str) -> list[str]:
    return re.findall(r"^```\w*\n(.*?)^```", text, re.M | re.S)


def example(name: str) -> str:
    """The block under "## Example": the document's one whole file."""
    text = FORMATS[name].text
    return fences(text[text.index("\n## Example\n"):])[0]


def described(name: str) -> set[str]:
    """Every word the document puts in backticks (outside its examples)."""
    text = re.sub(r"^```\w*\n.*?^```", "", FORMATS[name].text, flags=re.M | re.S)
    return set(re.findall(r"`([^`\n]+)`", text))


class Spy(dict):
    """A dict that notes which keys are asked for, all the way down."""
    asked: set = set()

    def __init__(self, data):
        super().__init__({k: spy(v) for k, v in data.items()})

    def get(self, key, default=None):
        Spy.asked.add(key)
        return super().get(key, default)

    def __getitem__(self, key):
        Spy.asked.add(key)
        return super().__getitem__(key)


def spy(value):
    if isinstance(value, dict):
        return Spy(value)
    return [spy(v) for v in value] if isinstance(value, list) else value


# ---- every document ----------------------------------------------------------------
def test_each_format_has_a_document_and_the_index_lists_it():
    index = (FOLDER / "README.md").read_text(encoding="utf-8")
    files = {p.stem for p in FOLDER.glob("*.md")} - {"README"}
    assert files == set(FORMATS)
    for f in FORMATS.values():
        assert f"[{f.name}.md]({f.name}.md)" in index
        assert (f"`{f.version}`" if f.version else "Version: none") in f.text
        assert f"Student information: {'always' if f.student_info else 'none'}" in f.text


def test_the_documents_are_plain_ascii():
    """So `painter format` prints them in any Windows terminal."""
    for path in FOLDER.glob("*.md"):
        assert path.read_text(encoding="utf-8").isascii(), path.name


def test_the_index_names_every_version_line_in_the_code():
    index = (FOLDER / "README.md").read_text(encoding="utf-8")
    found = set()
    for path in (ROOT / "painter").rglob("*.py"):
        found |= set(re.findall(r'"(painter\.[a-z-]+/\d+)"', path.read_text(encoding="utf-8")))
    assert len(found) >= 6
    assert {v for v in found if f"`{v}`" not in index} == set()


def test_the_documents_are_installed_with_painter():
    assert '"painter.formats" = ["*.md"]' in (ROOT / "pyproject.toml").read_text(encoding="utf-8")


# ---- rubric ------------------------------------------------------------------------
def test_the_rubric_example_has_nothing_to_report():
    data = json.loads(example("rubric"))
    check = load_rubric(data)
    assert check.problems == [] and lint(check.rubric) == []
    assert rubric_to_data(check.rubric) == data          # every key understood, none left over


def test_every_key_the_rubric_reader_asks_for_is_described():
    Spy.asked = set()
    for data in (json.loads(example("rubric")), json.loads(GOLDEN.read_text(encoding="utf-8"))):
        assert load_rubric(Spy(data)).ok
    asked = Spy.asked - {"schemaVersion"} - set(load_rubric(
        json.loads(GOLDEN.read_text(encoding="utf-8"))).rubric.codes)
    assert {"total_points", "comment_required", "renumbered"} <= asked      # the spy works
    assert asked - described("rubric") == set()
    assert set(KINDS) <= described("rubric")


# ---- grade file ----------------------------------------------------------------------
def test_the_grade_file_example_reads(tmp_path):
    path = tmp_path / "A1-lab.txt"
    path.write_text(example("grade-file"), encoding="utf-8")
    gf = parse_grade_file(path)
    assert (gf.assignment_id, gf.course_id, gf.section_id) == (280869, 24463, 27440)
    assert [s.grade for s in gf.students] == ["46.5", "EX", ""] and gf.blank_entries == 1


def test_the_grade_file_example_is_what_the_rubric_example_gives(tmp_path):
    """The comment shown is one the Grade screen would write, word for word."""
    path = tmp_path / "A1-lab.txt"
    path.write_text(example("grade-file"), encoding="utf-8")
    casey = parse_grade_file(path).students[0]
    out = try_codes(load_rubric(example("rubric")).rubric, ["A4x2", "A6"])
    assert casey.comments.startswith(out.comment)
    assert out.comment.splitlines()[0] == f"Score: {casey.grade}/50"


def test_the_grade_file_keys_are_described():
    words = described("grade-file")
    for block, keys in GRADE_FILE_KEYS.items():
        assert {f"[{block}]", *keys} <= words
    for line in ("Grade = 0 because", "[Note]"):         # rule 3
        assert refusal("9", f"First line\n{line}")


# ---- class list ------------------------------------------------------------------------
def test_the_class_list_example_reads(tmp_path):
    path = tmp_path / "roster.csv"
    path.write_text(example("class-list"), encoding="utf-8")
    assert len(read_roster_csv(path)) == 3
    assert next(csv.reader(io.StringIO(example("class-list")))) == ROSTER_CSV_COLUMNS
    assert set(ROSTER_CSV_COLUMNS) <= described("class-list")


# ---- quiz draft --------------------------------------------------------------------------
def bodies() -> dict[str, dict]:
    """type -> the body shown under its heading."""
    text = FORMATS["quiz"].text
    text = text[text.index("## Question types"):text.index("## Images")]
    parts = re.split(r"^### `([\w-]+)`$", text, flags=re.M)[1:]
    return {slug: json.loads(fences(part)[0]) for slug, part in zip(parts[::2], parts[1::2])}


def keys_in(value) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in keys_in(v)}
    return {k for v in value for k in keys_in(v)} if isinstance(value, list) else set()


def test_the_quiz_example_can_be_pushed_as_it_is():
    doc = json.loads(example("quiz"))
    assert check_quiz(doc) == []
    blank = {**new_quiz("x"), "items": [new_item("choice")]}
    assert set(doc) == set(blank) and set(doc["settings"]) == set(blank["settings"])
    assert all(set(it) == set(blank["items"][0]) for it in doc["items"])


@pytest.mark.parametrize("slug", types.PICKER)
def test_each_question_type_is_shown_whole(slug):
    body = bodies()[slug]
    assert set(types.get(slug).default_body()) == set(body)
    item = {**new_item(slug), "stem_html": "<p>Text</p>", "body": body}
    if slug == "rich-fill-blank":
        stem = re.search(r"`(<p>\[\[.*?)`", FORMATS["quiz"].text, re.S).group(1)
        item["stem_html"] = stem
    problems = [p for p in check_item(item) if p.blocking]
    # The document says so: Painter makes a formula's solutions, in the editor.
    assert [p.where for p in problems] == (["solutions"] if slug == "formula" else [])


def test_the_quiz_variants_are_all_shown():
    shown = bodies()
    assert set(shown) == set(types.PICKER)
    assert {a["kind"]: set(a) - {"id", "kind"} for a in shown["numeric"]["answers"]} == \
        {k: set(v) for k, v in numeric.KEYS.items()}
    assert {b["kind"]: set(b) for b in shown["rich-fill-blank"]["blanks"]} == \
        {k: set(rich_fill_blank.new_blank(k, "x", [])) for k in rich_fill_blank.KINDS}


def test_the_quiz_keys_and_values_are_described():
    words = described("quiz")
    doc = {**new_quiz("x"), "windows": [new_window(1)], "items": [new_item("choice")]}
    assert keys_in({k: v for k, v in doc.items() if k != "items"}) - words == set()
    assert (keys_in(doc["items"]) - keys_in(doc["items"][0]["body"]) | {"category"}) \
        - words == set()
    assert set(GRADING_TYPES) | set(SCORE_TO_KEEP) | set(rich_fill_blank.MATCH) <= words
    assert set(numeric.PRECISION) | set(numeric.MARGIN) <= words
    assert {*RESULT_DATES, *RESPONSE_QUALIFIERS, *CORRECTNESS_QUALIFIERS} <= words


# ---- the command ---------------------------------------------------------------------------
def test_the_command_lists_and_prints(capsys):
    assert main(["format"]) == 0
    out = capsys.readouterr().out
    assert all(name in out for name in FORMATS) and "painter.rubric/1" in out
    assert main(["format", "quiz"]) == 0
    assert capsys.readouterr().out == FORMATS["quiz"].text
    with pytest.raises(SystemExit) as stop:
        main(["format", "nothing"])
    assert stop.value.code == 2
