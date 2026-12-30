"""When each student submitted, and how late (grading G11). Offline from the
download's manifest.csv; from Canvas when connected and asked ("Check Canvas").
Never writes to Canvas.

The manifest's due date is each student's effective one (student override,
section override, else everyone's: domain/duedates.DueDates); Canvas's
submissions carry the same as `cached_due_date`. `seconds_late` is Canvas's own
figure, which already uses that date.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from painter.errors import Cancelled
from painter.domain.duedates import fmt_ts
from painter.domain.run_report import late_minutes
from painter.storage.tabular import read_records

NOT_LATE = ("excused", "extended")      # Canvas's late_policy_status: no penalty


@dataclass
class LateFacts:
    user_id: int
    submitted_at: str = ""           # as shown, in `zone`
    due_at: str = ""
    due_source: str = ""             # everyone, section override, student override, Canvas
    seconds_late: int | None = None
    status: str = ""                 # Canvas's late_policy_status: late, missing, excused...
    attempt: str = ""
    zone: str = ""                   # the times' zone; "" when the download didn't say
    source: str = "download"         # download | canvas
    as_of: str = ""                  # when these facts were true

    @property
    def excused(self) -> bool:
        return self.status in NOT_LATE

    @property
    def late(self) -> bool:
        return bool(self.seconds_late) and self.seconds_late > 0 and not self.excused

    def basis(self) -> dict:
        """What a decision was based on, kept with it."""
        return {k: getattr(self, k) for k in ("submitted_at", "due_at", "due_source",
                                              "seconds_late", "status", "attempt", "zone",
                                              "source", "as_of")}


def find_manifest(root: Path | None) -> Path | None:
    """manifest.csv at the download root: the folder the Grade screen reads, or above
    it when an assignment or section folder was chosen."""
    if root is None:
        return None
    for folder in (Path(root), *list(Path(root).parents)[:2]):
        if (folder / "manifest.csv").is_file():
            return folder / "manifest.csv"
    return None


def _int(value) -> int | None:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _row_seconds(row: dict) -> int | None:
    """Canvas's seconds_late (new manifests), else from late_by ('1d 2h 5m')."""
    exact = _int(row.get("seconds_late"))
    if exact is not None:
        return exact
    late_by = row.get("late_by") or ""
    if late_by:
        return max(late_minutes(late_by) * 60, 60)
    return 0 if str(row.get("late", "")).lower() in ("false", "0", "") else None


def lateness_for(root: Path | None, assignment_id: int) -> dict[int, LateFacts]:
    """{Canvas user id: facts} from the manifest, the latest attempt per student."""
    path = find_manifest(root)
    if path is None:
        return {}
    try:
        _, rows = read_records(path)
        as_of = datetime.fromtimestamp(path.stat().st_mtime).strftime("download of %d %b %Y")
    except (OSError, ValueError):
        return {}
    out: dict[int, tuple[tuple, LateFacts]] = {}
    for row in rows:
        if _int(row.get("assignment_id")) != assignment_id:
            continue
        uid = _int(row.get("user_id"))
        if uid is None:
            continue
        facts = LateFacts(uid, row.get("submitted_at") or "", row.get("due_at") or "",
                          row.get("due_source") or "", _row_seconds(row),
                          row.get("late_policy_status") or "", str(row.get("attempt") or ""),
                          row.get("timezone") or "", "download", as_of)
        rank = (_int(row.get("attempt")) or 0, facts.submitted_at)
        if uid not in out or rank > out[uid][0]:
            out[uid] = (rank, facts)
    return {uid: f for uid, (_, f) in out.items()}


def facts_from_submissions(subs: list[dict], now: datetime | None = None) -> dict[int, LateFacts]:
    """{user id: facts} from Canvas's submissions, times in this computer's zone."""
    local = (now or datetime.now()).astimezone().tzinfo
    zone = datetime.now(local).tzname() or ""
    as_of = (now or datetime.now()).strftime("Canvas, %d %b %Y %H:%M")
    out = {}
    for sub in subs:
        uid = _int(sub.get("user_id"))
        if uid is None:
            continue
        out[uid] = LateFacts(uid, fmt_ts(sub.get("submitted_at"), local),
                             fmt_ts(sub.get("cached_due_date"), local),
                             "Canvas (the student's own due date)",
                             _int(sub.get("seconds_late")),
                             sub.get("late_policy_status") or
                             ("missing" if sub.get("missing") else ""),
                             str(sub.get("attempt") or ""), zone, "canvas", as_of)
    return out


def check_canvas(canvas, course_id: int, assignment_id: int) -> dict[int, LateFacts]:
    """Fresh facts from Canvas (read only): who resubmitted since the download."""
    return facts_from_submissions(canvas.submissions(course_id, assignment_id))


def canvas_late_policy_on(canvas, course_id: int) -> bool | None:
    """Whether the course has Canvas's own automatic late deduction turned on (it may
    take points off again when grades are posted); None if Canvas won't say."""
    try:
        data = canvas.late_policy(course_id)
    except Cancelled:
        raise
    except Exception:                                  # no permission, old Canvas
        return None
    return bool((data or {}).get("late_submission_deduction_enabled"))


def fresh_from_canvas(canvas, course_id: int, assignment_id: int):
    """Runs on a worker thread: (facts from Canvas, whether Canvas's own late policy
    is on). A clone of the client, so the window's own isn't shared across threads."""
    return (check_canvas(canvas, course_id, assignment_id),
            canvas_late_policy_on(canvas, course_id))
