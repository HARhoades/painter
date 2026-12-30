"""What can go wrong between Painter and a model, in words. No I/O."""
from __future__ import annotations

from painter.errors import PainterError

KEY_REFUSED, FORBIDDEN, NO_KEY = "key_refused", "forbidden", "no_key"
NO_MODEL, NO_SERVICE, WEB_PAGE = "no_model", "no_service", "web_page"
UNREACHABLE, CERTIFICATE, REDIRECT = "unreachable", "certificate", "redirect"
TIMED_OUT, LOST, DROPPED = "timed_out", "lost", "dropped"
TOO_LARGE, BUSY, REFUSED = "too_large", "busy", "refused"
SERVER, BAD_REPLY = "server", "bad_reply"

# Failures before anything was sent.
NEVER_SENT = (NO_KEY, UNREACHABLE, CERTIFICATE)

# kind -> (title, what to do)
WORDS = {
    KEY_REFUSED: ("The service didn't accept the key",
                  "Check the key, and which header it goes in."),
    FORBIDDEN: ("The service says this isn't allowed",
                "The key may not have access to this model."),
    NO_KEY: ("No key is saved for this connection",
             "Edit the connection and enter its key. If its address changed, the key has to "
             "be entered again."),
    NO_MODEL: ("The service doesn't have this model",
               "Check the model's name; Get the list shows the names it offers."),
    NO_SERVICE: ("There's no model service at this address",
                 "Check the address. Many end in /v1, such as http://localhost:11434/v1."),
    WEB_PAGE: ("The address answered with a web page",
               "That may be a sign-in page, or the service's website rather than its API "
               "address."),
    UNREACHABLE: ("The service can't be reached",
                  "Check the address, that the service is running, and that you're on the "
                  "network it needs."),
    CERTIFICATE: ("The service's certificate isn't trusted",
                  "Painter won't send anything until it is. If the service belongs to your "
                  "organization, its certificate may need to be installed on this computer."),
    REDIRECT: ("The service tried to send Painter to another address",
               "Painter doesn't follow, because your key would go along. If the service has "
               "moved, change the connection's address."),
    TIMED_OUT: ("The model took too long to answer",
                "It may still be working. A larger wait time can be set on the connection."),
    LOST: ("The connection was lost before an answer came",
           "The model may have worked on it all the same. Painter doesn't send it again by "
           "itself."),
    DROPPED: ("The connection was lost part-way through the answer", "Try again."),
    TOO_LARGE: ("This is more than the model can take in",
                "Send less, or use a model with a larger context window."),
    BUSY: ("The service is too busy, or a limit was reached", "Try again in a while."),
    REFUSED: ("The service refused the request", ""),
    SERVER: ("The service had a problem of its own", "Try again later."),
    BAD_REPLY: ("The answer wasn't in the format Painter expected",
                "Check the connection's request format."),
}


class ModelError(PainterError):
    """detail: what the service itself said, already cleaned of secrets."""

    def __init__(self, kind: str, detail: str = "", retry_after: float | None = None):
        self.kind, self.detail, self.retry_after = kind, detail, retry_after
        self.title, self.advice = WORDS[kind]
        super().__init__(". ".join(x for x in (self.title, self.body) if x))

    @property
    def body(self) -> str:
        said = f"It said: {self.detail}" if self.detail else ""
        return "\n".join(x for x in (self.advice, said) if x)
