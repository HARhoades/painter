"""`painter rubric check | new | show | try`: rubric files, offline."""
from __future__ import annotations

from pathlib import Path
import sys

from painter.cli import exit_codes
from painter.errors import RubricFileError
from painter.rubric.lint import lint
from painter.rubric.load import rubric_hash
from painter.rubric.model import Rubric, deduction_text, fmt, fmt_grade
from painter.services.rubric_authoring import NewRubric, new_rubric
from painter.services.rubric_tryit import try_codes
from painter.storage.rubricfile import read_rubric_file


def rubric_check(args, parser) -> int:
    """0: every rubric can be graded with; 1: one has problems; 2: one can't be read."""
    worst = exit_codes.OK
    for name in args.paths:
        try:
            check = read_rubric_file(Path(name))
        except RubricFileError as exc:
            print(exc, file=sys.stderr)
            worst = exit_codes.BAD_INPUT
            continue
        r = check.rubric
        codes = sum(len(c.codes) for c in r.categories)
        title = r.title or r.id or "(no title)"
        print(f"{name}: {title}, {codes} codes in {len(r.categories)} categories, "
              f"{r.max_c / 100:g} points")
        for e in check.errors:
            print(f"  x {e}")
        for w in check.warnings:
            print(f"  i {w}")
        if not check.errors and not check.warnings:
            print("  ready to grade with")
        if check.errors and worst == exit_codes.OK:
            worst = exit_codes.PROBLEMS
    return worst


def rubric_new(args, parser) -> int:
    path = new_rubric(NewRubric(Path(args.folder), args.title, args.id or "",
                                args.points, args.start))
    print(f"Made {path}")
    return exit_codes.OK


def rubric_show(args, parser) -> int:
    """The rubric at a glance; exit 1 if it can't be graded with yet."""
    check = _read(args.path)
    if check is None:
        return exit_codes.BAD_INPUT
    for line in outline(check.rubric):
        print(line)
    notes = lint(check.rubric)
    print(f"{len(check.errors)} problem(s) that stop grading, "
          f"{len(check.warnings) + len(notes)} worth a look"
          + (" (painter rubric check lists them)" if check.errors or check.warnings else ""))
    return exit_codes.PROBLEMS if check.errors else exit_codes.OK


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


def rubric_try(args, parser) -> int:
    """Score and comment for these codes, as grading would give them; exit 1 if a
    code isn't one or the result has a problem."""
    check = _read(args.path)
    if check is None:
        return exit_codes.BAD_INPUT
    out = try_codes(check.rubric, args.codes)
    for text in out.messages:
        print(f"  i {text}")
    for token in out.unknown:
        print(f"  x {token} isn't a code in this rubric", file=sys.stderr)
    for e in out.result.errors:
        print(f"  x {e}", file=sys.stderr)
    print(out.comment)
    bad = out.unknown or out.result.errors or check.errors
    return exit_codes.PROBLEMS if bad else exit_codes.OK


def _read(name: str):
    try:
        return read_rubric_file(Path(name))
    except RubricFileError as exc:
        print(exc, file=sys.stderr)
        return None
