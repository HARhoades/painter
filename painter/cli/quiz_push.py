"""`painter quiz diff | push`: a draft against a course in Canvas."""
from __future__ import annotations

from pathlib import Path
import sys

from painter.cli import exit_codes
from painter.cli.commands import CONSOLE, connect
from painter.quiz.sync import CONFLICT
from painter.services.quiz_sync import PushRequest, execute_push, plan_lines, plan_push


def _request(args) -> PushRequest:
    return PushRequest(Path(args.path), args.course,
                       overwrite_canvas_changes=getattr(args, "overwrite_canvas_changes", False),
                       recreate_deleted=getattr(args, "recreate_deleted", False),
                       delete_with_attempts=getattr(args, "delete_with_attempts", False))


def _show(plan) -> None:
    for line in plan_lines(plan):
        print(line)
    if plan.errors:
        print("\nTo fix before it can be pushed:", file=sys.stderr)
        for e in plan.errors:
            print(f"  x {e}", file=sys.stderr)


def quiz_diff(args, parser) -> int:
    """0: Canvas matches the draft; 1: they differ; 2: a conflict or a problem to fix."""
    canvas = connect(args, parser)
    with CONSOLE.stoppable():
        plan = plan_push(canvas, _request(args), CONSOLE)
    _show(plan)
    if plan.errors or any(d.state == CONFLICT for d in plan.diff.items):
        return exit_codes.BAD_INPUT
    if plan.diff.same and not plan.total:
        print("Canvas matches the draft.")
        return exit_codes.OK
    return exit_codes.PROBLEMS


def quiz_push(args, parser) -> int:
    canvas = connect(args, parser)
    with CONSOLE.stoppable():
        plan = plan_push(canvas, _request(args), CONSOLE)
    _show(plan)
    if plan.errors:
        return exit_codes.BAD_INPUT
    if not plan.total:
        print("\nNothing to push: Canvas already has this draft.")
        return exit_codes.OK
    if args.dry_run:
        print(f"\nDry run: {plan.total} change(s) planned, nothing sent.")
        return exit_codes.OK
    if not args.yes:
        if not sys.stdin.isatty():
            print("\nNot pushing without confirmation; rerun with --yes.", file=sys.stderr)
            return exit_codes.BAD_INPUT
        answer = input(f"\nMake {plan.total} change(s) in Canvas? [y/N] ")
        if answer.strip().casefold() not in ("y", "yes"):
            print("Cancelled; nothing sent.")
            return exit_codes.OK
    result = execute_push(canvas, plan, CONSOLE)       # not stoppable midway
    for n in result.notes:
        print(f"note: {n}")
    for u in result.unverified:
        print(f"not verified: {u}", file=sys.stderr)
    print(f"\nPushed to assignment {result.assignment_id}: {len(result.done)} done, "
          f"{len(result.failed)} failed, {len(result.unverified)} not verified.")
    return exit_codes.OK if result.ok else exit_codes.PROBLEMS
