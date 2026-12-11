"""Reading a rubric (Painter's format or the browser grader's) and checking it.

Both formats load into the same model (model.py). rubric_to_data() writes
Painter's format, which is what the rubric editor saves; the browser
grader's files are read as they are and never rewritten. No I/O.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json

from painter.rubric.model import (
    CAPPED, FIXED, INSTRUCTOR, KINDS, OFF_THE_TOP, PER, SCHEMA, Category, Code, Deduction,
    Limit, Rubric, SubCategory, expand_range, fmt, parse_points, to_c,
)

PAGE = "page"
PAGE_MODES = {"once": FIXED, "per": PER, "custom": INSTRUCTOR}


@dataclass
class RubricCheck:
    """What loading found. rubric is None only when the data isn't a rubric at
    all; with errors it is there but can't be used for grading."""
    rubric: Rubric | None
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.rubric is not None and not self.errors


def load_rubric(data) -> RubricCheck:
    """A rubric from JSON text or parsed data, in either format, checked."""
    if isinstance(data, (str, bytes)):
        try:
            data = json.loads(data)
        except ValueError as exc:
            return RubricCheck(None, [f"This isn't valid JSON: {exc}"])
    if not isinstance(data, dict) or not isinstance(data.get("categories"), list):
        return RubricCheck(None, ["This isn't a rubric: it has no list of categories."])
    errors: list[str] = []
    try:
        if data.get("schema") == SCHEMA:
            rubric = _from_painter(data, errors)
        else:
            rubric = _from_page(data, errors)
    except (TypeError, AttributeError, KeyError) as exc:
        return RubricCheck(None, [f"This isn't a rubric Painter can read ({exc})."])
    warnings: list[str] = []
    check_rubric(rubric, errors, warnings)
    return RubricCheck(rubric, errors, warnings)


# ---- numbers --------------------------------------------------------------------
def _c(value, what: str, errors: list[str]) -> int | None:
    """Points from the file, in hundredths; None when absent."""
    if value is None:
        return None
    d = parse_points(value)
    if d is None:
        errors.append(f"{what} is {value!r}, which isn't a number.")
        return None
    return to_c(d)


def _count(value, what: str, errors: list[str]) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != int(value):
        errors.append(f"{what} must be a whole number, not {value!r}.")
        return None
    return int(value)


def _rest(raw: dict, used) -> dict:
    return {k: v for k, v in raw.items() if k not in used}


# ---- the browser grader's format --------------------------------------------------
PAGE_RUBRIC_KEYS = {"schemaVersion", "rubricId", "title", "totalPoints", "deductionRules",
                    "notes", "codeMapping", "categories"}
PAGE_CATEGORY_KEYS = {"id", "name", "cap", "offTop", "subcaps", "exclusive", "codes"}
PAGE_CODE_KEYS = {"code", "name", "mode", "deduction", "maxCount", "maxPoints", "sub",
                  "absorbs", "zeroesCategory", "flag", "note", "desc", "example",
                  "requiresComment", "requiresDeduction"}


def _from_page(raw: dict, errors: list[str]) -> Rubric:
    rules = raw.get("deductionRules") or {}
    notes = raw.get("notes") or []
    rubric = Rubric(
        id=str(raw.get("rubricId") or ""), title=str(raw.get("title") or ""),
        categories=[_page_category(c, errors) for c in raw["categories"]],
        total_points_c=_c(raw.get("totalPoints"), "totalPoints", errors),
        minimum_c=_c(rules.get("minimum"), "deductionRules.minimum", errors),
        increment_c=_c(rules.get("increment"), "deductionRules.increment", errors),
        notes=[notes] if isinstance(notes, str) else [str(n) for n in notes],
        extra=_rest(raw, PAGE_RUBRIC_KEYS), source_format=PAGE)
    for old, new in (raw.get("codeMapping") or {}).items():   # former code -> code now
        if new in rubric.codes:
            rubric.codes[new].aliases.append(str(old))
        else:
            errors.append(f"codeMapping maps {old} to {new}, which isn't a code.")
    rubric._index()
    return rubric


def _page_category(raw: dict, errors: list[str]) -> Category:
    cid = str(raw.get("id"))
    off = raw.get("offTop") is True
    if off and (raw.get("cap") is not None or raw.get("subcaps") is not None):
        errors.append(f"Category {cid}: off-the-top deductions cannot have a cap or "
                      "subcategories.")
    cap_c = None if off else _c(raw.get("cap"), f"Category {cid}: cap", errors)
    return Category(
        id=cid, name=str(raw.get("name") or ""), scoring=OFF_THE_TOP if off else CAPPED,
        cap_c=cap_c, subcategories=_page_subcategories(raw, cap_c, errors),
        exclusive=[[str(c) for c in g] for g in raw.get("exclusive") or []],
        codes=[_page_code(c, cid, errors) for c in raw.get("codes") or []],
        extra=_rest(raw, PAGE_CATEGORY_KEYS))


def _page_subcategories(raw: dict, cap_c, errors: list[str]) -> list[SubCategory]:
    """A "Miscellaneous" subcategory shares the category's cap: misc: true, or a
    cap equal to the category's when the others already add up to it."""
    cid, subs = raw.get("id"), raw.get("subcaps") or []
    caps = [_c(s.get("cap"), f"Category {cid}: subcategory {s.get('id')} cap", errors)
            for s in subs]
    out = []
    for s, sc in zip(subs, caps):
        others = sum(c or 0 for t, c in zip(subs, caps) if t is not s and t.get("misc") is not True)
        shares = s.get("misc") is True or (sc is not None and sc == cap_c and others == cap_c)
        if s.get("misc") is True and sc is not None and sc != cap_c:
            errors.append(f"Category {cid}: miscellaneous subcategory {s.get('id')} is worth "
                          f"{fmt(sc)} but must equal the category cap of {fmt(cap_c or 0)}.")
        out.append(SubCategory(str(s.get("id")), str(s.get("name") or ""),
                               None if shares else sc, _rest(s, {"id", "name", "cap", "misc"})))
    return out


def _page_code(raw: dict, cid: str, errors: list[str]) -> Code:
    code = str(raw.get("code"))
    mode = raw.get("mode")
    if mode not in PAGE_MODES:
        errors.append(f"{code}: mode must be once, per, or custom.")
    kind = PAGE_MODES.get(mode, FIXED)
    d = Deduction(kind)
    if kind != INSTRUCTOR:
        d.points_c = _c(raw.get("deduction"), f"{code}: deduction", errors)
    if kind == PER:
        d.max_count = _count(raw.get("maxCount"), f"{code}: maxCount", errors)
        d.max_points_c = _c(raw.get("maxPoints"), f"{code}: maxPoints", errors)
    if kind == INSTRUCTOR:
        d.comment_required = raw.get("requiresComment") is not False
    return Code(code=code, name=str(raw.get("name") or ""), category=cid, deduction=d,
                sub=raw.get("sub") or None, covers=[str(x) for x in raw.get("absorbs") or []],
                zeroes_category=raw.get("zeroesCategory") is True,
                review_flag=raw.get("flag") is True, desc=str(raw.get("desc") or ""),
                example=str(raw.get("example") or ""), note=str(raw.get("note") or ""),
                extra=_rest(raw, PAGE_CODE_KEYS))


# ---- Painter's format -------------------------------------------------------------
RUBRIC_KEYS = {"schema", "id", "title", "total_points", "deduction_rules", "notes",
               "categories"}
CATEGORY_KEYS = {"id", "name", "scoring", "cap", "subcategories", "exclusive", "limits",
                 "codes"}
CODE_KEYS = {"code", "name", "sub", "deduction", "covers", "zeroes_category", "review_flag",
             "aliases", "desc", "example", "note", "tags", "objective"}


def _from_painter(raw: dict, errors: list[str]) -> Rubric:
    rules = raw.get("deduction_rules") or {}
    return Rubric(
        id=str(raw.get("id") or ""), title=str(raw.get("title") or ""),
        categories=[_category(c, errors) for c in raw["categories"]],
        total_points_c=_c(raw.get("total_points"), "total_points", errors),
        minimum_c=_c(rules.get("minimum"), "deduction_rules.minimum", errors),
        increment_c=_c(rules.get("increment"), "deduction_rules.increment", errors),
        notes=[str(n) for n in raw.get("notes") or []], extra=_rest(raw, RUBRIC_KEYS))


def _category(raw: dict, errors: list[str]) -> Category:
    cid = str(raw.get("id"))
    scoring = raw.get("scoring", CAPPED)
    if scoring not in (CAPPED, OFF_THE_TOP):
        errors.append(f"Category {cid}: scoring must be capped or off_the_top.")
        scoring = CAPPED
    subs = [SubCategory(str(s.get("id")), str(s.get("name") or ""),
                        _c(s.get("cap"), f"Category {cid}: subcategory {s.get('id')} cap",
                           errors), _rest(s, {"id", "name", "cap"}))
            for s in raw.get("subcategories") or []]
    limits = [Limit([str(c) for c in lim.get("codes") or []],
                    _count(lim.get("max"), f"Category {cid}: a limit's max", errors) or 0,
                    str(lim.get("note") or ""))
              for lim in raw.get("limits") or []]
    return Category(id=cid, name=str(raw.get("name") or ""), scoring=scoring,
                    cap_c=_c(raw.get("cap"), f"Category {cid}: cap", errors),
                    subcategories=subs, limits=limits,
                    exclusive=[[str(c) for c in g] for g in raw.get("exclusive") or []],
                    codes=[_code(c, cid, errors) for c in raw.get("codes") or []],
                    extra=_rest(raw, CATEGORY_KEYS))


def _code(raw: dict, cid: str, errors: list[str]) -> Code:
    code = str(raw.get("code"))
    dd = raw.get("deduction") or {}
    kind = dd.get("kind")
    if kind not in KINDS:
        errors.append(f"{code}: deduction kind must be fixed, per or instructor.")
        kind = FIXED
    d = Deduction(kind, points_c=_c(dd.get("points"), f"{code}: points", errors),
                  max_count=_count(dd.get("max_count"), f"{code}: max_count", errors),
                  max_points_c=_c(dd.get("max_points"), f"{code}: max_points", errors),
                  min_c=_c(dd.get("min"), f"{code}: min", errors),
                  max_c=_c(dd.get("max"), f"{code}: max", errors),
                  default_c=_c(dd.get("default"), f"{code}: default", errors),
                  comment_required=dd.get("comment_required") is not False)
    return Code(code=code, name=str(raw.get("name") or ""), category=cid, deduction=d,
                sub=raw.get("sub") or None, covers=[str(x) for x in raw.get("covers") or []],
                zeroes_category=raw.get("zeroes_category") is True,
                review_flag=raw.get("review_flag") is True,
                aliases=[str(a) for a in raw.get("aliases") or []],
                desc=str(raw.get("desc") or ""), example=str(raw.get("example") or ""),
                note=str(raw.get("note") or ""), tags=[str(t) for t in raw.get("tags") or []],
                objective=str(raw.get("objective") or ""), extra=_rest(raw, CODE_KEYS))


# ---- checks ------------------------------------------------------------------------
def check_rubric(rubric: Rubric, errors: list[str], warnings: list[str]) -> None:
    """Problems that stop grading (errors) and ones worth a look (warnings)."""
    if not rubric.categories:
        errors.append("Rubric has no categories.")
    _check_unique(rubric, errors)
    for cat in rubric.categories:
        _check_category(cat, errors, warnings)
        for code in cat.codes:
            _check_code(rubric, cat, code, errors, warnings)
        _check_groups(rubric, cat, errors, warnings)
    _expand_covers(rubric, errors)
    if rubric.total_points_c is not None and rubric.max_c != rubric.total_points_c:
        errors.append(f"Category caps total {fmt(rubric.max_c)} but the rubric's total "
                      f"points are {fmt(rubric.total_points_c)}.")
    for what, c in (("minimum", rubric.minimum_c), ("increment", rubric.increment_c)):
        if c is not None and c <= 0:
            errors.append(f"The deduction rules' {what} must be > 0.")


def _check_unique(rubric: Rubric, errors: list[str]) -> None:
    seen: set[str] = set()
    for cat in rubric.categories:
        if cat.id in seen:
            errors.append(f"Category id {cat.id} is used twice.")
        seen.add(cat.id)
    codes: set[str] = set()
    for cat in rubric.categories:
        for c in cat.codes:
            if c.code.upper() in codes:
                errors.append(f"Duplicate code {c.code}.")
            codes.add(c.code.upper())
    aliases: set[str] = set()
    for c in rubric.codes.values():
        for a in c.aliases:
            if a.upper() in codes or a.upper() in aliases:
                errors.append(f"{c.code}: former code {a} is already a code or another "
                              "code's former code.")
            aliases.add(a.upper())


def _check_category(cat: Category, errors: list[str], warnings: list[str]) -> None:
    if cat.off_the_top:
        if cat.cap_c is not None or cat.subcategories:
            errors.append(f"Category {cat.id}: off-the-top deductions cannot have a cap or "
                          "subcategories.")
        return
    if not (cat.cap_c or 0) > 0:
        errors.append(f"Category {cat.id}: cap must be > 0.")
        return
    ids = [s.id for s in cat.subcategories]
    for s in cat.subcategories:
        if ids.count(s.id) > 1:
            errors.append(f"Category {cat.id}: subcategory id {s.id} is used twice.")
        if s.cap_c is not None and s.cap_c <= 0:
            errors.append(f"Category {cat.id}: subcategory {s.id} cap must be > 0.")
    capped = sum(s.cap_c for s in cat.subcategories if s.cap_c)
    if capped > cat.cap_c:
        errors.append(f"Category {cat.id}: subcategories total {fmt(capped)} but the "
                      f"category's cap is {fmt(cat.cap_c)}.")
    elif cat.subcategories and capped < cat.cap_c and \
            all(s.cap_c for s in cat.subcategories) and all(c.sub for c in cat.codes):
        warnings.append(f"Category {cat.id}: subcategories total {fmt(capped)} of its "
                        f"{fmt(cat.cap_c)}, so no deduction can reach the last "
                        f"{fmt(cat.cap_c - capped)}.")


def _check_code(rubric: Rubric, cat: Category, code: Code, errors: list[str],
                warnings: list[str]) -> None:
    c, d = code.code, code.deduction
    if cat.off_the_top and code.zeroes_category:
        errors.append(f"{c}: off-the-top deductions cannot zero a category.")
    if code.sub and not cat.subcategories:
        errors.append(f"{c}: has subcategory \"{code.sub}\" but category {cat.id} has none.")
    elif code.sub and not cat.sub(code.sub):
        errors.append(f"{c}: category {cat.id} has no subcategory {code.sub}; use one of "
                      f"{', '.join(s.id for s in cat.subcategories)}.")
    if d.kind in (FIXED, PER) and not (d.points_c or 0) > 0:
        errors.append(f"{c}: needs a positive deduction.")
    if d.kind == PER and d.max_count is not None and d.max_count < 1:
        errors.append(f"{c}: max_count must be at least 1.")
    if d.kind == PER and d.max_points_c is not None and d.max_points_c <= 0:
        errors.append(f"{c}: max_points must be > 0.")
    if d.kind == INSTRUCTOR:
        _check_instructor(rubric, code, errors)
    limit = _cap_of(cat, code)
    if d.kind == FIXED and limit is not None and (d.points_c or 0) > limit:
        warnings.append(f"{c}: deducts {fmt(d.points_c)} but can never take more than "
                        f"{fmt(limit)} (its cap).")


def _cap_of(cat: Category, code: Code) -> int | None:
    sub = cat.sub(code.sub) if code.sub else None
    if sub and sub.cap_c:
        return sub.cap_c
    return cat.cap_c


def _check_instructor(rubric: Rubric, code: Code, errors: list[str]) -> None:
    d, c = code.deduction, code.code
    lo = d.min_c if d.min_c is not None else rubric.minimum_c
    if d.min_c is not None and d.max_c is not None and d.min_c > d.max_c:
        errors.append(f"{c}: min is more than max.")
    if d.default_c is not None:
        if (lo is not None and d.default_c < lo) or (d.max_c is not None and d.default_c > d.max_c):
            errors.append(f"{c}: the default {fmt(d.default_c)} is outside its limits.")


def _check_groups(rubric: Rubric, cat: Category, errors: list[str],
                  warnings: list[str]) -> None:
    def check(codes, what):
        for g in codes:
            if g not in rubric.codes:
                errors.append(f"Category {cat.id}: {what} names unknown code {g}.")
            elif rubric.codes[g].category != cat.id:
                errors.append(f"Category {cat.id}: {what} names {g} from another category.")
    for group in cat.exclusive:
        check(group, "exclusive group")
        if len(group) < 2:
            warnings.append(f"Category {cat.id}: an exclusive group needs two or more codes.")
    for lim in cat.limits:
        check(lim.codes, "limit")
        if lim.max < 1:
            errors.append(f"Category {cat.id}: the limit on {', '.join(lim.codes)} needs a "
                          "max of at least 1.")
        if len(lim.codes) < 2:
            warnings.append(f"Category {cat.id}: a limit needs two or more codes.")


def _expand_covers(rubric: Rubric, errors: list[str]) -> None:
    known = set(rubric.codes)
    for code in rubric.codes.values():
        expanded = [x for t in code.covers for x in expand_range(t, known)]
        for x in expanded:
            if x not in known:
                errors.append(f"{code.code}: covers unknown code {x}.")
            elif rubric.codes[x].category != code.category:
                errors.append(f"{code.code}: covers {x}, which is in a different category.")
        code.covered = tuple(x for x in expanded if x in known)


# ---- writing Painter's format -----------------------------------------------------
def _pts(c: int | None):
    """Hundredths -> a JSON number (3.75, 10)."""
    if c is None:
        return None
    return c // 100 if c % 100 == 0 else float(fmt(c))


def _drop_empty(d: dict) -> dict:
    return {k: v for k, v in d.items() if v not in (None, False, "", [], {})}


def rubric_to_data(rubric: Rubric) -> dict:
    """The rubric in Painter's format (schema painter.rubric/1)."""
    return {"schema": SCHEMA, "id": rubric.id, "title": rubric.title,
            **_drop_empty({"total_points": _pts(rubric.total_points_c),
                           "deduction_rules": _drop_empty({
                               "minimum": _pts(rubric.minimum_c),
                               "increment": _pts(rubric.increment_c)}),
                           "notes": rubric.notes}),
            "categories": [_category_data(c) for c in rubric.categories], **rubric.extra}


def _category_data(cat: Category) -> dict:
    return {"id": cat.id, "name": cat.name, "scoring": cat.scoring,
            **_drop_empty({
                "cap": _pts(cat.cap_c),
                "subcategories": [{"id": s.id, "name": s.name,
                                   **_drop_empty({"cap": _pts(s.cap_c)}), **s.extra}
                                  for s in cat.subcategories],
                "exclusive": cat.exclusive,
                "limits": [_drop_empty({"codes": lim.codes, "max": lim.max, "note": lim.note})
                           for lim in cat.limits]}),
            "codes": [_code_data(c) for c in cat.codes], **cat.extra}


def _code_data(code: Code) -> dict:
    d = code.deduction
    deduction = {"kind": d.kind, **_drop_empty({
        "points": _pts(d.points_c), "max_count": d.max_count,
        "max_points": _pts(d.max_points_c), "min": _pts(d.min_c), "max": _pts(d.max_c),
        "default": _pts(d.default_c)})}
    if d.kind == INSTRUCTOR and not d.comment_required:
        deduction["comment_required"] = False
    return {"code": code.code, "name": code.name, **_drop_empty({"sub": code.sub}),
            "deduction": deduction,
            **_drop_empty({"covers": code.covers, "zeroes_category": code.zeroes_category,
                           "review_flag": code.review_flag, "aliases": code.aliases,
                           "desc": code.desc, "example": code.example, "note": code.note,
                           "tags": code.tags, "objective": code.objective}),
            **code.extra}


def rubric_hash(rubric: Rubric) -> str:
    """The rubric's version: SHA-256 of its canonical Painter-format JSON."""
    text = json.dumps(rubric_to_data(rubric), sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
