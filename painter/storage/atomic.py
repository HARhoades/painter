"""Write a file so that it is either complete or not there at all."""
from __future__ import annotations

from contextlib import contextmanager
import os
from pathlib import Path

PART_SUFFIX = ".part"           # a file still being written (also by downloads)


@contextmanager
def atomic_write(path: Path, mode: str = "w", durable: bool = False, **open_kwargs):
    """Open <path>.part for writing; rename it to path only if the block ends
    without an exception, otherwise delete it. An interrupted run never leaves
    a truncated file under the real name. Parent folders are created.

        with atomic_write(dest, "w", newline="", encoding="utf-8-sig") as fh:
            ...

    If the file can't be finished or renamed (it's open in Excel, OneDrive is
    syncing it, the disk is full), the error is raised, the old file is as it
    was, and the .part file is removed.

    durable=True also flushes the file to the disk before the rename, so when
    the block ends the new content is really written out (grade file edits).
    """
    if "w" not in mode:
        raise ValueError("atomic_write is for writing; mode must contain 'w'")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + PART_SUFFIX)
    fh = open(tmp, mode, **open_kwargs)
    try:
        yield fh
        if durable:
            fh.flush()
            os.fsync(fh.fileno())
        fh.close()
        tmp.replace(path)
    except BaseException:
        _drop(fh, tmp)
        raise


def _drop(fh, tmp: Path) -> None:
    """Close and remove an unfinished file, without hiding the error it's for."""
    for step in (fh.close, lambda: tmp.unlink(missing_ok=True)):
        try:
            step()
        except OSError:
            pass
