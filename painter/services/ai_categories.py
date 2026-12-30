"""What a message can ask a model for, besides anything: its category.

A category is a small thing: its name, the format its files are in (whose document
goes to the model), and the inputs it expects. How its files are read is in
ai_replies.py, and the buttons they get are in gui/reply_cards.py. It never limits
the message or the answer. To add one: add it to CATEGORIES, and its reader and card.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

from painter.formats import FORMATS, Format
from painter.llm import conversation as cv
from painter.llm import model as m

GENERAL, RUBRIC, NOTE, GRADES = "", "rubric", "note", "grades"
# Roles: which expected input a file is
FORMAT, INSTRUCTIONS, OLDER, NEWEST = "format", "instructions", "older", "newest"
STUDENT, GRADED, SUBMISSION = "student", "graded", "submission"      # when grading
OPEN = "open"                          # what is open in the screen beside the conversation


@dataclass(frozen=True)
class Input:
    role: str
    title: str
    optional: bool = False


@dataclass(frozen=True)
class Category:
    name: str
    title: str
    hint: str                          # shown in the empty message box
    format_name: str = ""
    inputs: tuple[Input, ...] = ()
    block: str = "json"                # how the file is asked for, as a fenced block
    ask: str = ""                      # for one without a file: what the answer should be

    @property
    def format(self) -> Format | None:
        return FORMATS.get(self.format_name)


CATEGORIES: dict[str, Category] = {c.name: c for c in (
    Category(GENERAL, "General", "Write a message. Enter sends it, Shift+Enter starts a new line."),
    Category(RUBRIC, "Rubric",
             "Say what the rubric is for: the total points, the categories you want, and how "
             "strict to be. Enter sends it, Shift+Enter starts a new line.", "rubric",
             (Input(FORMAT, "Painter rubric format"),
              Input(INSTRUCTIONS, "Assignment instructions"),
              Input(OLDER, "An older rubric", optional=True))),
    Category(NOTE, "Grading note",
             "Say how to word the note to the student. Enter sends it, Shift+Enter starts a "
             "new line.", ask="If the answer has a wording for the note in it: give only the "
             "note's own text, as plain text."),
    Category(GRADES, "Grade file",
             "Say how to reword the comments. Enter sends it, Shift+Enter starts a new line.",
             "grade-file", (Input(FORMAT, "Painter grade file format"),
                            Input(GRADED, "The grades and comments")), "text"),
)}


def category(name: str) -> Category:
    """One this version doesn't know is General: the conversation is still readable."""
    return CATEGORIES.get(name, CATEGORIES[GENERAL])


def header(conv: cv.Conversation) -> str:
    """What goes above the next message, for a category with a format; "" for General."""
    cat = category(conv.category)
    if cat.format is None:
        return f"Category: {cat.title}\n{cat.ask}" if cat.ask else ""
    names = "; ".join(f.name for f in conv.files if f.included)
    lines = [f"Category: {cat.title}", f"Format: {cat.format.version or cat.format.title}"]
    if names:
        lines.append(f"Files: {names}")
    lines.append(f"If the answer has a {cat.title.lower()} in it: give the whole file, in one "
                 f"```{cat.block} block.")
    mine = None if cat.name != RUBRIC else next(
        (f for f in reversed(conv.files) if f.role == OPEN and f.included), None)
    if mine is not None:
        lines.append(f"The {cat.title.lower()} to change is in the file \"{mine.name}\". Keep "
                     "what the message doesn't ask about exactly as it is, code numbers "
                     "included.")
    return "\n".join(lines)


def format_file(cat: Category) -> cv.Attachment:
    """The format's document, as a file for the model."""
    f = cat.format
    return cv.Attachment(cv.new_id(), f"Painter {f.title.lower()} format.md", m.FILE_TEXT,
                         f.text, role=FORMAT)


def choose(conv: cv.Conversation, name: str) -> None:
    """The category of the next message. Its format's document joins the files, unless
    it's there; one that never went is taken away again when it isn't wanted."""
    conv.category = category(name).name
    cat = category(name)
    wanted = f"Painter {cat.format.title.lower()} format.md" if cat.format else ""
    conv.waiting = [f for f in conv.waiting if f.role != FORMAT or f.name == wanted]
    if cat.format is None:
        return
    have = [f for f in conv.files if f.role == FORMAT and f.name == wanted]
    if have:
        have[-1].included = True
    else:
        conv.waiting.append(replace(format_file(cat), auto=bool(conv.about)))


def missing(conv: cv.Conversation) -> list[Input]:
    """The inputs the category expects that aren't ticked. Pointed out, never required."""
    have = {f.role for f in conv.files if f.included}
    return [i for i in category(conv.category).inputs if i.role not in have]
