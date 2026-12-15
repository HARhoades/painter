"""Access windows: the quiz open at other times for some sections. No I/O here.

The draft's own dates (doc["dates"]) are the quiz's window for everyone. Each
further window (doc["windows"]) gives its own available-from, due and until
dates to the sections it names, for example a second test window for the
afternoon sections:

    {"id": "…", "name": "Second window", "sections": ["A3-8", "A4-8"],
     "unlock_at": "2026-12-02T13:00:00Z", "due_at": None, "lock_at": "…"}

Canvas has one way to give some students other dates: assignment overrides,
one per section. So a push turns each window into one override per section
it names, matched to the course's sections by name (a draft can go to
several courses, and each has its own section ids). A name the course
doesn't have is reported and skipped. Students not in any window's sections
keep the quiz's own dates.

The course record keeps which override Painter made for which section
(binding["overrides"]: section id -> override id), so a later push updates or
removes only those. An override made in Canvas for a section a window names
is taken over (its dates replaced); other overrides are left alone.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from painter.quiz.document import DATE_KEYS, parse_when, utc_text
from painter.quiz.types._shared import new_id

DATE_NAMES = dict(zip(DATE_KEYS, ("available from", "due", "until")))


def new_window(n: int) -> dict:
    return {"id": new_id(), "name": f"Window {n}", "sections": [],
            **{k: None for k in DATE_KEYS}}


def windows(doc: dict) -> list[dict]:
    w = doc.get("windows")
    return w if isinstance(w, list) else []


def section_names(text: str) -> list[str]:
    """Sections as typed, separated by commas, in order, once each."""
    out: list[str] = []
    for part in str(text or "").split(","):
        name = part.strip()
        if name and name.casefold() not in (x.casefold() for x in out):
            out.append(name)
    return out


def dates_problems(dates: dict, subject: str = "the quiz", of: str = "") -> list[str]:
    """Available from <= due <= until, and each one a date and time.
    subject: what is due ("the quiz"); of: added after "the due date"."""
    out, when = [], {}
    for key, name in DATE_NAMES.items():
        if dates.get(key) and parse_when(dates[key]) is None:
            out.append(f"the {name} date{of} is not a date and time")
        when[key] = parse_when(dates.get(key))
    un, due, lock = (when[k] for k in DATE_KEYS)
    if un and due and un > due:
        out.append(f"{subject} is due before it is available")
    if due and lock and due > lock:
        out.append(f"{subject} is due after it closes (until)")
    if un and lock and un >= lock:
        out.append(f"{subject} closes before it opens")
    return out


def window_problems(doc: dict) -> list[tuple[str, bool]]:
    """(message, blocks the push) for each problem with the windows."""
    found: list[tuple[str, bool]] = []
    seen: dict[str, str] = {}
    for n, w in enumerate(windows(doc), start=1):
        if not isinstance(w, dict):
            found.append((f"access window {n} can't be read", True))
            continue
        name = str(w.get("name") or "").strip() or f"window {n}"
        sections = [str(s).strip() for s in w.get("sections") or [] if str(s).strip()]
        if not sections:
            found.append((f"access window {name!r} names no sections: add the sections "
                          "it is for, or remove it", True))
        if not any(w.get(k) for k in DATE_KEYS):
            found.append((f"access window {name!r} has no dates", True))
        found += [(m, True) for m in dates_problems(w, f"access window {name!r}",
                                                    f" of access window {name!r}")]
        for s in sections:
            other = seen.get(s.casefold())
            if other is not None:
                found.append((f"section {s!r} is in two access windows ({other!r} and "
                              f"{name!r}); Canvas gives a section one set of dates", True))
            else:
                seen[s.casefold()] = name
    return found


# ---- turning windows into Canvas overrides -------------------------------------
@dataclass
class OverrideAction:
    kind: str                       # "create" | "update" | "delete"
    section_id: str
    section: str                    # its name, for messages
    window: str = ""                # the window's name ("" when deleting)
    dates: dict = field(default_factory=dict)      # DATE_KEYS -> UTC text or None
    override_id: str | None = None
    adopted: bool = False           # an override made in Canvas, taken over


@dataclass
class WindowPlan:
    actions: list[OverrideAction] = field(default_factory=list)
    missing: list[tuple[str, str]] = field(default_factory=list)   # (window, section)
    wanted: dict = field(default_factory=dict)     # section id -> dates (for verifying)


def _norm(value) -> str | None:
    d = parse_when(value)
    return utc_text(d) if d else None


def same_dates(a: dict, b: dict) -> bool:
    return all(_norm(a.get(k)) == _norm(b.get(k)) for k in DATE_KEYS)


def plan_overrides(doc: dict, sections: list[dict], overrides: list[dict],
                   owned: dict) -> WindowPlan:
    """What a push does with the course's overrides.
    sections: the course's sections ({"id", "name"}); overrides: the quiz's
    assignment overrides in Canvas; owned: section id -> override id that
    Painter made (the course record)."""
    plan = WindowPlan()
    by_name = {str(s.get("name") or "").strip().casefold(): s for s in sections}
    for w in windows(doc):
        name = str(w.get("name") or "").strip() or "an access window"
        for s in w.get("sections") or []:
            hit = by_name.get(str(s).strip().casefold())
            if hit is None:
                plan.missing.append((name, str(s).strip()))
                continue
            sid = str(hit["id"])
            if sid not in plan.wanted:      # in two windows: the checks block the push
                plan.wanted[sid] = (name, hit.get("name") or str(s),
                                    {k: _norm(w.get(k)) for k in DATE_KEYS})
    in_canvas = {str(o.get("course_section_id")): o for o in overrides
                 if o.get("course_section_id") is not None}
    for sid, (window, section, dates) in plan.wanted.items():
        have = in_canvas.get(sid)
        if have is None:
            plan.actions.append(OverrideAction("create", sid, section, window, dates))
        elif not same_dates(dates, have):
            plan.actions.append(OverrideAction(
                "update", sid, section, window, dates, str(have["id"]),
                adopted=str(owned.get(sid)) != str(have["id"])))
    for sid, oid in owned.items():
        have = in_canvas.get(str(sid))
        if str(sid) not in plan.wanted and have is not None and str(have["id"]) == str(oid):
            plan.actions.append(OverrideAction("delete", str(sid),
                                               have.get("title") or f"section {sid}",
                                               override_id=str(oid)))
    plan.wanted = {sid: dates for sid, (_, _, dates) in plan.wanted.items()}
    return plan


def describe(action: OverrideAction) -> str:
    """One line for the push plan."""
    if action.kind == "delete":
        return f"- remove the access window for {action.section}"
    span = ", ".join(f"{DATE_NAMES[k]} {v[:16].replace('T', ' ')} UTC"
                     for k, v in action.dates.items() if v) or "no dates"
    verb = "+ give" if action.kind == "create" else "~ change"
    extra = " (replacing dates set in Canvas)" if action.adopted else ""
    return f"{verb} {action.section} access window {action.window!r}: {span}{extra}"
