"""Request formats: one module each, registered here by name.

An adapter turns a ChatRequest into its service's format and the answer back into
a ChatReply. To add one: write the module, add it to ADAPTERS, and add its fake
service to tests/test_llm_adapters.py, whose tests run against every adapter.
"""
from __future__ import annotations

from typing import Callable, Protocol

from painter.errors import InvalidInput
from painter.llm.adapters import openai_chat
from painter.llm.http import Link
from painter.llm.model import ChatReply, ChatRequest, ModelInfo


class Adapter(Protocol):
    NAME: str                          # kept in settings.json
    TITLE: str                         # shown in Settings

    @staticmethod
    def list_models(link: Link) -> list[ModelInfo]:
        """The models the service offers. ModelError if it has no list."""

    @staticmethod
    def send(link: Link, request: ChatRequest,
             on_text: Callable[[str], None] | None = None) -> ChatReply:
        """Send, and give each piece of text to on_text as it comes. An answer that
        broke off comes back marked so. Stopping raises Cancelled, whose .result is
        the ChatReply so far. If nothing came: ModelError."""


ADAPTERS: dict[str, Adapter] = {a.NAME: a for a in (openai_chat,)}
DEFAULT = openai_chat.NAME


def adapter(name: str) -> Adapter:
    if name not in ADAPTERS:
        raise InvalidInput(f"This version of Painter doesn't know the request format {name!r}. "
                           "Edit the connection and choose one.")
    return ADAPTERS[name]
