"""`painter quiz new | validate | show`: drafts in the quiz library, offline."""
from __future__ import annotations

from pathlib import Path
import sys

from painter.cli import exit_codes
from painter.qti.builder import strip_html
from painter.quiz import types
from painter.quiz.document import points_possible, set_in_canvas_on
from painter.quiz.items import read_only
from painter.quiz.validate import card_label
from painter.services.quiz_authoring import check_drafts, create_draft


def quiz_new(args, parser) -> int:
    if not args.title and not args.from_export:
        parser.error("give a TITLE, or --from-export FILE")
    folder = create_draft(Path(args.library), args.title,
                          Path(args.from_export) if args.from_export else None)
    print(f"Made {folder / 'quiz.json'}")
    return exit_codes.OK


def quiz_validate(args, parser) -> int:
    """0: nothing blocks a push; 1: something does; 2: a file can't be read."""
    worst = exit_codes.OK
    for c in check_drafts(args.paths):
        if c.error:
            print(c.error, file=sys.stderr)
            worst = exit_codes.BAD_INPUT
            continue
        labels = {i.get("id"): card_label(n, i) for n, i in enumerate(c.doc["items"], 1)}
        print(f"{c.path}: {len(c.blocking)} to fix, "
              f"{len(c.problems) - len(c.blocking)} to note")
        for p in c.problems:
            mark = "  x " if p.blocking else "  i "
            print(mark + p.text(labels.get(p.item, "quiz" if p.item is None else "")))
        if c.blocking and worst == exit_codes.OK:
            worst = exit_codes.PROBLEMS
    return worst


def _preview(html: str, width: int = 60) -> str:
    text = " ".join(strip_html(html or "").split())
    return text if len(text) <= width else text[:width - 1] + "…"


def outline(doc: dict) -> list[str]:
    """The draft at a glance: settings, then one line per card."""
    s = doc.get("settings") or {}
    allowed = (s.get("attempts") or {}).get("allowed", 1)
    lines = [f"{doc.get('title')}  ({points_possible(doc):g} points, "
             f"{len(doc['items'])} question(s))",
             f"  time limit: {s.get('time_limit_minutes') or 'none'}"
             f"{' min' if s.get('time_limit_minutes') else ''}; attempts: "
             f"{'unlimited' if allowed is None else allowed}; shuffle questions: "
             f"{'yes' if s.get('shuffle_questions') else 'no'}"]
    by_hand = set_in_canvas_on(s)
    if by_hand:
        lines.append(f"  set in Canvas by hand: {'; '.join(by_hand)}")
    for n, item in enumerate(doc["items"], start=1):
        mod = None if read_only(item) else types.get(item.get("type") or "")
        kind = mod.LABEL if mod else f"{item.get('type')} (kept as is)"
        pts = item.get("points")
        lines.append(f"  {card_label(n, item):<14} {kind:<24} "
                     f"{'' if pts is None else f'{pts:g} pt'}  "
                     f"{'' if read_only(item) else _preview(item.get('stem_html'))}".rstrip())
    return lines


def quiz_show(args, parser) -> int:
    (c,) = check_drafts([args.path])
    if c.error:
        print(c.error, file=sys.stderr)
        return exit_codes.BAD_INPUT
    for line in outline(c.doc):
        print(line)
    if c.blocking:
        print(f"\n{len(c.blocking)} problem(s) to fix before a push; "
              "see `painter quiz validate`.")
    return exit_codes.OK
