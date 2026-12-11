"""Rubric files on disk: reading either format, writing Painter's."""
from __future__ import annotations

import json
from pathlib import Path

from painter.errors import RubricFileError
from painter.rubric.load import RubricCheck, load_rubric, rubric_to_data
from painter.rubric.model import Rubric
from painter.storage.atomic import atomic_write


def read_rubric_file(path: Path) -> RubricCheck:
    """The rubric in a file, checked. RubricFileError if the file can't be
    read or isn't a rubric at all; problems inside one are in .errors."""
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise RubricFileError(f"{path}: no such file") from None
    except (OSError, UnicodeDecodeError) as exc:
        raise RubricFileError(f"{path}: can't be read ({exc})") from None
    check = load_rubric(text)
    if check.rubric is None:
        raise RubricFileError(f"{path}: {check.errors[0]}")
    return check


def write_rubric_file(path: Path, rubric: Rubric) -> Path:
    """Write a rubric in Painter's format, atomically, and check it reads back."""
    path = Path(path)
    data = rubric_to_data(rubric)
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    with atomic_write(path, "w", durable=True, encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    if json.loads(path.read_text(encoding="utf-8")) != data:
        raise RubricFileError(f"{path}: what was written doesn't read back the same")
    return path
