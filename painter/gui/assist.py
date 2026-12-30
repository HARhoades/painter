"""What a screen gives Model assistance: the panel beside it (gui/model_panel.py).

A screen that supports the panel returns one of these from View.assist(), and emits
assist_changed when what is open in it changes. The panel knows nothing else about it.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass


@dataclass
class Assist:
    pane: str                          # whose last model it remembers (Settings.last_models)
    about: str                         # which conversations belong to what is open
    category: str                      # what a new conversation asks for
    student_info: bool                 # whether the screen handles student information
    name: str                          # what is open, as a file for the model
    text: Callable[[], str]            # and its contents, as they are now
    hint: str                          # in the empty message box
    about_it: str                      # in an empty conversation
    show: Callable[..., None]          # (conversation, exchange, file): show it in the screen
    showing: Callable[..., bool]       # the same: is it shown now
    shown: tuple | None = None         # which one is: (conversation, exchange, file) ids
