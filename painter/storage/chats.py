"""Conversations with models on disk: one folder each, in the per-user app data
(not OneDrive, not the repository), because they can hold student information.

    chats/<id>/conversation.json     messages, answers, token counts, the files' names
    chats/<id>/files/<file id>.txt   a file's text, as sent
    chats/<id>/files/<file id>.bin   a picture or PDF

A conversation on the deletion list is marked so in its own file, so the list and
the conversations can't disagree. (One that can't be read has a to-delete.txt.)
"""
from __future__ import annotations

from dataclasses import dataclass, field, fields
import json
from pathlib import Path
import re
import shutil

from painter.errors import InvalidInput
from painter.llm.conversation import Answer, Attachment, Conversation, Exchange, Version
from painter.llm.model import Usage
from painter.storage.atomic import atomic_write

SCHEMA = "painter.conversation/1"
FILE, FILES = "conversation.json", "files"
_ID = re.compile(r"^[0-9a-f]{32}$")
MARK = "to-delete.txt"
_GOING = "_deleting-"                  # a folder on its way out


class ChatError(InvalidInput):
    """A conversation that can't be read."""


@dataclass(frozen=True)
class Summary:
    """One row of the list."""
    id: str
    name: str
    used: str = ""
    student_info: bool = False
    pinned: bool = False
    to_delete: str = ""
    problem: str = ""                  # why it can't be opened, if it can't
    about: str = ""
    group: dict = field(default_factory=dict)
    sent: int = 0                      # tokens, every version and try
    received: int = 0
    whose: dict = field(default_factory=dict)


# ---- to and from JSON ------------------------------------------------------------------
_FILE_KEYS = ("id", "name", "kind", "media_type", "student_info", "included", "source",
              "stamp", "role", "auto")
_ANSWER_KEYS = tuple(f.name for f in fields(Answer) if f.name != "usage")
_USAGE_KEYS = tuple(f.name for f in fields(Usage))
_ASKED_KEYS = ("id", "at", "text", "included", "category", "header", "read_as", "continues",
               "subject")
_CONV_KEYS = ("id", "title", "created", "used", "student_info", "student_why", "connection",
              "model", "pinned", "draft", "category", "newest_only", "to_delete",
              "about", "place", "group", "whose")


def _pick(obj, keys) -> dict:
    return {k: getattr(obj, k) for k in keys}


def to_data(c: Conversation) -> dict:
    def files(items):
        return [_pick(f, _FILE_KEYS) for f in items]

    def asked(items):
        return [{**_pick(x, _ASKED_KEYS), "files": files(x.files),
                 "answers": [{**_pick(a, _ANSWER_KEYS), "usage": _pick(a.usage, _USAGE_KEYS)}
                             for a in x.answers]} for x in items]
    out = {**c.extra, "schema": SCHEMA, **_pick(c, _CONV_KEYS), "waiting": files(c.waiting),
           "exchanges": asked(c.exchanges)}
    if c.versions:
        out["replaced"] = asked(c.replaced)
        out["versions"] = [{"at": v.at, "ids": v.ids} for v in c.versions]
    return out


def _made(cls, data: dict, keys, **more):
    """cls from the keys it has, each checked against its default's kind."""
    blank = {f.name: f.type for f in fields(cls)}
    kinds = {"str": str, "bool": bool, "int": int, "dict": dict}
    out = {}
    for k in keys:
        if k in data:
            want = kinds.get(str(blank[k]))
            if want and (not isinstance(data[k], want) or
                         (want is int and isinstance(data[k], bool))):
                raise ValueError(f"{k} is {type(data[k]).__name__}")
            out[k] = data[k]
    return cls(**out, **more)


def from_data(d: dict) -> Conversation:
    def files(rows):
        return [_made(Attachment, f, _FILE_KEYS) for f in rows or []]

    def asked(rows):
        return [_made(Exchange, x, _ASKED_KEYS, files=files(x.get("files")),
                      answers=[_made(Answer, a, _ANSWER_KEYS,
                                     usage=_made(Usage, a.get("usage") or {}, _USAGE_KEYS))
                               for a in x.get("answers") or []]) for x in rows or []]
    known = {*_CONV_KEYS, "schema", "waiting", "exchanges", "replaced", "versions"}
    return _made(Conversation, d, _CONV_KEYS, exchanges=asked(d.get("exchanges")),
                 waiting=files(d.get("waiting")), replaced=asked(d.get("replaced")),
                 versions=[Version(str(v["at"]), [str(i) for i in v["ids"]])
                           for v in d.get("versions") or []],
                 extra={k: v for k, v in d.items() if k not in known})


def group_of(d: dict) -> dict:
    """The group in a conversation's data; {} for none, or one without a name."""
    g = d.get("group")
    return g if isinstance(g, dict) and isinstance(g.get("name"), str) and g["name"] else {}


def _tokens(d: dict) -> tuple[int, int]:
    """(sent, received) in a conversation's data. Odd values count as none."""
    got = [0, 0]
    for part in ("exchanges", "replaced"):
        rows = d.get(part)
        for x in rows if isinstance(rows, list) else []:
            answers = x.get("answers") if isinstance(x, dict) else None
            for a in answers if isinstance(answers, list) else []:
                used = a.get("usage") if isinstance(a, dict) else None
                for i, key in enumerate(("sent", "received")):
                    n = used.get(key) if isinstance(used, dict) else None
                    got[i] += n if isinstance(n, int) and not isinstance(n, bool) else 0
    return got[0], got[1]


# ---- the store ----------------------------------------------------------------------------
class ChatStore:
    def __init__(self, root: Path):
        self.root = Path(root)
        self._seen: dict[str, tuple[tuple, Summary]] = {}   # what list() read, while unchanged

    def _folder(self, chat_id: str) -> Path:
        """The conversation's own folder: a plain folder directly inside root. Nothing
        else is ever written to or removed."""
        if not _ID.match(chat_id or ""):
            raise ChatError(f"{chat_id!r} isn't a conversation.")
        folder = self.root / chat_id
        if folder.is_symlink() or (folder.exists() and
                                   folder.resolve().parent != self.root.resolve()):
            raise ChatError(f"{folder} isn't Painter's own folder.")
        return folder

    def has(self, chat_id: str) -> bool:
        return (self._folder(chat_id) / FILE).exists()

    def save(self, c: Conversation) -> None:
        """Files first, each once, then the conversation; files nothing uses any more
        are removed."""
        folder = self._folder(c.id) / FILES
        wanted = set()
        for f in c.kept_files:
            for suffix, content in ((".txt", f.text), (".bin", f.data)):
                if content:
                    path = folder / (f.id + suffix)
                    wanted.add(path.name)
                    if not path.exists():
                        raw = content.encode("utf-8") if isinstance(content, str) else content
                        with atomic_write(path, "wb") as fh:
                            fh.write(raw)
        self._write(c.id, to_data(c))
        for path in folder.iterdir() if folder.is_dir() else []:
            if path.name not in wanted:
                path.unlink(missing_ok=True)

    def _read(self, chat_id: str) -> dict:
        path = self._folder(chat_id) / FILE
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise ChatError("This conversation isn't there any more.") from None
        except (OSError, ValueError, RecursionError):
            raise ChatError("This conversation can't be read; its file is damaged.") from None
        schema = data.get("schema") if isinstance(data, dict) else None
        if schema != SCHEMA:
            newer = re.fullmatch(r"painter\.conversation/(\d+)", str(schema))
            raise ChatError("This conversation was saved by a newer Painter." if newer else
                            "This conversation can't be read; its file is damaged.")
        return data

    def load(self, chat_id: str) -> Conversation:
        """The conversation with its files' contents."""
        try:
            c = from_data(self._read(chat_id))
        except (TypeError, ValueError, AttributeError, KeyError) as exc:
            if isinstance(exc, ChatError):
                raise
            raise ChatError("This conversation can't be read; its file is damaged.") from None
        folder = self._folder(chat_id) / FILES
        for f in c.kept_files:
            try:
                text, data = folder / f"{f.id}.txt", folder / f"{f.id}.bin"
                f.text = text.read_text(encoding="utf-8") if text.exists() else ""
                f.data = data.read_bytes() if data.exists() else b""
            except (OSError, UnicodeDecodeError):
                pass
            if not f.text and not f.data:
                f.included = False             # its contents are gone: it can't be sent
        return c

    def list(self) -> list[Summary]:
        """Every conversation, pinned ones first, then the last used; ones that can't be
        read say why."""
        out = []
        for folder in self.root.iterdir() if self.root.is_dir() else []:
            if not _ID.match(folder.name) or not folder.is_dir():
                continue
            try:
                st = (folder / FILE).stat()
                stamp = (st.st_mtime_ns, st.st_size)
            except OSError:
                stamp = None
            known = self._seen.get(folder.name)
            if stamp is not None and known is not None and known[0] == stamp:
                out.append(known[1])
                continue
            try:
                d = self._read(folder.name)
                whose = d.get("whose")
                out.append(Summary(folder.name, str(d.get("title") or "New conversation"),
                                   str(d.get("used") or ""), d.get("student_info") is True,
                                   d.get("pinned") is True, str(d.get("to_delete") or ""),
                                   about=str(d.get("about") or ""), group=group_of(d),
                                   whose=whose if isinstance(whose, dict) else {},
                                   **dict(zip(("sent", "received"), _tokens(d)))))
                self._seen[folder.name] = (stamp, out[-1])
            except ChatError as exc:
                out.append(Summary(folder.name, "Can't be read", problem=str(exc),
                                   to_delete=self._noted(folder)))
        return sorted(out, key=lambda s: (s.pinned, s.used), reverse=True)

    def mark(self, chat_id: str, to_delete: str) -> None:
        """Put a conversation on the deletion list (a time), or take it off ("").
        Only that changes: the file is read and written back as it is, and one that
        can't be read isn't touched."""
        folder = self._folder(chat_id)
        try:
            data = self._read(chat_id)
        except ChatError:
            if not folder.is_dir():
                raise
            (folder / MARK).unlink(missing_ok=True)
            if to_delete:
                (folder / MARK).write_text(to_delete, encoding="utf-8")
            return
        data["to_delete"] = to_delete
        self._write(chat_id, data)

    def pin(self, chat_id: str, on: bool) -> None:
        """Pin a conversation, or unpin it. Nothing else in it changes."""
        self._write(chat_id, {**self._read(chat_id), "pinned": on})

    def put_in_group(self, chat_id: str, group: dict) -> None:
        """Put a conversation in a group, or in none ({}). Nothing else changes."""
        self._write(chat_id, {**self._read(chat_id), "group": group})

    def _write(self, chat_id: str, data: dict) -> None:
        with atomic_write(self._folder(chat_id) / FILE, "w", encoding="utf-8",
                          durable=True) as fh:
            json.dump(data, fh, ensure_ascii=False, indent=1)

    @staticmethod
    def _noted(folder: Path) -> str:
        try:
            return (folder / MARK).read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError):
            return ""

    def delete(self, chat_id: str) -> None:
        """Remove a conversation's folder for good. OSError if it can't all be removed;
        the conversation is then still there, and still listed.

        The folder is renamed first, which fails at once if a file in it is open
        (on Windows), and conversation.json goes last."""
        folder = self._folder(chat_id)
        if not folder.exists():
            return
        going = self.root / (_GOING + chat_id)
        folder.rename(going)
        try:
            if (going / FILES).exists():
                shutil.rmtree(going / FILES)
            for path in sorted(going.iterdir(), key=lambda p: p.name == FILE):
                path.unlink()
            going.rmdir()
        except OSError:
            if not folder.exists() and (going / FILE).exists():
                going.rename(folder)
            raise

    def finish_deleting(self) -> None:
        """Clear away what a delete that was cut short left behind (Painter closed or
        crashed in the middle): the user had already confirmed it."""
        for folder in self.root.glob(_GOING + "*") if self.root.is_dir() else []:
            if _ID.match(folder.name[len(_GOING):]) and not folder.is_symlink():
                shutil.rmtree(folder, ignore_errors=True)
