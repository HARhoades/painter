"""A rubric as text, a line for each category, subcategory, code and rule. No I/O."""
from __future__ import annotations

from painter.rubric.load import rubric_hash
from painter.rubric.model import Rubric, deduction_text, fmt, fmt_grade


def outline(r: Rubric) -> list[str]:
    lines = [f"{r.title or '(no title)'}  [{r.id}]  version {rubric_hash(r)[:7]}",
             f"  {fmt_grade(r.total_points_c or 0)} points; categories add up to "
             f"{fmt_grade(r.max_c)}"]
    if r.derived_from:
        lines.append(f"  copied from {r.derived_from.title or r.derived_from.id}"
                     + (f" on {r.derived_from.copied_on}" if r.derived_from.copied_on else ""))
    for cat in r.categories:
        worth = "off the top" if cat.off_the_top else f"worth {fmt(cat.cap_c or 0)}"
        lines.append(f"{cat.id}  {cat.name}  ({worth})")
        for sub in cat.subcategories:
            cap = "shares the category's cap" if sub.cap_c is None else f"cap {fmt(sub.cap_c)}"
            lines.append(f"   {sub.name} ({cap})")
            lines += [_code_line(c, "     ") for c in cat.codes if c.sub == sub.id]
        lines += [_code_line(c, "   ") for c in cat.codes if not c.sub]
        lines += [f"   one of: {', '.join(g)}" for g in cat.exclusive]
        lines += [f"   at most {lim.max} of {', '.join(lim.codes)} together"
                  + (f": {lim.note}" if lim.note else "") for lim in cat.limits]
        if cat.retired:
            lines.append(f"   retired: {', '.join(cat.retired)}")
    if r.tests:
        lines.append(f"{len(r.tests)} saved test case(s)")
    return lines


def _code_line(c, indent: str) -> str:
    extra = [f"covers {', '.join(c.covers)}" if c.covers else "",
             "zeroes the category" if c.zeroes_category else "",
             "flags for review" if c.review_flag else "",
             f"formerly {', '.join(c.aliases)}" if c.aliases else ""]
    extra = [x for x in extra if x]
    return (f"{indent}{c.code:<5} {c.name}  {deduction_text(c.deduction)}"
            + (f"  ({'; '.join(extra)})" if extra else ""))
