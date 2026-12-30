"""The chat completions format, which most local model servers and many services use.

POST /chat/completions, streamed; GET /models. The services differ in small ways,
which are handled here: some answer all at once, some don't report tokens, and
some refuse a setting that others need (_without).
"""
from __future__ import annotations

import base64
from typing import Callable

from painter.errors import Cancelled
from painter.llm import errors as e
from painter.llm import model as m
from painter.llm.errors import ModelError
from painter.llm.http import Link, message_in, words
from painter.llm.model import ChatReply, ChatRequest, ModelInfo, Part, Usage

NAME = "openai-chat"
TITLE = "Chat completions (OpenAI style)"

STOPS = {"stop": m.ENDED, "length": m.CUT_OFF, "content_filter": m.FILTERED}
WINDOW_KEYS = ("context_length", "max_model_len", "context_window")


# ---- the request ---------------------------------------------------------------------
def _part(p: Part) -> dict:
    if p.kind in (m.TEXT, m.FILE_TEXT):
        return {"type": "text", "text": p.as_text()}
    data = base64.b64encode(p.data).decode("ascii")
    if p.kind == m.IMAGE:
        return {"type": "image_url", "image_url": {"url": f"data:{p.media_type};base64,{data}"}}
    return {"type": "file", "file": {"filename": p.name,
                                     "file_data": f"data:application/pdf;base64,{data}"}}


def _message(msg: m.Message) -> dict:
    """Text alone goes as plain text, which every server takes."""
    if all(p.kind in (m.TEXT, m.FILE_TEXT) for p in msg.parts):
        return {"role": msg.role, "content": msg.text}
    return {"role": msg.role, "content": [_part(p) for p in msg.parts]}


def body_for(request: ChatRequest) -> dict:
    body = {"model": request.model, "messages": [_message(x) for x in request.messages],
            "stream": True, "stream_options": {"include_usage": True}}
    if request.longest_reply:
        body["max_tokens"] = request.longest_reply
    return body


def _without(body: dict, said: str) -> dict | None:
    """The body again, without the setting the service refused by name; None if that
    isn't the trouble. A refused request wasn't worked on, so it can be sent again."""
    low = said.lower()
    if "max_tokens" in body and "max_completion_tokens" in low:
        return {("max_completion_tokens" if k == "max_tokens" else k): v
                for k, v in body.items()}
    if "stream_options" in body and "stream_options" in low:
        return {k: v for k, v in body.items() if k != "stream_options"}
    return None


# ---- the reply -----------------------------------------------------------------------
class _Reading:
    """The reply so far, put together from the pieces."""

    def __init__(self, request: ChatRequest, on_text):
        self.request, self.on_text = request, on_text
        self.text: list[str] = []
        self.stop = ""
        self.usage: Usage | None = None
        self.model = self.id = ""
        self.seen = False

    def add(self, piece: dict) -> None:
        if piece.get("error"):
            raise ModelError(e.SERVER, words(message_in(piece["error"])))
        choices = piece.get("choices")
        if not isinstance(choices, list):
            raise ModelError(e.DROPPED if self.seen else e.BAD_REPLY)
        self.seen = True
        self.model = str(piece.get("model") or self.model)
        self.id = str(piece.get("id") or self.id)
        if isinstance(piece.get("usage"), dict):
            self.usage = _usage(piece["usage"]) or self.usage
        for choice in choices[:1]:
            part = choice.get("delta") or choice.get("message") or {}
            text = part.get("content")
            if isinstance(text, list):             # some send a list of parts
                text = "".join(str(x.get("text") or "") for x in text if isinstance(x, dict))
            if text:
                self.text.append(text)
                if self.on_text:
                    self.on_text(text)
            if choice.get("finish_reason"):
                self.stop = STOPS.get(choice["finish_reason"], m.ENDED)

    def reply(self, stop: str = "") -> ChatReply:
        text = "".join(self.text)
        # No reason given and no more to come: the connection ended first.
        return ChatReply(text, stop or self.stop or m.DROPPED,
                         self.usage or m.estimate_usage(self.request, text),
                         self.model or self.request.model, request_id=self.id)


def _usage(d: dict) -> Usage | None:
    def count(value) -> int:
        return value if isinstance(value, int) and not isinstance(value, bool) else 0
    sent, received = count(d.get("prompt_tokens")), count(d.get("completion_tokens"))
    if not sent and not received:
        return None
    return Usage(sent, received,
                 count((d.get("prompt_tokens_details") or {}).get("cached_tokens")),
                 count((d.get("completion_tokens_details") or {}).get("reasoning_tokens")))


def send(link: Link, request: ChatRequest,
         on_text: Callable[[str], None] | None = None) -> ChatReply:
    body, reading = body_for(request), _Reading(request, on_text)
    while True:
        try:
            for piece in link.post("/chat/completions", body):
                reading.add(piece)
        except Cancelled:
            raise Cancelled("stopped", reading.reply(m.STOPPED)) from None
        except ModelError as exc:
            again = _without(body, exc.detail) if exc.kind == e.REFUSED else None
            if again is not None:
                body = again
                continue
            if exc.kind in (e.DROPPED, e.SERVER) and reading.text:
                return reading.reply(m.DROPPED)
            raise
        if not reading.seen:
            raise ModelError(e.BAD_REPLY)
        return reading.reply()


def list_models(link: Link) -> list[ModelInfo]:
    rows = link.get("/models").get("data")
    if not isinstance(rows, list):
        raise ModelError(e.BAD_REPLY)
    out = []
    for row in rows:
        if isinstance(row, dict) and isinstance(row.get("id"), str) and row["id"]:
            window = next((row[k] for k in WINDOW_KEYS if isinstance(row.get(k), int)
                           and not isinstance(row[k], bool) and row[k] > 0), None)
            out.append(ModelInfo(row["id"], window))
    return sorted(out, key=lambda x: x.name.casefold())
