"""A draft's link to each course it was pushed to (plan section 3.1).

<draft>/.canvas/<host>__<course_id>.json:
  assignment_id            the quiz in Canvas (None until the first push)
  assignment_group_id      the gradebook group it was put in
  quiz: {pushed, remote}   the quiz's settings as sent, and as Canvas had them after
  items: {card id: {canvas_id, pushed, remote}}
  (quiz and items also: unverified, what was sent and not read back yet)
  order: [canvas ids]      the questions' order after the last push
  creating: {card id: payload}   questions being added when a push was interrupted
  creating_quiz: true      the quiz itself was being made when a push was interrupted
  republish: true          a push of a published quiz began and hasn't ended
  media: {media/<file>: {sha256, url, file_id}}        images in text (course files)
  hotspot_media: {media/<file>: {sha256, url}}        hot spot images (quiz API)
  pushed_at

Written after every step that changes Canvas, so a push stopped halfway
leaves a record that matches what exists.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

from painter.errors import QuizFileError
from painter.storage.atomic import atomic_write
from painter.storage.quizlib import quiz_file

SCHEMA = "painter.quiz-binding/1"
FOLDER = ".canvas"


def host_of(base_url: str) -> str:
    return base_url.split("//", 1)[-1].split("/", 1)[0].lower()


def binding_file(draft: Path, base_url: str, course_id: int) -> Path:
    return quiz_file(Path(draft)).parent / FOLDER / f"{host_of(base_url)}__{course_id}.json"


def new_binding(base_url: str, course_id: int) -> dict:
    return {"schema": SCHEMA, "host": host_of(base_url), "course_id": course_id,
            "assignment_id": None, "assignment_group_id": None, "quiz": None,
            "items": {}, "media": {}, "hotspot_media": {}, "pushed_at": None}


def load_binding(draft: Path, base_url: str, course_id: int) -> dict:
    f = binding_file(draft, base_url, course_id)
    if not f.exists():
        return new_binding(base_url, course_id)
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise QuizFileError(f"{f}: can't be read ({exc}). Painter keeps what it knows "
                            "about this course's copy of the quiz there.")
    if data.get("schema") != SCHEMA:
        raise QuizFileError(f"{f}: not a Painter course record ({data.get('schema')!r})")
    return {**new_binding(base_url, course_id), **data}


def save_binding(draft: Path, binding: dict, base_url: str, pushed: bool = True) -> Path:
    """pushed=False: the record is brought in line, but nothing was sent now."""
    f = binding_file(draft, base_url, binding["course_id"])
    if pushed:
        binding["pushed_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    text = json.dumps(binding, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    with atomic_write(f, "w", durable=True, encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return f


def unfinished(draft: Path) -> list[tuple[str, int]]:
    """(host, course id) of each course where a push of this draft was interrupted:
    something sent wasn't read back, or the quiz may have been left unpublished."""
    out = []
    folder = quiz_file(Path(draft)).parent / FOLDER
    for f in sorted(folder.glob("*.json")) if folder.is_dir() else []:
        try:
            b = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(b, dict) or b.get("schema") != SCHEMA:
            continue
        snaps = [b.get("quiz") or {}, *(b.get("items") or {}).values()]
        if b.get("creating") or b.get("creating_quiz") or b.get("republish") or \
                any(s.get("unverified") for s in snaps):
            out.append((b.get("host") or "", b.get("course_id")))
    return out


def media_hashes(draft: Path, paths) -> dict:
    """sha256 of each media/ file that exists (a missing one is left out)."""
    folder = quiz_file(Path(draft)).parent
    out = {}
    for p in paths:
        f = folder / p
        if f.is_file():
            out[p] = hashlib.sha256(f.read_bytes()).hexdigest()
    return out


def read_media(draft: Path, path: str) -> bytes:
    return (quiz_file(Path(draft)).parent / path).read_bytes()
