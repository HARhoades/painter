"""What a screen gives Model assistance: the panel beside it (gui/model_panel.py).

A screen that supports the panel returns one of these from View.assist(), and emits
assist_changed when what is open in it changes. The panel knows nothing else about it.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from painter.services.ai_categories import GENERAL, OPEN, RUBRIC


@dataclass(frozen=True)
class Item:
    """Something open in the screen that goes with every message, as it is then."""
    name: str                          # its file name, for the model
    text: str
    role: str = OPEN
    student_info: bool = False


@dataclass(frozen=True)
class More:
    """Something the screen can add, offered but not added: nothing of it is read
    before it's asked for."""
    role: str
    title: str
    link: str
    add: Callable[[], None]
    again: bool = False                # still offered once some of it is there


@dataclass
class Assist:
    pane: str                          # whose last model it remembers (Settings.last_models)
    about: str                         # which conversations belong to what is open
    category: str                      # what a new conversation asks for
    student_info: bool                 # whether the screen handles student information
    items: Callable[..., list[Item]]   # (conversation): what is open, as it is now
    hint: str                          # in the empty message box
    about_it: str                      # in an empty conversation
    show: Callable[..., None]          # (conversation, exchange, file): show it in the screen
    showing: Callable[..., bool]       # the same: is it shown now
    shown: tuple | None = None         # which one is: (conversation, exchange, file) ids
    more: list[More] = field(default_factory=list)
    categories: tuple[str, ...] = (GENERAL, RUBRIC)
    title: str = ""                    # of a new conversation; "": its first words
    subject: str = ""                  # who is open, kept with each message
    place: dict = field(default_factory=dict)      # the assignment (ai_prompts.place_of)
    whose: dict = field(default_factory=dict)      # whose grading (ai_grading.whose)
    # More than one conversation beside the screen: (name, title) of each, and the one open
    tabs: list[tuple[str, str]] = field(default_factory=list)
    tab: str = ""
    set_tab: Callable[[str], None] | None = None
    option: tuple[str, bool, Callable[[bool], None]] | None = None     # a tick box: its words…
    note: Callable[..., None] | None = None        # (exchange, answer's text): beside the note
    noted: Callable[..., bool] | None = None       # (exchange): is it there now
    fits: Callable[[object], bool] = lambda f: f.rubric is not None   # can show() show it
    settle_first: bool = True          # show the model and files first in a new conversation
