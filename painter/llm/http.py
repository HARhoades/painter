"""The only module that contacts a model's service.

A Link is one connection with its key, for one task. What it makes sure of:

- the key goes in its header to the connection's own address and nowhere else:
  redirects are refused, and a .netrc file is never used in its place;
- the certificate is always checked, against this computer's own list as well as
  the one Python brings (an organization's certificates are usually only in the
  first);
- stopping works at once, even while a slow model hasn't said anything yet;
- nothing is sent twice, except after "too many requests", which a service says
  before doing any work.
"""
from __future__ import annotations

import json
import queue
import ssl
import threading
import time
from typing import Callable, Iterator

import requests
from requests.adapters import HTTPAdapter
from requests.auth import AuthBase

from painter.crash import redact
from painter.errors import Cancelled
from painter.llm import errors as e
from painter.llm.connections import BEARER, Connection, check_address, is_this_computer
from painter.llm.errors import ModelError

CONNECT_SECONDS = 10
BUSY_TRIES = 4                      # the first and 3 more
BUSY_WAITS = (2.0, 8.0, 30.0)       # unless the service says how long
BUSY_LONGEST = 60.0
LOOK_EVERY = 0.1                    # seconds between checks for Stop
ERROR_BYTES = 64 * 1024             # as much of an error as is read
REPLY_BYTES = 50 * 1024 * 1024      # a reply longer than this is a fault


class _Key(AuthBase):
    """Puts the key in its header. Always set, with or without a key: requests looks
    in .netrc only when there is no auth at all."""

    def __init__(self, header: str, key: str):
        self._header, self._key = header, key

    def __call__(self, request):
        if self._key:
            bearer = self._header.lower() == BEARER.lower()
            request.headers[self._header] = f"Bearer {self._key}" if bearer else self._key
        return request


class _SystemTrust(HTTPAdapter):
    """Also trusts the certificates installed on this computer (on Windows, its
    certificate store). requests adds its own list to the same context."""

    def __init__(self):
        self._context = ssl.create_default_context()
        super().__init__(max_retries=0)

    def init_poolmanager(self, *args, **kwargs):
        super().init_poolmanager(*args, ssl_context=self._context, **kwargs)

    def proxy_manager_for(self, proxy, **kwargs):
        return super().proxy_manager_for(proxy, ssl_context=self._context, **kwargs)


class Link:
    def __init__(self, conn: Connection, key: str = "",
                 cancelled: Callable[[], bool] | None = None,
                 on_wait: Callable[[str, float], None] | None = None):
        self.conn = conn
        self.address = check_address(conn.address, conn.plain_ok)
        self.cancelled = cancelled or (lambda: False)
        self.on_wait = on_wait or (lambda reason, seconds: None)
        self.sleep = time.sleep                 # swapped out in tests
        self._http = requests.Session()
        self._http.auth = _Key(conn.key_header, key)
        self._http.headers.update({"User-Agent": "Painter", **conn.headers})
        self._http.mount("https://", _SystemTrust())
        self._http.mount("http://", HTTPAdapter(max_retries=0))
        if is_this_computer(requests.utils.urlparse(self.address).hostname):
            self._http.trust_env = False         # never through a proxy

    # ---- what adapters use ----
    def get(self, path: str) -> dict:
        """One JSON answer."""
        for item in self._events("GET", path, None):
            return item
        raise ModelError(e.BAD_REPLY)

    def post(self, path: str, body: dict) -> Iterator[dict]:
        """The answer's JSON objects as they arrive: the pieces of a streamed answer,
        or the one object of a service that answers all at once.

        Raises Cancelled when the user stops, and ModelError otherwise; its kind is
        DROPPED when some of the answer had already come."""
        return self._events("POST", path, body)

    # ---- the request, on a thread of its own ----
    def _events(self, method: str, path: str, body: dict | None) -> Iterator[dict]:
        for attempt in range(BUSY_TRIES):
            try:
                yield from self._once(method, path, body)
                return
            except ModelError as exc:
                if exc.kind != e.BUSY or attempt == BUSY_TRIES - 1:
                    raise
                self._pause(min(exc.retry_after if exc.retry_after is not None
                                else BUSY_WAITS[attempt], BUSY_LONGEST))

    def _pause(self, seconds: float) -> None:
        self.on_wait("the service asked for a pause", seconds)
        while seconds > 0:
            if self.cancelled():
                raise Cancelled("stopped")
            step = min(seconds, 0.5)
            self.sleep(step)
            seconds -= step

    def _once(self, method: str, path: str, body: dict | None) -> Iterator[dict]:
        """Run the request on a thread and hand over what it reads, so Stop works
        while the service is silent. A thread left waiting ends with the service's
        answer or the wait time, and what it reads then goes nowhere."""
        out: queue.Queue = queue.Queue()
        job = _Job(self._http, method, self.address + path, body,
                   (CONNECT_SECONDS, self.conn.wait), out)
        threading.Thread(target=job.run, daemon=True, name="painter-model").start()
        while True:
            if self.cancelled():
                job.stop()
                raise Cancelled("stopped")
            try:
                kind, value = out.get(timeout=LOOK_EVERY)
            except queue.Empty:
                continue
            if kind == "item":
                yield value
            elif kind == "failed":
                raise value from None
            else:
                return


class _Job:
    """One request, and the reading of its answer."""

    def __init__(self, http, method, url, body, timeout, out):
        self.http, self.method, self.url, self.body = http, method, url, body
        self.timeout, self.out = timeout, out
        self.answer: requests.Response | None = None
        self.started = False                    # something of the answer has come
        self.stopped = False

    def stop(self) -> None:
        self.stopped = True
        raw = getattr(self.answer, "raw", None)
        try:                                    # closing it here would wait for the reader
            raw.shutdown()
        except Exception:                       # noqa: BLE001 - it ends by itself, later
            pass

    def run(self) -> None:
        try:
            self._read()
            self.out.put(("end", None))
        except ModelError as exc:
            self.out.put(("failed", exc))
        except Exception as exc:                # noqa: BLE001 - always answered
            self.out.put(("failed", failure(exc, self.started)))
        finally:
            if self.answer is not None:
                self.answer.close()

    def _read(self) -> None:
        self.answer = r = self.http.request(
            self.method, self.url, json=self.body, stream=True, timeout=self.timeout,
            allow_redirects=False,
            headers={"Accept": "application/json, text/event-stream",
                     "Accept-Encoding": "identity"})
        if r.status_code >= 300:
            raise refusal(r)
        kind = (r.headers.get("Content-Type") or "").lower()
        if "text/html" in kind:
            raise ModelError(e.WEB_PAGE)
        if "event-stream" in kind:
            self._read_events(r)
            return
        try:
            self._item(json.loads(_limited(r, REPLY_BYTES)))
        except ValueError:
            raise ModelError(e.BAD_REPLY) from None

    def _item(self, value) -> None:
        if not isinstance(value, dict):
            raise ModelError(e.BAD_REPLY)
        self.started = True
        self.out.put(("item", value))

    def _read_events(self, r) -> None:
        """Server-sent events: "data: {json}" lines, then "data: [DONE]"."""
        size, held = 0, b""
        # As it arrives: whole pieces when the service sends pieces, else by the byte.
        for piece in r.iter_content(None if getattr(r.raw, "chunked", False) else 1):
            if self.stopped:
                return
            size += len(piece)
            if size > REPLY_BYTES:
                raise ModelError(e.BAD_REPLY, "the answer never ended")
            *lines, held = (held + piece).split(b"\n")
            for line in lines:
                if self._event(line):
                    return
        self._event(held)                       # a last line without its line end

    def _event(self, line: bytes) -> bool:
        """Hand over one line's JSON; True at the end of the answer."""
        line = line.strip()
        if not line.startswith(b"data:"):
            return False
        data = line[5:].strip()
        if data == b"[DONE]":
            return True
        if data:
            try:
                self._item(json.loads(data))
            except ValueError:
                raise ModelError(e.DROPPED if self.started else e.BAD_REPLY) from None
        return False


# ---- what went wrong ---------------------------------------------------------------
def _limited(r, most: int) -> bytes:
    out = b""
    for piece in r.iter_content(64 * 1024):
        out += piece
        if len(out) > most:
            raise ModelError(e.BAD_REPLY, "the answer never ended")
    return out


def _said(r) -> str:
    """The service's own words about an error: short, and without secrets."""
    try:
        text = b"".join(p for _, p in zip(range(ERROR_BYTES // 4096), r.iter_content(4096)))
    except (requests.RequestException, OSError):
        return ""
    if "text/html" in (r.headers.get("Content-Type") or "").lower():
        return ""
    text = text.decode("utf-8", "replace")
    try:
        data = json.loads(text)
    except ValueError:
        return words(text)
    return words(message_in(data) or text)


def message_in(data) -> str:
    """The message in an error object, in the shapes services use."""
    if isinstance(data, dict):
        for key in ("error", "message", "detail", "msg"):
            found = message_in(data.get(key))
            if found:
                return found
    if isinstance(data, list) and data:
        return message_in(data[0])
    return data if isinstance(data, str) else ""


def words(text: str) -> str:
    text = " ".join(redact(text).split())
    return text if len(text) <= 300 else text[:297] + "..."


_LARGE = ("context length", "context_length", "context window", "maximum context",
          "too many tokens", "too long", "exceeds the available context")


def refusal(r) -> ModelError:
    """The error for an answer that isn't a 200."""
    code = r.status_code
    if code < 400:
        return ModelError(e.REDIRECT, words(r.headers.get("Location") or ""))
    said = _said(r)
    low = said.lower()
    if code == 401:
        return ModelError(e.KEY_REFUSED, said)
    if code == 403:
        return ModelError(e.FORBIDDEN, said)
    if code == 404:
        return ModelError(e.NO_MODEL if "model" in low else e.NO_SERVICE, said)
    if code == 405:
        return ModelError(e.NO_SERVICE, said)
    if code == 413 or (code in (400, 422) and any(x in low for x in _LARGE)):
        return ModelError(e.TOO_LARGE, said)
    if code == 429:
        try:
            after = max(0.0, float(r.headers.get("Retry-After", "")))
        except ValueError:
            after = None
        return ModelError(e.BUSY, said, after)
    if code >= 500:
        return ModelError(e.SERVER, said or f"status {code}")
    return ModelError(e.REFUSED, said or f"status {code}")


def failure(exc: Exception, started: bool) -> Exception:
    """The error for a request that broke. Anything unknown stays as it is, so it is
    reported as a fault in Painter."""
    if started and isinstance(exc, (requests.RequestException, OSError)):
        return ModelError(e.DROPPED)
    if isinstance(exc, requests.exceptions.SSLError):
        return ModelError(e.CERTIFICATE)
    if isinstance(exc, requests.exceptions.ConnectTimeout):
        return ModelError(e.UNREACHABLE)
    if isinstance(exc, requests.Timeout):
        return ModelError(e.TIMED_OUT)
    if isinstance(exc, requests.ConnectionError):
        if "Read timed out" in str(exc):
            return ModelError(e.TIMED_OUT)
        never = ("NewConnectionError", "NameResolutionError", "ProxyError",
                 "Failed to establish", "Cannot connect")
        text = repr(exc)
        return ModelError(e.UNREACHABLE if any(x in text for x in never) else e.LOST)
    if isinstance(exc, (requests.RequestException, OSError)):
        return ModelError(e.LOST)
    return exc
