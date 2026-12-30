"""Posting grades and comments: plan, post, verify."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
import re

import requests

from painter.canvas.client import Canvas
from painter.errors import Cancelled, CanvasHTTPError, InvalidInput, NotFound
from painter.events import NULL, ItemDone, Reporter, Stage, watches_canvas
from painter.domain.assignments import quiz_kind
from painter.domain.matching import StudentMatcher, same_words
from painter.domain.roster import Roster
from painter.services.grade_check import UNCHECKED, grade_problem, late_note, outcome
from painter.services.grade_flags import grade_flags, rubric_flags
from painter.services.grade_files import (
    GradeEntry, GradeFile, GradeFileError, parse_grade_file,
)
from painter.services.lateness import canvas_late_policy_on
from painter.storage.tabular import write_csv


CANVAS_ERRORS = (CanvasHTTPError, requests.ConnectionError, requests.Timeout)
EXCUSED_WORDS = {"ex", "excused", "excuse"}


PASS_FAIL_WORDS = {"pass", "fail", "complete", "incomplete"}


# Posting a grade to a New Quiz assignment overrides the score New Quizzes
# calculated, and a later regrade or SpeedGrader score can overwrite it (or be
# overwritten by it). Painter refuses unless the user says so for that run.
# Revisit when Canvas offers per-question grade posting for New Quizzes.
NEW_QUIZ_REFUSED = ("{name!r} is a New Quiz. Painter doesn't post grades to New "
                    "Quizzes, because a posted grade overrides the score New Quizzes "
                    "calculated. Grade it in SpeedGrader instead.")


NEW_QUIZ_ALLOWED = ("New Quiz: posting overrides the score New Quizzes calculated, and a "
                    "later regrade may overwrite it (allowed for this run)")


@dataclass
class PlannedGrade:
    entry: GradeEntry
    user_id: int
    student: str
    fields: dict[str, str]     # what goes into grade_data[<user_id>]
    grade_before: str
    comment_skipped: bool = False
    warnings: list[str] = field(default_factory=list)


@dataclass
class GradePlan:
    source: GradeFile
    course_id: int
    assignment: dict
    section: dict | None
    items: list[PlannedGrade]
    notes: list[str] = field(default_factory=list)
    new_quiz: bool = False            # the assignment is a New Quiz (see NEW_QUIZ_REFUSED)
    checks: list[str] = field(default_factory=list)   # "check this" about the whole file

    @property
    def to_send(self) -> list[PlannedGrade]:
        return [it for it in self.items if it.fields]


def resolve_grade_entry(roster: Roster, entry: GradeEntry,
                        section_id: int | None) -> dict:
    """Find the roster user a [STUDENT] block refers to, or raise LookupError."""
    def label(u: dict) -> str:
        return f"{u.get('sortable_name') or u.get('name')} ({u['id']})"

    students = StudentMatcher(roster.users.values())
    if entry.id:
        hits = students.by_id(entry.id)
        if not hits:
            raise LookupError(f"no student in the course has id {entry.id}")
        if len(hits) > 1:
            raise LookupError(f"id {entry.id} matches several students: "
                              + ", ".join(label(u) for u in hits))
        user = hits[0]
        if entry.name and not same_words(entry.name, user):
            raise LookupError(f"id {entry.id} is {label(user)}, not {entry.name!r}")
        return user

    hits = students.by_words(entry.name)
    if len(hits) > 1 and section_id:
        in_section = [u for u in hits
                      if section_id in roster.sections_of_user.get(u["id"], [])]
        if in_section:
            hits = in_section
    if not hits:
        raise LookupError(f"no student named {entry.name!r} in the course")
    if len(hits) > 1:
        raise LookupError(f"{entry.name!r} matches several students ("
                          + ", ".join(label(u) for u in hits) + "); add id=")
    return hits[0]


def grade_fields(entry: GradeEntry, assignment: dict) -> tuple[dict[str, str], list[str]]:
    """The grade_data fields for one student, checked against the grading type.

    Raises ValueError for a grade Canvas would reject or misread; returns
    warnings for grades that are legal but worth a second look.
    """
    fields: dict[str, str] = {}
    warnings: list[str] = []
    grade = entry.grade
    gtype = assignment.get("grading_type") or "points"

    if grade:
        if grade.casefold() in EXCUSED_WORDS:
            fields["excuse"] = "true"
        elif gtype == "not_graded":
            raise ValueError("the assignment is set to 'not graded', but a grade was given")
        elif gtype in ("points", "percent"):
            m = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*(%?)", grade)
            if not m:
                raise ValueError(f"grade {grade!r} is not a number "
                                 f"(the assignment is graded by {gtype})")
            value = float(m.group(1))
            pts = assignment.get("points_possible")
            warnings += [f"grade {grade} is negative"] if value < 0 else \
                grade_flags(grade, gtype, pts)
            fields["posted_grade"] = m.group(1) + m.group(2)
        elif gtype == "pass_fail":
            if grade.casefold() not in PASS_FAIL_WORDS:
                raise ValueError(f"grade {grade!r} must be one of "
                                 + "/".join(sorted(PASS_FAIL_WORDS)))
            fields["posted_grade"] = grade.casefold()
        else:
            # letter_grade / gpa_scale: Canvas checks it against the grading scheme
            fields["posted_grade"] = grade
            warnings += grade_flags(grade, gtype, assignment.get("points_possible"))

    if entry.comments:
        fields["text_comment"] = entry.comments
    return fields, warnings


def _norm_comment(text: str | None) -> str:
    return " ".join((text or "").split())


def _same_grade(a: str, b: str) -> bool:
    """Do two grades mean the same thing? 9 and 9.0, or 90% and 90.00%,
    compare as numbers; letter grades and EXCUSED compare as text, ignoring
    case (review finding 17)."""
    a, b = (a or "").strip(), (b or "").strip()
    if a.endswith("%") == b.endswith("%"):
        try:
            return float(a.rstrip("%")) == float(b.rstrip("%"))
        except ValueError:
            pass
    return a.casefold() == b.casefold()


def _grade_before(sub: dict | None) -> str:
    if not sub:
        return ""
    if sub.get("excused"):
        return "EXCUSED"
    return str(sub.get("entered_grade") or sub.get("grade") or "")


class _Errors(list):
    """Problems in one grade file, as '<file>:<line>: message'."""

    def __init__(self, where: str):
        super().__init__()
        self.where = where

    def __call__(self, msg: str, entry: GradeEntry | None = None) -> None:
        self.append(f"{self.where}:{entry.line}: {msg}" if entry else f"{self.where}: {msg}")


def plan_grade_file(canvas: Canvas, gf: GradeFile, course_id: int | None,
                    rosters: dict[int, Roster], allow_duplicate_comments: bool,
                    allow_new_quiz: bool = False) -> tuple[GradePlan | None, list[str]]:
    """Resolve a parsed grade file against Canvas. Reads only; posts nothing.

    A New Quiz assignment is an error unless allow_new_quiz (NEW_QUIZ_REFUSED).
    """
    err = _Errors(gf.path.name)
    course_id = _grade_file_course(canvas, gf, course_id, err)
    if course_id is None:
        return None, err

    if course_id not in rosters:
        try:
            rosters[course_id] = Roster.load(canvas, course_id)     # once per course
        except NotFound as exc:
            err(f"course {course_id} not found ({exc})")
            return None, err
    roster = rosters[course_id]
    notes: list[str] = []

    section = None
    if gf.section_id is not None:
        section = roster.section_by_id.get(gf.section_id)
        if section is None:
            err(f"section {gf.section_id} is not in course {course_id}")
        elif gf.section_title and \
                gf.section_title.casefold() not in (section.get("name") or "").casefold():
            notes.append(f"file says section {gf.section_title!r}, "
                         f"Canvas calls it {section.get('name')!r}")

    try:
        assignment = canvas.assignment(course_id, gf.assignment_id)
    except NotFound as exc:
        err(f"assignment {gf.assignment_id} not found in course {course_id} ({exc})")
        return None, err
    _check_assignment(gf, assignment, err, notes, allow_new_quiz)

    existing = {s.get("user_id"): s
                for s in canvas.submissions_with_comments(course_id, gf.assignment_id)}
    items: list[PlannedGrade] = []
    seen: dict[int, int] = {}
    for entry in gf.entries:
        item = _plan_entry(entry, gf, roster, section, assignment, existing, seen,
                           allow_duplicate_comments, err)
        if item is not None:
            items.append(item)

    _late_flags(canvas, course_id, items, existing)
    checks = rubric_flags([it.entry.comments for it in items if "posted_grade" in it.fields],
                          assignment.get("grading_type") or "points",
                          assignment.get("points_possible"))
    return GradePlan(source=gf, course_id=course_id, assignment=assignment,
                     section=section, items=items, notes=notes,
                     new_quiz=quiz_kind(assignment) == "new", checks=checks), err


def _late_flags(canvas: Canvas, course_id: int, items: list[PlannedGrade],
                existing: dict) -> None:
    """Late students, when the course has Canvas's own late policy on: it takes
    points off a posted grade by itself. Canvas is asked only if someone is late."""
    late = [it for it in items if "posted_grade" in it.fields
            and (existing.get(it.user_id) or {}).get("late")
            and (existing[it.user_id].get("late_policy_status") or "late") == "late"]
    if late and canvas_late_policy_on(canvas, course_id):
        for it in late:
            it.warnings.append("late, and Canvas's own late policy is on: Canvas may take "
                               "points off this grade")


def _grade_file_course(canvas: Canvas, gf: GradeFile, course_id: int | None,
                       err: _Errors) -> int | None:
    """The course: --course if given, else the file's course=, else the one
    the file's section is in. A file whose course= differs from --course is
    refused: it was made for another course."""
    if course_id is not None and gf.course_id is not None and gf.course_id != course_id:
        err(f"the file is for course {gf.course_id}, not course {course_id}; "
            "it can't be posted here")
        return None
    if course_id is not None:
        return course_id
    if gf.course_id is not None:
        return gf.course_id
    if gf.section_id is None:
        err("no [SECTION] id to find the course from; pass --course")
        return None
    try:
        return canvas.section(gf.section_id)["course_id"]
    except NotFound as exc:
        err(f"section {gf.section_id} not found ({exc})")
        return None


def _check_assignment(gf: GradeFile, assignment: dict, err: _Errors,
                      notes: list[str], allow_new_quiz: bool = False) -> None:
    """Assignment settings that block posting (errors) or that the user
    should know about before posting (notes)."""
    if quiz_kind(assignment) == "new":
        if allow_new_quiz:
            notes.append(NEW_QUIZ_ALLOWED)
        else:
            err(NEW_QUIZ_REFUSED.format(name=assignment.get("name") or gf.assignment_id))
    if gf.assignment_title and \
            gf.assignment_title.casefold() not in (assignment.get("name") or "").casefold():
        notes.append(f"file says assignment {gf.assignment_title!r}, "
                     f"Canvas calls it {assignment.get('name')!r}")
    if assignment.get("published") is False:
        err("the assignment is unpublished; Canvas will not accept grades for it")
    if assignment.get("post_manually"):
        notes.append("grades are posted manually for this assignment: students "
                     "will not see these grades or comments until you post them")
    if assignment.get("moderated_grading"):
        notes.append("moderated assignment: grades are saved as provisional grades")
    if assignment.get("anonymous_grading"):
        notes.append("anonymous grading is on for this assignment")
    if gf.blank_entries:
        notes.append(f"{gf.blank_entries} named student(s) have no grade or comment; skipped")


def _plan_entry(entry: GradeEntry, gf: GradeFile, roster: Roster, section: dict | None,
                assignment: dict, existing: dict, seen: dict[int, int],
                allow_duplicate_comments: bool, err: _Errors) -> PlannedGrade | None:
    """One [STUDENT] block: who it is, what to send, what to warn about.
    None (with an error recorded) if it cannot be posted."""
    try:
        user = resolve_grade_entry(roster, entry, gf.section_id)
    except LookupError as exc:
        err(str(exc), entry)
        return None
    uid = user["id"]
    if uid in seen:
        err(f"{user.get('sortable_name')} is listed twice (also line {seen[uid]})", entry)
        return None
    seen[uid] = entry.line

    try:
        fields, warnings = grade_fields(entry, assignment)
    except ValueError as exc:
        err(str(exc), entry)
        return None

    sub = existing.get(uid)
    if sub is None:
        err(f"{user.get('sortable_name')} has no submission record for this "
            "assignment (not assigned to them?)", entry)
        return None

    if gf.section_id and section and \
            gf.section_id not in roster.sections_of_user.get(uid, []):
        warnings.append(f"not enrolled in section {section.get('name')}")

    skipped = False
    if "text_comment" in fields and not allow_duplicate_comments:
        posted = {_norm_comment(c.get("comment"))
                  for c in sub.get("submission_comments") or []}
        if _norm_comment(fields["text_comment"]) in posted:
            del fields["text_comment"]
            skipped = True

    before = _grade_before(sub)
    if before and "posted_grade" in fields and \
            not _same_grade(before, fields["posted_grade"]):
        warnings.append(f"replaces existing grade {before}")

    return PlannedGrade(entry=entry, user_id=uid,
                        student=user.get("sortable_name") or user.get("name") or "",
                        fields=fields, grade_before=before,
                        comment_skipped=skipped, warnings=warnings)


def _preview(text: str, width: int = 60) -> str:
    one_line = " ".join(text.split())
    return repr(one_line if len(one_line) <= width else one_line[:width - 1] + "…")


def verify_posted(it: PlannedGrade, sub: dict | None, gtype: str,
                  points: float | None = None) -> list[str]:
    """Compare what Canvas now holds against what was sent (see grade_check)."""
    if sub is None:
        return ["submission not found after posting"]
    problems = []
    f = it.fields
    if "excuse" in f and not sub.get("excused"):
        problems.append("not marked excused")
    if "posted_grade" in f:
        if sub.get("excused"):
            problems.append("still marked excused")
        else:
            wrong = grade_problem(f["posted_grade"], sub, gtype, points)
            problems += [wrong] if wrong else []
    if "text_comment" in f:
        posted = {_norm_comment(c.get("comment"))
                  for c in sub.get("submission_comments") or []}
        if _norm_comment(f["text_comment"]) not in posted:
            problems.append("comment not found")
    return problems


def _send(canvas: Canvas, plan: GradePlan, reporter: Reporter) -> str:
    """The bulk update and Canvas's job for it: the state it ended in. An error
    here doesn't say whether Canvas saved the grades, so they're read back."""
    message = ""
    try:
        progress = canvas.bulk_update_grades(
            plan.course_id, plan.assignment["id"],
            {it.user_id: it.fields for it in plan.to_send})
        progress = canvas.wait_for_progress(progress)
        job_state = progress.get("workflow_state") or ""
        message = progress.get("message") or ""
    except CANVAS_ERRORS as exc:
        job_state = "request failed" if isinstance(exc, CanvasHTTPError) else "connection lost"
        message = str(exc)
    if job_state == "completed":
        reporter.info("  Canvas job completed.")
    else:
        reporter.info(f"  ! Canvas job {job_state or 'did not finish'}"
                      + (f": {message}" if message else "")
                      + ". Checking what was saved anyway.")
    return job_state


def _row(plan: GradePlan, it: PlannedGrade, sub: dict | None, job_state: str,
         problems: list[str]) -> dict:
    """One student's line in the log."""
    a, sub = plan.assignment, sub or {}
    return {
        "file": plan.source.path.name,
        "course_id": plan.course_id,
        "assignment_id": a["id"],
        "assignment": a.get("name", ""),
        "section": (plan.section or {}).get("name", ""),
        "user_id": it.user_id,
        "student": it.student,
        "grade_before": it.grade_before,
        "grade_sent": "EXCUSED" if "excuse" in it.fields
                      else it.fields.get("posted_grade", ""),
        "comment_sent": it.fields.get("text_comment", ""),
        "comment_skipped_duplicate": "yes" if it.comment_skipped else "",
        "new_quiz_override": "yes" if plan.new_quiz else "",
        "job_state": job_state,
        "canvas_grade_after": _grade_before(sub),
        "canvas_entered_score_after": sub.get("entered_score", ""),
        "canvas_score_after": sub.get("score", ""),
        "result": outcome(problems) if it.fields else "nothing to send",
        "problems": "; ".join(problems),
        "note": late_note(sub),
    }


def unchecked_rows(plan: GradePlan, job_state: str, why: str) -> list[dict]:
    """The file's rows when Canvas couldn't be (or hasn't been) asked."""
    return [_row(plan, it, None, job_state, [f"{UNCHECKED}: {why}"] if it.fields else [])
            for it in plan.items]


def post_grade_plan(canvas: Canvas, plan: GradePlan,
                    reporter: Reporter = NULL) -> list[dict]:
    """One bulk update_grades call for the file, then a read-back check."""
    a = plan.assignment
    to_send = plan.to_send
    reporter.info(f"\nPosting {len(to_send)} update(s) for {a.get('name')} "
                  f"({plan.source.path.name})...")
    reporter.event(Stage(f"Posting {plan.source.path.name}", total=len(plan.items)))
    job_state = _send(canvas, plan, reporter)
    after = {s.get("user_id"): s
             for s in canvas.submissions_with_comments(plan.course_id, a["id"])}
    rows = []
    bad = 0
    for n, it in enumerate(plan.items, start=1):
        reporter.progress(n, len(plan.items), it.student)
        sub = after.get(it.user_id)
        problems = verify_posted(it, sub, a.get("grading_type") or "points",
                                 a.get("points_possible")) if it.fields else []
        if problems:
            bad += 1
            reporter.info(f"  ! {it.student} ({it.user_id}): " + "; ".join(problems))
        elif "posted_grade" in it.fields and late_note(sub):
            reporter.info(f"  note: {it.student} ({it.user_id}): {late_note(sub)}")
        reporter.event(ItemDone("grade", it.student,
                                "problem" if problems else
                                ("verified" if it.fields else "nothing to send"),
                                "; ".join(problems)))
        rows.append(_row(plan, it, sub, job_state, problems))
    if not bad:
        reporter.info(f"  Verified: all {len(to_send)} update(s) are on Canvas.")
    return rows


@dataclass
class GradePlanSet:
    """Every grade file checked against Canvas. Nothing has been posted."""
    plans: list[GradePlan]
    errors: list[str]                 # any error means nothing may be posted
    allow_new_quiz: bool = False      # the user chose to post to New Quizzes this run

    @property
    def new_quizzes_refused(self) -> list[GradePlan]:
        """Plans held back only because their assignment is a New Quiz."""
        return [] if self.allow_new_quiz else [p for p in self.plans if p.new_quiz]

    @property
    def total(self) -> int:
        return sum(len(p.to_send) for p in self.plans)


@watches_canvas()
def plan_grades(canvas: Canvas, paths: list[Path], course_id: int | None = None,
                allow_duplicate_comments: bool = False,
                allow_new_quiz: bool = False) -> GradePlanSet:
    """Parse and check every grade file. Reads only; posts nothing.

    A front end shows the plans (and errors), asks for confirmation, and
    then calls post_grade_plans(). course_id None means each file's section
    says which course it is in. allow_new_quiz must come from an explicit
    choice by the user for this run (a flag or a box ticked each time),
    never from a saved setting.
    """
    plans: list[GradePlan] = []
    errors: list[str] = []
    rosters: dict[int, Roster] = {}
    for path in paths:
        path = Path(path)
        try:
            gf = parse_grade_file(path)
        except (OSError, UnicodeDecodeError) as exc:
            errors.append(f"{path}: {exc}")
            continue
        except GradeFileError as exc:
            errors.append(str(exc))
            continue
        plan, errs = plan_grade_file(canvas, gf, course_id, rosters,
                                     allow_duplicate_comments, allow_new_quiz)
        errors += errs
        if plan:
            plans.append(plan)
    return GradePlanSet(plans, errors, allow_new_quiz)


@dataclass
class PostResult:
    rows: list[dict]                  # one per student, also written to the log
    log_path: Path | None             # None if the log could not be written
    failed: int                       # updates Canvas does not show afterwards


@watches_canvas(cancellable=False)
def post_grade_plans(canvas: Canvas, plans: GradePlanSet, log_dir: Path,
                     run_started: datetime, reporter: Reporter = NULL) -> PostResult:
    """Post every plan, verify each against Canvas, write the CSV log.

    Refuses a plan set that has errors: the caller must not get this far.
    """
    if plans.errors:
        raise InvalidInput("grade files have errors; nothing was posted")
    if any(p.new_quiz for p in plans.plans) and not plans.allow_new_quiz:
        raise InvalidInput("a grade file is for a New Quiz and posting to New Quizzes "
                           "was not allowed for this run; nothing was posted")
    rows: list[dict] = []
    stopped_before = None
    log = _PostLog(Path(log_dir), run_started)
    plan_list = [p for p in plans.plans if p.to_send]
    for n, plan in enumerate(plan_list):
        if reporter.cancelled():
            stopped_before = plan.source.path.name
            break
        # In the log before it's sent, and again once checked: whatever happens,
        # the log shows every file that may have reached Canvas.
        log.write(rows + unchecked_rows(plan, "sending", "Painter stopped before reading "
                                        "the grades back"))
        try:
            rows += post_grade_plan(canvas, plan, reporter)
        except CANVAS_ERRORS as exc:             # posted, or not: Canvas can't be asked
            rows += _cut_off(plan_list[n:], exc, reporter)
            break
        log.write(rows)

    log.write(rows)
    log.report(reporter)
    failed = sum(1 for r in rows if r["problems"])
    if failed:
        reporter.warning(f"{failed} update(s) could not be verified; see the log.")
    result = PostResult(rows, log.path, failed)
    if stopped_before is not None:
        raise Cancelled(f"stopped before posting {stopped_before}; "
                        f"{len(rows)} student row(s) posted earlier are in the log",
                        result)
    return result


def _cut_off(plans: list[GradePlan], exc: Exception, reporter: Reporter) -> list[dict]:
    """Rows for a file whose grades couldn't be read back, and for the files
    after it, which are not sent: Canvas isn't answering."""
    first, rest = plans[0], plans[1:]
    reporter.warning(f"  ! {first.source.path.name}: the grades couldn't be read back "
                     f"({exc}). They may or may not be on Canvas.")
    rows = unchecked_rows(first, "couldn't be read back", "Canvas couldn't be read after "
                          "sending; it may or may not have saved this")
    for plan in rest:
        reporter.warning(f"  ! {plan.source.path.name}: not sent, because Canvas isn't "
                         "answering.")
        rows += [_row(plan, it, None, "not sent",
                      ["not sent: Canvas isn't answering"] if it.fields else [])
                 for it in plan.items]
    return rows


def post_log_path(folder: Path, run_started: datetime) -> Path:
    return Path(folder) / run_started.strftime("grade_post_log_%Y%m%d_%H%M%S.csv")


class _PostLog:
    """The CSV record of what was sent, rewritten whole after every step."""

    def __init__(self, folder: Path, run_started: datetime):
        self.file = post_log_path(folder, run_started)
        self.path: Path | None = None            # once written
        self.error: OSError | None = None

    def write(self, rows: list[dict]) -> None:
        if not rows:
            return
        try:
            write_csv(self.file, list(rows[0].keys()), rows)
            self.path, self.error = self.file, None
        except OSError as exc:
            self.error = exc

    def report(self, reporter: Reporter) -> None:
        if self.error is not None:
            reporter.warning(f"\nCould not write log {self.file}: {self.error}")
        elif self.path:
            reporter.info(f"\nLog: {self.path}")


def replan_failed(canvas: Canvas, plans: GradePlanSet, result: PostResult,
                  allow_duplicate_comments: bool = False) -> GradePlanSet:
    """A plan set for just the rows that didn't verify, checked afresh.

    Each source file is planned again against Canvas as it is now, then cut
    down to the students whose row had problems. Re-planning (rather than
    resending the old fields) means a comment that did reach Canvas is not
    sent a second time, and before-values are current. Reads only.
    """
    failed = {(r["file"], r["user_id"]) for r in result.rows if r.get("problems")}
    sources = [p.source.path for p in plans.plans
               if any(f == p.source.path.name for f, _ in failed)]
    courses = {p.course_id for p in plans.plans}
    fresh = plan_grades(canvas, sources, courses.pop() if len(courses) == 1 else None,
                        allow_duplicate_comments, plans.allow_new_quiz)
    kept = []
    for plan in fresh.plans:
        plan.items = [it for it in plan.items
                      if (plan.source.path.name, it.user_id) in failed]
        if plan.items:
            kept.append(plan)
    return GradePlanSet(kept, fresh.errors, fresh.allow_new_quiz)
