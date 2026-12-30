"""The formats people, other programs and models can write, and their documents.

Each document (the .md files here) is one text for three readers: the manual
points people to it, `painter format` prints it, and it is what a model gets
when it is asked to write that kind of file. They are package data, so an
installed Painter has them. README.md lists every format, Painter's own records
included. tests/test_formats.py keeps them in step with the code.
"""
from __future__ import annotations

from dataclasses import dataclass
from importlib.resources import files

from painter.quiz.document import SCHEMA as QUIZ_SCHEMA
from painter.rubric.model import SCHEMA as RUBRIC_SCHEMA


@dataclass(frozen=True)
class Format:
    name: str                          # what `painter format` calls it
    title: str
    version: str                       # its version line, "" when the file has none
    what: str                          # one line, for a list
    student_info: bool                 # whether such a file names students

    @property
    def text(self) -> str:
        """The document, in Markdown (ASCII only, so any terminal can show it)."""
        return files(__name__).joinpath(f"{self.name}.md").read_text(encoding="utf-8")


FORMATS: dict[str, Format] = {f.name: f for f in (
    Format("rubric", "Rubric", RUBRIC_SCHEMA,
           "categories and deduction codes to grade with", False),
    Format("grade-file", "Grade file", "",
           "one section's grades and comments for an assignment", True),
    Format("quiz", "Quiz draft", QUIZ_SCHEMA,
           "a quiz's settings and questions, to push to Canvas", False),
    Format("class-list", "Class list", "",
           "students and their sections, as `painter roster` writes it", True),
)}
