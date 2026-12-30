"""Reading a rubric (Painter's format or the browser grader's) and checking it.

Both formats load into the same model (model.py). rubric_to_data() writes
Painter's format, which is what the rubric editor saves; the browser
grader's files are read as they are and never rewritten. No I/O.

Every message is a Problem (model.py): the same text as always, plus where it
is, so the rubric editor can put it beside the field it is about.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import re

from painter.rubric.cases import case_problems     # cases imports score, never load
from painter.rubric.model import (
    CAPPED, ERROR, FIXED, INSTRUCTOR, KINDS, OFF_THE_TOP, PER, SCHEMA, WARNING, Category,
    Code, Deduction, DerivedFrom, Expect, Limit, Problem, Rubric, RubricCase, SubCategory,
    expand_range, fmt, parse_points, problem, to_c,
)

PAGE = "page"
PAGE_MODES = {"once": FIXED, "per": PER, "custom": INSTRUCTOR}
ID_SAFE = re.compile(r"^[A-Za-z0-9._-]*$")
ID_LONGEST = 60                       # session files use slug(id, 60)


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

    @property
    def problems(self) -> list[Problem]:
        """Errors then warnings, each with its level and place."""
        return ([problem(e, level=ERROR) for e in self.errors]
                + [problem(w, level=WARNING) for w in self.warnings])


def load_rubric(data) -> RubricCheck:
    """A rubric from JSON text or parsed data, in either format, checked."""
    if isinstance(data, (str, bytes)):
        try:
            data = json.loads(data)
        except ValueError as exc:
            return RubricCheck(None, [problem(f"This isn't valid JSON: {exc}")])
    if not isinstance(data, dict) or not isinstance(data.get("categories"), list):
        return RubricCheck(None, [problem("This isn't a rubric: it has no list of categories.")])
    errors: list[str] = []
    warnings: list[str] = []
    schema = data.get("schema")
    if isinstance(schema, str) and schema.startswith("painter.") and schema != SCHEMA:
        return RubricCheck(None, [problem(_other_schema(schema))])
    painters = schema == SCHEMA
    if not painters and _painter_shaped(data):
        painters = True
        warnings.append(problem(f"The version line (\"schema\": \"{SCHEMA}\") is missing or "
                                "isn't one Painter knows; the rubric was read as that "
                                "version.", ("rubric", "schema"), WARNING))
    try:
        if painters:
            rubric = _from_painter(data, errors, warnings)
        else:
            rubric = _from_page(data, errors)
    except (TypeError, AttributeError, KeyError) as exc:
        return RubricCheck(None, [problem(f"This isn't a rubric Painter can read ({exc}).")])
    check_rubric(rubric, errors, warnings)
    return RubricCheck(rubric, [problem(e, level=ERROR) for e in errors],
                       [problem(w, level=WARNING) for w in warnings])


def _other_schema(schema: str) -> str:
    """Why a file that names another of Painter's formats, or another version of
    this one, isn't read: guessing could lose what the newer version added."""
    kind, _, version = schema.partition("/")
    if kind != SCHEMA.partition("/")[0]:
        return f"This isn't a rubric: it says it is {schema}."
    if version.isdigit() and int(version) > int(SCHEMA.partition("/")[2]):
        return (f"This rubric was written in a newer format ({schema}). This Painter reads "
                f"{SCHEMA}; update Painter to open it.")
    return f"This rubric's version, {schema}, isn't one Painter knows. It reads {SCHEMA}."


def _painter_shaped(data: dict) -> bool:
    """Whether a rubric without a usable version line is written Painter's way
    (total_points, scoring, a deduction with a kind), not the browser grader's
    (schemaVersion, totalPoints, a mode on each code)."""
    if "schemaVersion" in data:
        return False
    if "total_points" in data or "deduction_rules" in data:
        return True
    cats = [c for c in data["categories"] if isinstance(c, dict)]
    codes = [c for cat in cats for c in cat.get("codes") or [] if isinstance(c, dict)]
    return any("scoring" in c for c in cats) or \
        any(isinstance(c.get("deduction"), dict) for c in codes)


# ---- numbers --------------------------------------------------------------------
def _c(value, what: str, errors: list[str], where=()) -> int | None:
    """Points from the file, in hundredths; None when absent."""
    if value is None:
        return None
    d = parse_points(value)
    if d is None:
        errors.append(problem(f"{what} is {value!r}, which isn't a number.", where))
        return None
    return to_c(d)


def _count(value, what: str, errors: list[str], where=()) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != int(value):
        errors.append(problem(f"{what} must be a whole number, not {value!r}.", where))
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
        total_points_c=_c(raw.get("totalPoints"), "totalPoints", errors,
                          ("rubric", "total_points")),
        minimum_c=_c(rules.get("minimum"), "deductionRules.minimum", errors,
                     ("rubric", "deduction_rules")),
        increment_c=_c(rules.get("increment"), "deductionRules.increment", errors,
                       ("rubric", "deduction_rules")),
        notes=[notes] if isinstance(notes, str) else [str(n) for n in notes],
        extra=_rest(raw, PAGE_RUBRIC_KEYS), source_format=PAGE)
    for old, new in (raw.get("codeMapping") or {}).items():   # former code -> code now
        if new in rubric.codes:
            rubric.codes[new].aliases.append(str(old))
        else:
            errors.append(problem(f"codeMapping maps {old} to {new}, which isn't a code.",
                                  ("rubric", "aliases")))
    rubric._index()
    return rubric


def _page_category(raw: dict, errors: list[str]) -> Category:
    cid = str(raw.get("id"))
    off = raw.get("offTop") is True
    if off and (raw.get("cap") is not None or raw.get("subcaps") is not None):
        errors.append(problem(f"Category {cid}: off-the-top deductions cannot have a cap or "
                              "subcategories.", ("category", cid, "scoring")))
    cap_c = None if off else _c(raw.get("cap"), f"Category {cid}: cap", errors,
                                ("category", cid, "cap"))
    return Category(
        id=cid, name=str(raw.get("name") or ""), scoring=OFF_THE_TOP if off else CAPPED,
        cap_c=cap_c, subcategories=_page_subcategories(raw, cap_c, errors),
        exclusive=[[str(c) for c in g] for g in raw.get("exclusive") or []],
        codes=[_page_code(c, cid, errors) for c in raw.get("codes") or []],
        extra=_rest(raw, PAGE_CATEGORY_KEYS))


def _page_subcategories(raw: dict, cap_c, errors: list[str]) -> list[SubCategory]:
    """A "Miscellaneous" subcategory shares the category's cap: misc: true, or a
    cap equal to the category's when the others already add up to it."""
    cid, subs = str(raw.get("id")), raw.get("subcaps") or []
    caps = [_c(s.get("cap"), f"Category {cid}: subcategory {s.get('id')} cap", errors,
               ("sub", cid, str(s.get("id")), "cap"))
            for s in subs]
    out = []
    for s, sc in zip(subs, caps):
        others = sum(c or 0 for t, c in zip(subs, caps) if t is not s and t.get("misc") is not True)
        shares = s.get("misc") is True or (sc is not None and sc == cap_c and others == cap_c)
        if s.get("misc") is True and sc is not None and sc != cap_c:
            errors.append(problem(
                f"Category {cid}: miscellaneous subcategory {s.get('id')} is worth "
                f"{fmt(sc)} but must equal the category cap of {fmt(cap_c or 0)}.",
                ("sub", cid, str(s.get("id")), "cap")))
        out.append(SubCategory(str(s.get("id")), str(s.get("name") or ""),
                               None if shares else sc, _rest(s, {"id", "name", "cap", "misc"})))
    return out


def _page_code(raw: dict, cid: str, errors: list[str]) -> Code:
    code = str(raw.get("code"))
    mode = raw.get("mode")
    if mode not in PAGE_MODES:
        errors.append(problem(f"{code}: mode must be once, per, or custom.",
                              ("code", code, "deduction")))
    kind = PAGE_MODES.get(mode, FIXED)
    d = Deduction(kind)
    at = ("code", code, "deduction")
    if kind != INSTRUCTOR:
        d.points_c = _c(raw.get("deduction"), f"{code}: deduction", errors, at)
    if kind == PER:
        d.max_count = _count(raw.get("maxCount"), f"{code}: maxCount", errors, at)
        d.max_points_c = _c(raw.get("maxPoints"), f"{code}: maxPoints", errors, at)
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
               "categories", "derived_from", "tests"}
CATEGORY_KEYS = {"id", "name", "scoring", "cap", "subcategories", "exclusive", "limits",
                 "codes", "tags", "objective", "retired"}
CODE_KEYS = {"code", "name", "sub", "deduction", "covers", "zeroes_category", "review_flag",
             "aliases", "desc", "example", "note", "tags", "objective"}
DERIVED_KEYS = {"id", "title", "hash", "copied_on", "renumbered"}
CASE_KEYS = {"name", "sel", "adjustments", "expect"}


def _from_painter(raw: dict, errors: list[str], warnings: list[str]) -> Rubric:
    rules = raw.get("deduction_rules") or {}
    extra = _rest(raw, RUBRIC_KEYS)
    derived = _derived_from(raw.get("derived_from"), extra, warnings)
    tests = _cases(raw.get("tests"), extra, warnings)
    return Rubric(
        id=str(raw.get("id") or ""), title=str(raw.get("title") or ""),
        categories=[_category(c, errors, warnings) for c in raw["categories"]],
        total_points_c=_c(raw.get("total_points"), "total_points", errors,
                          ("rubric", "total_points")),
        minimum_c=_c(rules.get("minimum"), "deduction_rules.minimum", errors,
                     ("rubric", "deduction_rules")),
        increment_c=_c(rules.get("increment"), "deduction_rules.increment", errors,
                       ("rubric", "deduction_rules")),
        notes=[str(n) for n in raw.get("notes") or []], extra=extra,
        derived_from=derived, tests=tests)


def _derived_from(raw, extra: dict, warnings: list[str]) -> DerivedFrom | None:
    """derived_from, or None; one that can't be read is kept as it is (in extra)."""
    if raw is None:
        return None
    renumbered = raw.get("renumbered") if isinstance(raw, dict) else None
    if not isinstance(raw, dict) or not isinstance(renumbered or {}, dict):
        extra["derived_from"] = raw
        warnings.append(problem("derived_from can't be read; it is kept as it is.",
                                ("rubric", "derived_from"), WARNING))
        return None
    out = DerivedFrom(str(raw.get("id") or ""), str(raw.get("title") or ""),
                      str(raw.get("hash") or ""), str(raw.get("copied_on") or ""),
                      {str(k): str(v) for k, v in (renumbered or {}).items()},
                      _rest(raw, DERIVED_KEYS))
    if not out.id or not out.hash:
        warnings.append(problem("derived_from: the copied-from information is incomplete "
                                "(it needs the source's id and hash).",
                                ("rubric", "derived_from"), WARNING))
    return out


def _cases(raw, extra: dict, warnings: list[str]) -> list[RubricCase]:
    """The saved test cases. If any can't be read, all are kept as they are (in
    extra) and none are loaded, so nothing is lost and nothing is half-read."""
    if raw is None:
        return []
    try:
        if not isinstance(raw, list):
            raise ValueError("tests isn't a list")
        return [_case(item) for item in raw]
    except (ValueError, TypeError, AttributeError) as exc:
        extra["tests"] = raw
        warnings.append(problem(f"The saved test cases can't be read ({exc}); they are "
                                "kept as they are.", ("rubric", "tests"), WARNING))
        return []


def _case(raw: dict) -> RubricCase:
    sel, adjustments = raw.get("sel") or {}, raw.get("adjustments") or []
    if not isinstance(sel, dict) or not isinstance(adjustments, list):
        raise ValueError(f"case {raw.get('name')!r}: sel must be an object and "
                         "adjustments a list")
    expect = raw.get("expect")
    if expect is not None:
        total = expect.get("total")
        cats = expect.get("categories") or {}
        expect = Expect(None if total is None else _point_c(total),
                        {str(k): _point_c(v) for k, v in cats.items()})
    return RubricCase(str(raw.get("name") or ""), dict(sel), list(adjustments), expect,
                      _rest(raw, CASE_KEYS))


def _point_c(value) -> int:
    d = parse_points(value)
    if d is None:
        raise ValueError(f"{value!r} isn't a number")
    return to_c(d)


def _category(raw: dict, errors: list[str], warnings: list[str]) -> Category:
    cid = str(raw.get("id"))
    scoring = raw.get("scoring", CAPPED)
    if scoring not in (CAPPED, OFF_THE_TOP):
        errors.append(problem(f"Category {cid}: scoring must be capped or off_the_top.",
                              ("category", cid, "scoring")))
        scoring = CAPPED
    subs = [SubCategory(str(s.get("id")), str(s.get("name") or ""),
                        _c(s.get("cap"), f"Category {cid}: subcategory {s.get('id')} cap",
                           errors, ("sub", cid, str(s.get("id")), "cap")),
                        _rest(s, {"id", "name", "cap"}))
            for s in raw.get("subcategories") or []]
    limits = [Limit([str(c) for c in lim.get("codes") or []],
                    _count(lim.get("max"), f"Category {cid}: a limit's max", errors,
                           ("rule", cid, "limit", i)) or 0,
                    str(lim.get("note") or ""))
              for i, lim in enumerate(raw.get("limits") or [])]
    return Category(id=cid, name=str(raw.get("name") or ""), scoring=scoring,
                    cap_c=_c(raw.get("cap"), f"Category {cid}: cap", errors,
                             ("category", cid, "cap")),
                    subcategories=subs, limits=limits,
                    exclusive=[[str(c) for c in g] for g in raw.get("exclusive") or []],
                    codes=[_code(c, cid, errors) for c in raw.get("codes") or []],
                    extra=_rest(raw, CATEGORY_KEYS),
                    tags=_tags(raw.get("tags"), ("category", cid, "tags"), warnings),
                    objective=str(raw.get("objective") or ""),
                    retired=[str(r) for r in raw.get("retired") or []])


def _tags(raw, where, warnings: list[str]) -> list[str]:
    tags = raw if isinstance(raw, list) else ([] if raw is None else [raw])
    kept = [t for t in tags if isinstance(t, str)]
    if len(kept) != len(tags):
        warnings.append(problem(f"Category {where[1]}: tags must be text; "
                                f"{len(tags) - len(kept)} left out.", where, WARNING))
    return kept


def _code(raw: dict, cid: str, errors: list[str]) -> Code:
    code = str(raw.get("code"))
    dd = raw.get("deduction") or {}
    kind = dd.get("kind")
    at = ("code", code, "deduction")
    if kind not in KINDS:
        errors.append(problem(f"{code}: deduction kind must be fixed, per or instructor.", at))
        kind = FIXED
    d = Deduction(kind, points_c=_c(dd.get("points"), f"{code}: points", errors, at),
                  max_count=_count(dd.get("max_count"), f"{code}: max_count", errors, at),
                  max_points_c=_c(dd.get("max_points"), f"{code}: max_points", errors, at),
                  min_c=_c(dd.get("min"), f"{code}: min", errors, at),
                  max_c=_c(dd.get("max"), f"{code}: max", errors, at),
                  default_c=_c(dd.get("default"), f"{code}: default", errors, at),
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
        errors.append(problem("Rubric has no categories.", ("rubric", "categories")))
    _check_unique(rubric, errors)
    for cat in rubric.categories:
        _check_category(cat, errors, warnings)
        for code in cat.codes:
            _check_code(rubric, cat, code, errors, warnings)
        _check_groups(rubric, cat, errors, warnings)
    _expand_covers(rubric, errors)
    if rubric.total_points_c is not None and rubric.max_c != rubric.total_points_c:
        errors.append(problem(f"Category caps total {fmt(rubric.max_c)} but the rubric's "
                              f"total points are {fmt(rubric.total_points_c)}.",
                              ("rubric", "total_points")))
    for what, c in (("minimum", rubric.minimum_c), ("increment", rubric.increment_c)):
        if c is not None and c <= 0:
            errors.append(problem(f"The deduction rules' {what} must be > 0.",
                                  ("rubric", "deduction_rules")))
    _check_id(rubric, warnings)
    _check_retired(rubric, errors, warnings)
    for i, case in enumerate(rubric.tests):
        warnings.extend(case_problems(rubric, i, case))


def _check_id(rubric: Rubric, warnings: list[str]) -> None:
    at = ("rubric", "id")
    if not ID_SAFE.match(rubric.id):
        warnings.append(problem(f"The rubric's id {rubric.id!r} has characters other than "
                                "letters, digits, '.', '_' and '-'; another id could share "
                                "its sessions and saved notes.", at, WARNING))
    if len(rubric.id) > ID_LONGEST:
        warnings.append(problem(f"The rubric's id is longer than {ID_LONGEST} characters; "
                                "another id could share its sessions.", at, WARNING))


def _check_retired(rubric: Rubric, errors: list[str], warnings: list[str]) -> None:
    live = {c.upper() for c in rubric.codes}
    for cat in rubric.categories:
        at = ("category", cat.id, "retired")
        seen: set[str] = set()
        for r in cat.retired:
            if r.upper() in live:
                errors.append(problem(f"Category {cat.id}: retired code {r} is still a code.",
                                      at))
            if r.upper() in seen:
                warnings.append(problem(f"Category {cat.id}: retired code {r} is listed "
                                        "twice.", at, WARNING))
            elif not re.fullmatch(re.escape(cat.id) + r"\d+", r, re.IGNORECASE):
                warnings.append(problem(f"Category {cat.id}: retired code {r} isn't one of "
                                        "this category's codes.", at, WARNING))
            seen.add(r.upper())


def _check_unique(rubric: Rubric, errors: list[str]) -> None:
    seen: set[str] = set()
    for cat in rubric.categories:
        if cat.id in seen:
            errors.append(problem(f"Category id {cat.id} is used twice.",
                                  ("category", cat.id, "id")))
        seen.add(cat.id)
    codes: set[str] = set()
    for cat in rubric.categories:
        for c in cat.codes:
            if c.code.upper() in codes:
                errors.append(problem(f"Duplicate code {c.code}.", ("code", c.code, "code")))
            codes.add(c.code.upper())
    aliases: set[str] = set()
    for c in rubric.codes.values():
        for a in c.aliases:
            if a.upper() in codes or a.upper() in aliases:
                errors.append(problem(f"{c.code}: former code {a} is already a code or "
                                      "another code's former code.",
                                      ("code", c.code, "aliases")))
            aliases.add(a.upper())


def _check_category(cat: Category, errors: list[str], warnings: list[str]) -> None:
    if cat.off_the_top:
        if cat.cap_c is not None or cat.subcategories:
            errors.append(problem(f"Category {cat.id}: off-the-top deductions cannot have a "
                                  "cap or subcategories.", ("category", cat.id, "scoring")))
        return
    if not (cat.cap_c or 0) > 0:
        errors.append(problem(f"Category {cat.id}: cap must be > 0.",
                              ("category", cat.id, "cap")))
        return
    ids = [s.id for s in cat.subcategories]
    for s in cat.subcategories:
        if ids.count(s.id) > 1:
            errors.append(problem(f"Category {cat.id}: subcategory id {s.id} is used twice.",
                                  ("sub", cat.id, s.id, "id")))
        if s.cap_c is not None and s.cap_c <= 0:
            errors.append(problem(f"Category {cat.id}: subcategory {s.id} cap must be > 0.",
                                  ("sub", cat.id, s.id, "cap")))
    capped = sum(s.cap_c for s in cat.subcategories if s.cap_c)
    if capped > cat.cap_c:
        errors.append(problem(f"Category {cat.id}: subcategories total {fmt(capped)} but the "
                              f"category's cap is {fmt(cat.cap_c)}.",
                              ("category", cat.id, "cap")))
    elif cat.subcategories and capped < cat.cap_c and \
            all(s.cap_c for s in cat.subcategories) and all(c.sub for c in cat.codes):
        warnings.append(problem(f"Category {cat.id}: subcategories total {fmt(capped)} of its "
                                f"{fmt(cat.cap_c)}, so no deduction can reach the last "
                                f"{fmt(cat.cap_c - capped)}.", ("category", cat.id, "cap"),
                                WARNING))


def _check_code(rubric: Rubric, cat: Category, code: Code, errors: list[str],
                warnings: list[str]) -> None:
    c, d = code.code, code.deduction
    at = ("code", c, "deduction")
    if cat.off_the_top and code.zeroes_category:
        errors.append(problem(f"{c}: off-the-top deductions cannot zero a category.",
                              ("code", c, "zeroes_category")))
    if code.sub and not cat.subcategories:
        errors.append(problem(f"{c}: has subcategory \"{code.sub}\" but category {cat.id} "
                              "has none.", ("code", c, "sub")))
    elif code.sub and not cat.sub(code.sub):
        errors.append(problem(f"{c}: category {cat.id} has no subcategory {code.sub}; use one "
                              f"of {', '.join(s.id for s in cat.subcategories)}.",
                              ("code", c, "sub")))
    if d.kind in (FIXED, PER) and not (d.points_c or 0) > 0:
        errors.append(problem(f"{c}: needs a positive deduction.", at))
    if d.kind == PER and d.max_count is not None and d.max_count < 1:
        errors.append(problem(f"{c}: max_count must be at least 1.", at))
    if d.kind == PER and d.max_points_c is not None and d.max_points_c <= 0:
        errors.append(problem(f"{c}: max_points must be > 0.", at))
    if d.kind == INSTRUCTOR:
        _check_instructor(rubric, code, errors)
    limit = _cap_of(cat, code)
    if d.kind == FIXED and limit is not None and (d.points_c or 0) > limit:
        warnings.append(problem(f"{c}: deducts {fmt(d.points_c)} but can never take more "
                                f"than {fmt(limit)} (its cap).", at, WARNING))


def _cap_of(cat: Category, code: Code) -> int | None:
    sub = cat.sub(code.sub) if code.sub else None
    if sub and sub.cap_c:
        return sub.cap_c
    return cat.cap_c


def _check_instructor(rubric: Rubric, code: Code, errors: list[str]) -> None:
    d, c = code.deduction, code.code
    at = ("code", c, "deduction")
    lo = d.min_c if d.min_c is not None else rubric.minimum_c
    if d.min_c is not None and d.max_c is not None and d.min_c > d.max_c:
        errors.append(problem(f"{c}: min is more than max.", at))
    if d.default_c is not None:
        if (lo is not None and d.default_c < lo) or (d.max_c is not None and d.default_c > d.max_c):
            errors.append(problem(f"{c}: the default {fmt(d.default_c)} is outside its "
                                  "limits.", at))


def _check_groups(rubric: Rubric, cat: Category, errors: list[str],
                  warnings: list[str]) -> None:
    def check(codes, what, where):
        for g in codes:
            if g not in rubric.codes:
                errors.append(problem(f"Category {cat.id}: {what} names unknown code {g}.",
                                      where))
            elif rubric.codes[g].category != cat.id:
                errors.append(problem(f"Category {cat.id}: {what} names {g} from another "
                                      "category.", where))
    for i, group in enumerate(cat.exclusive):
        at = ("rule", cat.id, "exclusive", i)
        check(group, "exclusive group", at)
        if len(group) < 2:
            warnings.append(problem(f"Category {cat.id}: an exclusive group needs two or more "
                                    "codes.", at, WARNING))
    for i, lim in enumerate(cat.limits):
        at = ("rule", cat.id, "limit", i)
        check(lim.codes, "limit", at)
        if lim.max < 1:
            errors.append(problem(f"Category {cat.id}: the limit on {', '.join(lim.codes)} "
                                  "needs a max of at least 1.", at))
        if len(lim.codes) < 2:
            warnings.append(problem(f"Category {cat.id}: a limit needs two or more codes.",
                                    at, WARNING))


def _expand_covers(rubric: Rubric, errors: list[str]) -> None:
    known = set(rubric.codes)
    for code in rubric.codes.values():
        expanded = [x for t in code.covers for x in expand_range(t, known)]
        for x in expanded:
            if x not in known:
                errors.append(problem(f"{code.code}: covers unknown code {x}.",
                                      ("code", code.code, "covers")))
            elif rubric.codes[x].category != code.category:
                errors.append(problem(f"{code.code}: covers {x}, which is in a different "
                                      "category.", ("code", code.code, "covers")))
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
    """The rubric in Painter's format (schema painter.rubric/1). Keys come in a
    fixed order and empty ones are left out, so a saved file is stable."""
    return {"schema": SCHEMA, "id": rubric.id, "title": rubric.title,
            **_drop_empty({"total_points": _pts(rubric.total_points_c),
                           "deduction_rules": _drop_empty({
                               "minimum": _pts(rubric.minimum_c),
                               "increment": _pts(rubric.increment_c)}),
                           "notes": rubric.notes,
                           "derived_from": _derived_data(rubric.derived_from)}),
            "categories": [_category_data(c) for c in rubric.categories],
            **_drop_empty({"tests": [case_to_data(t) for t in rubric.tests]}),
            **rubric.extra}


def _derived_data(d: DerivedFrom | None) -> dict | None:
    if d is None:
        return None
    return {"id": d.id, "title": d.title, "hash": d.hash,
            **_drop_empty({"copied_on": d.copied_on, "renumbered": d.renumbered}), **d.extra}


def case_to_data(case: RubricCase) -> dict:
    out = {"name": case.name, **_drop_empty({"sel": case.sel,
                                             "adjustments": case.adjustments})}
    if case.expect is not None:
        e = case.expect
        out["expect"] = {**({} if e.total_c is None else {"total": _pts(e.total_c)}),
                         **_drop_empty({"categories": {k: _pts(v) for k, v in
                                                       e.categories_c.items()}})}
    return {**out, **case.extra}


def _category_data(cat: Category) -> dict:
    return {"id": cat.id, "name": cat.name, "scoring": cat.scoring,
            **_drop_empty({
                "cap": _pts(cat.cap_c), "tags": cat.tags, "objective": cat.objective,
                "subcategories": [{"id": s.id, "name": s.name,
                                   **_drop_empty({"cap": _pts(s.cap_c)}), **s.extra}
                                  for s in cat.subcategories],
                "exclusive": cat.exclusive,
                "limits": [_drop_empty({"codes": lim.codes, "max": lim.max, "note": lim.note})
                           for lim in cat.limits]}),
            "codes": [_code_data(c) for c in cat.codes],
            **_drop_empty({"retired": cat.retired}), **cat.extra}


def _code_data(code: Code) -> dict:
    d = code.deduction
    return {"code": code.code, "name": code.name, **_drop_empty({"sub": code.sub}),
            "deduction": _deduction_data(d),
            **_drop_empty({"covers": code.covers, "zeroes_category": code.zeroes_category,
                           "review_flag": code.review_flag, "aliases": code.aliases,
                           "desc": code.desc, "example": code.example, "note": code.note,
                           "tags": code.tags, "objective": code.objective}),
            **code.extra}


def _deduction_data(d: Deduction) -> dict:
    out = {"kind": d.kind, **_drop_empty({
        "points": _pts(d.points_c), "max_count": d.max_count,
        "max_points": _pts(d.max_points_c), "min": _pts(d.min_c), "max": _pts(d.max_c),
        "default": _pts(d.default_c)})}
    if d.kind == INSTRUCTOR and not d.comment_required:
        out["comment_required"] = False
    return out


# ---- the version --------------------------------------------------------------------
def version_data(rubric: Rubric) -> dict:
    """What the version covers: only what scoring, the comment and reading a
    comment back use (score.py, comment.py), plus the id. Titles, notes,
    descriptions, examples, grader notes, tags, objectives, limit notes, test
    cases, derived_from, retired codes and unknown keys leave it unchanged."""
    known = set(rubric.codes)
    return {"id": rubric.id, "total_points": rubric.total_points_c,
            "minimum": rubric.minimum_c, "increment": rubric.increment_c,
            "categories": [{
                "id": cat.id, "name": cat.name, "scoring": cat.scoring, "cap": cat.cap_c,
                "subcategories": [[s.id, s.name, s.cap_c] for s in cat.subcategories],
                "exclusive": cat.exclusive,
                "limits": [[lim.codes, lim.max] for lim in cat.limits],
                "codes": [{"code": c.code, "name": c.name, "sub": c.sub,
                           "deduction": _deduction_data(c.deduction),
                           "covers": [x for t in c.covers for x in expand_range(t, known)],
                           "zeroes_category": c.zeroes_category,
                           "review_flag": c.review_flag, "aliases": c.aliases}
                          for c in cat.codes]}
                for cat in rubric.categories]}


def rubric_hash(rubric: Rubric) -> str:
    """The rubric's version: SHA-256 of what scoring and comments use
    (version_data), as canonical JSON."""
    text = json.dumps(version_data(rubric), sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
