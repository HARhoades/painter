"""Download run: listings, submission files, manifest and run log."""
from __future__ import annotations

from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor
from concurrent.futures import wait as wait_for_futures
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
import threading
import time

from painter.canvas.client import Canvas
from painter.domain.assignments import assignment_folder, quiz_kind
from painter.domain.duedates import DueDates, fmt_lateness, fmt_ts, parse_tz
from painter.domain.measures import fmt_bytes, fmt_duration, fmt_speed
from painter.domain.naming import attachment_filenames, flat_filename, slug, student_dir_name
from painter.domain.roster import Roster
from painter.domain.selection import Selection
from painter.errors import Cancelled
from painter.events import (
    NULL, AssignmentProgress, ItemDone, LockedReporter, Note, RateLimit, Reporter, Stage,
    StudentStart, emit, watch, watches_canvas,
)
from painter.storage.files import ARCHIVE_SUFFIXES, download, extract, mark_tree
from painter.storage.runlog_xlsx import RunInfo, log_filename, write_run_log
from painter.storage.tabular import read_records, write_csv


def collect_attachments(sub: dict, include_history: bool) -> list[dict]:
    """Attachments for a submission, de-duplicated by attachment id.

    Group assignments repeat the same attachment for every member, and
    resubmissions live in submission_history rather than the top level.
    """
    seen, out = set(), []
    buckets = [sub]
    if include_history:
        buckets += sub.get("submission_history") or []
    for bucket in buckets:
        for att in bucket.get("attachments") or []:
            aid = att.get("id")
            if aid in seen:
                continue
            seen.add(aid)
            out.append(att)
    return out


def write_manifest(path: Path, rows: list[dict]) -> int:
    """Merge this run's rows into manifest.csv, keyed by saved path.

    A run of one assignment or one section no longer erases the rows from
    earlier runs; a file fetched again replaces its old row. Written with a
    BOM like every other CSV here (review finding 13). Returns the row count.
    """
    merged: dict[str, dict] = {}
    columns: list[str] = []
    if path.exists():
        columns, old_rows = read_records(path)
        for old in old_rows:
            merged[old.get("path") or f"#{len(merged)}"] = old
    for row in rows:
        for key in row:
            if key not in columns:
                columns.append(key)
        merged[str(row["path"])] = row
    write_csv(path, columns, merged.values())
    return len(merged)


# --------------------------------------------------------------------------
# Listings (--list-sections, --list-students, --list-assignments)
# --------------------------------------------------------------------------
def section_listing(roster: Roster) -> list[dict]:
    """Sections sorted by name, each with its student count."""
    return [{"id": s["id"], "sis_section_id": s.get("sis_section_id"),
             "name": s.get("name", ""),
             "students": len(roster.users_of_section.get(s["id"], set()))}
            for s in sorted(roster.sections, key=lambda x: x.get("name") or "")]


@dataclass
class StudentListing:
    users: list[dict]                     # sorted by sortable name
    in_course: int                        # students in the whole course
    filtered: bool                        # a filter narrowed the list
    notes: list[Note] = field(default_factory=list)


def student_listing(canvas: Canvas, course_id: int, roster: Roster,
                    selection: Selection = Selection(),
                    assignment_ids: tuple[int, ...] = ()) -> StudentListing:
    """Same selection rules as a download run: (--section OR --student), then
    narrowed to students who have one of assignment_ids, if given."""
    chosen = selection.resolve_assigned(canvas, roster, course_id, assignment_ids)
    users = [u for u in roster.users.values()
             if chosen.student_ids is None or u["id"] in chosen.student_ids]
    users.sort(key=lambda x: x.get("sortable_name") or "")
    return StudentListing(users, len(roster.users),
                          chosen.student_ids is not None or bool(assignment_ids),
                          chosen.notes)


@dataclass
class AssignmentInfo:
    id: int
    name: str
    due: str                              # formatted "Everyone" due date, "" if none
    new_quiz: bool                        # files come via Quiz uploads, not here
    published: bool = True
    points_possible: float | None = None
    grading_type: str = "points"


def assignment_listing(canvas: Canvas, course_id: int, tz: str | None = None
                       ) -> list[AssignmentInfo]:
    """Assignments in course order, for a picker."""
    zone = parse_tz(tz)
    return [AssignmentInfo(a["id"], a.get("name", ""),
                           fmt_ts(DueDates(a).base, zone) or "",
                           quiz_kind(a) == "new", bool(a.get("published", True)),
                           a.get("points_possible"), a.get("grading_type") or "points")
            for a in canvas.assignments(course_id)]


@dataclass
class AssignmentCount:
    submitted: int                        # selected students who submitted
    files: int                            # attachments a download would fetch


@dataclass
class FileCount:
    per_assignment: dict[int, AssignmentCount]
    students: int | None                  # selected students; None: everyone

    @property
    def files(self) -> int:
        return sum(c.files for c in self.per_assignment.values())


@watches_canvas()
def count_files(canvas: Canvas, course_id: int, assignment_ids: tuple[int, ...],
                selection: Selection = Selection(), history: bool = False,
                reporter: Reporter = NULL) -> FileCount:
    """How many files a download with these choices would fetch.

    Reads only. Stops between assignments when cancelled (Cancelled carries
    the count so far). Uses submissions_to_fetch, like the download.
    """
    student_ids = None
    if selection.active:
        chosen = selection.resolve(Roster.load(canvas, course_id))
        student_ids = chosen.student_ids
    result = FileCount({}, None if student_ids is None else len(student_ids))
    for n, aid in enumerate(assignment_ids, start=1):
        if reporter.cancelled():
            raise Cancelled("stopped counting", result)
        submitted, todo = submissions_to_fetch(canvas, course_id, aid, student_ids, history)
        result.per_assignment[aid] = AssignmentCount(submitted, sum(len(a) for _, a in todo))
        reporter.progress(n, len(assignment_ids), str(aid))
    return result


@dataclass
class AssignmentFiles:
    """Who submitted to one assignment and how many files each has, kept per
    student so any choice of students can be totalled without asking Canvas.
    Only counts and ids: no scores, grades or comments."""
    submitted: set[int]                   # students with a submission
    files: dict[int, int]                 # student id -> files (latest attempt)
    files_history: dict[int, int]         # student id -> files incl. earlier attempts


def assignment_files(canvas: Canvas, course_id: int, assignment_id: int) -> AssignmentFiles:
    """One read of an assignment's submissions, reduced to AssignmentFiles."""
    out = AssignmentFiles(set(), {}, {})
    for sub in canvas.submissions(course_id, assignment_id, True):
        uid = sub.get("user_id")
        if uid is None or sub.get("workflow_state") == "unsubmitted":
            continue
        out.submitted.add(uid)
        for table, history in ((out.files, False), (out.files_history, True)):
            n = len(collect_attachments(sub, history))
            if n:
                table[uid] = n
    return out


@watches_canvas()
def file_counts(canvas: Canvas, course_id: int, assignment_ids: tuple[int, ...],
                reporter: Reporter = NULL) -> dict[int, AssignmentFiles]:
    """assignment_files for each id; reads only. Stops between assignments when
    cancelled (Cancelled carries what was read so far)."""
    result: dict[int, AssignmentFiles] = {}
    for n, aid in enumerate(assignment_ids, start=1):
        if reporter.cancelled():
            raise Cancelled("stopped counting", result)
        result[aid] = assignment_files(canvas, course_id, aid)
        reporter.progress(n, len(assignment_ids), str(aid))
    return result


def count_from(known: dict[int, AssignmentFiles], assignment_ids: tuple[int, ...],
               student_ids: set[int] | None, history: bool = False) -> FileCount:
    """The same answer as count_files, worked out from what is already known.
    Assignments not in `known` are left out; student_ids None means everyone."""
    result = FileCount({}, None if student_ids is None else len(student_ids))
    for aid in assignment_ids:
        data = known.get(aid)
        if data is None:
            continue
        table = data.files_history if history else data.files
        pick = (lambda u: True) if student_ids is None else (lambda u: u in student_ids)
        result.per_assignment[aid] = AssignmentCount(
            sum(1 for u in data.submitted if pick(u)),
            sum(n for u, n in table.items() if pick(u)))
    return result


# --------------------------------------------------------------------------
# Downloading submission files
# --------------------------------------------------------------------------
@dataclass
class DownloadRequest:
    course_id: int
    out_root: Path
    assignment_ids: tuple[int, ...] = ()   # empty: every assignment
    selection: Selection = field(default_factory=Selection)
    by_section: bool = False               # a folder per section
    flat: bool = False                     # no per-student folders
    extract: bool = True                   # unpack zip/tar attachments
    history: bool = False                  # earlier attempts too
    tz: str | None = None                  # IANA zone for displayed times
    excel_log: bool = True
    log_dir: Path | None = None            # default: out_root
    run_started: datetime = field(default_factory=datetime.now)
    workers: int = 1                       # files at once; 1: one at a time, in order


@dataclass
class DownloadResult:
    rows: list[dict]                       # one per attachment, as in manifest.csv
    failures: int                          # attachments that could not be fetched
    new_quizzes_without_files: list[dict]  # New Quizzes: uploads not reachable here
    manifest: Path | None = None
    log_path: Path | None = None
    rate: RateLimit | None = None          # Canvas rate limiting in this run, if any
    elapsed: float = 0.0                   # seconds, start to finish (or to the stop)
    downloaded_bytes: int = 0              # bytes of files newly downloaded
    workers: int = 1                       # files fetched at once


@dataclass
class _DownloadRun:
    """One download run in progress: what the per-assignment, per-submission
    and per-attachment steps share."""
    canvas: Canvas
    req: DownloadRequest
    reporter: Reporter
    tz: object
    roster: Roster | None
    student_ids: set[int] | None           # None: no filter
    section_ids: set[int]
    rows: list[dict] = field(default_factory=list)
    failures: int = 0
    stopped: bool = False                  # cancelled; finish and raise
    stage_done: int = 0                    # files done / to do in this assignment
    stage_total: int = 0
    new_quizzes_without_files: list[dict] = field(default_factory=list)
    tallies: dict[int, "_Tally"] = field(default_factory=dict)   # per-assignment progress
    rate: "_RateWatch | None" = None
    started: float = field(default_factory=time.monotonic)
    downloaded_bytes: int = 0


def submissions_to_fetch(canvas: Canvas, course_id: int, assignment_id: int,
                         student_ids: set[int] | None, history: bool
                         ) -> tuple[int, list[tuple[dict, list[dict]]]]:
    """(submitted count, [(submission, attachments)]) for one assignment.

    The one place that decides which files a download fetches, so the
    window's file count and the download itself always agree.
    """
    submitted = 0
    todo = []
    for sub in canvas.submissions(course_id, assignment_id, history):
        if student_ids is not None and sub.get("user_id") not in student_ids:
            continue
        if sub.get("workflow_state") == "unsubmitted":
            continue
        submitted += 1
        attachments = collect_attachments(sub, history)
        if attachments:
            todo.append((sub, attachments))
    return submitted, todo


@watches_canvas()
def download_submissions(canvas: Canvas, req: DownloadRequest,
                         reporter: Reporter = NULL) -> DownloadResult:
    """Download submission files, then write manifest.csv and the Excel log.

    A file that fails is recorded with status "failed: ..." and counted in
    result.failures; the run carries on. Cancellation is checked before
    each file and leaves the tree as a rerun expects (no partial files).
    """
    started = time.monotonic()
    run, assignments = _start_download(canvas, req, reporter)
    run.started = started                  # the roster and assignments count too
    if req.workers > 1:
        _ParallelDownload(run, assignments).execute()
    else:
        _serial_download(run, assignments)
    return _finish_download(run)


def _serial_download(run: _DownloadRun, assignments: list[dict]) -> None:
    """One file at a time, in order: the same text the CLI has always printed.
    Also sends AssignmentProgress, so the window shows one bar per assignment
    whatever the worker count."""
    run.tallies = {a["id"]: _Tally(a) for a in assignments}
    for aid in run.tallies:
        _tell(run, aid)
    for n, assign in enumerate(assignments, start=1):
        _download_assignment(run, assign, n, len(assignments))
        if run.stopped:
            break
    if run.stopped:
        for aid, tally in run.tallies.items():
            if tally.state != "done":
                tally.state = "stopped"
                _tell(run, aid)


@dataclass
class _Tally:
    """Where one assignment stands, for AssignmentProgress."""
    assign: dict
    state: str = "waiting"
    done: int = 0
    total: int | None = None
    failed: int = 0


def _tell(run: _DownloadRun, aid: int) -> None:
    tally = run.tallies.get(aid)
    if tally is None:
        return
    a = tally.assign
    run.reporter.event(AssignmentProgress(a["id"], a.get("name", ""), tally.state,
                                          tally.done, tally.total, tally.failed))


def _start_download(canvas: Canvas, req: DownloadRequest,
                    reporter: Reporter) -> tuple[_DownloadRun, list[dict]]:
    """Roster and filters (only if needed), and the assignments to fetch."""
    tz = parse_tz(req.tz)
    # The roster is needed for any filtering and for --by-section. Built
    # once, two API calls.
    roster = (Roster.load(canvas, req.course_id)
              if req.selection.active or req.by_section else None)
    assignments = canvas.assignments(req.course_id)

    # None means "no filter" -- the all-students pass stays the default.
    student_ids, section_ids = None, set()
    if roster:
        chosen = req.selection.resolve(roster)
        emit(chosen.notes, reporter)
        student_ids, section_ids = chosen.student_ids, chosen.section_ids
    if student_ids is not None:
        reporter.info(f"Filtering to {len(student_ids)} student(s).")

    if req.assignment_ids:
        wanted = set(req.assignment_ids)
        assignments = [a for a in assignments if a["id"] in wanted]
    run = _DownloadRun(canvas, req, reporter, tz, roster, student_ids, section_ids)
    run.rate = _RateWatch(canvas, req.workers)
    return run, assignments


class _RateWatch:
    """Counts this run's rate-limit use and reports it when it changes
    (main thread only)."""

    def __init__(self, canvas: Canvas, workers: int):
        self.canvas, self.workers = canvas, workers
        self.mark = canvas.rate_mark()
        self.last: RateLimit | None = None

    def now(self) -> RateLimit:
        use = self.canvas.rate_since(self.mark)
        return RateLimit(use["throttled"], use["throttle_seconds"], use["paced_seconds"],
                         use["lowest_remaining"], self.workers)

    def check(self, reporter: Reporter) -> None:
        use = self.now()
        if use.limited and use != self.last:
            self.last = use
            reporter.event(use)


def _timing_line(result: "DownloadResult", stopped: bool) -> str:
    """'Finished in 3 min 42 s: 412 new file(s) (1.20 GB, 5.5 MB/s),
    3 already here, 1 failed; 4 files at a time.' Zero counts are left out."""
    rows = result.rows
    failed = sum(1 for r in rows if str(r.get("status", "")).startswith("failed"))
    cached = sum(1 for r in rows if str(r.get("status", "")).startswith("cached"))
    fresh = len(rows) - failed - cached
    size = fmt_bytes(result.downloaded_bytes)
    speed = fmt_speed(result.downloaded_bytes, result.elapsed)
    parts = [f"{fresh} new file(s) ({size}{', ' + speed if speed else ''})"]
    if cached:
        parts.append(f"{cached} already here")
    if failed:
        parts.append(f"{failed} failed")
    return (f"{'Stopped' if stopped else 'Finished'} in {fmt_duration(result.elapsed)}: "
            f"{', '.join(parts)}; "
            + ("one file at a time." if result.workers == 1
               else f"{result.workers} files at a time."))


def _rate_summary(use: RateLimit | None) -> str:
    """The rate-limit totals for the Excel log; "" when there were none."""
    if use is None:
        return ""
    parts = []
    if use.throttled:
        parts.append(f"{use.throttled} request(s) refused, waited "
                     f"{fmt_duration(use.throttle_seconds)}")
    if use.paced_seconds:
        parts.append(f"paused {fmt_duration(use.paced_seconds)} to stay under the limit")
    if use.lowest_remaining is not None:
        parts.append(f"lowest remaining {use.lowest_remaining:.0f}")
    return "; ".join(parts)


def _rate_line(use: RateLimit) -> str:
    parts = []
    if use.throttled:
        parts.append(f"{use.throttled} request(s) refused, waited {use.throttle_seconds:.0f}s")
    if use.paced_seconds:
        parts.append(f"paused {use.paced_seconds:.0f}s to stay under the limit")
    if use.lowest_remaining is not None:
        parts.append(f"lowest remaining {use.lowest_remaining:.0f}")
    return (f"Canvas rate limiting during this run: {'; '.join(parts)} "
            f"({use.workers} file(s) at a time). If this happens often, download "
            "fewer files at once (--jobs, or Settings › Downloads).")


@dataclass
class _AssignmentStart:
    """What the serial and parallel paths both work out for one assignment."""
    adir: Path
    due: DueDates
    is_new_quiz: bool


def _open_assignment(run: _DownloadRun, assign: dict) -> _AssignmentStart:
    """The assignment folder, its due dates, and its header line (printed)."""
    req, reporter = run.req, run.reporter
    adir, note = assignment_folder(Path(req.out_root), assign)
    if note:
        reporter.warning(note)
    due = DueDates(assign)
    base_str = fmt_ts(due.base, run.tz) or "no due date"
    is_new_quiz = quiz_kind(assign) == "new"
    reporter.info(f"\n[{assign['id']}] {assign['name']}  (due {base_str})"
                  + ("  [New Quiz]" if is_new_quiz else ""))
    return _AssignmentStart(adir, due, is_new_quiz)


def _note_new_quiz(run: _DownloadRun, assign: dict, submitted: int) -> None:
    # New Quiz submissions are LTI launches (basic_lti_launch): the
    # files from File Upload questions stay inside New Quizzes and
    # never appear as attachments on the Canvas submission.
    run.new_quizzes_without_files.append(assign)
    run.reporter.info(f"  {submitted} submitted, but New Quizzes keeps File Upload "
                      "answers inside the quiz tool, not on the Canvas submission, "
                      "so there are no attachments to download here.")


def _download_assignment(run: _DownloadRun, assign: dict, step: int, steps: int) -> None:
    req, reporter = run.req, run.reporter
    tally = run.tallies.get(assign["id"]) or _Tally(assign)
    tally.state = "listing"
    _tell(run, assign["id"])
    opened = _open_assignment(run, assign)
    submitted, todo = submissions_to_fetch(run.canvas, req.course_id, assign["id"],
                                           run.student_ids, req.history)
    with_files = len(todo)
    run.stage_done, run.stage_total = 0, sum(len(a) for _, a in todo)
    tally.total = run.stage_total
    tally.state = "downloading" if run.stage_total else "done"
    _tell(run, assign["id"])
    if run.rate:
        run.rate.check(reporter)
    reporter.event(Stage(f"Downloading {assign['name']}", total=run.stage_total,
                         step=step, steps=steps))
    reporter.progress(0, run.stage_total, assign["name"])

    for n, (sub, attachments) in enumerate(todo, start=1):
        who = (sub.get("user") or {}).get("sortable_name") or str(sub.get("user_id"))
        reporter.event(StudentStart(who, len(attachments), n, len(todo)))
        _download_submission(run, assign, opened.adir, opened.due, sub, attachments)
        if run.stopped:
            return
    if tally.state != "done":
        tally.state = "done"
        _tell(run, assign["id"])

    if opened.is_new_quiz and not with_files:
        _note_new_quiz(run, assign, submitted)


@dataclass
class _SubmissionPlan:
    """Where one student's files go, the line that introduces them, the
    manifest columns they share, and (attachment, file name) for each."""
    sdir: Path
    line: str
    common: dict
    files: list[tuple[dict, str]]


def _plan_submission(run: _DownloadRun, assign: dict, adir: Path, due: DueDates,
                     sub: dict, attachments: list[dict]) -> _SubmissionPlan:
    """One student's submission: where it goes, how late it is, its files."""
    req, roster, tz = run.req, run.roster, run.tz
    uid = sub["user_id"]
    section = roster.primary_section(uid, run.section_ids) if roster else None
    section_label = (section or {}).get("name", "")
    user_sections = roster.sections_of_user.get(uid, []) if roster else []
    due_at, due_source = due.effective(uid, user_sections)
    lateness = fmt_lateness(sub.get("seconds_late"))
    policy = sub.get("late_policy_status") or ""

    sdir = adir
    if req.by_section:
        sdir = sdir / slug(section_label or "no-section", 40)
    if not req.flat:
        sdir = sdir / student_dir_name(sub)
    flag = f"  [LATE +{lateness}]" if lateness else ""
    if policy == "excused":
        flag = "  [EXCUSED]"
    where = (sdir.relative_to(adir) / student_dir_name(sub)
             if req.flat else sdir.relative_to(adir))
    line = (f"  {where}"
            f"  submitted {fmt_ts(sub.get('submitted_at'), tz) or '-'}{flag}")

    common = {
        "assignment": assign["name"],
        "assignment_id": assign["id"],
        "student": (sub.get("user") or {}).get("sortable_name", ""),
        "user_id": sub.get("user_id"),
        "section": section_label,
        "all_sections": "; ".join(roster.section_names(uid)) if roster else "",
        "due_at": fmt_ts(due_at, tz),
        "due_source": due_source,
        "submitted_at": fmt_ts(sub.get("submitted_at"), tz),
        "attempt": sub.get("attempt") or "",
        "late": sub.get("late", False),
        "late_by": lateness,
        "seconds_late": sub.get("seconds_late") if sub.get("seconds_late") is not None else "",
        "timezone": getattr(tz, "key", None) or (str(tz) if tz else "UTC"),
        "late_policy_status": policy,
        "missing": sub.get("missing", False),
        "graded_at": fmt_ts(sub.get("graded_at"), tz),
        "score": sub.get("score") if sub.get("score") is not None else "",
        "workflow_state": sub.get("workflow_state", ""),
    }
    files = []
    for att, fname in zip(attachments, attachment_filenames(attachments)):
        files.append((att, flat_filename(sub, fname) if req.flat else fname))
    return _SubmissionPlan(sdir, line, common, files)


def _download_submission(run: _DownloadRun, assign: dict, adir: Path, due: DueDates,
                         sub: dict, attachments: list[dict]) -> None:
    plan = _plan_submission(run, assign, adir, due, sub, attachments)
    run.reporter.info(plan.line)
    for att, fname in plan.files:
        if run.reporter.cancelled():
            run.stopped = True    # finish below: manifest and log still written
            return
        try:
            status_text, target, extracted_to = _download_attachment(run, att, plan.sdir, fname)
        except Cancelled:          # during a retry pause: this file is not saved
            run.stopped = True
            return
        run.rows.append({**plan.common, "filename": fname, "status": status_text,
                         "path": str(target), "extracted_to": extracted_to})
        run.stage_done += 1
        run.reporter.progress(run.stage_done, run.stage_total, fname)
        run.reporter.event(ItemDone("file", fname, status_text,
                                    plan.common["student"], target))
        tally = run.tallies.get(assign["id"])
        if tally is not None:
            tally.done += 1
            tally.failed += status_text.startswith("failed")
            _tell(run, assign["id"])
        if run.rate:
            run.rate.check(run.reporter)


@dataclass
class _FileOutcome:
    """What fetching one attachment did; lines are for the reporter, in order."""
    status: str
    target: Path
    extracted_to: str
    failed: bool
    lines: list[Note] = field(default_factory=list)
    bytes: int = 0                         # size on disk, if newly downloaded


def _fetch_one(canvas: Canvas, att: dict, sdir: Path, fname: str,
               unpack: bool) -> _FileOutcome:
    """Fetch one file (and unpack it if it is an archive). Never reports:
    safe to run on a download worker. Raises Cancelled if stopped part-way."""
    target = sdir / fname
    lines: list[Note] = []
    # Every attachment gets a row, including failures, so the manifest and
    # Excel log never make a partial run look complete (review finding 4).
    try:
        fresh = download(canvas, att["url"], target, att.get("size"))
        if fresh.note:
            lines.append(("warning", fresh.note))
    except Cancelled:
        raise
    except Exception as exc:
        lines.append(("info", f"    ! failed {fname}: {exc}"))
        return _FileOutcome(f"failed: {exc}", target, "", True, lines)
    status_text = "downloaded" if fresh else "cached"
    lines.append(("info", f"    {status_text} {fname}"))
    size = target.stat().st_size if fresh else 0
    if fresh:
        _mark(lines, target, getattr(canvas, "base", ""))
    extracted_to = ""
    if unpack and target.suffix.lower() in ARCHIVE_SUFFIXES:
        unpack_dir = sdir / target.stem
        if not fresh and unpack_dir.is_dir():
            extracted_to = str(unpack_dir)   # done on an earlier run
        else:
            unpacked = extract(target, unpack_dir)
            lines += [("info", note) for note in unpacked.notes]
            if unpacked:
                _mark(lines, unpack_dir, getattr(canvas, "base", ""))
                extracted_to = str(unpack_dir)
                lines.append(("info", f"      extracted -> {unpack_dir.name}/"))
            else:
                status_text += "; extract failed"
    return _FileOutcome(status_text, target, extracted_to, False, lines, size)


def _mark(lines: list[Note], path: Path, host: str) -> None:
    """The internet mark (Windows), so Office opens the file in Protected View."""
    _, problems = mark_tree(path, host)
    lines += [("warning", p) for p in problems[:3]]
    if len(problems) > 3:
        lines.append(("warning", f"      ! {len(problems) - 3} more files could not be marked"))


def _download_attachment(run: _DownloadRun, att: dict, sdir: Path,
                         fname: str) -> tuple[str, Path, str]:
    """Serial path: fetch one file and report it at once.
    Returns (status, saved path, extracted-to folder or "")."""
    outcome = _fetch_one(run.canvas, att, sdir, fname, run.req.extract)
    emit(outcome.lines, run.reporter)
    if outcome.failed:
        run.failures += 1
    run.downloaded_bytes += outcome.bytes
    return outcome.status, outcome.target, outcome.extracted_to


# --------------------------------------------------------------------------
# Parallel downloads (workers > 1)
# --------------------------------------------------------------------------
# The main thread lists assignment k+1 while the workers download assignment
# k. Within an assignment the largest files go first; the pool's queue is
# first-in first-out, so assignments still finish roughly in course order.
# Workers only run _fetch_one; every row, count, line and event is made on
# the main thread, so the run's own state needs no lock.
COLLECT_POLL = 0.25                        # seconds between stop checks while waiting


@dataclass
class _FileJob:
    index: int                             # listing order: manifest and log keep it
    aid: int
    block: tuple[int, int]                 # (assignment id, user id): one student
    pos: int                               # the file's place in that student's list
    att: dict
    sdir: Path
    fname: str
    common: dict

    @property
    def target(self) -> Path:
        return self.sdir / self.fname


@dataclass
class _Block:
    """One student's lines, printed together once all their files are in."""
    aid: int
    line: str
    pending: int
    lines: dict[int, list[Note]] = field(default_factory=dict)


class _ParallelDownload:
    def __init__(self, run: _DownloadRun, assignments: list[dict]):
        self.run = run
        self.assignments = assignments
        self.stop_now = threading.Event()  # a second Ctrl+C: workers stop at once
        run.reporter = self.rep = LockedReporter(run.reporter, self.stop_now)
        run.tallies = self.tallies = {a["id"]: _Tally(a) for a in assignments}
        self.blocks: dict[tuple[int, int], _Block] = {}
        self.pending: dict[Future, _FileJob] = {}
        self.same_path: dict[Path, list[_FileJob]] = {}   # jobs queued behind one
        self.rows: list[tuple[int, dict]] = []
        self.next_index = 0
        self.done = self.total = 0
        self.last_aid: int | None = None   # assignment of the last header printed
        self.pool = ThreadPoolExecutor(max_workers=run.req.workers,
                                       initializer=run.canvas.attach_thread_session,
                                       thread_name_prefix="painter-download")

    # ---- the run ------------------------------------------------------------
    def execute(self) -> None:
        rep = self.rep
        workers, n = self.run.req.workers, len(self.assignments)
        rep.info(f"Downloading {workers} files at a time.")
        rep.event(Stage(f"Downloading {n} assignment{'s' if n != 1 else ''} "
                        f"· {workers} at a time"))
        for tally in self.tallies.values():
            self._tell(tally)
        try:
            # Pauses and stop checks made on the workers come through the lock.
            with watch(self.run.canvas, rep):
                self._list_and_download()
        except BaseException:
            # A second Ctrl+C (KeyboardInterrupt) or an unexpected error: stop
            # the workers within one chunk (their .part files are removed),
            # rather than leave them running behind the error.
            self.stop_now.set()
            self.pool.shutdown(wait=True, cancel_futures=True)
            raise
        self._close()

    def _list_and_download(self) -> None:
        for assign in self.assignments:
            if self.rep.cancelled():
                self.run.stopped = True
                break
            try:
                self._list(assign)
            except Cancelled:              # stopped during a listing pause
                self.run.stopped = True
                break
            self._collect(wait=False)
            if self.run.stopped:
                break
        while self.pending and not self.run.stopped:
            self._collect(wait=True)

    def _list(self, assign: dict) -> None:
        run, req, aid = self.run, self.run.req, assign["id"]
        tally = self.tallies[aid]
        tally.state = "listing"
        self._tell(tally)
        opened = _open_assignment(run, assign)
        self.last_aid = aid
        submitted, todo = submissions_to_fetch(run.canvas, req.course_id, aid,
                                               run.student_ids, req.history)
        jobs: list[_FileJob] = []
        for sub, attachments in todo:
            plan = _plan_submission(run, assign, opened.adir, opened.due, sub, attachments)
            key = (aid, sub["user_id"])
            self.blocks[key] = _Block(aid, plan.line, len(plan.files))
            for pos, (att, fname) in enumerate(plan.files):
                jobs.append(_FileJob(self.next_index, aid, key, pos, att,
                                     plan.sdir, fname, plan.common))
                self.next_index += 1
        if opened.is_new_quiz and not todo:
            _note_new_quiz(run, assign, submitted)
        if jobs:
            self.rep.info(f"  {len(jobs)} file(s) to download")
        tally.total = len(jobs)
        tally.state = "downloading" if jobs else "done"
        self.total += len(jobs)
        self._tell(tally)
        # Largest first; sorted() is stable, so equal sizes keep listing order.
        for job in sorted(jobs, key=lambda j: -(j.att.get("size") or 0)):
            self._submit(job)

    def _submit(self, job: _FileJob) -> None:
        queued = self.same_path.get(job.target)
        if queued is not None:
            # Same saved path as a job already running: wait for it, or the
            # two would write one .part. Run after it, it finds the file cached.
            queued.append(job)
            return
        self.same_path[job.target] = []
        fut = self.pool.submit(_fetch_one, self.run.canvas, job.att, job.sdir,
                               job.fname, self.run.req.extract)
        self.pending[fut] = job

    def _release(self, job: _FileJob) -> None:
        queued = self.same_path.pop(job.target, [])
        if queued and not self.run.stopped:
            nxt, rest = queued[0], queued[1:]
            self._submit(nxt)
            self.same_path[nxt.target].extend(rest)

    # ---- collecting results (main thread) -----------------------------------
    def _collect(self, wait: bool) -> None:
        if self.pending:
            finished, _ = wait_for_futures(list(self.pending),
                                           timeout=COLLECT_POLL if wait else 0,
                                           return_when=FIRST_COMPLETED)
            for fut in sorted(finished, key=lambda f: self.pending[f].index):
                self._finish(self.pending.pop(fut), fut)
        self.run.rate.check(self.rep)
        if self.rep.cancelled():
            self.run.stopped = True

    def _finish(self, job: _FileJob, fut: Future) -> None:
        if fut.cancelled():
            return
        try:
            outcome: _FileOutcome = fut.result()
        except Cancelled:                  # stopped part-way: this file is not saved
            self.run.stopped = True
            return
        self._release(job)
        run, tally = self.run, self.tallies[job.aid]
        run.downloaded_bytes += outcome.bytes
        if outcome.failed:
            run.failures += 1
            tally.failed += 1
        self.rows.append((job.index, {**job.common, "filename": job.fname,
                                      "status": outcome.status,
                                      "path": str(outcome.target),
                                      "extracted_to": outcome.extracted_to}))
        tally.done += 1
        self.done += 1
        self.rep.progress(self.done, self.total, job.fname)
        self.rep.event(ItemDone("file", job.fname, outcome.status,
                                job.common["student"], outcome.target))
        block = self.blocks[job.block]
        block.lines[job.pos] = outcome.lines
        block.pending -= 1
        if block.pending == 0:
            self._print_block(job.block)
        if tally.done == tally.total:
            tally.state = "done"
            failed = f", {tally.failed} failed" if tally.failed else ""
            self.rep.info(f"  [{job.aid}] done: {tally.done} file(s){failed}")
        self._tell(tally)

    def _print_block(self, key: tuple[int, int]) -> None:
        block = self.blocks.pop(key)
        if self.last_aid != block.aid:
            assign = self.tallies[block.aid].assign
            self.rep.info(f"\n[{assign['id']}] {assign['name']}  (continued)")
            self.last_aid = block.aid
        self.rep.info(block.line)
        for pos in sorted(block.lines):
            emit(block.lines[pos], self.rep)

    def _close(self) -> None:
        """After the last file, or after a stop: no partial files remain, every
        assignment has its final state, and the rows are in listing order."""
        if self.run.stopped:
            self.pool.shutdown(wait=True, cancel_futures=True)
            for fut, job in sorted(self.pending.items(), key=lambda p: p[1].index):
                self._finish(job, fut)
            self.pending.clear()
            for key in [k for k, b in self.blocks.items() if b.lines]:
                self._print_block(key)     # students cut short: what they got
            for tally in self.tallies.values():
                if tally.state != "done":
                    tally.state = "stopped"
                    self._tell(tally)
        else:
            self.pool.shutdown(wait=True)
        self.run.rows.extend(row for _, row in sorted(self.rows, key=lambda r: r[0]))

    def _tell(self, tally: _Tally) -> None:
        _tell(self.run, tally.assign["id"])


def _finish_download(run: _DownloadRun) -> DownloadResult:
    """The New Quiz hint, manifest.csv and the Excel log; then raise
    Cancelled (with the result) if the run was stopped."""
    req, reporter, rows = run.req, run.reporter, run.rows
    out_root = Path(req.out_root)
    result = DownloadResult(rows, run.failures, run.new_quizzes_without_files,
                            elapsed=time.monotonic() - run.started,
                            downloaded_bytes=run.downloaded_bytes, workers=req.workers)
    if run.rate:
        use = run.rate.now()
        if use.limited:
            result.rate = use
            run.rate.check(reporter)          # the last running total, for the window
    if run.new_quizzes_without_files:
        reporter.info("\nNew Quiz file uploads can't be fetched with the Submissions API. "
                      "To try pulling them from the quiz's answers report instead, run:")
        for a in run.new_quizzes_without_files:
            reporter.info(f"  painter quiz export --course {req.course_id} "
                          f"--assignment {a['id']} --uploads --no-course-export")

    if rows:
        out_root.mkdir(parents=True, exist_ok=True)
        result.manifest = out_root / "manifest.csv"
        total = write_manifest(result.manifest, rows)
        reporter.info(f"\n{len(rows)} file(s). Manifest: {result.manifest}"
                      + (f" ({total} row(s) including earlier runs)"
                         if total != len(rows) else ""))
        if run.failures:
            reporter.warning(f"{run.failures} file(s) could not be downloaded; they are "
                             "listed in the manifest with status 'failed'.")
    else:
        reporter.info("\nNo submission files found."
                      + (" (New Quizzes skipped for the reason above.)"
                         if run.new_quizzes_without_files else ""))
    reporter.info(_timing_line(result, run.stopped))
    if result.rate:
        reporter.warning(_rate_line(result.rate))

    # The Excel log is written even on an empty run, so there is a record
    # that the run happened and matched nothing.
    if req.excel_log:
        log_dir = Path(req.log_dir) if req.log_dir else out_root
        log_path = log_dir / log_filename(req.run_started)
        try:
            write_run_log(rows, log_path, RunInfo(
                req.run_started, req.course_id, run.canvas.base, out_root,
                tuple(req.assignment_ids), req.selection.sections,
                req.selection.students, req.tz, elapsed=result.elapsed,
                downloaded_bytes=result.downloaded_bytes, workers=req.workers,
                rate_limiting=_rate_summary(result.rate)))
            result.log_path = log_path
            reporter.info(f"Excel log: {log_path}")
        except ImportError:
            reporter.warning("Excel log skipped: openpyxl is not installed "
                             "(pip install openpyxl, or pass --no-xlsx).")
        except Exception as exc:
            reporter.warning(f"Excel log failed: {exc}")
    if run.stopped:
        raise Cancelled(f"stopped after {len(rows)} file(s); manifest written, "
                        "rerun to resume", result)
    return result
