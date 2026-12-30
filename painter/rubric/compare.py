"""A suggested version of a rubric against the open one: what it would change, and
taking in some of it or all. No I/O.

Three versions take part: the one the model was given (base), the one it wrote, and
the open one now. Only what the model changed counts. What was edited in the open
rubric meanwhile isn't undone, and what was accepted already isn't offered again.

The open rubric's codes keep their numbers, however the model numbered them. A new
code gets the next free number when it is accepted. The rubric's id, its former and
retired codes, its test cases and where it was copied from always stay its own.
"""
from __future__ import annotations

from collections.abc import Iterable
import copy
from dataclasses import dataclass

from painter.rubric import edit
from painter.rubric.load import load_rubric
from painter.rubric.match import match, match_new
from painter.rubric.model import OFF_THE_TOP, deduction_text, expand_range

NEW, GONE, MOVED, EDITED, ORDER = "new", "gone", "moved", "edited", "order"
SETTINGS = ("rubric",)
IN_USE = "Not while the rubric is in use."
PARTIAL_FROM = 4                       # codes: a smaller rubric can well lose half of them

SETTING_FIELDS = {"title": "Title", "total_points": "Total points",
                  "deduction_rules": "Deductions the grader types", "notes": "Notes"}
CAT_FIELDS = {"name": "Name", "scoring": "Scoring", "cap": "Worth", "tags": "Tags",
              "objective": "Objective"}
RULE_FIELDS = {"exclusive": "Only one of", "limits": "Shared limits"}
SUB_FIELDS = {"name": "Name", "cap": "Worth"}
CODE_FIELDS = {"name": "Name", "deduction": "Points", "zeroes_category": "Sets the category to 0",
               "review_flag": "Flags for review", "desc": "When to use it",
               "example": "Example", "note": "Note for the grader", "tags": "Tags",
               "objective": "Objective"}


@dataclass(frozen=True)
class Change:
    """key: the same however the open rubric is edited meanwhile. where: the outline
    row it belongs to (for something new: once it's there, see preview())."""
    key: tuple
    kind: str
    where: tuple
    lines: tuple[str, ...] = ()        # what it changes, to read
    mark: str = ""                     # that in a word or two
    blocked: str = ""                  # why it can't be accepted
    brings: tuple = ()                 # keys accepted along with it


def _cats(doc: dict) -> dict[str, dict]:
    return {c["id"]: c for c in doc["categories"]}


def _codes(doc: dict) -> dict[str, tuple[str, dict]]:
    """code -> (its category's id, the code)."""
    return {c["code"]: (cat["id"], c) for cat in doc["categories"] for c in cat.get("codes", [])}


def _subs(cat: dict) -> dict[str, dict]:
    return {s["id"]: s for s in cat.get("subcategories") or []}


def _said(value) -> str:
    if value in (None, "", [], {}, False):
        return "none" if value is not False else "no"
    if value is True:
        return "yes"
    if isinstance(value, dict):
        return ", ".join(f"{k} {v}" for k, v in value.items())
    if isinstance(value, list):
        return "; ".join(map(str, value))
    return str(value).replace("off_the_top", "off the top")


def _line(title: str, was, now) -> str:
    return f"{title}: {_said(was)} → {_said(now)}"


class _Version:
    """One of the three, with a name for each code and subcategory that is the same in
    all of them: "b…" if the base has it, "p…" if the model added it, "o…" otherwise."""

    def __init__(self, doc: dict, codes: dict[str, str], subs: dict[tuple, str]):
        self.doc, self.name, self.sub_name = doc, codes, subs
        self.apart: set[str] = set()   # codes that can't go where this version has them
        self.cats, self.codes = _cats(doc), _codes(doc)

    def value(self, cid: str, item: dict, what: str):
        """A field with the codes in it by their common names, so it can be compared.
        A rule about fewer than two codes says nothing."""
        got = item.get(what)

        def named(codes) -> frozenset:
            return frozenset(self.name.get(x, x) for x in codes) - self.apart
        if what == "covers":
            return named(x for t in got or [] for x in expand_range(t, self.codes))
        if what == "sub":
            return self.sub_name.get((cid, got)) if got else None
        if what == "exclusive":
            return frozenset(g for g in map(named, got or []) if len(g) > 1)
        if what == "limits":
            return frozenset((g, r["max"], r.get("note", "")) for r in got or []
                             if len(g := named(r["codes"])) > 1)
        return got or None


class Comparison:
    """current, proposed, base: documents in Painter's format (rubric_to_data). base
    None: the model was given the open rubric as it is now. locked: grading has used
    the rubric, so codes stay in their categories and categories aren't deleted. made:
    where what was accepted before went (Accepted.made), to know it again if it has been
    reworded since."""

    def __init__(self, current: dict, proposed: dict, base: dict | None = None,
                 locked: bool = False, made: dict[tuple, tuple] | None = None):
        self.current, self.locked, self.before = current, locked, made or {}
        base = base or current
        self._name_things(current, proposed, base)
        self.changes: list[Change] = [*self._settings(), *self._categories(), *self._all_codes()]
        self.by_key = {c.key: c for c in self.changes}

    # ---- what is what ----
    def _name_things(self, current: dict, proposed: dict, base: dict) -> None:
        mine, theirs = match(base, current), match(base, proposed)
        back = {b: c for c, b in mine.cats.items()}

        def went(what: str, there: dict) -> dict[str, str]:
            return {k[2]: at[1] for k, at in self.before.items()
                    if k[:2] == (NEW, what) and k[2] in there and at[1] in
                    (_cats(current) if what == "category" else _codes(current))}
        direct = match_new(current, proposed, {
            **{p: back[b] for p, b in theirs.cats.items() if b in back},
            **went("category", _cats(proposed))}, mine, theirs, went("code", _codes(proposed)))
        mine_codes = {c: f"b{b}" for c, b in mine.codes.items()}
        mine_subs = {k: f"b{'/'.join(v)}" for k, v in mine.subs.items()}
        their_codes = {p: f"b{b}" for p, b in theirs.codes.items()}
        their_subs = {k: f"b{'/'.join(v)}" for k, v in theirs.subs.items()}
        for p in _codes(proposed):
            if p not in their_codes:                      # new; accepted already?
                their_codes[p] = f"p{p}"
                mine_codes.setdefault(direct.codes.get(p, ""), f"p{p}")
        # A category: the model's id -> the open rubric's, or None if it isn't there
        self.home: dict[str, str | None] = {}
        self.dropped = set()                              # deleted here since
        for cid in _cats(proposed):
            was = theirs.cats.get(cid)
            here = direct.cats.get(cid)
            self.home[cid] = back.get(was) if was else here if here not in mine.cats else None
            if was and was not in back:
                self.dropped.add(cid)
        for cat in proposed["categories"]:
            for s in _subs(cat):
                if (cat["id"], s) not in their_subs:
                    their_subs[(cat["id"], s)] = name = f"p{cat['id']}/{s}"
                    mine_subs.setdefault(direct.subs.get((cat["id"], s)), name)
        for c in _codes(current):
            mine_codes.setdefault(c, f"o{c}")
        for cat in current["categories"]:
            for s in _subs(cat):
                mine_subs.setdefault((cat["id"], s), f"o{cat['id']}/{s}")
        mine_codes.pop("", None)
        mine_subs.pop(None, None)
        self.was_cat = {b: p for p, b in theirs.cats.items()}
        self.their_cat = theirs.cats
        self.here_cat = back
        self.o = _Version(current, mine_codes, mine_subs)
        self.p = _Version(proposed, their_codes, their_subs)
        self.b = _Version(base, {c: f"b{c}" for c in _codes(base)},
                          {(cat["id"], s): f"b{cat['id']}/{s}" for cat in base["categories"]
                           for s in _subs(cat)})
        self.now = {n: c for c, n in mine_codes.items()}          # common name -> open code
        self.now_sub = {n: k for k, n in mine_subs.items()}       # -> (category, sub) here
        if self.locked:
            self.p.apart = {self.p.name[c] for c in self.p.codes
                            if (self._code_key(c) or ("",))[0] == MOVED}
        self.rubrics = [load_rubric(v.doc).rubric for v in (self.o, self.p)]

    def _differs(self, fields, b, p, o) -> list[str]:
        """Fields the model changed that aren't yet as it wrote them. b, p, o: (category
        id, item), b None for something the base doesn't have."""
        def value(v, at, what):
            return v.value(at[0], at[1], what) if at else None
        out = []
        for what in fields:
            theirs = value(self.p, p, what)
            if (theirs or None) != (value(self.b, b, what) or None) and \
                    (theirs or None) != (value(self.o, o, what) or None):
                out.append(what)
        return out

    # ---- the rubric and its categories ----
    def _settings(self) -> Iterable[Change]:
        b, p, o = ((None, v.doc) for v in (self.b, self.p, self.o))
        diff = self._differs(SETTING_FIELDS, b, p, o)
        if diff:
            yield Change((EDITED, "settings"), EDITED, SETTINGS,
                         tuple(_line(SETTING_FIELDS[f], o[1].get(f), p[1].get(f)) for f in diff),
                         "Changed")
        order = self._order([self.here_cat.get(c) for c in self.b.cats],
                            [self.home[c] for c in self.p.cats], list(self.o.cats))
        if order:
            yield Change((ORDER, "categories"), ORDER, SETTINGS,
                         (f"Categories in the order {', '.join(order)}",), "Reordered")

    @staticmethod
    def _order(was: list, wanted: list, now: list) -> list:
        """The order the model put things in, of those all three have; [] if it's not a
        change."""
        shared = set(was) & set(wanted) & set(now) - {None}
        was, wanted, now = ([x for x in xs if x in shared] for xs in (was, wanted, now))
        return wanted if wanted != was and wanted != now else []

    def _categories(self) -> Iterable[Change]:
        for cid, cat in self.p.cats.items():
            here = self.home[cid]
            if cid in self.dropped:
                continue
            if here is None:
                yield self._new_category(cid, cat)
                continue
            was = self.their_cat.get(cid)
            b = (was, self.b.cats[was]) if was else None
            o = (here, self.o.cats[here])
            fields = {**(CAT_FIELDS if b else {}), **RULE_FIELDS}
            diff = self._differs(fields, b, (cid, cat), o)
            if diff:
                going = tuple(k for k in self._gone_subs(cid, here)
                              if "scoring" in diff and cat.get("scoring") == OFF_THE_TOP)
                yield Change((EDITED, "category", was or f"+{cid}"), EDITED, ("category", here),
                             tuple(self._cat_line(f, fields[f], o, (cid, cat)) for f in diff),
                             "Changed", brings=going)
            yield from self._subcategories(cid, here, b)
            yield from self._code_order(cid, here, was)
        for was, here in self.here_cat.items():
            if was not in self.was_cat:
                yield self._gone_category(was, here)

    def _new_category(self, cid: str, cat: dict) -> Change:
        inside = [self._code_key(c["code"]) for c in cat.get("codes", [])]
        inside = [k for k in inside if k and not (k[0] == MOVED and self.locked)]
        n = len(inside)
        worth = "off the top" if cat.get("scoring") == OFF_THE_TOP else _said(cat.get("cap"))
        return Change((NEW, "category", cid), NEW, ("category", cid),
                      (f"A new category: {cat.get('name')}, {worth}",
                       *([f"Accepting it takes in its {n} code{'s' * (n != 1)} too"] if n else [])),
                      "New", brings=tuple(inside))

    def _gone_category(self, was: str, here: str) -> Change:
        codes = [c["code"] for c in self.o.cats[here].get("codes", [])]
        gone = {self.now.get(f"b{b}"): (GONE, "code", b) for b in self.b.codes
                if f"b{b}" not in self.p.name.values()}
        moved = {self.now.get(f"b{b}"): (MOVED, "code", b) for b in self.b.codes
                 if f"b{b}" in self.p.name.values()}
        keys = [gone.get(c) or moved.get(c) for c in codes]
        yours = [c for c, k in zip(codes, keys) if k is None]
        why = IN_USE if self.locked else \
            f"{', '.join(yours)} {'is' if len(yours) == 1 else 'are'} still in it." if yours else ""
        return Change((GONE, "category", was), GONE, ("category", here),
                      ("The model left this category out",
                       *(["Its codes go with it, or move where the model put them"] if codes
                         else [])), "Removed", why, tuple(k for k in keys if k))

    def _cat_line(self, what: str, title: str, o: tuple, p: tuple) -> str:
        if what not in RULE_FIELDS:
            return _line(title, o[1].get(what), p[1].get(what))

        def said(v: _Version, item: dict) -> str:
            rows = item.get(what) or []
            if what == "exclusive":
                return "; ".join(", ".join(self._called(v, x) for x in g) for g in rows)
            return "; ".join(f"at most {r['max']} of "
                             + ", ".join(self._called(v, x) for x in r["codes"]) for r in rows)
        return _line(title, said(self.o, o[1]), said(self.p, p[1]))

    def _called(self, v: _Version, code: str) -> str:
        """A code as the open rubric has it; one it doesn't have yet by its name."""
        here = self.now.get(v.name.get(code, ""))
        if here:
            return here
        return f"“{v.codes[code][1].get('name')}” (new)" if code in v.codes else code

    def _gone_subs(self, cid: str, here: str) -> list[tuple]:
        was, theirs = self.their_cat.get(cid), {self.p.sub_name[(cid, s)]
                                                for s in _subs(self.p.cats[cid])}
        return [(GONE, "sub", was, s) for s in _subs(self.b.cats[was])
                if f"b{was}/{s}" not in theirs and f"b{was}/{s}" in self.now_sub] if was else []

    def _subcategories(self, cid: str, here: str, b) -> Iterable[Change]:
        for sid, sub in _subs(self.p.cats[cid]).items():
            name = self.p.sub_name[(cid, sid)]
            at = self.now_sub.get(name)
            if at is None and name.startswith("p"):
                cap = f"worth {sub['cap']}" if sub.get("cap") else "sharing the category's cap"
                yield Change((NEW, "sub", cid, sid), NEW, ("sub", here, sid),
                             (f"A new subcategory: {sub.get('name')}, {cap}",), "New")
            elif at is not None and name.startswith("b"):
                was = name[1:].split("/", 1)[1]
                o = (here, _subs(self.o.cats[at[0]])[at[1]])
                diff = self._differs(SUB_FIELDS, (None, _subs(b[1])[was]), (cid, sub), o)
                if diff:
                    yield Change((EDITED, "sub", b[0], was), EDITED, ("sub", *at),
                                 tuple(_line(SUB_FIELDS[f], o[1].get(f), sub.get(f))
                                       for f in diff), "Changed")
        for key in self._gone_subs(cid, here):
            yield Change(key, GONE, ("sub", *self.now_sub[f"b{key[2]}/{key[3]}"]),
                         ("The model left this subcategory out; codes in it stay in the category",),
                         "Removed")

    def _code_order(self, cid: str, here: str, was: str | None) -> Iterable[Change]:
        def names(v: _Version, c: str) -> list[str]:
            return [v.name[x["code"]] for x in v.cats[c].get("codes", [])]
        if was is None:
            return
        order = self._order(names(self.b, was), names(self.p, cid), names(self.o, here))
        if order:
            yield Change((ORDER, "category", was), ORDER, ("category", here),
                         (f"Codes in the order {', '.join(self.now[n] for n in order)}",),
                         "Reordered")

    # ---- codes ----
    def _code_key(self, code: str) -> tuple | None:
        """The change that puts the model's code in its category, if it isn't there."""
        name, cid = self.p.name[code], self.p.codes[code][0]
        if name.startswith("p"):
            return None if name in self.now else (NEW, "code", code)
        here = self.now.get(name)
        was = self.b.codes[name[1:]][0]
        if here is None or self.their_cat.get(cid) == was or \
                self.o.codes[here][0] == self.home[cid]:
            return None
        return (MOVED, "code", name[1:])

    def _all_codes(self) -> Iterable[Change]:
        for code, (cid, item) in self.p.codes.items():
            if cid in self.dropped:
                continue
            key, name = self._code_key(code), self.p.name[code]
            if key and key[0] == NEW:
                yield self._new_code(code, cid, item)
                continue
            if key:
                yield self._moved_code(key, name, cid)
            here = self.now.get(name)
            if here:
                yield from self._edited_code(name, here, (cid, item), moving=bool(key))
        theirs = set(self.p.name.values())
        for code in self.b.codes:
            here = self.now.get(f"b{code}")
            if here and f"b{code}" not in theirs:
                yield Change((GONE, "code", code), GONE, ("code", here),
                             (f"The model left this code out. {here} is retired, and its number "
                              "isn't used again",), "Removed")

    def _new_code(self, code: str, cid: str, item: dict) -> Change:
        d = deduction_text(self.rubrics[1].codes[code].deduction)
        more = [f"{CODE_FIELDS[f]}: {_said(item.get(f))}" for f in CODE_FIELDS
                if item.get(f) and f not in ("name", "deduction")]
        return Change((NEW, "code", code), NEW, ("code", code),
                      (f"A new code: {item.get('name')}", f"Points: {d}", *more), "New")

    def _moved_code(self, key: tuple, name: str, cid: str) -> Change:
        here, to = self.now[name], self.home[cid]
        into = to or f"the new category “{self.p.cats[cid].get('name')}”"
        return Change(key, MOVED, ("code", here),
                      (f"Moves to {into}: it gets the next number there, and {here} still reads "
                       "in old comments",), f"Moves to {to or 'new'}",
                      IN_USE if self.locked else "")

    def _edited_code(self, name: str, here: str, p: tuple, moving: bool) -> Iterable[Change]:
        o = self.o.codes[here]
        known = name.startswith("b")
        b = self.b.codes[name[1:]] if known else None
        fields = [*(CODE_FIELDS if known else ()), "covers"]
        if known and not moving and self.home[p[0]] == o[0]:
            fields.insert(1, "sub")
        diff = self._differs(fields, b, p, o)
        if moving:                         # what they cover changes with the category
            diff = [f for f in diff if f != "covers"]
        if diff:
            yield Change((EDITED, "code", name), EDITED, ("code", here),
                         tuple(self._code_line(f, here, o, p) for f in diff), "Changed")

    def _code_line(self, what: str, here: str, o: tuple, p: tuple) -> str:
        if what == "deduction":
            mine, theirs = self.rubrics[0].codes[here], self.rubrics[1].codes[p[1]["code"]]
            return _line("Points", deduction_text(mine.deduction),
                         deduction_text(theirs.deduction))
        if what == "covers":
            return _line("Covers", *(", ".join(self._called(v, x) for t in item.get("covers") or []
                                               for x in expand_range(t, v.codes))
                                     for v, item in ((self.o, o[1]), (self.p, p[1]))))
        if what == "sub":
            return _line("Subcategory", *(_subs(v.cats[cid]).get(item.get("sub"), {}).get("name")
                                          for v, (cid, item) in ((self.o, o), (self.p, p))))
        return _line(CODE_FIELDS[what], o[1].get(what), p[1].get(what))

    # ---- worth knowing before accepting ----
    @property
    def warning(self) -> str:
        gone = sum(c.kind == GONE and c.key[1] == "code" for c in self.changes)
        n = len(self.o.codes)
        if n >= PARTIAL_FROM and gone * 2 > n:
            return (f"It leaves out {gone} of your {n} codes, so it may be only part of the "
                    "rubric.")
        return ""

    # ---- taking it in ----
    def _with_places(self, keys: Iterable[tuple]) -> set[tuple]:
        """keys, with the new category or subcategory a code among them goes in. Such a
        category comes without its other codes. Blocked ones are left out."""
        out = {k for k in keys if k in self.by_key and not self.by_key[k].blocked}
        their = {n: p for p, n in self.p.name.items()}
        for kind, what, *rest in list(out):
            if what == "code" and kind in (NEW, MOVED, EDITED):
                name = {NEW: f"p{rest[0]}", MOVED: f"b{rest[0]}", EDITED: rest[0]}[kind]
                cid, item = self.p.codes[their[name]]
                out |= {k for k in ((NEW, "category", cid), (NEW, "sub", cid, item.get("sub")))
                        if k in self.by_key and (kind != EDITED or k[1] == "sub")}
        return out

    def accept(self, keys: Iterable[tuple]) -> "Accepted":
        """The open rubric with these changes in it. EditError if one can't be made."""
        keys = {k for k in keys if k in self.by_key and not self.by_key[k].blocked}
        for key in list(keys):
            keys |= set(self.by_key[key].brings)
        return Accepted(self, self._with_places(keys))

    def preview(self, keys: Iterable[tuple]) -> "Accepted":
        """The open rubric with only what's new among these added, to show where."""
        return Accepted(self, self._with_places({k for k in keys if k[0] == NEW}))


class Accepted:
    """The document that comes of accepting some changes. made: where each new thing
    went, by its change's key."""

    def __init__(self, c: Comparison, keys: set[tuple]):
        self.c, self.keys, self.made = c, keys, {}
        self.now, self.home = dict(c.now), dict(c.home)
        self.now_sub = dict(c.now_sub)
        self.doc = copy.deepcopy(c.current)
        if keys:
            self._settings()
            self._categories()
            self._codes()
            self._rules()
            self._orders()
            for key in self._of(GONE, "category"):
                self._do(edit.delete_category, c.by_key[key].where[1])

    def _do(self, fn, *args, **kw):
        res = fn(self.doc, *args, **kw)
        self.doc = res.doc
        return res

    def _of(self, kind: str, what: str) -> list[tuple]:
        return [x.key for x in self.c.changes if x.key in self.keys and x.key[:2] == (kind, what)]

    def _set(self, where: tuple, fields, theirs: dict) -> None:
        """Only what the model changed: the rest may have been edited here since."""
        for what in fields:
            self._do(edit.set_field, where, what, theirs.get(what))

    def _settings(self) -> None:
        c = self.c
        if (EDITED, "settings") in self.keys:
            diff = c._differs(SETTING_FIELDS, (None, c.b.doc), (None, c.p.doc), (None, c.o.doc))
            self._set(SETTINGS, diff, c.p.doc)

    # ---- categories and subcategories ----
    def _categories(self) -> None:
        c = self.c
        for key in self._of(GONE, "sub"):
            self._do(edit.delete_subcategory, *c.by_key[key].where[1:])
        order = list(c.p.cats)
        for key in self._of(NEW, "category"):
            cid = key[2]
            cat, at = c.p.cats[cid], order.index(cid)
            ids = [x["id"] for x in self.doc["categories"]]
            before = [ids.index(self.home[x]) for x in order[:at] if self.home[x] in ids]
            made = self._do(edit.add_category, cat.get("name") or "", cat.get("cap"),
                            cat.get("scoring"), index=max(before) + 1 if before else 0).made
            self.home[cid], self.made[key] = made, ("category", made)
            self._set(("category", made), ("tags", "objective"), cat)
            for s in cat.get("subcategories") or []:
                self._add_sub(cid, s)
        for key in self._of(EDITED, "category"):
            where = c.by_key[key].where
            cid = next(p for p, h in self.home.items() if h == where[1])
            was = c.their_cat.get(cid)
            if was:
                diff = c._differs(CAT_FIELDS, (was, c.b.cats[was]), (cid, c.p.cats[cid]),
                                  (where[1], c.o.cats[where[1]]))
                self._set(where, diff, c.p.cats[cid])
        for key in self._of(NEW, "sub"):
            self.made[key] = self._add_sub(key[2], _subs(c.p.cats[key[2]])[key[3]])
        for key in self._of(EDITED, "sub"):
            _, _, was, sid = key
            cid = c.was_cat[was]
            theirs = next(s for s in _subs(c.p.cats[cid]).values()
                          if c.p.sub_name[(cid, s["id"])] == f"b{was}/{sid}")
            here = c.by_key[key].where
            diff = c._differs(SUB_FIELDS, (None, _subs(c.b.cats[was])[sid]), (None, theirs),
                              (None, _subs(c.o.cats[here[1]])[here[2]]))
            self._set(here, diff, theirs)

    def _add_sub(self, cid: str, sub: dict) -> tuple:
        here = self.home[cid]
        taken = _subs(_cats(self.doc)[here])
        made = self._do(edit.add_subcategory, here, sub.get("name") or sub["id"], sub.get("cap"),
                        None if sub["id"] in taken else sub["id"]).made
        self.now_sub[self.c.p.sub_name[(cid, sub["id"])]] = (here, made)
        return ("sub", here, made)

    # ---- codes ----
    def _sub_here(self, cid: str, item: dict) -> str | None:
        at = self.now_sub.get(self.c.p.sub_name.get((cid, item.get("sub")), ""))
        return at[1] if at and at[0] == self.home[cid] and \
            at[1] in _subs(_cats(self.doc)[at[0]]) else None

    def _covers_here(self, item: dict) -> list[str]:
        c = self.c
        live = _codes(self.doc)
        names = [c.p.name.get(x) for t in item.get("covers") or []
                 for x in expand_range(t, c.p.codes)]
        return [self.now[n] for n in names if self.now.get(n) in live]

    def _codes(self) -> None:
        c = self.c
        their = {n: p for p, n in c.p.name.items()}
        for key in self._of(GONE, "code"):
            self._do(edit.delete_code, c.by_key[key].where[1])
        for code, (cid, item) in c.p.codes.items():          # in the model's order
            name = c.p.name[code]
            if (key := (NEW, "code", code)) in self.keys:
                extra = {f: item[f] for f in edit.ADD_CODE_FIELDS if f in item and f != "covers"}
                made = self._do(edit.add_code, self.home[cid], item.get("name") or "",
                                item["deduction"], sub=self._sub_here(cid, item),
                                index=self._place(cid, code), **extra).made
            elif name.startswith("b") and (key := (MOVED, "code", name[1:])) in self.keys:
                made = self._do(edit.move_to_category, self.now[name], self.home[cid]).made
                self._do(edit.move, ("code", made), self._place(cid, code),
                         sub=self._sub_here(cid, item))
            else:
                continue
            self.now[name], self.made[key] = made, ("code", made)
        for key in self._of(EDITED, "code"):
            self._edit_code(key, their[key[2]])
        for key in [*self._of(NEW, "code"), *self._of(MOVED, "code")]:      # all are there now
            item = c.p.codes[key[2] if key[0] == NEW else their[f"b{key[2]}"]][1]
            if item.get("covers"):
                self._do(edit.set_field, self.made[key], "covers", self._covers_here(item))

    def _edit_code(self, key: tuple, code: str) -> None:
        c = self.c
        cid, item = c.p.codes[code]
        o = c.o.codes[c.by_key[key].where[1]]
        b = c.b.codes[key[2][1:]] if key[2].startswith("b") else None
        where = ("code", self.now[key[2]])
        diff = c._differs(["covers", *(["sub", *CODE_FIELDS] if b else [])], b, (cid, item), o)
        in_place = _codes(self.doc)[where[1]][0] == self.home[cid]
        for what in diff:
            if what in ("covers", "sub") and not in_place:
                continue
            if what == "covers" and set(self._covers_here(item)) == {
                    self.now.get(n) for n in c.o.value(*o, "covers")}:
                continue               # all that differs isn't in the rubric yet
            value = self._covers_here(item) if what == "covers" else \
                self._sub_here(cid, item) if what == "sub" else item.get(what)
            self._do(edit.set_field, where, what, value)

    def _place(self, cid: str, code: str) -> int:
        """After the nearest code before it, in the model's order, that is there."""
        c = self.c
        here = [x["code"] for x in _cats(self.doc)[self.home[cid]].get("codes", [])]
        order = [x["code"] for x in c.p.cats[cid].get("codes", [])]
        before = [here.index(self.now[c.p.name[x]]) for x in order[:order.index(code)]
                  if self.now.get(c.p.name[x]) in here]
        return before[-1] + 1 if before else 0

    # ---- rules between codes, and the order ----
    def _rules(self) -> None:
        c = self.c
        live = _codes(self.doc)

        def here(cid: str, codes: list[str]) -> list[str]:
            got = [self.now.get(c.p.name.get(x, "")) for x in codes]
            return [x for x in got if x in live and live[x][0] == self.home[cid]]
        for key in [*self._of(NEW, "category"), *self._of(EDITED, "category")]:
            where = self.made.get(key) or c.by_key[key].where
            cid = next(p for p, h in self.home.items() if h == where[1])
            cat, was = c.p.cats[cid], c.their_cat.get(cid)
            old = (where[1], c.o.cats[where[1]]) if where[1] in c.o.cats and key[0] != NEW else None
            for what in c._differs(RULE_FIELDS, (was, c.b.cats[was]) if was else None,
                                   (cid, cat), old):
                rows = [here(cid, g) for g in cat.get(what) or []] if what == "exclusive" else \
                    [{**r, "codes": here(cid, r["codes"])} for r in cat.get(what) or []]
                self._do(edit.set_field, where, what, [
                    r for r in rows if len(r if what == "exclusive" else r["codes"]) > 1])

    def _orders(self) -> None:
        c = self.c
        if (ORDER, "categories") in self.keys:
            self._sort(self.doc["categories"], [self.home[x] for x in c.p.cats], "id")
        for key in self._of(ORDER, "category"):
            cid = c.was_cat[key[2]]
            self._sort(_cats(self.doc)[self.home[cid]]["codes"],
                       [self.now.get(c.p.name[x["code"]]) for x in c.p.cats[cid]["codes"]], "code")

    @staticmethod
    def _sort(rows: list[dict], order: list, key: str) -> None:
        """Those named in order take that order, in the places they have between them."""
        by = {r[key]: r for r in rows}
        places = [i for i, r in enumerate(rows) if r[key] in order]
        for i, k in zip(places, [k for k in order if k in by]):
            rows[i] = by[k]
