"""What goes to a model and what comes back, whatever the service. No I/O."""
from __future__ import annotations

from dataclasses import dataclass, field

USER, ASSISTANT, SYSTEM = "user", "assistant", "system"

# Part kinds
TEXT, FILE_TEXT, IMAGE, PDF = "text", "file_text", "image", "pdf"

# Why a reply ended
ENDED = "ended"             # the model finished
CUT_OFF = "cut_off"         # it reached its longest reply
FILTERED = "filtered"       # the service held some of it back
DROPPED = "dropped"         # the connection was lost part-way
STOPPED = "stopped"         # the user stopped it
INCOMPLETE = (CUT_OFF, FILTERED, DROPPED, STOPPED)


@dataclass(frozen=True)
class Part:
    """One piece of a message: something typed, or a file."""
    kind: str = TEXT
    text: str = ""                     # TEXT and FILE_TEXT
    data: bytes = b""                  # IMAGE and PDF
    media_type: str = ""               # IMAGE: "image/png"...
    name: str = ""                     # a file's name, without its folder
    student_info: bool = False

    def as_text(self) -> str:
        """A file's text is marked with its name, so the model can tell files apart."""
        if self.kind != FILE_TEXT:
            return self.text
        return f"--- File: {self.name} ---\n{self.text}\n--- End of {self.name} ---"


@dataclass(frozen=True)
class Usage:
    """Tokens in one message. reported: False when Painter worked them out from the
    length, because the service didn't say."""
    sent: int = 0
    received: int = 0
    cached: int = 0                    # of sent: read from the service's cache
    reasoning: int = 0                 # of received: thinking that isn't shown
    reported: bool = True


@dataclass(frozen=True)
class Message:
    role: str
    parts: tuple[Part, ...]

    @property
    def text(self) -> str:
        return "\n\n".join(p.as_text() for p in self.parts if p.kind in (TEXT, FILE_TEXT))


def said(role: str, text: str) -> Message:
    return Message(role, (Part(TEXT, text),))


@dataclass(frozen=True)
class ChatRequest:
    model: str                         # the service's own name for it
    messages: tuple[Message, ...]
    longest_reply: int | None = None   # in tokens


@dataclass(frozen=True)
class ReplyFile:
    name: str
    data: bytes
    media_type: str = ""


@dataclass(frozen=True)
class ChatReply:
    text: str = ""
    stop: str = ENDED
    usage: Usage = field(default_factory=Usage)
    model: str = ""                    # the model that answered, as the service says
    files: tuple[ReplyFile, ...] = ()
    request_id: str = ""               # for asking the service about a problem

    @property
    def complete(self) -> bool:
        return self.stop not in INCOMPLETE


@dataclass(frozen=True)
class ModelInfo:
    """One model a service offers. window: its context size, if the service says."""
    name: str
    window: int | None = None


def estimate_tokens(text: str) -> int:
    """About how many tokens a text is: four characters each, as English runs."""
    return (len(text) + 3) // 4


def estimate_usage(request: ChatRequest, reply_text: str) -> Usage:
    return Usage(sum(estimate_tokens(m.text) for m in request.messages),
                 estimate_tokens(reply_text), reported=False)
