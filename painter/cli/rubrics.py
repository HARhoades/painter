"""`painter rubric check`: rubric files, offline."""
from __future__ import annotations

from pathlib import Path
import sys

from painter.cli import exit_codes
from painter.errors import RubricFileError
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
