"""Look again at grades that were sent but couldn't be confirmed. Reads Canvas
only: nothing is ever sent from here.

It works from the post log's rows, so it can finish what an earlier run left
open (Painter closed, or the connection dropped) without the grade files. The
log is brought up to date with what Canvas holds now.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

from painter.errors import InvalidInput
from painter.events import NULL, Reporter, watches_canvas
from painter.services.grade_check import UNCHECKED, late_note, outcome
from painter.services.grade_files import GradeEntry
from painter.services.grading import PlannedGrade, PostResult, _grade_before, verify_posted
from painter.storage import pending_posts
from painter.storage.tabular import CsvError, read_records, write_csv

NEEDED = {"file", "course_id", "assignment_id", "user_id", "grade_sent", "comment_sent",
          "problems"}


def was_sent(row: dict) -> bool:
    return bool(row.get("grade_sent") or row.get("comment_sent"))


def _fields(row: dict) -> dict[str, str]:
    """What the row says was sent, as the post sent it."""
    f = {}
    if row.get("grade_sent") == "EXCUSED":
        f["excuse"] = "true"
    elif row.get("grade_sent"):
        f["posted_grade"] = str(row["grade_sent"])
    if row.get("comment_sent"):
        f["text_comment"] = row["comment_sent"]
    return f


def _checked(row: dict, sub: dict | None, assignment: dict) -> dict:
    it = PlannedGrade(GradeEntry(0, row.get("student") or "", str(row["user_id"]), "", ""),
                      int(row["user_id"]), row.get("student") or "", _fields(row), "")
    problems = verify_posted(it, sub, assignment.get("grading_type") or "points",
                             assignment.get("points_possible"))
    if problems and row.get("job_state") == "not sent":
        problems = [row["problems"]]                 # still true, and says why
    sub = sub or {}
    return {**row, "canvas_grade_after": _grade_before(sub),
            "canvas_entered_score_after": sub.get("entered_score", ""),
            "canvas_score_after": sub.get("score", ""),
            "result": outcome(problems), "problems": "; ".join(problems),
            "note": late_note(sub)}


@watches_canvas()
def recheck_rows(canvas, rows: list[dict], reporter: Reporter = NULL) -> list[dict]:
    """The same rows, those with a problem compared with Canvas as it is now."""
    open_rows = [r for r in rows if r.get("problems") and was_sent(r)]
    out = {}
    for course, aid in sorted({(int(r["course_id"]), int(r["assignment_id"]))
                               for r in open_rows}):
        assignment = canvas.assignment(course, aid)
        subs = {s.get("user_id"): s for s in canvas.submissions_with_comments(course, aid)}
        for r in open_rows:
            if (int(r["course_id"]), int(r["assignment_id"])) == (course, aid):
                out[id(r)] = _checked(r, subs.get(int(r["user_id"])), assignment)
                reporter.progress(len(out), len(open_rows), r.get("student") or "")
    return [out.get(id(r), r) for r in rows]


def _save(rows: list[dict], log: Path | None) -> None:
    if log is not None and rows:
        write_csv(log, list(rows[0].keys()), rows)


def recheck_post(canvas, result: PostResult, reporter: Reporter = NULL) -> PostResult:
    """A post's result, looked at again; its log is updated if it can be."""
    rows = recheck_rows(canvas, result.rows, reporter)
    try:
        _save(rows, result.log_path)
    except OSError as exc:
        reporter.warning(f"Could not update the log {result.log_path}: {exc}")
    return replace(result, rows=rows, failed=sum(1 for r in rows if r["problems"]))


def recheck_log(canvas, log: Path, reporter: Reporter = NULL) -> PostResult:
    """The same, from a post log on disk."""
    return recheck_post(canvas, read_post_log(log), reporter)


def read_post_log(log: Path) -> PostResult:
    log = Path(log)
    try:
        columns, rows = read_records(log)
        for r in rows:
            for k in ("user_id", "course_id", "assignment_id"):
                r[k] = int(r[k])
    except (OSError, UnicodeDecodeError, CsvError, KeyError, TypeError, ValueError) as exc:
        raise InvalidInput(f"{log.name} can't be read as a post log ({exc})") from None
    if not NEEDED <= set(columns):
        raise InvalidInput(f"{log.name} isn't a post log")
    return PostResult(rows, log, sum(1 for r in rows if r["problems"]))


# ---- posts a run left open --------------------------------------------------------
@dataclass
class OpenPost:
    """A post Painter began and never saw confirmed."""
    marker: Path
    log: Path
    started: str
    files: list[str] = field(default_factory=list)
    names: list[str] = field(default_factory=list)     # assignments
    keys: list[tuple[int, int]] = field(default_factory=list)
    unknown: int = 0                                    # updates not confirmed

    @property
    def when(self) -> str:
        try:
            return f"{datetime.fromisoformat(self.started):%d %b, %H:%M}"
        except ValueError:
            return self.started


def begin_post(folder: Path, host: str, plans, log: Path, started: datetime) -> Path | None:
    """Note that a post is under way (ids and paths only: no names or grades)."""
    return pending_posts.write(folder, {
        "host": host, "log": str(log), "started": started.isoformat(timespec="seconds"),
        "files": [str(p.source.path) for p in plans.plans],
        "assignments": [[p.course_id, p.assignment["id"], p.assignment.get("name") or ""]
                        for p in plans.plans]})


def settled(result: PostResult) -> bool:
    """Nothing left to find out (what's wrong is known, and shown)."""
    return not any((r.get("problems") or "").startswith(UNCHECKED) for r in result.rows)


def open_posts(folder: Path, host: str) -> list[OpenPost]:
    """Posts to this Canvas with something still unknown. Notes with nothing
    behind them (no log was written, or it has since been settled) are removed."""
    out = []
    for marker, data in pending_posts.read_all(folder):
        if data.get("host") != host:
            continue
        log = Path(data.get("log") or "")
        try:
            result = read_post_log(log)
        except InvalidInput:
            if not log.exists():
                pending_posts.remove(marker)
            continue
        if settled(result):
            pending_posts.remove(marker)
            continue
        rows = data.get("assignments") or []
        out.append(OpenPost(marker, log, str(data.get("started") or ""),
                            list(data.get("files") or []),
                            sorted({str(a[2]) for a in rows if a[2]}),
                            [(int(a[0]), int(a[1])) for a in rows],
                            sum(1 for r in result.rows
                                if (r.get("problems") or "").startswith(UNCHECKED))))
    return out
