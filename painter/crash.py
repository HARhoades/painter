"""Crash reports and the error log: unexpected errors, saved where the user (or
whoever helps them) can find them. Shared by every front end. Access tokens and
the signatures in download links are removed first, so a report can be sent on.
A key of any other shape is removed too, once hide() has been told of it."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
import re
import traceback

from painter.config import app_data_dir

LOG_FILE = "painter.log"
KEEP_REPORTS = 50
LOG_LIMIT = 512 * 1024             # then it becomes painter.log.1 and a new one starts

_SECRETS = (
    (re.compile(r"(?i)\b(bearer\s+)[^\s'\",;)]+"), r"\1[removed]"),
    (re.compile(r"(?i)((?:access_token|api_token|token|verifier|signature|x-amz-[a-z-]+|"
                r"policy|key-pair-id|sf_verifier|jwt|password|awsaccesskeyid|api[_-]?key)"
                r"['\"]?\s*[=:]\s*['\"]?)[^\s&'\",)}\]]+"), r"\1[removed]"),
    (re.compile(r"\b\d{1,6}~[A-Za-z0-9]{20,}"), "[token removed]"),      # a Canvas token
)


_hidden: set[str] = set()          # keys in use, whatever they look like


def hide(secret: str) -> None:
    """Take this out of everything written from now on."""
    if len(secret or "") >= 4:
        _hidden.add(secret)


def redact(text: str) -> str:
    for secret in _hidden:
        text = text.replace(secret, "[removed]")
    for pattern, new in _SECRETS:
        text = pattern.sub(new, text)
    return text


def crash_text(exc: BaseException) -> str:
    return redact("".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))


def logs_dir() -> Path:
    return app_data_dir() / "logs"


def write_crash_report(exc: BaseException, header: str) -> Path | None:
    """app_data_dir()/logs/crash_<time>.txt, or None if it can't be written."""
    try:
        logs = logs_dir()
        logs.mkdir(parents=True, exist_ok=True)
        base, n = f"crash_{datetime.now():%Y%m%d_%H%M%S}", 1
        path = logs / f"{base}.txt"
        while path.exists():
            n += 1
            path = logs / f"{base}-{n}.txt"
        for old in sorted(logs.glob("crash_*.txt"))[:-(KEEP_REPORTS - 1)]:
            old.unlink(missing_ok=True)
        path.write_text(f"{redact(header)}\n\n{crash_text(exc)}", encoding="utf-8")
    except OSError:
        return None
    return path


def log_error(exc: BaseException) -> None:
    """Add one error to logs/painter.log. Never raises: it's the last resort."""
    try:
        path = logs_dir() / LOG_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.stat().st_size > LOG_LIMIT:
            path.replace(path.with_name(LOG_FILE + ".1"))
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}  {crash_text(exc)}\n")
    except Exception:              # noqa: BLE001
        pass
