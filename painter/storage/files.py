"""Saving attachments and unpacking archives safely."""
from __future__ import annotations

import bz2
import gzip
import lzma
from dataclasses import dataclass, field
import os
from pathlib import Path
import shutil
import tarfile
import zipfile

from painter.canvas.client import Canvas, FetchResult
from painter.storage.atomic import atomic_write  # noqa: F401  (re-exported)


ARCHIVE_SUFFIXES = {".zip", ".tar", ".gz", ".tgz", ".bz2", ".xz"}


# Single-file compression (not a tar inside): suffix -> opener.
_COMPRESSED = {".gz": gzip.open, ".bz2": bz2.open, ".xz": lzma.open}


@dataclass
class ExtractResult:
    """Truthy when the archive was unpacked; notes are lines for the user."""
    ok: bool
    notes: list[str] = field(default_factory=list)

    def __bool__(self) -> bool:
        return self.ok


# ---- the internet mark ---------------------------------------------------------------
# Windows keeps where a file came from in an alternate data stream. Office opens a
# marked file in Protected View with macros blocked; Explorer warns before running
# one. Every file Painter downloads or unpacks gets it. Elsewhere this does nothing.
IS_WINDOWS = os.name == "nt"
ZONE_INTERNET = 3


def zone_text(host_url: str = "") -> str:
    lines = ["[ZoneTransfer]", f"ZoneId={ZONE_INTERNET}"]
    if host_url:
        lines.append(f"HostUrl={host_url.rstrip('/')}/")
    return "\r\n".join(lines) + "\r\n"


def mark_from_internet(path: Path, host_url: str = "") -> str | None:
    """Give `path` the internet mark. Returns a line for the user if it failed,
    else None. Never raises: a missing mark must not stop a download."""
    if not IS_WINDOWS:
        return None
    try:
        with open(f"{path}:Zone.Identifier", "w", encoding="ascii", newline="") as out:
            out.write(zone_text(host_url))
        return None
    except OSError as exc:
        return f"      ! could not mark {Path(path).name} as downloaded: {exc}"


def mark_tree(root: Path, host_url: str = "") -> tuple[int, list[str]]:
    """Mark every file under root (or root itself, if a file). (marked, problems)."""
    files = [root] if root.is_file() else [p for p in root.rglob("*") if p.is_file()]
    marked, problems = 0, []
    for f in files:
        note = mark_from_internet(f, host_url)
        if note:
            problems.append(note)
        else:
            marked += IS_WINDOWS
    return marked, problems


def download(canvas: Canvas, url: str, dest: Path,
             expected_size: int | None = None) -> FetchResult:
    """Download a submission attachment. Returns True if newly downloaded.

    Canvas attachment URLs are pre-signed and redirect to blob storage, so
    the Bearer header is NOT sent (some backends reject it). Retries,
    throttling backoff and the .part-then-rename handling come from
    Canvas.fetch_file.
    """
    return canvas.fetch_file(url, dest, expected_size, auth=False)


def extract(archive: Path, dest: Path) -> ExtractResult:
    """Extract a zip/tar into dest, refusing any member that escapes dest.

    A .gz/.bz2/.xz that is not a tar is decompressed to one file in dest.
    Members are streamed to disk, never read whole into memory (review
    finding 11).
    """
    dest.mkdir(parents=True, exist_ok=True)
    dest_res = dest.resolve()
    notes: list[str] = []

    def is_inside(target: Path) -> bool:
        try:
            target.resolve().relative_to(dest_res)
            return True
        except ValueError:
            return False

    try:
        if zipfile.is_zipfile(archive):
            with zipfile.ZipFile(archive) as zf:
                for member in zf.infolist():
                    name = member.filename
                    if name.startswith("__MACOSX/") or name.endswith("/"):
                        continue
                    target = dest / name
                    if not is_inside(target):
                        notes.append(f"      ! skipped unsafe path in archive: {name}")
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(member) as src, open(target, "wb") as out:
                        shutil.copyfileobj(src, out, 1 << 20)
            return ExtractResult(True, notes)

        if tarfile.is_tarfile(archive):
            with tarfile.open(archive) as tf:
                for member in tf.getmembers():
                    if not member.isreg():
                        continue
                    target = dest / member.name
                    if not is_inside(target):
                        notes.append(f"      ! skipped unsafe path in archive: {member.name}")
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with tf.extractfile(member) as src, open(target, "wb") as out:
                        shutil.copyfileobj(src, out, 1 << 20)
            return ExtractResult(True, notes)

        opener = _COMPRESSED.get(archive.suffix.lower())
        if opener is not None:
            target = dest / (archive.stem or "file")
            with opener(archive, "rb") as src, atomic_write(target, "wb") as out:
                shutil.copyfileobj(src, out, 1 << 20)
            return ExtractResult(True, notes)
        notes.append(f"      ! {archive.name} is not a readable archive; left as is")
    except Exception as exc:
        notes.append(f"      ! could not extract {archive.name}: {exc}")
    return ExtractResult(False, notes)
