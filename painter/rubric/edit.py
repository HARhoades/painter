"""Editing a rubric document (Painter's format, as a dict): pure operations. No I/O.

Every operation takes a document and returns EditResult(doc, messages, ...);
the document passed in is never changed. The document returned is in the
saved form (rubric_to_data of what it loads to), so its keys are always in
the order a file is written in, whatever was edited.

Code ids never change except through renumber() and move_to_category().
A deleted code's id goes to its category's `retired` list and next_code()
never hands it out again.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
import re

from painter.rubric.cases import make_case
from painter.rubric.load import case_to_data, load_rubric, rubric_hash, rubric_to_data
from painter.rubric.model import CAPPED, OFF_THE_TOP, SCHEMA, expand_range

KEEP = object()                       # move(): leave a code's subcategory as it is

RUBRIC_FIELDS = {"id", "title", "total_points", "deduction_rules", "notes"}
CATEGORY_FIELDS = {"name", "scoring", "cap", "tags", "objective", "exclusive", "limits"}
SUB_FIELDS = {"name", "cap"}
CODE_FIELDS = {"name", "sub", "deduction", "covers", "zeroes_category", "review_flag",
               "aliases", "desc", "example", "note", "tags", "objective"}
ADD_CODE_FIELDS = CODE_FIELDS - {"name", "sub", "deduction", "aliases"}


class EditError(ValueError):
    """The operation can't be done (an unknown code, a code already in use...)."""


@dataclass
class EditResult:
    doc: dict
    messages: list[str] = field(default_factory=list)
    made: str | None = None                                 # the id of what was added
    plan: dict[str, str] = field(default_factory=dict)      # renumber: old -> new


# ---- finding things -------------------------------------------------------------------
def _start(doc: dict) -> dict:
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
        raise EditError("Only a rubric in Painter's format can be edited; convert it first.")
    return copy.deepcopy(doc)


def _done(doc: dict, messages=(), made=None, plan=None) -> EditResult:
    check = load_rubric(doc)
    if check.rubric is None:
        raise EditError(check.errors[0])
    return EditResult(rubric_to_data(check.rubric), list(messages), made, dict(plan or {}))


def _cat(doc: dict, cid: str) -> dict:
    for cat in doc["categories"]:
        if cat["id"] == cid:
            return cat
    raise EditError(f"There is no category {cid}.")


def _find_code(doc: dict, code: str) -> tuple[dict, int]:
    for cat in doc["categories"]:
        for i, c in enumerate(cat.get("codes", [])):
            if c["code"] == code:
                return cat, i
    raise EditError(f"There is no code {code}.")


def _taken(doc: dict) -> set[str]:
    """Every id a new code may not take: live codes, retired codes, former codes."""
    out = set()
    for cat in doc["categories"]:
        out |= {r.upper() for r in cat.get("retired", [])}
        for c in cat.get("codes", []):
            out.add(c["code"].upper())
            out |= {a.upper() for a in c.get("aliases", [])}
    return out


def _known(doc: dict) -> set[str]:
    return {c["code"] for cat in doc["categories"] for c in cat.get("codes", [])}


# ---- numbering ------------------------------------------------------------------------
def next_letter(doc: dict) -> str:
    """The next free category letter: A…Z, then AA, AB…"""
    used = {cat["id"] for cat in doc["categories"]}
    n = 1
    while True:
        k, letters = n, ""
        while k:
            k, r = divmod(k - 1, 26)
            letters = chr(65 + r) + letters
        if letters not in used:
            return letters
        n += 1


def next_code(doc: dict, cid: str) -> str:
    """The next code in a category: one past the highest of its codes, its retired
    codes and any former codes in it (A1…A6 with A7 retired gives A8)."""
    cat = _cat(doc, cid)
    pattern = re.compile(re.escape(cid) + r"(\d+)$", re.IGNORECASE)
    ids = list(cat.get("retired", []))
    for c in cat.get("codes", []):
        ids += [c["code"], *c.get("aliases", [])]
    numbers = [int(m.group(1)) for x in ids if (m := pattern.match(x))]
    return f"{cid}{max(numbers, default=0) + 1}"


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "sub"


# ---- making ---------------------------------------------------------------------------
def new_rubric(rubric_id: str, title: str, total_points=100, minimum=0.25,
               increment=0.25) -> EditResult:
    """A rubric with no categories yet (a draft until it has some)."""
    doc = {"schema": SCHEMA, "id": rubric_id, "title": title, "total_points": total_points,
           "deduction_rules": {"minimum": minimum, "increment": increment}, "categories": []}
    return _done(doc, made=rubric_id)


def add_category(doc: dict, name: str = "", cap=10, scoring: str = CAPPED,
                 cid: str | None = None, index: int | None = None) -> EditResult:
    doc = _start(doc)
    cid = cid or next_letter(doc)
    if any(cat["id"] == cid for cat in doc["categories"]):
        raise EditError(f"Category {cid} already exists.")
    cat = {"id": cid, "name": name or f"Category {cid}", "scoring": scoring, "codes": []}
    if scoring != OFF_THE_TOP:
        cat["cap"] = cap
    _insert(doc["categories"], cat, index)
    return _done(doc, made=cid)


def add_subcategory(doc: dict, cid: str, name: str, cap=None, sid: str | None = None,
                    index: int | None = None) -> EditResult:
    """cap None: the subcategory shares the category's cap."""
    doc = _start(doc)
    cat = _cat(doc, cid)
    if cat.get("scoring") == OFF_THE_TOP:
        raise EditError(f"Category {cid} is off the top, so it can't have subcategories.")
    subs = cat.setdefault("subcategories", [])
    ids = {s["id"] for s in subs}
    if sid is None:
        base = sid = _slug(name)
        n = 2
        while sid in ids:
            sid, n = f"{base}_{n}", n + 1
    elif sid in ids:
        raise EditError(f"Category {cid} already has a subcategory {sid}.")
    sub = {"id": sid, "name": name}
    if cap is not None:
        sub["cap"] = cap
    _insert(subs, sub, index)
    return _done(doc, made=sid)


def add_code(doc: dict, cid: str, name: str = "", deduction: dict | None = None,
             sub: str | None = None, code: str | None = None, index: int | None = None,
             **fields) -> EditResult:
    """A new code in a category: the next free id unless one is given (never a
    live, retired or former code). fields: covers, zeroes_category,
    review_flag, desc, example, note, tags, objective."""
    doc = _start(doc)
    cat = _cat(doc, cid)
    unknown = set(fields) - ADD_CODE_FIELDS
    if unknown:
        raise EditError(f"A code has no field {', '.join(sorted(unknown))}.")
    code = code or next_code(doc, cid)
    if code.upper() in _taken(doc):
        raise EditError(f"{code} is already a code, or was one (retired or former).")
    item = {"code": code, "name": name, "sub": sub,
            "deduction": deduction or {"kind": "fixed", "points": 1}, **fields}
    _insert(cat.setdefault("codes", []), item, index)
    return _done(doc, made=code)


def _insert(items: list, item, index) -> None:
    items.insert(len(items) if index is None else index, item)


# ---- changing -------------------------------------------------------------------------
def set_field(doc: dict, where: tuple, name: str, value) -> EditResult:
    """Set one field: where is ("rubric",), ("category", cid), ("sub", cid, sid) or
    ("code", code). None, "" or [] removes the field. Ids don't change here."""
    doc = _start(doc)
    target, allowed = _target(doc, where)
    if name not in allowed:
        raise EditError(f"{name} can't be set on a {where[0]}.")
    messages = []
    if where[0] == "category" and name == "scoring":
        messages = _switch_scoring(target, value)
    if value is None or value == "" or value == []:
        target.pop(name, None)
    else:
        target[name] = copy.deepcopy(value)
    return _done(doc, messages)


def _target(doc: dict, where: tuple) -> tuple[dict, set]:
    kind = where[0] if where else ""
    if kind == "rubric":
        return doc, RUBRIC_FIELDS
    if kind == "category":
        return _cat(doc, where[1]), CATEGORY_FIELDS
    if kind == "sub":
        for s in _cat(doc, where[1]).get("subcategories", []):
            if s["id"] == where[2]:
                return s, SUB_FIELDS
        raise EditError(f"Category {where[1]} has no subcategory {where[2]}.")
    if kind == "code":
        cat, i = _find_code(doc, where[1])
        return cat["codes"][i], CODE_FIELDS
    raise EditError(f"Nothing to edit at {where!r}.")


def _switch_scoring(cat: dict, scoring) -> list[str]:
    if scoring == OFF_THE_TOP:
        if cat.get("subcategories"):
            raise EditError(f"Category {cat['id']} has subcategories, so it can't be off "
                            "the top; remove them first.")
        if cat.pop("cap", None) is not None:
            return [f"Category {cat['id']} is now off the top; its cap was removed."]
    elif scoring == CAPPED and cat.get("cap") is None:
        return [f"Category {cat['id']} now needs a cap."]
    return []


def move(doc: dict, where: tuple, index: int, sub=KEEP) -> EditResult:
    """Put a category, a subcategory or a code at index in its own list. A code
    stays in its category; sub (a subcategory id, or None for straight in the
    category) moves it under another heading. Letters and ids stay."""
    doc = _start(doc)
    if where[0] == "category":
        items, item = doc["categories"], _cat(doc, where[1])
    elif where[0] == "sub":
        items = _cat(doc, where[1]).get("subcategories", [])
        item = _target(doc, where)[0]
    elif where[0] == "code":
        cat, i = _find_code(doc, where[1])
        items, item = cat["codes"], cat["codes"][i]
        if sub is not KEEP:
            item["sub"] = sub
    else:
        raise EditError(f"Nothing to move at {where!r}.")
    items.remove(item)
    items.insert(max(0, min(index, len(items))), item)
    return _done(doc)


# ---- deleting -------------------------------------------------------------------------
def delete_code(doc: dict, code: str) -> EditResult:
    """Remove a code, retire its id, and take it out of every exclusive group,
    limit and covers list. Saved test cases that name it are left (they show
    as broken). The messages say what else was changed."""
    doc = _start(doc)
    cat, i = _find_code(doc, code)
    del cat["codes"][i]
    retired = cat.setdefault("retired", [])
    if code.upper() not in {r.upper() for r in retired}:
        retired.append(code)
    messages = [f"{code} deleted; its id is retired and won't be used again."]
    messages += _drop_refs(doc, cat, code)
    return _done(doc, messages)


def restore_code(doc: dict, cid: str, item: dict, index: int | None = None) -> EditResult:
    """Put a deleted code back (Undo), taking its id off the retired list."""
    doc = _start(doc)
    cat = _cat(doc, cid)
    code = item["code"]
    if code in _known(doc):
        raise EditError(f"{code} is already a code.")
    cat["retired"] = [r for r in cat.get("retired", []) if r.upper() != code.upper()]
    _insert(cat.setdefault("codes", []), copy.deepcopy(item), index)
    return _done(doc, [f"{code} restored."], made=code)


def _drop_refs(doc: dict, cat: dict, code: str) -> list[str]:
    known, out = _known(doc) | {code}, []
    for c in cat.get("codes", []):
        expanded = [x for t in c.get("covers", []) for x in expand_range(t, known)]
        if code in expanded:
            c["covers"] = [x for x in expanded if x != code]
            out.append(f"{c['code']} no longer covers {code}.")
    groups = [[x for x in g if x != code] for g in cat.get("exclusive", [])]
    if any(code in g for g in cat.get("exclusive", [])):
        out.append(f"{code} was taken out of its exclusive group.")
    cat["exclusive"] = [g for g in groups if len(g) >= 2]
    for lim in cat.get("limits", []):
        if code in lim["codes"]:
            lim["codes"] = [x for x in lim["codes"] if x != code]
            out.append(f"{code} was taken out of a shared limit.")
    cat["limits"] = [lim for lim in cat.get("limits", []) if len(lim["codes"]) >= 2]
    return out


def delete_subcategory(doc: dict, cid: str, sid: str) -> EditResult:
    """Remove a subcategory heading; its codes stay, straight in the category."""
    doc = _start(doc)
    cat = _cat(doc, cid)
    subs = cat.get("subcategories", [])
    if not any(s["id"] == sid for s in subs):
        raise EditError(f"Category {cid} has no subcategory {sid}.")
    cat["subcategories"] = [s for s in subs if s["id"] != sid]
    moved = [c["code"] for c in cat.get("codes", []) if c.get("sub") == sid]
    for c in cat.get("codes", []):
        if c.get("sub") == sid:
            c.pop("sub", None)
    note = [f"{', '.join(moved)} now straight in category {cid}."] if moved else []
    return _done(doc, [f"Subcategory {sid} removed."] + note)


def delete_category(doc: dict, cid: str) -> EditResult:
    """Remove a category with no codes (delete or move its codes first)."""
    doc = _start(doc)
    cat = _cat(doc, cid)
    if cat.get("codes"):
        raise EditError(f"Category {cid} still has codes; delete or move them first.")
    doc["categories"] = [c for c in doc["categories"] if c["id"] != cid]
    return _done(doc, [f"Category {cid} removed."])


# ---- renumbering and moving between categories ---------------------------------------
def move_to_category(doc: dict, code: str, to_cid: str) -> EditResult:
    """Move a code to another category: it gets the next id there, keeps its old
    id as a former code (so old comments still read), and the old id is
    retired where it was. Rules that tied it to its old category are dropped."""
    doc = _start(doc)
    src, i = _find_code(doc, code)
    if src["id"] == to_cid:
        raise EditError(f"{code} is already in category {to_cid}.")
    dest = _cat(doc, to_cid)
    item = src["codes"].pop(i)
    new = next_code(doc, to_cid)
    messages = [f"{code} is now {new} in category {to_cid}; {code} stays readable in old "
                "comments."]
    messages += _drop_refs(doc, src, code)
    src.setdefault("retired", []).append(code)
    item.update(code=new, aliases=[*item.get("aliases", []), code], sub=None)
    if item.pop("covers", None):
        messages.append(f"{new}'s covers list was cleared (it named category "
                        f"{src['id']}'s codes).")
    dest.setdefault("codes", []).append(item)
    _rename_cases(doc, {code: new})
    return _done(doc, messages, made=new)


def renumber(doc: dict) -> EditResult:
    """Close the gaps: each category's codes numbered 1, 2, 3… in outline order.
    Every reference follows; retired and former codes are cleared. In a copied
    rubric the mapping is added to derived_from.renumbered. Only for a rubric
    no grading has used: the caller checks that."""
    doc = _start(doc)
    live, plan = _known(doc), {}
    for cat in doc["categories"]:
        for n, c in enumerate(cat.get("codes", []), start=1):
            if c["code"] != f"{cat['id']}{n}":
                plan[c["code"]] = f"{cat['id']}{n}"
    _rename_refs(doc, plan)
    for cat in doc["categories"]:
        cat.pop("retired", None)
        for c in cat.get("codes", []):
            c["code"] = plan.get(c["code"], c["code"])
            c.pop("aliases", None)
    derived = doc.get("derived_from")
    if plan and isinstance(derived, dict):
        before = derived.get("renumbered") or {}
        chained = {old: plan.get(now, now) for old, now in before.items() if now in live}
        derived["renumbered"] = {**chained, **{k: v for k, v in plan.items()
                                               if k not in before.values()}}
    messages = [f"{old} → {new}" for old, new in plan.items()] or ["No gaps to close."]
    return _done(doc, messages, plan=plan)


def _rename_refs(doc: dict, plan: dict[str, str]) -> None:
    known = _known(doc)
    for cat in doc["categories"]:
        for c in cat.get("codes", []):
            covers = c.get("covers", [])
            expanded = [x for t in covers for x in expand_range(t, known)]
            if any(x in plan for x in expanded):
                c["covers"] = [plan.get(x, x) for x in expanded]
        cat["exclusive"] = [[plan.get(x, x) for x in g] for g in cat.get("exclusive", [])]
        for lim in cat.get("limits", []):
            lim["codes"] = [plan.get(x, x) for x in lim["codes"]]
    _rename_cases(doc, plan)


def _rename_cases(doc: dict, plan: dict[str, str]) -> None:
    for case in doc.get("tests", []) or []:
        if isinstance(case, dict) and isinstance(case.get("sel"), dict):
            case["sel"] = {plan.get(k, k): v for k, v in case["sel"].items()}


# ---- saved test cases -----------------------------------------------------------------
def save_case(doc: dict, name: str, sel: dict, adjustments=None) -> EditResult:
    """Save what is ticked as a test case expecting what it scores now; a case
    with the same name is replaced (that is also how its new totals are
    accepted)."""
    doc = _start(doc)
    check = load_rubric(doc)
    if not check.ok:
        raise EditError("A test case can't be saved while the rubric has errors.")
    case = make_case(check.rubric, name, sel, adjustments)
    data = case_to_data(case)
    cases = list(doc.get("tests", []))
    at = next((i for i, c in enumerate(cases) if isinstance(c, dict) and c.get("name") == name),
              None)
    replaced = at is not None                    # in place: the list keeps its order
    cases[at if replaced else len(cases):] = [data] + (cases[at + 1:] if replaced else [])
    doc["tests"] = cases
    return _done(doc, [f"Test case {name!r} {'updated' if replaced else 'saved'}."], made=name)


def delete_case(doc: dict, name: str) -> EditResult:
    doc = _start(doc)
    cases = doc.get("tests", [])
    kept = [c for c in cases if not (isinstance(c, dict) and c.get("name") == name)]
    if len(kept) == len(cases):
        raise EditError(f"There is no test case {name!r}.")
    doc["tests"] = kept
    return _done(doc, [f"Test case {name!r} deleted."])


# ---- copies and other formats -------------------------------------------------------
def duplicate(doc: dict, new_id: str, new_title: str, copied_on: str) -> EditResult:
    """A copy for a new term: derived_from names this rubric (id, title, version,
    date); test cases and retired codes are kept, former codes dropped."""
    source = _start(doc)
    check = load_rubric(source)
    if check.rubric is None:
        raise EditError(check.errors[0])
    dup = copy.deepcopy(source)
    dup.update(id=new_id, title=new_title,
                 derived_from={"id": source["id"], "title": source.get("title", ""),
                               "hash": rubric_hash(check.rubric), "copied_on": copied_on})
    for cat in dup["categories"]:
        for c in cat.get("codes", []):
            c.pop("aliases", None)
    return _done(dup, [f"Copied from {source.get('title') or source['id']}."], made=new_id)


def convert(data) -> EditResult:
    """Any rubric Painter reads (either format) as a Painter-format document."""
    check = load_rubric(data)
    if check.rubric is None:
        raise EditError(check.errors[0])
    note = [] if check.rubric.source_format == SCHEMA else \
        ["Converted from the browser grader's format."]
    return EditResult(rubric_to_data(check.rubric), note)
