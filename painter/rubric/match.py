"""Which category, subcategory and code of one version of a rubric is which in another.
No I/O.

A code's number isn't enough: a model asked to change a rubric may number the codes
again, or move one to another category. So a code is known by its name first, then by
its description, and only then by its number.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from difflib import SequenceMatcher
import re

ALIKE = 0.8                            # how much two names must agree to be one code's
SAYS_ENOUGH = 20                       # letters: a shorter description proves nothing


@dataclass
class Match:
    """Each maps the other version's to the reference's; what's missing is new."""
    cats: dict[str, str] = field(default_factory=dict)
    subs: dict[tuple, tuple] = field(default_factory=dict)     # (category, sub) -> the same
    codes: dict[str, str] = field(default_factory=dict)


def norm(text) -> str:
    return " ".join(re.findall(r"\w+", str(text or "").casefold()))


def alike(a: dict, b: dict) -> float:
    """How much two codes look like one, 0 to 1, by name or by description."""
    x, y = norm(a.get("name")), norm(b.get("name"))
    if x and x == y:
        return 1.0
    said = norm(a.get("desc"))
    if len(said) >= SAYS_ENOUGH and said == norm(b.get("desc")):
        return 0.95
    if not x or not y or re.findall(r"\d+", x) != re.findall(r"\d+", y):
        return 0.0                     # "1 day late" isn't "2 days late"
    m = SequenceMatcher(None, x, y, autojunk=False)
    if m.real_quick_ratio() < ALIKE or m.quick_ratio() < ALIKE:
        return 0.0                     # the same answer, sooner
    return m.ratio()


def match(ref: dict, other: dict) -> Match:
    """ref and other: two rubric documents in Painter's format."""
    out = Match(_by_name(ref["categories"], other["categories"]))
    near = {**out.cats, **_same_id(ref, other, out.cats)}
    out.codes = _codes(ref, other, near)
    _most_codes(ref, other, out)
    out.cats.update(_same_id(ref, other, out.cats))
    _subs(ref, other, out)
    return out


def match_new(ref: dict, other: dict, cats: dict[str, str], ref_old: Match,
              other_old: Match, codes: dict[str, str]) -> Match:
    """The same, among what is in neither case from the version both came from (ref_old
    and other_old say what is). cats, codes: known already. A number proves nothing
    here: each side gave its new codes the next one."""
    def new_in(doc: dict, old: dict, done) -> dict:
        return {"categories": [{**c, "codes": [x for x in c.get("codes", []) if x["code"]
                                               not in old and x["code"] not in done]}
                               for c in doc["categories"]]}
    a, b = new_in(ref, ref_old.codes, codes.values()), new_in(other, other_old.codes, codes)
    new_a = [c for c in a["categories"] if c["id"] not in ref_old.cats and
             c["id"] not in cats.values()]
    new_b = [c for c in b["categories"] if c["id"] not in other_old.cats and c["id"] not in cats]
    out = Match({**cats, **_by_name(new_a, new_b)})
    out.codes = {**_codes(a, b, out.cats, by_number=False), **codes}
    _most_codes({"categories": new_a}, {"categories": new_b}, out)
    _subs(ref, other, out)
    return out


def _by_name(ref: list[dict], other: list[dict]) -> dict[str, str]:
    """Those with one name, if only one on each side has it."""
    names, others = Counter(norm(c.get("name")) for c in ref), \
        Counter(norm(c.get("name")) for c in other)
    at = {norm(c.get("name")): c["id"] for c in ref}
    return {c["id"]: at[n] for c in other
            if (n := norm(c.get("name"))) and names[n] == others[n] == 1}


def _same_id(ref: dict, other: dict, cats: dict) -> dict[str, str]:
    free = {c["id"] for c in ref["categories"]} - set(cats.values())
    return {c["id"]: c["id"] for c in other["categories"]
            if c["id"] in free and c["id"] not in cats}


def _listed(doc: dict) -> list[tuple[str, int, dict]]:
    return [(cat["id"], n, c) for cat in doc["categories"]
            for n, c in enumerate(cat.get("codes", []))]


def _codes(ref: dict, other: dict, near: dict[str, str],
           by_number: bool = True) -> dict[str, str]:
    """near: other's category -> the reference's it probably is."""
    here, there = _listed(ref), _listed(other)
    count = Counter(norm(c.get("name")) for _, _, c in here)
    counts = Counter(norm(c.get("name")) for _, _, c in there)

    def number(cid: str, code: str) -> str:
        """The code as it would be if its category had kept its letter."""
        return near.get(cid, cid) + code[len(cid):] if code.startswith(cid) else code

    # Most are as they were. Settling those first leaves few to compare one by one.
    at = {(rid, r["code"], norm(r.get("name"))): r["code"] for rid, _, r in here}
    out = {c["code"]: was for cid, _, c in there if norm(c.get("name")) and
           (was := at.get((near.get(cid), number(cid, c["code"]), norm(c.get("name")))))}
    used = set(out.values())
    pairs = []
    for i, (cid, n, c) in enumerate(there):
        for j, (rid, k, r) in enumerate(here):
            if c["code"] in out or r["code"] in used:
                continue
            same_cat, same_number = near.get(cid) == rid, number(cid, c["code"]) == r["code"]
            score = alike(r, c)
            if score < ALIKE:
                continue
            once = count[norm(r.get("name"))] == counts[norm(c.get("name"))] == 1
            if same_cat or once:           # "Other" in two categories isn't one code moved
                pairs.append((score * 10 + 2 * same_number + same_cat - abs(n - k) / 1000,
                              -i, -j, c["code"], r["code"]))
    for *_, code, was in sorted(pairs, reverse=True):
        if code not in out and was not in used:
            out[code] = was
            used.add(was)
    for cid, _, c in there if by_number else ():       # nothing better: the same number is the same code
        was = number(cid, c["code"])
        if c["code"] not in out and was not in used and any(r["code"] == was for *_, r in here):
            out[c["code"]] = was
            used.add(was)
    return out


def _most_codes(ref: dict, other: dict, m: Match) -> None:
    """Categories with another name: the one most of its codes come from."""
    home = {c["code"]: rid for rid, _, c in _listed(ref)}
    votes = Counter((cid, home[m.codes[c["code"]]]) for cid, _, c in _listed(other)
                    if c["code"] in m.codes)
    used = set(m.cats.values())
    for (cid, rid), _ in sorted(votes.items(), key=lambda v: (-v[1], v[0][0] != v[0][1], v[0])):
        if cid not in m.cats and rid not in used:
            m.cats[cid] = rid
            used.add(rid)


def _subs(ref: dict, other: dict, m: Match) -> None:
    ref_cats = {c["id"]: c for c in ref["categories"]}
    for cat in other["categories"]:
        rid = m.cats.get(cat["id"])
        if rid is None:
            continue
        was, now = ref_cats[rid].get("subcategories") or [], cat.get("subcategories") or []
        ids = {s["id"] for s in was}
        found = {s["id"]: s["id"] for s in now if s["id"] in ids}
        left = [s for s in was if s["id"] not in found]
        found.update(_by_name(left, [s for s in now if s["id"] not in found]))
        m.subs.update({(cat["id"], s): (rid, r) for s, r in found.items()})
