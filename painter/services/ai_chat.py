"""One turn of a conversation: may it be sent, what is sent, and what came back.

prepare() is the only way to make something ask() will send, and it refuses to
send student information to a model that isn't approved for PII. The window checks
the same rule to explain it, but the rule is kept here.
"""
from __future__ import annotations

from dataclasses import dataclass

from painter.config import Settings
from painter.errors import Cancelled, InvalidInput
from painter.events import NULL, Reporter
from painter.llm import conversation as cv
from painter.llm import errors as e
from painter.llm import model as m
from painter.llm.adapters import adapter
from painter.llm.connections import Connection, Model
from painter.llm.conversation import Answer, Conversation, Exchange
from painter.llm.errors import ModelError
from painter.services import model_connections as mc
from painter.services.ai_categories import NEWEST, OPEN, header
from painter.services.ai_replies import newest_file, trim

ANY_MODEL = Model("", images=True, pdfs=True)      # before one is chosen: everything goes
NOT_APPROVED = "This model isn't approved for PII, so nothing can be sent."


class NotApproved(InvalidInput):
    """Student information, and a model the user hasn't approved for it."""


@dataclass(frozen=True)
class ReplyText:
    """An event: a piece of the answer, as it comes."""
    text: str


# ---- which model ---------------------------------------------------------------------------
def choices(settings: Settings) -> list[tuple[Connection, Model]]:
    return [(c, x) for c in mc.connections(settings) for x in c.models]


def pick(settings: Settings, connection: str, model: str) -> tuple[Connection, Model] | None:
    return next(((c, x) for c, x in choices(settings)
                 if c.id == connection and x.name == model), None)


def may_send(conn: Connection, model: Model, student_info: bool) -> bool:
    return not student_info or conn.approved(model)


def model_for(settings: Settings, pane: str, conv: Conversation) \
        -> tuple[Connection, Model] | None:
    """The model a conversation opens with: its own last one, else the last used in
    this pane; with student information, only an approved one. None: ask."""
    last = settings.last_models.get(pane) or {}
    tried = [(conv.connection, conv.model),
             tuple(last.get("approved" if conv.student_info else "any") or ("", ""))]
    for connection, model in tried:
        hit = pick(settings, connection, model)
        if hit and may_send(*hit, conv.student_info):
            return hit
    fit = [x for x in choices(settings) if may_send(*x, conv.student_info)]
    return fit[0] if len(fit) == 1 else None


def remember_model(settings: Settings, pane: str, conn: Connection, model: Model) -> None:
    """The caller saves settings."""
    last = dict(settings.last_models.get(pane) or {})
    last["any"] = [conn.id, model.name]
    if conn.approved(model):
        last["approved"] = [conn.id, model.name]
    settings.last_models = {**settings.last_models, pane: last}


# ---- a turn ------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Prepared:
    """What prepare() allowed: only this is ever sent."""
    connection: Connection
    model: Model
    request: m.ChatRequest
    estimate: int


def prepare(conv: Conversation, conn: Connection, model: Model, asking: Exchange) -> Prepared:
    """The request for one exchange. NotApproved or InvalidInput if it can't be sent."""
    if not may_send(conn, model, conv.student_info):
        raise NotApproved(NOT_APPROVED)
    bad = cv.unreadable(conv, model)
    if bad:
        raise InvalidInput(cant_read(bad, model))
    msgs = cv.messages(conv, model, asking, trim(conv))
    if not msgs or msgs[-1].role != m.USER:
        raise InvalidInput("Write a message first.")
    size = cv.estimate(msgs)
    return Prepared(conn, model, m.ChatRequest(model.name, msgs, model.longest_reply), size)


def next_exchange(conv: Conversation, text: str) -> Exchange:
    """What Send would add, with the header its category gives it."""
    return cv.next_exchange(conv, text, header(conv))


def context(conv: Conversation, model: Model | None, text: str) -> cv.Context:
    return cv.context(conv, model, next_exchange(conv, text), trim(conv))


def request_text(conv: Conversation, model: Model | None, text: str) -> str:
    """Everything the next message would send, to read."""
    return cv.as_sent(cv.messages(conv, model or ANY_MODEL, next_exchange(conv, text),
                                  trim(conv)))


def fresh(conv: Conversation, text: str = "") -> Conversation:
    """A new conversation with the ticked files and the newest version of what the
    category makes, and none of the messages."""
    new = cv.fresh(conv, text)
    newest = newest_file(conv)
    if newest is not None:
        new.waiting = [f for f in new.waiting if f.role != NEWEST] + [newest]
    return new


def offer(conv: Conversation, name: str, text: str, role: str = OPEN,
          student_info: bool = False) -> bool:
    """What is open in the screen beside the conversation, as it is now. Only its newest
    state goes with a message; each earlier one stays with the message it went with. The
    user's tick stays. True if anything changed."""
    sent = [f for x in conv.exchanges for f in x.files if f.role == role and f.auto]
    waiting = [f for f in conv.waiting if f.role == role and f.auto]
    newest = (sent + waiting)[-1] if sent or waiting else None
    if newest is not None and newest.text == text:
        return False
    ticked = newest is None or newest.included
    conv.waiting = [f for f in conv.waiting if f not in waiting]
    if sent and sent[-1].text == text:             # changed and changed back
        sent[-1].included = ticked
        return True
    for f in sent:
        f.included = False
    conv.waiting.insert(0, cv.Attachment(cv.new_id(), name, m.FILE_TEXT, text, role=role,
                                         included=ticked, auto=True, student_info=student_info))
    return True


def cant_read(files, model: Model) -> str:
    f = files[0]
    if f.kind == m.IMAGE:
        why = f"is a picture, and {model.shown} isn't marked as reading pictures"
    elif f.data:
        why = (f"has no text Painter can read (it may be a scan), and {model.shown} isn't "
               "marked as reading PDF files")
    else:
        why = "has nothing left to send"
    return f"{f.name} {why}. Untick it, or choose another model."


def ask(prepared: Prepared, key: str, reporter: Reporter = NULL) -> Answer:
    """Send it. Whatever happens to it comes back as an Answer: whole, broken off,
    stopped, or failed with the reason. Only a fault in Painter raises."""
    conn, model = prepared.connection, prepared.model

    def answer(reply: m.ChatReply, **kw) -> Answer:
        return Answer(cv.now(), conn.id, model.name, model.shown, conn.approved(model),
                      reply.text, reply.stop, reply.usage, prepared.estimate,
                      request_id=reply.request_id, **kw)
    try:
        return answer(adapter(conn.format).send(
            mc.open_link(conn, key, reporter), prepared.request,
            lambda text: reporter.event(ReplyText(text))))
    except Cancelled as stop:
        return answer(stop.result or m.ChatReply(stop=m.STOPPED))
    except ModelError as exc:
        return answer(m.ChatReply(stop=m.DROPPED), error=str(exc),
                      reached=exc.kind not in e.NEVER_SENT)


# ---- student information ----------------------------------------------------------------------
def mark(conv: Conversation, why: str = "") -> list[str]:
    """Mark the conversation as containing student information. Returns the models that
    aren't approved and already have some of it: that can't be undone."""
    if not conv.student_info:
        conv.student_info, conv.student_why = True, why
    return conv.unapproved()


def add_file(conv: Conversation, f: cv.Attachment, why: str) -> None:
    """A file for the next message. One that holds student information marks the
    conversation."""
    conv.waiting.append(f)
    if why:
        mark(conv, f"On because of {f.name}: {why}.")
