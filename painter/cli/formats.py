"""`painter format`: the documents of Painter's file formats, offline."""
from __future__ import annotations

from painter.cli import exit_codes
from painter.formats import FORMATS


def show_format(args, parser) -> int:
    """The document of one format, or a list of them."""
    if args.name:
        print(FORMATS[args.name].text, end="")
        return exit_codes.OK
    for f in FORMATS.values():
        version = f.version or "no version line"
        print(f"{f.name:<12} {f.what} ({version})"
              + ("; holds student information" if f.student_info else ""))
    print("\n`painter format NAME` prints one, in Markdown.")
    return exit_codes.OK
