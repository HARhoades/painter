"""What changed between two versions of a quiz or question, in words a person
reads, not payload paths: "the question text: “…clean the values.” became
“…clean every value.”" rather than "entry.item_body". No I/O.

Used by the push plan for each side of a change: what Painter changed since
the last push (the draft against what was pushed) and what was changed in
Canvas (Canvas now against what it held after the push).
"""
from __future__ import annotations

from datetime import datetime
import difflib

from painter.qti.builder import strip_html

# A payload path -> what it is, in words.
NAMES = {
    # the quiz
    "title": "the title",
    "instructions": "the instructions",
    "points_possible": "the points",
    "due_at": "the due date",
    "unlock_at": "the available-from date",
    "lock_at": "the until date",
    "grading_type": "how it's graded",
    "assignment_group_id": "the gradebook group",
    "published": "whether it's published",
    "quiz_settings.shuffle_questions": "shuffling the questions",
    "quiz_settings.shuffle_answers": "shuffling the answers",
    "quiz_settings.has_time_limit": "the time limit",
    "quiz_settings.session_time_limit_in_seconds": "the time limit",
    "quiz_settings.multiple_attempts": "the attempts allowed",
    "quiz_settings.one_at_a_time_type": "one question at a time",
    "quiz_settings.allow_backtracking": "going back to earlier questions",
    "quiz_settings.calculator_type": "the calculator",
    "quiz_settings.require_student_access_code": "the access code",
    "quiz_settings.student_access_code": "the access code",
    "quiz_settings.filter_ip_address": "the IP filter",
    "quiz_settings.filters": "the IP filter",
    "quiz_settings.result_view_settings": "what students see after submitting",
    # a question
    "position": "its place in the quiz",
    "entry.title": "the question's title",
    "entry.item_body": "the question text",
    "entry.interaction_data": "the answer options",
    "entry.scoring_data": "the correct answer",
    "entry.scoring_algorithm": "how it's scored",
    "entry.feedback": "the feedback",
    "entry.answer_feedback": "the feedback on each answer",
    "entry.properties": "the question's options (shuffling, word limits and the like)",
    "entry.calculator_type": "the calculator",
    "entry.interaction_type_slug": "the question type",
}
DATES = {"due_at", "unlock_at", "lock_at"}
HTML = {"instructions", "entry.item_body"}
SNIPPET = 10                     # words shown either side of a change in text
NESTED = ("entry", "quiz_settings")


def name_of(path: str) -> str:
    """Words for a payload path, by the nearest part with a name
    ("entry.interaction_data.choices.0.item_body" is the answer options); an
    unknown one is spelled out from its key."""
    parts = path.split(".")
    for n in range(len(parts), 0, -1):
        if ".".join(parts[:n]) in NAMES:
            return NAMES[".".join(parts[:n])]
    key = next((p for p in reversed(parts) if not p.isdigit()), path).replace("_", " ")
    return f"“{key}” (a detail Canvas keeps)"


def changes(new: dict | None, old: dict | None) -> list[str]:
    """One sentence per part that differs, new against old. The same thing
    (the time limit's two keys) is said once."""
    out: list[str] = []
    found = _differing(new or {}, old or {})
    paths = {p for p, _, _ in found}
    for path, a, b in found:
        if path.endswith("has_time_limit") and \
                "quiz_settings.session_time_limit_in_seconds" in paths:
            continue                    # "from no limit to 45 min" says it better
        line = f"{name_of(path)}: {_describe(path, a, b)}"
        if not any(x.startswith(name_of(path) + ":") for x in out):
            out.append(line)
    return out


def _differing(new: dict, old: dict, prefix: str = "") -> list[tuple]:
    out = []
    for key in sorted(set(new) | set(old)):
        a, b, path = new.get(key), old.get(key), prefix + key
        if a == b:
            continue
        if key in NESTED and not prefix and isinstance(a, dict) and isinstance(b, dict):
            out += _differing(a, b, path + ".")
        else:
            out.append((path, a, b))
    return out


def _describe(path: str, new, old) -> str:
    if path in DATES:
        return f"from {_date(old)} to {_date(new)}"
    if path in HTML or (isinstance(new, str) and isinstance(old, str) and "<" in new + old):
        return text_change(old or "", new or "")
    if path.endswith("session_time_limit_in_seconds"):
        return f"from {_minutes(old)} to {_minutes(new)}"
    if isinstance(new, (dict, list)) or isinstance(old, (dict, list)):
        return _nested_change(old, new)
    return f"from {_value(old)} to {_value(new)}"


def _value(v) -> str:
    if v is None or v == "":
        return "not set"
    if isinstance(v, bool):
        return "on" if v else "off"
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    text = str(v).replace("_", " ")
    return f"“{text[:60]}{'…' if len(text) > 60 else ''}”" if isinstance(v, str) else text


def _minutes(seconds) -> str:
    if not seconds:
        return "no limit"
    return f"{int(seconds) // 60} min"


def _date(value) -> str:
    """A UTC date from Canvas or the draft, in this computer's time zone."""
    if not value:
        return "none"
    try:
        d = datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone()
    except ValueError:
        return str(value)
    return d.strftime("%a %d %b %Y, %H:%M").replace(" 0", " ", 1)


def _words(html_text: str) -> list[str]:
    return strip_html(html_text).split()


def text_change(old_html: str, new_html: str) -> str:
    """How rich text changed: the first changed words with a little context,
    and how many other places changed; "formatting only" when the words are
    the same."""
    a, b = _words(old_html), _words(new_html)
    if a == b:
        return "formatting only (the words are the same)"
    ops = [op for op in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes()
           if op[0] != "equal"]
    tag, i1, i2, j1, j2 = ops[0]
    start = max(0, i1 - 3)                      # up to three words of context before
    before = " ".join(a[start:i1])
    lead = ("…" if start else "") + (f"{before} " if before else "")

    def span(words, lo, hi):
        part = words[lo:hi][:SNIPPET]
        return " ".join(part) + ("…" if hi - lo > SNIPPET else "")
    where = f" after “{lead.strip()}”" if before else " at the start" if a else ""
    if tag == "insert":
        text = f"added “{span(b, j1, j2)}”{where}"
    elif tag == "delete":
        text = f"removed “{span(a, i1, i2)}”{where}"
    else:
        text = f"“{lead}{span(a, i1, i2)}” became “{lead}{span(b, j1, j2)}”"
    more = len(ops) - 1
    return text + (f", and {more} other place{'s' * (more != 1)}" if more else "")


def _texts(v) -> list[str]:
    """Every piece of text in a nested value, stripped of tags."""
    if isinstance(v, str):
        t = " ".join(_words(v))
        return [t] if t and not _looks_like_id(t) else []
    if isinstance(v, dict):
        return [t for x in v.values() for t in _texts(x)]
    if isinstance(v, list):
        return [t for x in v for t in _texts(x)]
    return []


def _looks_like_id(t: str) -> bool:
    return " " not in t and len(t) >= 8 and any(c.isdigit() for c in t) and "-" in t


def _nested_change(old, new) -> str:
    """For answer options and the like: the texts added and removed, if any."""
    a, b = _texts(old), _texts(new)
    gone = [t for t in a if t not in b]
    came = [t for t in b if t not in a]

    def quote(ts):
        shown = ", ".join(f"“{t[:40]}{'…' if len(t) > 40 else ''}”" for t in ts[:2])
        return shown + (f" and {len(ts) - 2} more" if len(ts) > 2 else "")
    if gone and came and len(gone) == len(came) == 1:
        return f"“{gone[0][:50]}” became “{came[0][:50]}”"
    parts = ([f"removed {quote(gone)}"] if gone else []) + \
        ([f"added {quote(came)}"] if came else [])
    return "; ".join(parts) if parts else "changed (settings, not wording)"
