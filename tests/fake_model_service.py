"""A model service on this computer, for tests: real HTTP, no model.

FakeService(format) answers in one request format. `how` picks what happens to the
next requests; every request is kept in .got. A new adapter adds its format's
answers to FORMATS, and tests/test_llm_adapters.py runs against it too.
"""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading

WORDS = ["Here ", "is ", "the ", "answer: ", "caf\u00e9."]
TEXT = "".join(WORDS)


class OpenAIChat:
    """Chat completions."""
    models_path, send_path = "/v1/models", "/v1/chat/completions"
    done = "data: [DONE]\n\n"

    @staticmethod
    def models() -> dict:
        return {"data": [{"id": "small", "max_model_len": 32000}, {"id": "Big"},
                         {"id": "asleep", "context_length": True}, {"no": "id"}]}

    @staticmethod
    def pieces(reason="stop", usage=True) -> list[dict]:
        base = {"id": "req-7", "model": "small-2026"}
        out = [{**base, "choices": [{"delta": {"role": "assistant", "content": ""}}]}]
        out += [{**base, "choices": [{"delta": {"content": w}}]} for w in WORDS]
        if reason:
            out.append({**base, "choices": [{"delta": {}, "finish_reason": reason}]})
        if usage:
            out.append({**base, "choices": [], "usage": OpenAIChat.usage()})
        return out

    @staticmethod
    def usage() -> dict:
        return {"prompt_tokens": 40, "completion_tokens": 9,
                "prompt_tokens_details": {"cached_tokens": 32},
                "completion_tokens_details": {"reasoning_tokens": 4}}

    @staticmethod
    def whole() -> dict:
        return {"id": "req-7", "model": "small-2026", "usage": OpenAIChat.usage(),
                "choices": [{"message": {"role": "assistant", "content": TEXT},
                             "finish_reason": "stop"}]}

    @staticmethod
    def error(message: str) -> dict:
        return {"error": {"message": message, "type": "x"}}

    cut_off = "length"
    no_such_model = "model 'nope' not found"
    too_large = "This model's maximum context length is 4096 tokens."


FORMATS = {"openai-chat": OpenAIChat}


class FakeService:
    def __init__(self, fmt: str = "openai-chat", tls=None):
        self.format, self.tls = FORMATS[fmt], tls
        self.how = "stream"
        self.got: list[dict] = []
        self.plan: list[str] = []            # one way per request, before `how`
        self.go_on = threading.Event()       # lets a "silent" or "slow" answer finish

        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def do_GET(self):
                outer._handle(self, None)

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                outer._handle(self, json.loads(self.rfile.read(n) or b"{}"))

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        if tls:
            self.server.socket = tls.wrap_socket(self.server.socket, server_side=True)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def address(self) -> str:
        return f"{'https' if self.tls else 'http'}://localhost:{self.server.server_port}/v1"

    def close(self):
        self.go_on.set()
        self.server.shutdown()
        self.server.server_close()

    # ---- answering ----
    def _handle(self, h, body):
        self.got.append({"path": h.path, "headers": dict(h.headers), "body": body})
        how = self.plan.pop(0) if self.plan else self.how
        if h.path == self.format.models_path and how in ("stream", "whole"):
            return self._json(h, 200, self.format.models())
        getattr(self, "_" + how)(h)

    @staticmethod
    def _json(h, status, data, headers=()):
        raw = data if isinstance(data, bytes) else json.dumps(data).encode()
        h.send_response(status)
        h.send_header("Content-Type", "application/json")
        h.send_header("Content-Length", str(len(raw)))
        for k, v in headers:
            h.send_header(k, v)
        h.end_headers()
        h.wfile.write(raw)

    def _events(self, h, pieces, end=True, chunked=True, wait_after=None):
        h.send_response(200)
        h.send_header("Content-Type", "text/event-stream; charset=utf-8")
        h.send_header(*(("Transfer-Encoding", "chunked") if chunked else
                        ("Connection", "close")))
        h.end_headers()

        def write(text):
            raw = text.encode()
            h.wfile.write(b"%X\r\n%s\r\n" % (len(raw), raw) if chunked else raw)
            h.wfile.flush()
        write(": a comment\n\n")
        for n, piece in enumerate(pieces):
            if n == 1:
                write("event: message\r\n")
            # ensure_ascii off, so a letter can be split between two reads
            write(f"data: {json.dumps(piece, ensure_ascii=False)}\n\n")
            if wait_after == n:
                self.go_on.wait(20)
        if end:
            write(self.format.done)
        if chunked and end:
            h.wfile.write(b"0\r\n\r\n")
        h.close_connection = True

    def _stream(self, h):
        self._events(h, self.format.pieces())

    def _stream_plain(self, h):
        self._events(h, self.format.pieces(), chunked=False)

    def _whole(self, h):
        self._json(h, 200, self.format.whole())

    def _no_usage(self, h):
        self._events(h, self.format.pieces(usage=False))

    def _cut_off(self, h):
        self._events(h, self.format.pieces(self.format.cut_off))

    def _dropped(self, h):
        self._events(h, self.format.pieces(None, False)[:4], end=False)
        h.connection.close()

    def _slow(self, h):
        self._events(h, self.format.pieces(), wait_after=2)

    def _silent(self, h):
        self.go_on.wait(20)
        self._stream(h)

    def _hang_up(self, h):
        h.connection.close()
        h.close_connection = True

    def _error_inside(self, h):
        self._events(h, [self.format.error("out of memory")])

    def _bad_key(self, h):
        sent = next((v for k, v in h.headers.items() if k.lower() in
                     ("authorization", "x-api-key", "x-own")), "")
        self._json(h, 401, self.format.error(f"Incorrect API key provided: {sent}"))

    def _forbidden(self, h):
        self._json(h, 403, self.format.error("not for you"))

    def _no_model(self, h):
        self._json(h, 404, self.format.error(self.format.no_such_model))

    def _no_service(self, h):
        self._json(h, 404, b"404 page not found")

    def _too_large(self, h):
        self._json(h, 400, self.format.error(self.format.too_large))

    def _odd(self, h):
        self._json(h, 400, self.format.error("temperature must be a number"))

    def _busy(self, h):
        self._json(h, 429, self.format.error("slow down"), [("Retry-After", "3")])

    def _broken(self, h):
        self._json(h, 503, b"oops")

    def _redirect(self, h):
        h.send_response(307)
        h.send_header("Location", self.elsewhere)
        h.send_header("Content-Length", "0")
        h.end_headers()

    def _web_page(self, h):
        raw = b"<html><title>Sign in</title></html>"
        h.send_response(200)
        h.send_header("Content-Type", "text/html")
        h.send_header("Content-Length", str(len(raw)))
        h.end_headers()
        h.wfile.write(raw)

    def _not_json(self, h):
        self._json(h, 200, b"hello")

    def _other_json(self, h):
        self._json(h, 200, {"hello": "there"})
