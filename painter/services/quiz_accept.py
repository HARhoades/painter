"""Update a draft with the changes made in Canvas that the user chose to keep.

Changes the draft and its course record on this computer only. Works from a
plan (quiz_sync.plan_push), so what is taken is exactly what was shown; if the
draft has changed since, nothing is done. The version before is kept, so it
can be undone.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from pathlib import Path

from painter.errors import InvalidInput
from painter.quiz.accept import (
    accept_deleted, accept_item, accept_new, accept_order, accept_quiz,
)
from painter.quiz.sync import CANVAS_ONLY, DELETED_IN_CANVAS
from painter.storage.quizbind import load_binding, save_binding
from painter.storage.quizlib import dumps, load_quiz, save_quiz


@dataclass
class Accepted:
    draft: Path
    base_url: str
    done: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    before: dict = field(default_factory=dict)            # the draft ...
    before_binding: dict = field(default_factory=dict)    # ... and the record, for undo
    after: str = ""                                       # the draft as saved


def accept_changes(plan) -> Accepted:
    """Take the entries marked "accept" in the plan. Nothing is sent to Canvas."""
    draft, course = plan.request.draft, plan.request.course_id
    doc = load_quiz(draft)
    if dumps(doc) != dumps(plan.doc):
        raise InvalidInput("The draft changed after it was compared with Canvas. Check again, "
                           "then choose.")
    binding = load_binding(draft, plan.base_url, course)
    out = Accepted(Path(draft), plan.base_url, before=copy.deepcopy(doc),
                   before_binding=copy.deepcopy(binding))
    remote = {str(q["id"]): q for q in plan.remote_items}
    for d in [d for d in plan.diff.items if d.accept]:
        if d.state == DELETED_IN_CANVAS:
            accept_deleted(doc, binding, d.item_id)
            out.done.append(f"{d.label} removed from the draft")
        elif d.state == CANVAS_ONLY:
            accept_new(doc, binding, remote[d.canvas_id], plan.remote_items, plan.hashes)
            out.done.append(f"{d.label} added to the draft")
        else:
            out.notes += accept_item(doc, binding, d.item_id, remote[d.canvas_id], plan.hashes)
            out.done.append(f"{d.label} is now as in Canvas")
    if plan.accept_order:
        accept_order(doc, binding, plan.remote_items)
        out.done.append("the questions are in Canvas's order")
    if plan.accept_quiz:
        out.notes += accept_quiz(doc, binding, plan.remote_quiz, plan.group_names, plan.hashes)
        out.done.append("the quiz's settings are now as in Canvas")
    out.notes = list(dict.fromkeys(out.notes))
    if out.done:
        _write(out, doc, binding)
    return out


def _write(out: Accepted, doc: dict, binding: dict) -> None:
    """The draft first: if the record can't be written, the draft goes back, so
    the two never disagree."""
    save_quiz(out.draft, doc)
    try:
        save_binding(out.draft, binding, out.base_url, pushed=False)
    except OSError:
        save_quiz(out.draft, out.before)
        raise
    out.after = dumps(doc)


def undo(accepted: Accepted) -> None:
    """Put the draft and its record back as they were. Refused once the draft has
    been edited since."""
    if dumps(load_quiz(accepted.draft)) != accepted.after:
        raise InvalidInput("The draft has been edited since, so it can't be put back.")
    save_quiz(accepted.draft, accepted.before)
    save_binding(accepted.draft, accepted.before_binding, accepted.base_url, pushed=False)
