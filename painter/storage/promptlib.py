"""Saved prompts: one text file each, in the folder set in Settings › Models › Prompts.

    ---
    format: painter.prompt/1
    name: Draft a rubric
    category: rubric                   left out: a general message
    attach: instructions               inputs to ask for each time
    ---
    The message, with {course}, {assignment} and {points} to fill in.

They hold no student data and no keys, so the folder can be shared. A file without
those lines at the top isn't a prompt and isn't listed; one that can't be read says why.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
import re

from painter.domain.naming import slug
from painter.errors import InvalidInput, LibraryUnavailable
from painter.storage.atomic import atomic_write

FORMAT = "painter.prompt/1"
LARGEST = 200_000                      # bytes; a longer file isn't somebody's prompt
LONGEST_NAME = 80


class PromptExists(InvalidInput):
    """Another prompt in the folder has this name."""


@dataclass(frozen=True)
class Prompt:
    name: str
    text: str = ""
    category: str = ""
    attach: tuple[str, ...] = ()
    path: Path | None = None           # None: it comes with Painter
    problem: str = ""                  # why it can't be used, if it can't
    extra: dict = field(default_factory=dict, compare=False)


def parse(raw: str) -> Prompt | None:
    """A prompt from a file's text; None if it isn't one. InvalidInput: one this
    Painter can't use."""
    lines = raw.lstrip("\ufeff").splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    end = next((i for i, line in enumerate(lines[1:], 1) if line.strip() == "---"), None)
    pairs = [line.partition(":") for line in lines[1:end]] if end else []
    head = {k.strip().lower(): v.strip() for k, colon, v in pairs if colon}
    fmt = head.pop("format", "")
    if not fmt.startswith("painter.prompt/"):
        return None
    if fmt != FORMAT:
        raise InvalidInput("It was saved by a newer Painter.")
    text = "\n".join(lines[end + 1:]).strip()
    if not text:
        raise InvalidInput("It has no message in it.")
    attach = tuple(a.strip() for a in head.pop("attach", "").split(",") if a.strip())
    return Prompt(head.pop("name", ""), text, head.pop("category", ""), attach, extra=head)


def as_file(p: Prompt) -> str:
    head = {"format": FORMAT, "name": p.name, "category": p.category,
            "attach": ", ".join(p.attach), **p.extra}
    lines = [f"{k}: {v}" for k, v in head.items() if v]
    return "\n".join(["---", *lines, "---", p.text.strip(), ""])


def _with(p: Prompt, path: Path | None, name: str = "") -> Prompt:
    return Prompt(p.name or name, p.text, p.category, p.attach, path, p.problem, p.extra)


def shipped() -> list[Prompt]:
    """The ones that come with Painter."""
    found = (parse(f.read_text(encoding="utf-8")) for f in
             resources.files("painter.prompts").iterdir() if f.name.endswith(".md"))
    return sorted((p for p in found if p), key=lambda p: p.name.casefold())


def saved(folder) -> list[Prompt]:
    """The folder's prompts by name. LibraryUnavailable if the folder isn't there."""
    if not folder:
        return []
    if not Path(folder).is_dir():
        raise LibraryUnavailable(f"The prompt folder {folder} isn't there.")
    out = []
    for path in sorted(Path(folder).glob("*.md")):
        try:
            if path.stat().st_size > LARGEST:
                continue
            p = parse(path.read_text(encoding="utf-8"))
            if p is not None:
                out.append(_with(p, path, path.stem))
        except InvalidInput as exc:
            out.append(Prompt(path.stem, path=path, problem=str(exc)))
        except (OSError, UnicodeDecodeError):
            out.append(Prompt(path.stem, path=path, problem="It can't be read."))
    return sorted(out, key=lambda p: p.name.casefold())


def every(folder) -> list[Prompt]:
    """The user's, then Painter's own that none of theirs is named after."""
    mine = saved(folder)
    names = {p.name.casefold() for p in mine if not p.problem}
    return mine + [p for p in shipped() if p.name.casefold() not in names]


def save(folder, p: Prompt, replace: bool = False) -> Path:
    """Write it as a file named after it. PromptExists if the folder has one of that
    name, unless replace."""
    name = " ".join(p.name.split())[:LONGEST_NAME]
    if not name:
        raise InvalidInput("A prompt needs a name.")
    if not p.text.strip():
        raise InvalidInput("A prompt needs a message.")
    folder = Path(folder)
    same = next((q for q in saved(folder) if q.name.casefold() == name.casefold()), None)
    if same is not None and not replace:
        raise PromptExists(f"There is a prompt called “{same.name}” already.")
    if same is not None:
        path = same.path
    else:
        stem = re.sub(r"^[._-]+", "", slug(name)) or "prompt"
        path, n = folder / f"{stem}.md", 2
        while path.exists():
            path, n = folder / f"{stem}-{n}.md", n + 1
    extra = same.extra if same is not None else p.extra
    with atomic_write(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(as_file(Prompt(name, p.text, p.category, p.attach, extra=extra)))
    return path
