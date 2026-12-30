"""Notes of grade posts under way, in the per-user app data folder: one small
file per post, removed when Canvas has confirmed every grade. One left behind
means Painter stopped, or lost Canvas, before it knew. Reading and writing only."""
from __future__ import annotations

import json
from pathlib import Path
import uuid

from painter.storage.atomic import atomic_write


def write(folder: Path, data: dict) -> Path | None:
    """None if it can't be written: a note never stops a post."""
    path = Path(folder) / f"post-{uuid.uuid4().hex[:12]}.json"
    try:
        with atomic_write(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=1)
    except OSError:
        return None
    return path


def read_all(folder: Path) -> list[tuple[Path, dict]]:
    out = []
    for path in sorted(Path(folder).glob("post-*.json")) if Path(folder).is_dir() else []:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            out.append((path, data))
    return out


def remove(path: Path | None) -> None:
    if path is not None:
        try:
            Path(path).unlink(missing_ok=True)
        except OSError:
            pass
