"""Connections to model services: keeping them, finding their key, trying them.

The window's Settings › Models and everything that sends to a model go through
here. Keys come from the credential store, or from an environment variable whose
name starts with PAINTER_KEY_; they are never in settings, and never logged.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
import time

from painter import credentials as default_store
from painter.config import Settings
from painter.crash import hide
from painter.errors import InvalidInput
from painter.events import NULL, Reporter, Waiting
from painter.llm import errors as e
from painter.llm.adapters import ADAPTERS, DEFAULT, adapter
from painter.llm.connections import (
    ENV_KEY, ENV_PREFIX, NO_KEY, SAVED_KEY, Connection, check_connection, check_key,
    from_data, new_id, to_data,
)
from painter.llm.errors import ModelError
from painter.llm.http import Link
from painter.llm.model import USER, ChatReply, ChatRequest, ModelInfo, said

FORMATS = tuple((a.NAME, a.TITLE) for a in ADAPTERS.values())
# All that Test ever sends.
TEST_SENTENCE = "This is a connection test. Reply with the single word: ready"
TEST_REPLY = 256                       # tokens: room for a model that thinks first


# ---- keeping them ----------------------------------------------------------------------
def connections(settings: Settings) -> list[Connection]:
    return [c for c in map(from_data, settings.model_connections) if c]


def find(settings: Settings, connection_id: str) -> Connection | None:
    return next((c for c in connections(settings) if c.id == connection_id), None)


def put(settings: Settings, conn: Connection) -> Connection:
    """Add the connection, or replace the one with its id. The caller saves settings.
    An entry this version can't read is left as it is."""
    conn = check_connection(conn)
    if conn.format not in ADAPTERS:
        raise InvalidInput("Choose the request format.")
    if any(c.name.casefold() == conn.name.casefold() and c.id != conn.id
           for c in connections(settings)):
        raise InvalidInput(f"There is already a connection called {conn.name}.")
    rows = settings.model_connections
    at = next((i for i, d in enumerate(rows) if isinstance(d, dict) and
               d.get("id") == conn.id), None)
    settings.model_connections = [*rows, to_data(conn)] if at is None else \
        [*rows[:at], to_data(conn), *rows[at + 1:]]
    return conn


def remove(settings: Settings, connection_id: str, store=default_store) -> None:
    """Forget a connection, its models and its key."""
    store.remove_model_key(connection_id)
    settings.model_connections = [d for d in settings.model_connections
                                  if not (isinstance(d, dict) and d.get("id") == connection_id)]


def blank() -> Connection:
    return Connection(new_id(), "", "", DEFAULT)


# ---- the key -----------------------------------------------------------------------------
def save_key(conn: Connection, key: str, store=default_store) -> None:
    store.save_model_key(conn.id, conn.origin, check_key(key))


def key_for(conn: Connection, store=default_store, env=None) -> str:
    """The key to send, "" for a connection without one. ModelError(NO_KEY) if it
    needs one that isn't there, or that was saved for another address."""
    if conn.sign_in == NO_KEY:
        return ""
    if conn.sign_in == ENV_KEY:
        env = os.environ if env is None else env
        key = env.get(conn.key_env) if conn.key_env.startswith(ENV_PREFIX) else None
        if not key:
            raise ModelError(e.NO_KEY, f"the variable {conn.key_env} isn't set")
        hide(key)
        return check_key(key)
    key = store.model_key(conn.id, conn.origin)
    if not key:
        raise ModelError(e.NO_KEY)
    return key


def key_words(conn: Connection, store=default_store, env=None) -> tuple[bool, str]:
    """(fine, how the connection signs in, in a few words). Never the key."""
    if conn.sign_in == NO_KEY:
        return True, "No key needed"
    if conn.sign_in == ENV_KEY:
        env = os.environ if env is None else env
        there = bool(env.get(conn.key_env))
        return there, f"Key from {conn.key_env}" + ("" if there else ", which isn't set")
    hint = store.model_key_hint(conn.id, conn.origin)
    if not hint:
        return False, "No key saved for this address"
    return True, "Key saved" if hint == "saved" else f"Key saved, ends in {hint}"


# ---- using one -----------------------------------------------------------------------------
def open_link(conn: Connection, key: str, reporter: Reporter = NULL) -> Link:
    """A line to the service for one task, which the reporter can stop."""
    return Link(check_connection(conn), key, reporter.cancelled,
                lambda reason, seconds: reporter.event(Waiting(reason, seconds)))


def list_models(conn: Connection, key: str, reporter: Reporter = NULL) -> list[ModelInfo]:
    """The models the service says it offers (reads only)."""
    return adapter(conn.format).list_models(open_link(conn, key, reporter))


@dataclass(frozen=True)
class Tested:
    reply: ChatReply
    seconds: float


def try_model(conn: Connection, model_name: str, key: str,
              reporter: Reporter = NULL) -> Tested:
    """Send TEST_SENTENCE, and nothing else, to one model."""
    began = time.monotonic()
    reply = adapter(conn.format).send(
        open_link(conn, key, reporter),
        ChatRequest(model_name, (said(USER, TEST_SENTENCE),), TEST_REPLY))
    return Tested(reply, time.monotonic() - began)


__all__ = ["ENV_KEY", "ENV_PREFIX", "FORMATS", "NO_KEY", "SAVED_KEY", "TEST_SENTENCE",
           "Tested", "blank", "connections", "find", "key_for", "key_words", "list_models",
           "open_link", "put", "remove", "save_key", "try_model"]
