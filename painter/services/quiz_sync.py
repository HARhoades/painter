"""Push a quiz draft to a Canvas course: plan, execute, verify (plan section 3.5).

plan_push only reads Canvas. execute_push makes the changes in this order:
gradebook group, images in text (course files), the quiz, its access windows
(one assignment override per section, quiz.windows), hot spot images, new
questions, changed questions, removed questions, the questions' order.
Each step that changes Canvas is recorded in the draft's course record at
once (storage.quizbind), so a push stopped halfway can be pushed again.
Then everything pushed is read back and compared ("verified"); the snapshot
the next push compares against is written from what Canvas actually holds.

Nothing is published: a new quiz stays unpublished, an existing one keeps
its state. Canvas has a known issue where updating a published New Quiz
through the API unpublishes it; if that happens, the push publishes it again
and says so, also when a later step fails. The record notes that a push of a
published quiz has begun, so if Canvas can't be reached to publish it again,
the next push offers to.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import mimetypes
from pathlib import Path

import requests

from painter.canvas.client import Canvas
from painter.domain.naming import slug
from painter.errors import CanvasHTTPError, NotFound, QuizFileError
from painter.events import NULL, Reporter, watches_canvas
from painter.quiz.accept import remote_order
from painter.quiz.changes import name_of
from painter.quiz.document import set_in_canvas_on
from painter.quiz.sync import (
    ADD, CANVAS_CHANGED, CANVAS_ONLY, CANT_CREATE, CHANGE, CONFLICT, DELETE,
    DELETED_IN_CANVAS, PUSHABLE, UNVERIFIED, QuizDiff, compare, desired_order, differences,
    hotspot_media, item_payload, local_media, quiz_payload, remote_item_payload, settle,
)
from painter.quiz.validate import card_label
from painter.quiz.windows import WindowPlan, describe, plan_overrides, same_dates, windows
from painter.services.quiz_authoring import check_drafts
from painter.storage.quizbind import (
    load_binding, media_hashes, new_binding, read_media, save_binding,
)

IMAGES_FOLDER = "Quiz images"
CANVAS_ERRORS = (CanvasHTTPError, requests.ConnectionError, requests.Timeout)


@dataclass(frozen=True)
class PushRequest:
    draft: Path
    course_id: int
    overwrite_canvas_changes: bool = False   # conflicts: the draft wins
    recreate_deleted: bool = False           # questions deleted in Canvas: add them again
    delete_with_attempts: bool = False       # remove questions even if students took it
    # (the window can also tick single questions, and the quiz, to replace them)


@dataclass
class PushPlan:
    request: PushRequest
    base_url: str
    doc: dict | None = None
    binding: dict = field(default_factory=dict)
    diff: QuizDiff | None = None
    errors: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    group_to_create: str | None = None
    attempts: bool = False                   # students have submitted this quiz
    published: bool | None = None            # as it should be after the push
    republish: bool = False                  # an interrupted push left it unpublished
    hashes: dict = field(default_factory=dict)
    uploads: list[str] = field(default_factory=list)       # images in text
    hot_uploads: list[str] = field(default_factory=list)   # hot spot images
    manual: list[str] = field(default_factory=list)        # set in Canvas by hand
    replace_quiz: bool = False      # chosen: replace settings changed in Canvas
    replace_order: bool = False     # chosen: replace an order changed in Canvas
    accept_quiz: bool = False       # chosen: Canvas's settings, order, into the draft
    accept_order: bool = False
    remote_quiz: dict | None = None                         # as Canvas has them now
    remote_items: list[dict] = field(default_factory=list)
    group_names: dict = field(default_factory=dict)         # gradebook groups, id -> name
    windows: WindowPlan = field(default_factory=WindowPlan)   # access windows

    @property
    def quiz_selected(self) -> bool:
        d = self.diff
        force = self.request.overwrite_canvas_changes or self.replace_quiz
        return d is not None and (d.quiz in (ADD, CHANGE) or
                                  (d.quiz in (CONFLICT, CANVAS_CHANGED, UNVERIFIED) and force))

    @property
    def order_selected(self) -> bool:
        """Put the questions in the draft's order. An order changed in Canvas is kept
        unless the user says otherwise."""
        d = self.diff
        return d is not None and d.moved and (
            not d.moved_in_canvas or self.replace_order or
            self.request.overwrite_canvas_changes)

    @property
    def accepting(self) -> int:
        """Changes to take from Canvas into the draft."""
        if self.diff is None:
            return 0
        return sum(d.accept for d in self.diff.items) + int(self.accept_quiz) + \
            int(self.accept_order)

    @property
    def total(self) -> int:
        """Changes the push would make (0: nothing to push)."""
        if self.diff is None:
            return 0
        return (int(self.quiz_selected) + len(self.diff.doing()) + int(self.order_selected) +
                len(self.uploads) + len(self.hot_uploads) + int(bool(self.group_to_create)) +
                len(self.windows.actions) + int(self.republish))


@dataclass
class PushResult:
    plan: PushPlan
    done: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    unverified: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    assignment_id: int | None = None

    @property
    def ok(self) -> bool:
        return not self.failed and not self.unverified


# ---- planning (reads only) ------------------------------------------------------------
def _remote(canvas: Canvas, plan: PushPlan):
    """The quiz, its items and its assignment in Canvas, if the draft is bound
    and the quiz still exists there."""
    b, cid = plan.binding, plan.request.course_id
    if not b.get("assignment_id"):
        if b.get("creating_quiz"):
            plan.notes.append("The last push was interrupted while it was making the quiz. "
                              f"If Canvas already has {plan.doc.get('title')!r}, delete that "
                              "copy: this push makes a new one.")
        return None, []
    try:
        quiz = canvas.new_quiz(cid, b["assignment_id"])
        items = canvas.new_quiz_items(cid, b["assignment_id"])
        assignment = canvas.assignment(cid, b["assignment_id"])
    except NotFound:
        plan.notes.append(f"The quiz this draft was pushed to (assignment "
                          f"{b['assignment_id']}) is gone from Canvas: the push makes a "
                          "new one.")
        fresh = new_binding(plan.base_url, cid)
        fresh.update(media=b.get("media") or {}, assignment_group_id=None)
        plan.binding = fresh
        return None, []
    now = bool(assignment.get("published"))
    plan.republish = bool(b.get("republish")) and not now
    plan.published = now or plan.republish
    stale = bool(b.pop("republish", None)) and now           # published by hand since
    if settle(b, quiz, items) or stale:                      # an interrupted push
        save_binding(plan.request.draft, b, plan.base_url, pushed=False)
    if plan.republish:
        b["republish"] = True
    plan.attempts = bool(assignment.get("has_submitted_submissions"))
    return quiz, items


def _group(canvas: Canvas, plan: PushPlan) -> None:
    """The gradebook group, by name, in this course (made by the push if missing)."""
    name = ((plan.doc.get("gradebook") or {}).get("assignment_group") or "").strip()
    if not name:
        plan.binding["assignment_group_id"] = None
        return
    hit = next((g for g in canvas.assignment_groups(plan.request.course_id)
                if (g.get("name") or "").strip().casefold() == name.casefold()), None)
    if hit is None:
        plan.group_to_create = name
    else:
        plan.binding["assignment_group_id"] = hit.get("id")


def _uploads(plan: PushPlan) -> None:
    b = plan.binding
    hot = hotspot_media(plan.doc)
    for path in sorted(set(plan.diff.media) | hot):
        if path not in plan.hashes:
            continue
        uploads = b["hotspot_media"] if path in hot else b["media"]
        if (uploads.get(path) or {}).get("sha256") != plan.hashes[path]:
            (plan.hot_uploads if path in hot else plan.uploads).append(path)


def _windows(canvas: Canvas, plan: PushPlan) -> None:
    """The access windows as overrides in this course: which to make, change or
    remove, and the sections the course doesn't have."""
    owned = plan.binding.get("overrides") or {}
    if not windows(plan.doc) and not owned:
        return
    cid, aid = plan.request.course_id, plan.binding.get("assignment_id")
    sections = canvas.sections(cid) if windows(plan.doc) else []
    overrides = canvas.assignment_overrides(cid, aid) if aid else []
    plan.windows = plan_overrides(plan.doc, sections, overrides, owned)
    for window, section in plan.windows.missing:
        plan.notes.append(f"Access window {window!r} names section {section!r}, which this "
                          "course doesn't have: its students would get the quiz's own dates. "
                          f"(Sections here: {', '.join(s.get('name') or '' for s in sections)})")
    taken = [a.section for a in plan.windows.actions if a.adopted]
    if taken:
        plan.notes.append("Dates set in Canvas for these sections are replaced by the "
                          f"draft's access windows: {', '.join(taken)}.")


def _attempt_rules(plan: PushPlan) -> None:
    if not plan.attempts:
        return
    plan.notes.append("Students have already taken this quiz. Changing answers or points "
                      "may not regrade their attempts.")
    for d in plan.diff.items:
        if d.state == DELETE and d.selected and not plan.request.delete_with_attempts:
            d.selected = False
            plan.notes.append(f"Not removing {d.label}: students have taken the quiz "
                              "(allow it with --delete-with-attempts, or tick it).")


@watches_canvas()
def plan_push(canvas: Canvas, req: PushRequest, reporter: Reporter = NULL) -> PushPlan:
    """Read the draft and Canvas and work out what a push would do."""
    plan = PushPlan(req, canvas.base)
    (check,) = check_drafts([req.draft])
    if check.error:
        raise QuizFileError(check.error)
    plan.doc = check.doc
    labels = {i["id"]: card_label(n, i) for n, i in enumerate(plan.doc["items"], 1)}
    plan.errors = [p.text(labels.get(p.item, "quiz" if p.item is None else ""))
                   for p in check.blocking]
    plan.binding = load_binding(req.draft, canvas.base, req.course_id)
    reporter.info(f"Reading course {req.course_id} in Canvas…")
    quiz, items = _remote(canvas, plan)
    plan.remote_quiz, plan.remote_items = quiz, items
    _group(canvas, plan)
    plan.hashes = media_hashes(req.draft, local_media(plan.doc))
    plan.diff = compare(plan.doc, plan.binding, quiz, items, plan.hashes,
                        req.overwrite_canvas_changes, req.recreate_deleted)
    if plan.diff.quiz in (CANVAS_CHANGED, CONFLICT, UNVERIFIED):
        plan.group_names = {g.get("id"): g.get("name")
                            for g in canvas.assignment_groups(req.course_id)}
    _uploads(plan)
    _windows(canvas, plan)
    _attempt_rules(plan)
    canvas_note = _canvas_changes_note(plan.diff)
    if canvas_note:
        plan.notes.append(canvas_note)
    plan.manual = set_in_canvas_on(plan.doc.get("settings") or {})
    return plan


def _count(n: int, what: str) -> str:
    return f"{n} {what}{'s' * (n != 1)}"


def _canvas_changes_note(d) -> str:
    """One plain summary of what was edited in Canvas since the last push."""
    parts = []
    for state, words in ((CANVAS_CHANGED, "changed in Canvas only"),
                         (CONFLICT, "changed in both Canvas and Painter"),
                         (UNVERIFIED, "sent but not checked, because the push was "
                                      "interrupted")):
        n = sum(x.state == state for x in d.items)
        quiz = d.quiz == state
        if n or quiz:
            what = " and ".join(([_count(n, "question")] if n else []) +
                                (["the quiz's settings"] if quiz else []))
            parts.append(f"{what} {words}")
    if not parts:
        return ""
    return ("Since the last push, " + "; ".join(parts) + ". Canvas's version is kept "
            "unless you choose otherwise below: take it into the draft, or send the draft's "
            "(on the command line: --overwrite-canvas-changes), which loses the edits made "
            "in Canvas.")


# ---- executing --------------------------------------------------------------------------
def _names(paths: list[str]) -> str:
    """Payload paths as one phrase: "question text and answer options"."""
    names = []
    for p in paths:
        n = name_of(p).removeprefix("the ")
        if n not in names:
            names.append(n)
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


class _Run:
    def __init__(self, canvas: Canvas, plan: PushPlan, reporter: Reporter):
        self.canvas, self.plan, self.reporter = canvas, plan, reporter
        self.labels = {d.item_id: d.label for d in plan.diff.items if d.item_id}
        self.b, self.cid = plan.binding, plan.request.course_id
        self.result = PushResult(plan, assignment_id=self.b.get("assignment_id"))
        self.steps, self.step = plan.total + 1, 0
        self.pushed: set[str] = set()            # cards sent this run (verified after)

    def save(self) -> None:
        save_binding(self.plan.request.draft, self.b, self.plan.base_url)

    def tick(self, label: str) -> None:
        self.step += 1
        self.reporter.progress(self.step, self.steps, label)

    def did(self, text: str) -> None:
        self.result.done.append(text)
        self.reporter.info(f"  ✓ {text}")

    def failed(self, text: str, exc: Exception) -> None:
        self.result.failed.append(f"{text}: {exc}")
        self.reporter.warning(f"  ✕ {text}: {exc}")

    @property
    def aid(self) -> int:
        return self.b["assignment_id"]


def _make_group(run: _Run) -> None:
    name = run.plan.group_to_create
    if name:
        g = run.canvas.create_assignment_group(run.cid, name)
        run.b["assignment_group_id"] = g.get("id")
        run.save()
        run.did(f"gradebook group {name!r} made")
        run.tick("gradebook group")


def _upload_text_images(run: _Run) -> None:
    folder = f"{IMAGES_FOLDER}/{slug(run.plan.doc.get('title') or 'quiz', 40)}"
    for path in run.plan.uploads:
        name = path.rsplit("/", 1)[-1]
        ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
        f = run.canvas.upload_course_file(run.cid, name, read_media(run.plan.request.draft,
                                                                     path), ctype, folder)
        run.b["media"][path] = {"sha256": run.plan.hashes[path], "file_id": f.get("id"),
                                "url": f"{run.plan.base_url}/courses/{run.cid}/files/"
                                       f"{f.get('id')}/preview"}
        run.save()
        run.did(f"image {name} uploaded to the course's files ({folder})")
        run.tick(name)


def _upload_hotspot_images(run: _Run) -> None:
    for path in run.plan.hot_uploads:
        name = path.rsplit("/", 1)[-1]
        ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
        url = run.canvas.quiz_media_upload(run.cid, run.aid,
                                           read_media(run.plan.request.draft, path), ctype)
        run.b["hotspot_media"][path] = {"sha256": run.plan.hashes[path], "url": url}
        run.save()
        run.did(f"hot spot image {name} uploaded")
        run.tick(name)


def _push_quiz(run: _Run) -> None:
    plan = run.plan
    if not plan.quiz_selected:
        return
    payload = quiz_payload(plan.doc, run.b, plan.hashes)
    if plan.diff.quiz == ADD:
        run.b["creating_quiz"] = True
        run.save()
        try:
            q = run.canvas.create_new_quiz(run.cid, payload)
        except CanvasHTTPError as exc:
            if exc.response is not None and exc.response.status_code < 500:
                run.b.pop("creating_quiz")                   # refused: nothing was made
                run.save()
            raise
        run.b.pop("creating_quiz")
        run.b.update(assignment_id=int(q.get("assignment_id") or q["id"]), items={},
                     quiz={"pushed": None, "remote": None, "unverified": payload})
        run.result.assignment_id = run.aid
        run.save()
        run.did(f"quiz made in Canvas (assignment {run.aid}, unpublished)")
    else:
        run.b["quiz"] = {**(run.b.get("quiz") or {}), "unverified": payload}
        run.save()                                           # before it's sent
        run.canvas.update_new_quiz(run.cid, run.aid, payload)
        run.did("quiz settings updated")
    run.tick("quiz")


def _push_windows(run: _Run) -> None:
    """One override per section in an access window; Painter's own are updated
    or removed. Each is recorded at once, so a stopped push can go again."""
    owned = run.b.setdefault("overrides", {})
    for a in run.plan.windows.actions:
        line = describe(a)[2:]
        try:
            if a.kind == "create":
                o = run.canvas.create_assignment_override(run.cid, run.aid, a.section_id,
                                                          a.dates)
                owned[a.section_id] = str(o.get("id"))
            elif a.kind == "update":
                run.canvas.update_assignment_override(run.cid, run.aid, a.override_id,
                                                      a.dates)
                owned[a.section_id] = a.override_id
            else:
                run.canvas.delete_assignment_override(run.cid, run.aid, a.override_id)
                owned.pop(a.section_id, None)
            run.save()
            run.did(line)
        except CANVAS_ERRORS as exc:
            run.failed(line, exc)
        run.tick(line)


def _verify_windows(run: _Run) -> None:
    wanted = run.plan.windows.wanted
    if not wanted and not run.plan.windows.actions:
        return
    have = {str(o.get("course_section_id")): o
            for o in run.canvas.assignment_overrides(run.cid, run.aid)}
    for sid, dates in wanted.items():
        o = have.get(sid)
        if o is None or not same_dates(dates, o):
            name = (o or {}).get("title") or f"section {sid}"
            run.result.unverified.append(f"access window for {name}: Canvas has "
                                         + ("no override" if o is None else "other dates"))


def _push_items(run: _Run) -> None:
    plan = run.plan
    cards = {i["id"]: i for i in plan.doc["items"]}
    position = {i["id"]: n for n, i in enumerate(plan.doc["items"], start=1)}
    for d in plan.diff.items:
        if not d.selected or d.state not in PUSHABLE:
            continue
        try:
            _push_one(run, d, cards, position)
        except CANVAS_ERRORS as exc:
            if not (d.state in (ADD, DELETED_IN_CANVAS) and _made_anyway(run, d)):
                run.failed(d.label, exc)
        run.tick(d.label)


def _made_anyway(run: _Run, d) -> bool:
    """After an add failed: an error doesn't prove Canvas didn't make the item
    (adds are never retried). Look for it among the items no card is bound to;
    if it's there, record it rather than make it again next time. If Canvas
    can't be asked now, the record's "creating" has the next push look."""
    try:
        remote = run.canvas.new_quiz_items(run.cid, run.aid)
    except CANVAS_ERRORS:
        return False
    was = (run.b["items"].get(d.item_id) or {}).get("canvas_id")
    settle(run.b, None, remote)
    run.save()
    if (run.b["items"].get(d.item_id) or {}).get("canvas_id") in (None, was):
        return False
    run.pushed.add(d.item_id)
    run.did(f"{d.label} added (Canvas answered with an error but had made it)")
    return True


def _push_one(run: _Run, d, cards: dict, position: dict) -> None:
    if d.state == DELETE:
        run.canvas.delete_quiz_item(run.cid, run.aid, d.canvas_id)
        run.b["items"].pop(d.item_id, None)
        run.save()
        run.did(f"{d.label} removed")
        return
    payload = item_payload(cards[d.item_id], run.b, run.plan.hashes)
    if d.state in (ADD, DELETED_IN_CANVAS):
        run.b.setdefault("creating", {})[d.item_id] = payload
        run.save()                                           # before it's sent
        made = run.canvas.create_quiz_item(run.cid, run.aid,
                                           {**payload, "position": position[d.item_id]})
        run.b["creating"].pop(d.item_id)
        run.b["items"][d.item_id] = {"canvas_id": str(made["id"]), "pushed": None,
                                     "remote": None, "unverified": payload}
        run.pushed.add(d.item_id)
        run.save()
        run.did(f"{d.label} added")
    else:
        run.b["items"][d.item_id]["unverified"] = payload
        run.save()                                           # before it's sent
        run.canvas.update_quiz_item(run.cid, run.aid, d.canvas_id, payload)
        run.pushed.add(d.item_id)
        run.did(f"{d.label} updated")


def _order(run: _Run) -> None:
    """Put the questions in the draft's order; items Canvas has that the draft
    doesn't (passages, bank entries, questions added in Canvas) go after them."""
    remote = sorted(run.canvas.new_quiz_items(run.cid, run.aid),
                    key=lambda q: q.get("position") or 0)
    current = [str(q["id"]) for q in remote]
    if run.plan.diff.moved_in_canvas and not run.plan.order_selected:
        return                                   # Canvas's order stays, as the plan said
    wanted = [c for c in desired_order(run.plan.doc, run.b) if c in current]
    target = wanted + [c for c in current if c not in wanted]
    moved = 0
    for n, cid in enumerate(target, start=1):
        if current.index(cid) + 1 != n:
            run.canvas.update_quiz_item(run.cid, run.aid, cid, {"position": n})
            current.remove(cid)
            current.insert(n - 1, cid)
            moved += 1
    if moved:
        run.did(f"questions put in order ({moved} moved)")
    if run.plan.order_selected:
        run.tick("order")


def _verify(run: _Run) -> None:
    """Read back what was pushed; the next push compares against what Canvas holds."""
    quiz = run.canvas.new_quiz(run.cid, run.aid)
    remote = {str(q["id"]): q for q in run.canvas.new_quiz_items(run.cid, run.aid)}
    snap = run.b.get("quiz") or {}
    sent = snap.get("unverified")
    if sent and run.plan.quiz_selected:
        view = {k: quiz.get(k) for k in sent}
        off = differences(sent, view)
        if off:
            run.result.unverified.append(f"quiz settings: Canvas holds a different "
                                         f"{_names(off)} from what was sent")
        run.b["quiz"] = {"pushed": sent, "remote": view}
    for item_id, s in run.b["items"].items():
        qi = remote.get(str(s.get("canvas_id")))
        if qi is None or not s.get("unverified") or item_id not in run.pushed:
            continue
        mine, sent = remote_item_payload(qi), s.pop("unverified")
        off = differences(sent, mine)
        if off:
            label = run.labels.get(item_id, f"question {item_id[:8]}")
            run.result.unverified.append(f"{label}: Canvas holds a different "
                                         f"{_names(off)} from what was sent")
        s.update(pushed=sent, remote=mine)
    if run.plan.order_selected or not run.plan.diff.moved_in_canvas:
        run.b["order"] = remote_order(run.b, list(remote.values()))
    settle(run.b, quiz, list(remote.values()))      # changes that failed: did they arrive?
    run.save()
    run.tick("verify")


def _republish(run: _Run) -> None:
    if not run.plan.published or not run.b.get("assignment_id"):
        return
    if not run.canvas.assignment(run.cid, run.aid).get("published"):
        run.canvas.set_assignment_published(run.cid, run.aid, True)
        run.result.notes.append("Canvas unpublished the quiz when it was updated (a known "
                                "Canvas issue); Painter published it again.")
    if run.b.pop("republish", None):
        run.save()
    if run.plan.republish:
        run.did("quiz published again")
        run.tick("publish")


def _republish_after(run: _Run) -> None:
    """A step failed: publish the quiz again all the same, if Canvas answers."""
    if not run.plan.published:
        return
    try:
        _republish(run)
    except CANVAS_ERRORS:
        run.result.notes.append("This quiz was published, and Canvas may have unpublished it "
                                "during the push. Canvas couldn't be asked: check it there, or "
                                "push again to publish it.")


@watches_canvas(cancellable=False)
def execute_push(canvas: Canvas, plan: PushPlan, reporter: Reporter = NULL) -> PushResult:
    """Make the planned changes, then verify. Never called with plan.errors.

    If Canvas fails partway, the result says what was done and where it stopped;
    if nothing was done yet, the error is raised."""
    if plan.errors:
        raise QuizFileError("the draft has problems to fix before it can be pushed")
    run = _Run(canvas, plan, reporter)
    if plan.published and run.b.get("assignment_id"):
        run.b["republish"] = True                # until the end: see _republish
        run.save()
    try:
        _steps(run)
        _republish(run)
    except CANVAS_ERRORS as exc:
        _republish_after(run)
        if not run.result.done:
            raise
        run.failed("the push stopped here, before the rest was sent or checked", exc)
        run.result.notes.append("What was done is recorded. Check again to see what's left "
                                "to push.")
    except BaseException:
        _republish_after(run)
        raise
    if plan.manual:
        run.result.notes.append("Set these in the quiz's Settings tab in Canvas: " +
                                "; ".join(plan.manual))
    return run.result


def _steps(run: _Run) -> None:
    _make_group(run)
    _upload_text_images(run)
    _push_quiz(run)
    if not run.b.get("assignment_id"):
        return
    _push_windows(run)
    _upload_hotspot_images(run)
    _push_items(run)
    _order(run)
    _verify(run)
    _verify_windows(run)


# ---- describing --------------------------------------------------------------------------
@dataclass
class PlanEntry:
    label: str                      # "Q2 'Pivot tables'" or "Quiz settings"
    lines: list[str]                # what changed, in words
    diff: object = None             # the ItemDiff (None: the quiz's settings)
    choice: str = ""                # what sending the draft's side does ("": no choice)
    accept: str = ""                # what taking Canvas's side does ("": no choice)
    what: str = "item"              # "item" | "quiz" | "order"


@dataclass
class PlanSection:
    key: str                        # "painter" | "both" | "canvas" | "new" | …
    title: str
    explain: str
    entries: list[PlanEntry]


SECTIONS = (
    ("painter", (CHANGE,), "Changed in Painter",
     "Edited in the draft since the last push. Pushing sends these to Canvas."),
    ("both", (CONFLICT,), "Changed in both Painter and Canvas",
     "Edited in the draft and in Canvas since the last push. Canvas's version is kept "
     "unless you choose: use it in the draft (losing the draft's edit), or send mine "
     "(losing the edit in Canvas)."),
    ("canvas", (CANVAS_CHANGED,), "Changed in Canvas only",
     "Edited in Canvas since the last push; the draft hasn't changed. Use Canvas's "
     "version to bring the edit into the draft, or send mine to undo it in Canvas."),
    ("unchecked", (UNVERIFIED,), "Sent, but not checked",
     "The last push was interrupted before Painter could read these back, and Canvas "
     "doesn't hold exactly what was sent: Canvas may have tidied the text, or someone may "
     "have edited it. Canvas's version is kept unless you choose to send the draft's."),
    ("canvas-only", (CANVAS_ONLY,), "Only in Canvas",
     "Made in Canvas, not by Painter. Left as they are unless you add them to the draft."),
    ("new", (ADD,), "New in Painter", "Added to the draft; pushing adds them to Canvas."),
    ("removed", (DELETE,), "Removed from the draft",
     "Still in Canvas, and removed there by a push unless you leave them."),
    ("deleted", (DELETED_IN_CANVAS,), "Deleted in Canvas",
     "Removed in Canvas since the last push. Take them out of the draft too, or add "
     "them to Canvas again."),
    ("other", (CANT_CREATE,), "Not pushed",
     "A kind of question Canvas's API can't create."),
)
TICK = {CONFLICT: "send the draft's version", CANVAS_CHANGED: "send the draft's version",
        UNVERIFIED: "send the draft's version",
        DELETE: "remove it from Canvas", DELETED_IN_CANVAS: "add it again"}
ACCEPT = {CONFLICT: "use Canvas's version", CANVAS_CHANGED: "use Canvas's version",
          UNVERIFIED: "use Canvas's version", DELETED_IN_CANVAS: "remove it from my draft",
          CANVAS_ONLY: "add it to my draft"}
LEAVE, TAKE, SEND = "leave", "take", "send"       # an entry's answer


def answer(plan: PushPlan, e: PlanEntry) -> str:
    if e.what == "quiz":
        return TAKE if plan.accept_quiz else SEND if plan.quiz_selected else LEAVE
    if e.what == "order":
        return TAKE if plan.accept_order else SEND if plan.order_selected else LEAVE
    return TAKE if e.diff.accept else SEND if e.diff.selected else LEAVE


def choose(plan: PushPlan, e: PlanEntry, value: str) -> None:
    """The user's answer for one entry: leave it for now, take Canvas's version into
    the draft, or send the draft's."""
    if e.what == "quiz":
        plan.accept_quiz, plan.replace_quiz = value == TAKE, value == SEND
    elif e.what == "order":
        plan.accept_order, plan.replace_order = value == TAKE, value == SEND
    else:
        e.diff.accept, e.diff.selected = value == TAKE, value == SEND


def _entry_lines(state: str, in_painter: list[str], in_canvas: list[str]) -> list[str]:
    if state == CONFLICT:
        return [f"In Painter: {x}" for x in in_painter] + \
            [f"In Canvas: {x}" for x in in_canvas]
    return list(in_painter if state == CHANGE else in_canvas if state in (CANVAS_CHANGED, UNVERIFIED)
                else [])


def plan_sections(plan: PushPlan) -> list[PlanSection]:
    """The plan's questions (and the quiz's settings) by what happened to them,
    each with what changed in words. Empty sections are left out."""
    d = plan.diff
    out = []
    for key, states, title, explain in SECTIONS:
        entries = []
        if d.quiz in states and d.quiz != ADD:
            entries.append(PlanEntry("Quiz settings",
                                     _entry_lines(d.quiz, d.quiz_in_painter,
                                                  d.quiz_in_canvas),
                                     None, TICK.get(d.quiz, ""), ACCEPT.get(d.quiz, ""),
                                     "quiz"))
        if key == "canvas" and d.moved and d.moved_in_canvas:
            entries.append(PlanEntry("The questions' order", [], None,
                                     "put them in the draft's order", "use Canvas's order",
                                     "order"))
        if key == "new" and d.quiz == ADD:
            entries.append(PlanEntry("The quiz itself (made unpublished)", [], what="quiz"))
        for x in d.items:
            if x.state in states:
                entries.append(PlanEntry(x.label, _entry_lines(x.state, x.in_painter,
                                                               x.in_canvas),
                                         x, TICK.get(x.state, ""), ACCEPT.get(x.state, "")))
        if entries:
            out.append(PlanSection(key, title, explain, entries))
    return out


def also_lines(plan: PushPlan) -> list[str]:
    """The plan's other steps: group, images, access windows, order."""
    lines = []
    if plan.group_to_create:
        lines.append(f"+ make gradebook group {plan.group_to_create!r}")
    lines += [f"+ upload image {p}" for p in plan.uploads + plan.hot_uploads]
    lines += [describe(a) for a in plan.windows.actions]
    if plan.order_selected:
        lines.append("~ put the questions in the draft's order")
    if plan.republish:
        lines.append("~ publish the quiz again (a push that was interrupted left it "
                     "unpublished)")
    return lines


def plan_lines(plan: PushPlan) -> list[str]:
    """The plan as text (the CLI prints it; the window shows the same sections)."""
    where = f"course {plan.request.course_id}" + (
        f", assignment {plan.binding['assignment_id']}" if plan.binding.get("assignment_id")
        else " (a new quiz)")
    lines = [f"{plan.doc.get('title')} → {where}"]
    for sec in plan_sections(plan):
        lines.append(f"  {sec.title.upper()} ({len(sec.entries)})")
        for e in sec.entries:
            sent = answer(plan, e) == SEND
            if e.choice:
                mark = "[x]" if sent else "[ ]"
                lines.append(f"  {mark} {e.label}" + (f" — {e.choice}" if sent else
                                                       " — kept as Canvas has it"))
            else:
                lines.append(f"  {'·' if sec.key in ('other', 'canvas-only') else '~' if sec.key == 'painter' else '+'}"
                             f" {e.label}")
            lines += [f"        {x}" for x in e.lines]
    also = also_lines(plan)
    if also:
        lines.append("  ALSO")
        lines += [f"  {x}" for x in also]
    lines += [f"  note: {n}" for n in plan.notes]
    return lines
