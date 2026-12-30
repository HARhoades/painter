"""A conversation with a model: what was asked, what came back, and what the next
message would send. No I/O (storage/chats.py keeps them).

Services don't remember earlier messages, so each message sends the whole
conversation again: every question and answer still included, and every file still
ticked. That is why the student information mark is the conversation's, not a
message's, and why the context grows with each turn.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
import uuid

from painter.llm import model as m
from painter.llm.connections import Model

IMAGE_TOKENS = 1000                    # a picture, roughly; services differ a lot
WARN_AT = 0.8                          # of the context window
LOW, HIGH = 0.6, 3.0                   # how far a service's count may be from the estimate
SURE_FROM = 2000                       # tokens; below this a difference says nothing
TITLE_LONGEST = 60


def new_id() -> str:
    return uuid.uuid4().hex


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---- the pieces -------------------------------------------------------------------
@dataclass
class Attachment:
    """A file as it was when it was added. A PDF has its text (if it could be read)
    and itself; which one is sent depends on the model."""
    id: str
    name: str
    kind: str                          # m.FILE_TEXT, m.IMAGE or m.PDF
    text: str = ""
    data: bytes = b""
    media_type: str = ""
    student_info: bool = False
    included: bool = True              # ticked: goes with every message
    role: str = ""                     # which expected input it is (ai_categories), if one
    source: str = ""                   # where it was read from, to notice a change
    stamp: str = ""                    # and what it looked like then
    auto: bool = False                 # Painter put it there by itself

    def part(self, model: Model) -> m.Part | None:
        """How this goes to a model; None if the model can't read it."""
        if self.kind == m.IMAGE:
            return m.Part(m.IMAGE, data=self.data, media_type=self.media_type,
                          name=self.name) if model.images else None
        if self.kind == m.PDF and model.pdfs and self.data:
            return m.Part(m.PDF, self.text, self.data, name=self.name)
        return m.Part(m.FILE_TEXT, self.text, name=self.name) if self.text else None

    @property
    def tokens(self) -> int:
        return IMAGE_TOKENS if self.kind == m.IMAGE else m.estimate_tokens(self.text) + 10

    def copy(self) -> "Attachment":
        return replace(self, id=new_id())


@dataclass
class Answer:
    """One try at an answer. A failed one has no text and says why."""
    at: str
    connection: str = ""               # ids and names as they were, for the record
    model: str = ""
    shown: str = ""
    approved: bool = False             # was the model approved for PII then
    text: str = ""
    stop: str = m.ENDED
    usage: m.Usage = field(default_factory=m.Usage)
    estimate: int = 0                  # what Painter thought it was sending
    error: str = ""
    reached: bool = True               # False: it failed before anything was sent
    request_id: str = ""
    saved: dict = field(default_factory=dict)   # number of a file in it -> where it was saved

    @property
    def complete(self) -> bool:
        return not self.error and self.stop not in m.INCOMPLETE

    @property
    def cut_input(self) -> bool:
        """The service counted far less than was sent: some of it was probably dropped."""
        return self.usage.reported and self.estimate >= SURE_FROM and \
            0 < self.usage.sent < self.estimate * LOW


@dataclass
class Exchange:
    """A message and the tries at answering it."""
    id: str
    at: str
    text: str
    files: list[Attachment] = field(default_factory=list)
    answers: list[Answer] = field(default_factory=list)
    included: bool = True
    category: str = ""                 # what it asked for (ai_categories); "": anything
    header: str = ""                   # what Painter put above the text, as sent
    read_as: str = ""                  # a category given to the answer afterwards
    continues: bool = False            # it asked for the rest of the answer before it
    subject: str = ""                  # who was open in the Grade screen when it was asked

    @property
    def sent_text(self) -> str:
        """The message as the model gets it."""
        return f"{self.header}\n---\n{self.text}" if self.header else self.text

    @property
    def answer(self) -> Answer | None:
        """The answer that counts: the latest with any text."""
        return next((a for a in reversed(self.answers) if a.text), None)

    @property
    def last(self) -> Answer | None:
        return self.answers[-1] if self.answers else None

    @property
    def needs_answer(self) -> bool:
        """Nothing came back, or not all of it."""
        return self.last is None or not self.last.complete


@dataclass
class Version:
    """The conversation as it was before a message in it was changed: its exchanges, by
    id, in order."""
    at: str                            # when it was replaced
    ids: list[str] = field(default_factory=list)


@dataclass
class Conversation:
    id: str
    title: str = ""
    created: str = ""
    used: str = ""                     # when a message was last sent or answered
    student_info: bool = False
    student_why: str = ""              # why Painter turned it on, if it did
    connection: str = ""               # the model last chosen in it
    model: str = ""
    exchanges: list[Exchange] = field(default_factory=list)
    waiting: list[Attachment] = field(default_factory=list)   # added, not sent yet
    pinned: bool = False               # kept at the top of the list
    draft: str = ""
    category: str = ""                 # of the next message
    newest_only: bool = True           # of the files a category makes, send the newest only
    to_delete: str = ""                # when it was put on the deletion list
    about: str = ""                    # what it was started beside: "rubric:<its id>"
    place: dict = field(default_factory=dict)   # the assignment its instructions are from
    group: dict = field(default_factory=dict)   # {} or {"name", and its assignment's place}
    whose: dict = field(default_factory=dict)   # whose grading it is about (ai_grading)
    replaced: list[Exchange] = field(default_factory=list)    # only in earlier versions
    versions: list[Version] = field(default_factory=list)     # the earlier ones, oldest first
    extra: dict = field(default_factory=dict)

    @property
    def name(self) -> str:
        return self.title or "New conversation"

    @property
    def files(self) -> list[Attachment]:
        return [f for x in self.exchanges for f in x.files] + self.waiting

    @property
    def kept_files(self) -> list[Attachment]:
        """Every file, also those only an earlier version has."""
        return self.files + [f for x in self.replaced for f in x.files]

    @property
    def empty(self) -> bool:
        return not (self.exchanges or any(not f.auto for f in self.waiting) or
                    self.draft.strip() or self.title)

    @property
    def totals(self) -> tuple[int, int, bool]:
        """(sent, received, all as the service counted) over every try, earlier versions
        included: they were sent too."""
        used = [a.usage for x in self.all_asked for a in x.answers if a.usage.sent]
        return (sum(u.sent for u in used), sum(u.received for u in used),
                all(u.reported for u in used))

    @property
    def all_asked(self) -> list[Exchange]:
        return self.exchanges + self.replaced

    @property
    def by_model(self) -> dict[str, tuple[int, int]]:
        """Model -> (sent, received)."""
        out: dict[str, tuple[int, int]] = {}
        for a in (a for x in self.all_asked for a in x.answers if a.usage.sent):
            sent, received = out.get(a.shown, (0, 0))
            out[a.shown] = (sent + a.usage.sent, received + a.usage.received)
        return out

    def unapproved(self) -> list[str]:
        """Models that aren't approved for PII and were (or may have been) sent some
        of this, in any version."""
        return list(dict.fromkeys(a.shown for x in self.all_asked for a in x.answers
                                  if a.model and a.reached and not a.approved))


def start(**kw) -> Conversation:
    at = now()
    return Conversation(new_id(), created=at, used=at, **kw)


def title_from(text: str) -> str:
    """The first words of the first message."""
    line = " ".join((text or "").split())
    if len(line) <= TITLE_LONGEST:
        return line
    cut = line[:TITLE_LONGEST]
    return (cut[:cut.rfind(" ")] if " " in cut[20:] else cut).rstrip(" ,;:.") + "…"


@dataclass(frozen=True)
class Trim:
    """What goes differently from how it was written, so that only the newest version
    of a file goes (services/ai_replies.py works it out)."""
    said: dict = field(default_factory=dict)    # exchange id -> its answer, shortened
    skip: frozenset = frozenset()               # ids of files a newer version stands in for
    parts: tuple = ()                           # goes with the message being asked


# ---- what a message sends --------------------------------------------------------------
def messages(conv: Conversation, model: Model, asking: Exchange,
             trim: Trim = Trim()) -> tuple[m.Message, ...]:
    """Everything still included, then the exchange being asked. The files of a
    message that is left out go with the next one, so a ticked file is always sent."""
    out: list[m.Message] = []
    carried: list[m.Part] = []
    for x in [x for x in conv.exchanges if x.id != asking.id] + [asking]:
        parts = carried + [p for f in x.files
                           if f.included and f.id not in trim.skip
                           for p in [f.part(model)] if p]
        carried = []
        if not x.included and x is not asking:
            carried = parts
            continue
        if x is asking:
            parts += trim.parts
        if x.text.strip():
            parts = [*parts, m.Part(m.TEXT, x.sent_text)]
        if out and out[-1].role == m.USER:          # the one before got no answer
            out[-1] = m.Message(m.USER, (*out[-1].parts, *parts))
        elif parts:
            out.append(m.Message(m.USER, tuple(parts)))
        if x is not asking and x.answer is not None:
            out.append(m.said(m.ASSISTANT, trim.said.get(x.id, x.answer.text)))
    return tuple(out)


def next_exchange(conv: Conversation, text: str, header: str = "") -> Exchange:
    """What Send would add: the text, and the files waiting."""
    return Exchange("next", now(), text, list(conv.waiting), category=conv.category,
                    header=header)


def unreadable(conv: Conversation, model: Model) -> list[Attachment]:
    """Ticked files this model can't be given in any form."""
    return [f for f in conv.files if f.included and f.part(model) is None]


def estimate(msgs) -> int:
    return sum(IMAGE_TOKENS if p.kind == m.IMAGE else m.estimate_tokens(p.as_text() or p.text)
               for msg in msgs for p in msg.parts)


def estimate_text(text: str) -> int:
    return m.estimate_tokens(text)


def _scale(conv: Conversation) -> float:
    """How this service counts, against the estimate: from the last answer it
    counted. An odd count (input it dropped, say) isn't used."""
    for x in reversed(conv.exchanges):
        for a in reversed(x.answers):
            if a.usage.reported and a.usage.sent and a.estimate >= 200:
                ratio = a.usage.sent / a.estimate
                return ratio if LOW <= ratio <= HIGH else 1.0
    return 1.0


@dataclass(frozen=True)
class Context:
    """How much the next message would send, against what the model can take in."""
    tokens: int
    window: int | None
    reply: int = 0                     # kept free for the longest reply, if one is set

    @property
    def share(self) -> float | None:
        return (self.tokens + self.reply) / self.window if self.window else None

    @property
    def high(self) -> bool:
        return self.share is not None and self.share > WARN_AT

    @property
    def over(self) -> bool:
        return self.share is not None and self.share > 1


def context(conv: Conversation, model: Model | None, asking: Exchange,
            trim: Trim = Trim()) -> Context:
    model = model or Model("", images=True, pdfs=True)
    size = estimate(messages(conv, model, asking, trim))
    return Context(round(size * _scale(conv)), model.window, model.longest_reply or 0)


def as_sent(msgs) -> str:
    """What will be sent, to read before sending it."""
    who = {m.USER: "You", m.ASSISTANT: "Model", m.SYSTEM: "Instructions"}
    out = []
    for msg in msgs:
        parts = [p.as_text() if p.kind in (m.TEXT, m.FILE_TEXT) else
                 f"[{'Picture' if p.kind == m.IMAGE else 'PDF file'}: {p.name}, "
                 f"{len(p.data) / 1024:,.0f} KB]" for p in msg.parts]
        out.append(f"===== {who.get(msg.role, msg.role)} =====\n" + "\n\n".join(parts))
    return "\n\n".join(out)


def fresh(conv: Conversation, text: str = "") -> Conversation:
    """A new conversation with the same model, ticked files and mark, and none of the
    messages."""
    return start(student_info=conv.student_info, student_why=conv.student_why,
                 connection=conv.connection, model=conv.model, draft=text,
                 category=conv.category, newest_only=conv.newest_only, about=conv.about,
                 place=dict(conv.place), group=dict(conv.group), whose=deepcopy(conv.whose),
                 waiting=[f.copy() for f in conv.files if f.included])


# ---- earlier versions ------------------------------------------------------------------
def _set_aside(conv: Conversation, now_there: list[Exchange]) -> None:
    """now_there becomes the conversation; as it was, it's an earlier version."""
    known = {x.id: x for x in conv.all_asked}
    if conv.exchanges:
        conv.versions.append(Version(now(), [x.id for x in conv.exchanges]))
    known.update((x.id, x) for x in now_there)
    conv.exchanges = now_there
    here, wanted = {x.id for x in now_there}, {i for v in conv.versions for i in v.ids}
    conv.replaced = [x for i, x in known.items() if i not in here and i in wanted]


def _same_ticks(was: list[Attachment], files: list[Attachment]) -> None:
    """What Painter keeps up to date by itself goes, or doesn't, as it did just now: an
    older copy of it was unticked only because a newer one took its place."""
    ticked = {f.role: f.included for f in was if f.auto}
    for f in {f.role: f for f in files if f.auto and f.role in ticked}.values():
        f.included = ticked[f.role]


def rewind(conv: Conversation, x: Exchange) -> None:
    """Go back to just before a message, to ask it differently. It and all that came
    after stay readable as an earlier version; its files wait to go with the new one."""
    at = conv.exchanges.index(x)
    was = conv.files
    newer = {f.role for f in conv.waiting if f.auto}
    mine = [replace(f) for f in x.files if not (f.auto and f.role in newer)]
    have = {f.id for f in mine}
    _set_aside(conv, conv.exchanges[:at])
    conv.waiting = mine + [f for f in conv.waiting if f.id not in have]
    conv.category = x.category
    _same_ticks(was, conv.files)


def version_of(conv: Conversation, v: Version) -> list[Exchange]:
    known = {x.id: x for x in conv.all_asked}
    return [known[i] for i in v.ids if i in known]


def go_back(conv: Conversation, v: Version) -> None:
    """Carry on from an earlier version; the one there now takes its place in the list."""
    back, was = version_of(conv, v), conv.files
    conv.versions.remove(v)
    _set_aside(conv, back)
    sent = {f.id for x in back for f in x.files}
    conv.waiting = [f for f in conv.waiting if f.id not in sent]
    _same_ticks(was, conv.files)


def as_read(exchanges: list[Exchange]) -> str:
    """Messages and answers as plain text."""
    out = []
    for x in exchanges:
        out.append(f"===== You =====\n{x.text}")
        if x.files:
            out[-1] += "\n\nFiles: " + ", ".join(f.name for f in x.files)
        if x.answer:
            out.append(f"===== {x.answer.shown} =====\n{x.answer.text}")
    return "\n\n".join(out)
