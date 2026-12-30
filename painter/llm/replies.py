"""Finding files in what a model wrote: fenced blocks, or JSON on its own. No I/O.

Where each one is in the text is kept, so it can be shown on a card instead, and
left out of a later message once there is a newer version.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import re

FENCE = re.compile(r"^[ \t]*(`{3,}|~{3,})[ \t]*([^\n`]*)$")
FILE_NAME = re.compile(r"[A-Za-z0-9][\w-]*(?:\.[\w-]+)*\.[A-Za-z][A-Za-z0-9]{0,4}")
HEADS_A_FILE = re.compile(r"^\s*(?:#+ .*|\*\*.*\*\*:?|`[^`]*`:?|.{0,80}:)\s*$")
SUFFIX = {"json": ".json", "csv": ".csv", "markdown": ".md", "md": ".md", "python": ".py",
          "py": ".py", "html": ".html", "xml": ".xml", "yaml": ".yaml", "yml": ".yaml"}
LONG = 12                              # lines: a block this long is worth a card


@dataclass(frozen=True)
class Found:
    """A file in a text. start, end: where it is, fences included."""
    text: str
    start: int
    end: int
    name: str = ""
    kind: str = ""                     # what the fence says it is: "json"...
    closed: bool = True                # False: the text ended before it did

    @property
    def is_json(self) -> bool:
        return self.kind.startswith("json") or self.text.lstrip()[:1] == "{"

    @property
    def worth_a_card(self) -> bool:
        return bool(self.name) or self.text.count("\n") + 1 >= LONG

    @property
    def file_name(self) -> str:
        return self.name or "file" + SUFFIX.get(self.kind, ".json" if self.is_json else ".txt")


def _name(info: str, before: str) -> str:
    """The name the fence or the line above it gives the file. Never a folder."""
    hit = FILE_NAME.search(info.replace("\\", "/").rpartition("/")[2])
    if not hit and HEADS_A_FILE.match(before) and "://" not in before:
        hit = FILE_NAME.search(before.replace("\\", "/").rpartition("/")[2])
    return hit.group()[:80] if hit else ""


def find_files(text: str) -> list[Found]:
    """The files in a reply, in order."""
    out: list[Found] = []
    at, before, opened = 0, "", None
    for line in text.splitlines(keepends=True):
        bare = line.rstrip("\r\n")
        fence = FENCE.match(bare)
        if opened is None:
            if fence:
                opened = (fence.group(1), fence.group(2).strip(), at, at + len(line), before)
            elif bare.strip():
                before = bare
        elif fence and not fence.group(2).strip() and fence.group(1).startswith(opened[0]):
            out.append(_block(text, opened, at, at + len(line), True))
            opened, before = None, ""
        at += len(line)
    if opened is not None:
        out.append(_block(text, opened, len(text), len(text), False))
    return out or _bare_json(text)


def _block(text: str, opened, stop: int, end: int, closed: bool) -> Found:
    _, info, start, first, before = opened
    kind = re.split(r"[\s:{]", info, maxsplit=1)[0].lower()
    kind = kind if kind.isalnum() else ""
    return Found(text[first:stop].rstrip("\r\n"), start, end, _name(info, before), kind, closed)


def _bare_json(text: str) -> list[Found]:
    """JSON objects written without a fence."""
    out, at = [], 0
    read = json.JSONDecoder()
    for start in (x.start(1) for x in re.finditer(r"^[ \t]*(\{)", text, re.MULTILINE)):
        if start < at:
            continue
        try:
            value, at = read.raw_decode(text, start)
        except (ValueError, RecursionError):
            continue
        if value:
            out.append(Found(text[start:at], start, at, kind="json"))
    return out


def joined(first: str, rest: str) -> tuple[str, int]:
    """(two halves of an answer as one text, how much of the second was dropped).
    A model asked to go on inside a block often opens the block again."""
    found = find_files(first)
    if found and not found[-1].closed:
        again = re.match(r"\s*(`{3,}|~{3,})[^\n]*\n", rest)
        if again:
            return first + rest[again.end():], again.end()
    return first + rest, 0
