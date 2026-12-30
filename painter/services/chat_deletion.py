"""Deleting conversations with models, once the user has said which."""
from __future__ import annotations

from dataclasses import dataclass, field

from painter.errors import PainterError
from painter.storage.chats import ChatStore


@dataclass
class Deleted:
    gone: list[str] = field(default_factory=list)            # ids
    kept: list[tuple[str, str]] = field(default_factory=list)    # (id, why)


def delete(store: ChatStore, ids, busy: str = "") -> Deleted:
    """Delete these conversations' folders. One that can't be removed doesn't stop the
    others; it stays where it is, with the reason. busy: the conversation a model is
    answering in, which has to wait."""
    out = Deleted()
    for i in ids:
        if i == busy:
            out.kept.append((i, "a model is still answering in it"))
            continue
        try:
            store.delete(i)
            out.gone.append(i)
        except (OSError, PainterError) as exc:
            out.kept.append((i, getattr(exc, "strerror", None) or str(exc)))
    return out
