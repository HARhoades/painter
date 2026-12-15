"""Points planning: the quiz's proposed total, categories with point budgets,
and splitting a category's budget among its questions.

doc["gradebook"]["target_points"]: the proposed total (None: none set).
doc["point_plan"] = {"auto_split": bool, "categories": [{"name", "points"}]}
item["category"]: the category's name, or None.

None of this is sent to Canvas: Canvas gets each question's points and the
gradebook total as before. Allocated points are always the questions' own
points added up, so the tally and what Canvas receives can't disagree.
"""
from __future__ import annotations

from painter.quiz.document import total_points
from painter.quiz.items import read_only


def default_plan() -> dict:
    return {"auto_split": False, "categories": []}


def plan(doc: dict) -> dict:
    """The draft's point plan, for reading (a draft without one isn't changed)."""
    p = doc.get("point_plan") or {}
    return {"auto_split": bool(p.get("auto_split")), "categories": p.get("categories") or []}


def distribute(total, n: int) -> list[int]:
    """total whole points over n questions, the remainder to the first ones:
    10 over 3 -> [4, 3, 3]."""
    if n <= 0:
        return []
    base, extra = divmod(int(total), n)
    return [base + (i < extra) for i in range(n)]


def budget(doc: dict, name: str):
    """A category's point budget, or None."""
    return next((c.get("points") for c in plan(doc)["categories"] if c.get("name") == name),
                None)


def members(doc: dict, name: str) -> list[dict]:
    """The questions in a category that take points (read-only cards keep theirs)."""
    return [it for it in doc.get("items") or []
            if it.get("category") == name and not read_only(it)]


def splittable(points) -> bool:
    return isinstance(points, (int, float)) and not isinstance(points, bool) and \
        float(points).is_integer() and points >= 0


def managed(doc: dict, item: dict) -> bool:
    """True when the item's points are set by its category's split."""
    return bool(plan(doc)["auto_split"]) and not read_only(item) and \
        splittable(budget(doc, item.get("category")))


def apply_split(doc: dict) -> list[str]:
    """With auto split on, give each category's questions their share of its
    budget. Returns the ids of the questions whose points changed."""
    changed: list[str] = []
    if not plan(doc)["auto_split"]:
        return changed
    for cat in plan(doc)["categories"]:
        pts = cat.get("points")
        if not splittable(pts):
            continue
        group = members(doc, cat.get("name"))
        for item, share in zip(group, distribute(pts, len(group))):
            if item.get("points") != share:
                item["points"] = share
                changed.append(item["id"])
    return changed


def allocated(doc: dict) -> float:
    """The points the questions add up to."""
    return total_points(doc)


def tally(doc: dict) -> tuple[str, float, float | None]:
    """(state, allocated, proposed): state is "none" (no total proposed),
    "ok" (they match), "under" or "over"."""
    have = allocated(doc)
    want = (doc.get("gradebook") or {}).get("target_points")
    if not isinstance(want, (int, float)) or isinstance(want, bool):
        return "none", have, None
    if abs(have - want) < 1e-9:
        return "ok", have, want
    return ("under" if have < want else "over"), have, want


def category_names(doc: dict) -> list[str]:
    """The categories in the plan, then any only used on questions."""
    names = [c.get("name") for c in plan(doc)["categories"] if c.get("name")]
    for it in doc.get("items") or []:
        if it.get("category") and it["category"] not in names:
            names.append(it["category"])
    return names
