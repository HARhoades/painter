"""Taking Canvas's version of a quiz into the draft (plan section 3). No I/O.

Each function changes a draft (and the course's record, so that both sides
read as the same afterwards) and returns notes for the user. What only the
draft has is kept: a question's category and bank origin, the point plan, and
the images' own files, which Canvas knows by other addresses.
"""
from __future__ import annotations

import copy
import re

from painter.quiz import points
from painter.quiz.document import quiz_from_canvas, total_points
from painter.quiz.items import item_from_canvas
from painter.quiz.sync import item_payload, quiz_payload, remote_item_payload

FILE_ID = re.compile(r"/files/(\d+)(?=[/?#]|$)")
SRC = re.compile(r'(<img\b[^>]*?\bsrc=")([^"]*)(")')


def local_images(obj, binding: dict):
    """A copy of obj with images Painter uploaded pointing at the draft's own
    files again. Canvas may add to an image's address, so text images are
    recognized by their file id."""
    by_file = {str(u.get("file_id")): p for p, u in (binding.get("media") or {}).items()
               if u.get("file_id")}
    hot = {u.get("url"): p for p, u in (binding.get("hotspot_media") or {}).items()
           if u.get("url")}

    def back(m):
        found = FILE_ID.search(m.group(2))
        path = by_file.get(found.group(1)) if found else None
        return m.group(1) + (path or m.group(2)) + m.group(3)

    def walk(v):
        if isinstance(v, str):
            return SRC.sub(back, v)
        if isinstance(v, dict):
            out = {k: (x if k in ("canvas_extra", "canvas_item") else walk(x))
                   for k, x in v.items()}
            if out.get("image_url") in hot and "image_file" in out:
                out["image_file"], out["image_url"] = hot[out["image_url"]], None
            return out
        if isinstance(v, list):
            return [walk(x) for x in v]
        return v
    return walk(copy.deepcopy(obj))


def _bind(binding: dict, card: dict, qi: dict, hashes: dict) -> None:
    """The record as after a push of this card: nothing differs on either side."""
    binding.setdefault("items", {})[card["id"]] = {
        "canvas_id": str(qi["id"]), "pushed": item_payload(card, binding, hashes),
        "remote": remote_item_payload(qi)}


def accept_item(doc: dict, binding: dict, item_id: str, qi: dict, hashes: dict) -> list[str]:
    """Canvas's version of one question, in place of the draft's."""
    n = next(i for i, it in enumerate(doc["items"]) if it["id"] == item_id)
    old = doc["items"][n]
    new = local_images(item_from_canvas(qi, item_id), binding)
    new.update({k: v for k, v in old.items() if k not in new or k == "from_bank"})
    notes = []
    if points.managed(doc, old) and new.get("points") != old.get("points"):
        doc["point_plan"]["auto_split"] = False
        notes.append("Splitting each category's points evenly was turned off: it would have "
                     "changed Canvas's points back (Quiz settings › Points).")
    doc["items"][n] = new
    _bind(binding, new, qi, hashes)
    return notes


def accept_deleted(doc: dict, binding: dict, item_id: str) -> None:
    """A question deleted in Canvas goes from the draft too."""
    doc["items"] = [it for it in doc["items"] if it["id"] != item_id]
    (binding.get("items") or {}).pop(item_id, None)


def accept_new(doc: dict, binding: dict, qi: dict, remote_items: list[dict],
               hashes: dict) -> None:
    """A question made in Canvas joins the draft, after the one it follows there."""
    card = local_images(item_from_canvas(qi), binding)
    if any(it.get("category") for it in doc["items"]):
        card["category"] = None
    ids = {str(s.get("canvas_id")): i for i, s in (binding.get("items") or {}).items()}
    at = 0
    for other in _in_order(remote_items):
        if str(other["id"]) == str(qi["id"]):
            break
        here = next((n for n, it in enumerate(doc["items"])
                     if it["id"] == ids.get(str(other["id"]))), None)
        at = at if here is None else here + 1
    doc["items"].insert(at, card)
    _bind(binding, card, qi, hashes)


def _in_order(remote_items: list[dict]) -> list[dict]:
    return sorted(remote_items or [], key=lambda q: q.get("position") or 0)


def accept_order(doc: dict, binding: dict, remote_items: list[dict]) -> None:
    """The questions in Canvas's order. One Canvas doesn't have stays after the
    question it follows in the draft."""
    items = binding.get("items") or {}
    place = {str(q["id"]): n for n, q in enumerate(_in_order(remote_items))}
    order, last = {}, (-1, 0)
    for it in doc["items"]:
        n = place.get(str((items.get(it["id"]) or {}).get("canvas_id")))
        last = (n, 0) if n is not None else (last[0], last[1] + 1)
        order[it["id"]] = last
    doc["items"].sort(key=lambda it: order[it["id"]])
    binding["order"] = remote_order(binding, remote_items)


def remote_order(binding: dict, remote_items: list[dict]) -> list[str]:
    """Canvas's order of the questions the record knows."""
    known = {str(s.get("canvas_id")) for s in (binding.get("items") or {}).values()}
    return [str(q["id"]) for q in _in_order(remote_items) if str(q["id"]) in known]


def accept_quiz(doc: dict, binding: dict, quiz: dict, groups: dict, hashes: dict) -> list[str]:
    """Canvas's title, instructions, dates, gradebook choices and settings. groups:
    this course's gradebook groups, id -> name."""
    theirs = local_images(quiz_from_canvas(quiz, []), binding)
    mine = doc.get("settings") or {}
    doc["title"], doc["instructions_html"] = theirs["title"], theirs["instructions_html"]
    doc["dates"] = theirs["dates"]
    doc["settings"] = {**theirs["settings"],
                       "set_in_canvas": mine.get("set_in_canvas")
                       or theirs["settings"]["set_in_canvas"]}
    gb = doc.setdefault("gradebook", {})
    gb["grading_type"] = theirs["gradebook"]["grading_type"]
    gid = quiz.get("assignment_group_id")
    if gid is not None and gid != binding.get("assignment_group_id"):
        gb["assignment_group"] = groups.get(gid)
        binding["assignment_group_id"] = gid if groups.get(gid) else None
    pp = quiz.get("points_possible")
    gb["points_possible"] = "auto" if pp is None or pp == total_points(doc) else pp
    settle_quiz(doc, binding, quiz, hashes)
    return []


def settle_quiz(doc: dict, binding: dict, quiz: dict, hashes: dict) -> None:
    """The quiz's record as after a push."""
    local = quiz_payload(doc, binding, hashes)
    binding["quiz"] = {"pushed": local,
                       "remote": {k: copy.deepcopy(quiz.get(k)) for k in local}}


