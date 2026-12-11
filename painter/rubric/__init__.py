"""Deduction rubrics: the model, loading and checking, scoring, comments.

No I/O here (tests enforce it); storage/rubricfile.py reads and writes files.
See docs/manual.md, "Rubric files".
"""
from painter.rubric.comment import (
    GROUP_LABEL, SINGLE_LABEL, ParsedComment, format_comment, parse_comment,
)
from painter.rubric.load import RubricCheck, load_rubric, rubric_hash, rubric_to_data
from painter.rubric.model import ENGINE_VERSION, SCHEMA, Rubric, fmt, fmt_grade, to_c
from painter.rubric.score import Result, merge_selections, score, score_member
from painter.rubric.summary import CategoryAverage, Summary, summarize

__all__ = [
    "ENGINE_VERSION", "GROUP_LABEL", "ParsedComment", "Result", "Rubric", "RubricCheck",
    "CategoryAverage", "SCHEMA", "SINGLE_LABEL", "Summary", "fmt", "fmt_grade", "format_comment",
    "load_rubric", "merge_selections", "parse_comment", "rubric_hash", "rubric_to_data",
    "score", "score_member", "summarize", "to_c",
]
