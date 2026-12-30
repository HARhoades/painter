"""`painter rubric check | new | show | try`: rubric files, offline."""
from __future__ import annotations

from pathlib import Path
import sys

from painter.cli import exit_codes
from painter.errors import RubricFileError
from painter.rubric.lint import lint
from painter.rubric.outline import outline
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
