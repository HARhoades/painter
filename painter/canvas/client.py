"""Canvas REST client: auth, retry, rate-limit pacing, pagination, downloads."""
from __future__ import annotations

from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path
import random
import threading
import time

import requests

from painter.canvas.allowance import Allowance
from painter.canvas.jobs import poll_until
from painter.storage.atomic import atomic_write
from painter.errors import Cancelled, InvalidInput, error_for_status


# --------------------------------------------------------------------------
# Throttling, retry and polling limits
# --------------------------------------------------------------------------
# Canvas throttles per API token with a leaky bucket. Every response carries
# X-Request-Cost and, when throttling applies, X-Rate-Limit-Remaining. A
# throttled request is answered 429 (current docs) or 403 "Rate Limit
# Exceeded" (older instances); both are retried here.
MAX_ATTEMPTS = 6            # first try + 5 retries


BACKOFF_BASE = 2.0          # seconds; doubles per retry ...


BACKOFF_CAP = 60.0          # ... but never waits longer than this


RATE_LOW_WATER = 150.0      # pace requests once the bucket drops below this


RATE_REFILL_PER_SEC = 10.0  # approximate refill rate; Canvas does not publish it


PACE_CAP = 20.0             # longest single pacing pause, seconds


JOB_ENDED = ("completed", "failed", "canceled", "cancelled")   # a Progress job is over


DOWNLOAD_ATTEMPTS = 4       # whole-file retries when a transfer is cut off


WAIT_SLICE = 1.0            # longest sleep between cancel checks, seconds


STOP_CHECK_BYTES = 1 << 20  # a download asks whether to stop after each MiB


def is_throttled(resp: requests.Response) -> bool:
    """429, or the older 403 whose body says the rate limit was exceeded."""
    if resp.status_code == 429:
        return True
    return resp.status_code == 403 and "rate limit" in (resp.text or "").lower()


def retry_after_seconds(resp: requests.Response) -> float | None:
    """Retry-After in seconds, if the server sent a numeric one."""
    try:
        value = float(resp.headers.get("Retry-After", ""))
    except ValueError:
        return None
    return value if value >= 0 else None


def backoff_delay(attempt: int, retry_after: float | None = None) -> float:
    """Wait before retry number `attempt` (0-based).

    Exponential with jitter, capped at BACKOFF_CAP, so repeated throttling
    never turns into a tight loop that drains the bucket again the moment it
    refills. A server-supplied Retry-After wins, within the same cap.
    """
    if retry_after is not None:
        return min(retry_after, BACKOFF_CAP)
    ceiling = min(BACKOFF_CAP, BACKOFF_BASE * (2 ** attempt))
    return ceiling / 2 + random.uniform(0, ceiling / 2)


@dataclass
class FetchResult:
    """What fetch_file did. Truthy when the file was newly downloaded."""
    fresh: bool
    note: str | None = None      # e.g. size differs from what Canvas listed

    def __bool__(self) -> bool:
        return self.fresh


# --------------------------------------------------------------------------
# Canvas API client
# --------------------------------------------------------------------------
def check_base_url(base_url: str) -> str:
    """The Canvas address, normalised; https only, since every request
    carries the API token (review finding 16)."""
    parsed = requests.utils.urlparse((base_url or "").strip())
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise InvalidInput(f"--base-url must be an https:// address, e.g. "
                         f"https://yourschool.instructure.com (got {base_url!r})")
    return base_url.strip().rstrip("/")


class Canvas:
    def __init__(self, base_url: str, token: str, per_page: int = 100,
                 allowance: Allowance | None = None):
        self.base = check_base_url(base_url)
        self.per_page = per_page
        self.session = requests.Session()
        self.session.headers["Authorization"] = f"Bearer {token}"
        self.sleep = time.sleep          # swapped out in tests
        # Set by a service while it runs (events.watch): told about every
        # pause, and asked between short slices of it whether to stop.
        self.on_wait = None              # callable(reason, seconds, percent)
        self.should_stop = None          # callable() -> bool
        self.stats = {"requests": 0, "throttled": 0, "retries": 0,
                      "paced_seconds": 0.0, "min_remaining": None,
                      "throttle_seconds": 0.0}
        self._mark_min: float | None = None  # lowest remaining since rate_mark()
        # Shared with every clone: the pause after throttling, and how many
        # requests are in the air at once (canvas/allowance.py).
        self.allowance = allowance or Allowance()
        # Parallel downloads: stats are shared between threads, so every change
        # to them goes through this lock. Held only for the update itself,
        # never across a request or a sleep.
        self._lock = threading.Lock()
        self._local = threading.local()      # per-thread session (download workers)
        self.clock = time.monotonic          # swapped out in tests

    # ---- threads -----------------------------------------------------------
    def clone(self) -> "Canvas":
        """A second client for the same Canvas and token, for one task. Its
        session, counts and cancel are its own; the token's allowance is shared.

        on_wait / should_stop are set per running service (events.watch) and
        requests.Session is not thread-safe, so a service that runs alongside
        another one (grade posting confirming in the background while a
        download runs) needs its own client rather than this one: on a shared
        one, stopping a lookup could stop a push.
        """
        twin = Canvas(self.base, "", self.per_page, self.allowance)
        twin.session.headers.update(self.session.headers)
        twin.sleep, twin.clock = self.sleep, self.clock
        return twin

    def attach_thread_session(self) -> None:
        """Give the calling thread its own requests.Session (same headers).

        requests.Session is not documented as thread-safe, so each download
        worker calls this once (ThreadPoolExecutor initializer). Every other
        thread keeps using self.session, exactly as before.
        """
        own = requests.Session()
        own.headers.update(self.session.headers)
        self._local.session = own

    def _session(self):
        return getattr(self._local, "session", None) or self.session

    def _bump(self, key: str, n: float = 1) -> None:
        with self._lock:
            self.stats[key] += n

    def _hold_off(self, seconds: float) -> None:
        """Tell the other threads to wait `seconds` before their next request."""
        self.allowance.hold_off(self.clock() + seconds)

    def _await_gate(self) -> None:
        """Wait out another thread's throttling pause, if one is running.
        The thread that was throttled already waits in _request itself."""
        delay = self.allowance.delay(self.clock())
        if delay > 0:
            self.wait(delay, "Canvas is rate-limiting requests; waiting")

    def _note_rate(self, resp: requests.Response) -> float | None:
        try:
            remaining = float(resp.headers["X-Rate-Limit-Remaining"])
        except (KeyError, ValueError):
            return None
        with self._lock:
            low = self.stats["min_remaining"]
            self.stats["min_remaining"] = remaining if low is None else min(low, remaining)
            mark = self._mark_min
            self._mark_min = remaining if mark is None else min(mark, remaining)
        return remaining

    def wait(self, seconds: float, reason: str, percent: float | None = None,
             cancellable: bool = True) -> None:
        """Pause, telling on_wait why. With should_stop set (a front end that
        can cancel) and cancellable, the pause is slept in slices of at most
        WAIT_SLICE seconds and raises Cancelled as soon as should_stop() is
        true; otherwise it is one sleep, exactly as before."""
        if self.on_wait:
            self.on_wait(reason, seconds, percent)
        if not (cancellable and self.should_stop):
            self.sleep(seconds)
            return
        remaining = seconds
        while True:
            if self.should_stop():
                raise Cancelled(f"stopped while {reason}")
            if remaining <= 0:
                return
            step = min(WAIT_SLICE, remaining)
            self.sleep(step)
            remaining -= step

    def _check_stop(self) -> None:
        if self.should_stop and self.should_stop():
            raise Cancelled("stopped while waiting to ask Canvas")

    def _pace(self, remaining: float | None, cancellable: bool = True) -> None:
        """Slow down before the bucket runs dry, instead of after a 429."""
        if remaining is None or remaining >= RATE_LOW_WATER:
            return
        wait = min(PACE_CAP, (RATE_LOW_WATER - remaining) / RATE_REFILL_PER_SEC)
        if wait > 0:
            self._bump("paced_seconds", wait)
            self.wait(wait, "pacing requests to stay under Canvas's rate limit",
                      cancellable=cancellable)

    def _request(self, method: str, url: str, retry_server_errors: bool = True,
                 auth: bool = True, timeout: float = 60, **kw) -> requests.Response:
        """One request, with backoff for throttling and transient failures.

        Throttled responses (429, or 403 "rate limit") are always retried:
        Canvas rejects those without processing them. Pass
        retry_server_errors=False for writes that are not safe to repeat --
        a 5xx does not prove Canvas ignored the request, and resending a bulk
        grade update or a content export would do the work twice. Connection
        errors are retried for GETs only, for the same reason.

        auth=False drops the Bearer header (pre-signed file URLs; some
        storage backends reject it).
        """
        headers = dict(kw.pop("headers", None) or {})
        if not auth:
            headers["Authorization"] = None   # requests drops None headers
        idempotent = method.upper() == "GET"
        last = None
        for attempt in range(MAX_ATTEMPTS):
            final = attempt == MAX_ATTEMPTS - 1
            self._await_gate()
            try:
                # Pre-signed file links carry no token, so they don't take a place.
                with self.allowance.request(self._check_stop) if auth else nullcontext():
                    self._bump("requests")
                    resp = self._session().request(method, url, timeout=timeout,
                                                headers=headers or None, **kw)
            except (requests.ConnectionError, requests.Timeout):
                if not idempotent or final:
                    raise
                self._bump("retries")
                self.wait(backoff_delay(attempt), "retrying after a connection error")
                continue
            last = resp
            remaining = self._note_rate(resp)
            if is_throttled(resp):
                self._bump("throttled")
                if final:
                    break
                self._bump("retries")
                resp.close()
                # A throttled request was not processed, so stopping here is safe
                delay = backoff_delay(attempt, retry_after_seconds(resp))
                self._bump("throttle_seconds", delay)
                self._hold_off(delay)        # other threads wait too
                self.wait(delay, "Canvas is rate-limiting requests; retrying")
                continue
            if retry_server_errors and resp.status_code in (500, 502, 503, 504):
                if final:
                    break
                self._bump("retries")
                resp.close()
                self.wait(backoff_delay(attempt), "Canvas server error; retrying")
                continue
            err = error_for_status(resp)
            if err is not None:
                raise err
            # After a write Canvas has acted: never stop here, or its reply
            # (e.g. a new job's ID) would be lost.
            self._pace(remaining, cancellable=idempotent)
            return resp
        err = error_for_status(last)
        if err is not None:
            raise err
        return last

    def get_json(self, url: str, params: dict | None = None):
        return self._request("GET", url, params=params).json()

    def paginate_url(self, url: str, params: dict | None = None):
        """Yield items across all pages of a full URL, following Link headers."""
        while url:
            resp = self._request("GET", url, params=params)
            params = None  # the "next" URL already carries the query string
            payload = resp.json()
            if isinstance(payload, list):
                yield from payload
            else:
                yield payload
            url = resp.links.get("next", {}).get("url")

    def paginate(self, path: str, params: dict | None = None):
        """Yield items across all pages of an /api/v1 path."""
        params = dict(params or {})
        params.setdefault("per_page", self.per_page)
        yield from self.paginate_url(f"{self.base}/api/v1{path}", params)

    def fetch_file(self, url: str, dest: Path, expected_size: int | None = None,
                   auth: bool = False) -> "FetchResult":
        """Stream a file to disk. The result is truthy if it was newly
        downloaded; .note says if the size differs from what Canvas listed.

        Goes through _request, so throttling and 5xx are retried with
        backoff; a transfer cut off part-way is restarted from scratch up to
        DOWNLOAD_ATTEMPTS times. Written to <dest>.part and renamed only when
        complete, so a failed run never leaves a truncated file in place.

        With should_stop set, a long transfer asks after every
        STOP_CHECK_BYTES whether to stop, and raises Cancelled (the .part is
        removed), so Stop doesn't wait for a large file to finish.
        """
        if dest.exists() and (expected_size is None or dest.stat().st_size == expected_size):
            return FetchResult(False)  # already have it -- makes reruns cheap
        written = 0
        for attempt in range(DOWNLOAD_ATTEMPTS):
            try:
                with self._request("GET", url, auth=auth, stream=True,
                                   timeout=120) as r, atomic_write(dest, "wb") as fh:
                    written = 0
                    next_check = STOP_CHECK_BYTES
                    for chunk in r.iter_content(chunk_size=1 << 16):
                        fh.write(chunk)
                        written += len(chunk)
                        if written >= next_check:
                            next_check += STOP_CHECK_BYTES
                            if self.should_stop and self.should_stop():
                                raise Cancelled(f"stopped while downloading {dest.name}")
                break
            except (requests.ConnectionError, requests.Timeout,
                    requests.exceptions.ChunkedEncodingError):
                if attempt == DOWNLOAD_ATTEMPTS - 1:
                    raise
                self._bump("retries")
                self.wait(backoff_delay(attempt), "download interrupted; retrying")
        note = None
        if expected_size is not None and written != expected_size:
            note = (f"      ! {dest.name}: {written} bytes, Canvas listed "
                    f"{expected_size}")
        return FetchResult(True, note)

    def rate_mark(self) -> dict:
        """Start counting rate-limit use for one run; pass the result to
        rate_since(). Also restarts "lowest remaining" for the run."""
        with self._lock:
            self._mark_min = None
            return dict(self.stats)

    def rate_since(self, mark: dict) -> dict:
        """Rate-limit use since rate_mark(): throttled (requests Canvas refused
        as over the limit), throttle_seconds (backoff after those), paced_seconds
        (slowing down before the limit), lowest_remaining (None if Canvas sent
        no X-Rate-Limit-Remaining)."""
        with self._lock:
            return {"throttled": self.stats["throttled"] - mark["throttled"],
                    "throttle_seconds": self.stats["throttle_seconds"] - mark["throttle_seconds"],
                    "paced_seconds": self.stats["paced_seconds"] - mark["paced_seconds"],
                    "lowest_remaining": self._mark_min}

    def rate_summary(self) -> str:
        s = self.stats
        parts = [f"{s['requests']} request(s)"]
        if s["throttled"]:
            parts.append(f"{s['throttled']} throttled")
        if s["retries"]:
            parts.append(f"{s['retries']} retried")
        if s["paced_seconds"]:
            parts.append(f"paused {s['paced_seconds']:.0f}s to stay under the rate limit")
        if s["min_remaining"] is not None:
            parts.append(f"lowest X-Rate-Limit-Remaining {s['min_remaining']:.0f}")
        return ", ".join(parts)

    def courses(self) -> list[dict]:
        """Courses the user is enrolled in (any role), with term, sections,
        student count and the user's own enrollments (to tell teacher from TA)."""
        return list(self.paginate("/courses", {
            "enrollment_state": "active",
            "include[]": ["term", "total_students", "sections"],
        }))

    def assignments(self, course_id: int):
        """Assignments, including per-section and per-student date overrides.

        assignment["due_at"] alone is only the "Everyone" date. all_dates adds
        an AssignmentDate per override, but identifies it only by title, so
        overrides is requested too -- that is what carries course_section_id
        and student_ids.
        """
        return list(self.paginate(f"/courses/{course_id}/assignments",
                                  {"order_by": "position",
                                   "include[]": ["all_dates", "overrides"]}))

    def sections(self, course_id: int):
        """Sections in the course.

        Note: include[]=students is deliberately NOT used here. Canvas caps
        that nested collection and does not paginate it, so it silently
        truncates in large courses. Section membership comes from the
        enrollments endpoint below instead, which does paginate.
        """
        return list(self.paginate(f"/courses/{course_id}/sections",
                                  {"include[]": ["total_students"]}))

    def student_enrollments(self, course_id: int):
        """One record per student-per-section, each carrying course_section_id.

        A student in two sections yields two enrollments. sis_user_id and
        login_id appear only if your role may view SIS data; treated as
        optional throughout.
        """
        return list(self.paginate(
            f"/courses/{course_id}/enrollments",
            {"type[]": "StudentEnrollment", "state[]": ["active", "invited"]},
        ))

    def teacher_enrollments(self, course_id: int):
        """Instructors per section; used to fill instructor= in a grade file."""
        return list(self.paginate(
            f"/courses/{course_id}/enrollments",
            {"type[]": ["TeacherEnrollment", "TaEnrollment"],
             "state[]": ["active", "invited"]},
        ))

    def course(self, course_id: int) -> dict:
        """The course, with its enrollment term (term name carries AY/semester)."""
        return self._request(
            "GET", f"{self.base}/api/v1/courses/{course_id}",
            params={"include[]": ["term"]},
        ).json()

    def submissions(self, course_id: int, assignment_id: int, include_history=False):
        include = ["user"] + (["submission_history"] if include_history else [])
        return list(self.paginate(
            f"/courses/{course_id}/assignments/{assignment_id}/submissions",
            {"include[]": include},
        ))

    def late_policy(self, course_id: int) -> dict:
        """The course's own automatic late policy (Canvas's "late_policy")."""
        return self._request(
            "GET", f"{self.base}/api/v1/courses/{course_id}/late_policy").json().get(
            "late_policy") or {}

    # ---- grading -----------------------------------------------------------
    def section(self, section_id: int) -> dict:
        """A single section; carries course_id, so a grade file needs no --course."""
        return self._request("GET", f"{self.base}/api/v1/sections/{section_id}").json()

    def assignment(self, course_id: int, assignment_id: int) -> dict:
        return self._request(
            "GET", f"{self.base}/api/v1/courses/{course_id}/assignments/{assignment_id}"
        ).json()

    def submissions_with_comments(self, course_id: int, assignment_id: int):
        """Every submission's current grade plus its comment thread."""
        return list(self.paginate(
            f"/courses/{course_id}/assignments/{assignment_id}/submissions",
            {"include[]": ["submission_comments"]},
        ))

    def bulk_update_grades(self, course_id: int, assignment_id: int,
                           grade_data: dict[int, dict[str, str]]) -> dict:
        """POST .../submissions/update_grades and return the Progress object.

        grade_data maps Canvas user ID -> {"posted_grade": ..., "excuse": ...,
        "text_comment": ...}; each becomes a grade_data[<id>][<key>] form field.
        The update runs as a background job; see wait_for_progress().
        """
        form = {f"grade_data[{uid}][{key}]": value
                for uid, fields in grade_data.items()
                for key, value in fields.items()}
        url = (f"{self.base}/api/v1/courses/{course_id}/assignments/"
               f"{assignment_id}/submissions/update_grades")
        return self._request("POST", url, data=form,
                             retry_server_errors=False).json()

    def wait_for_progress(self, progress: dict, timeout: float = 300.0) -> dict:
        """Poll a Progress object until it completes, fails, or times out.

        The polling interval grows from POLL_START to at most POLL_CAP, so a
        slow job costs a handful of requests rather than one every 2 seconds.
        """
        url = progress.get("url") or f"{self.base}/api/v1/progress/{progress['id']}"
        first = [progress]
        last = [progress]

        def fetch():
            last[0] = first.pop() if first else self.get_json(url)
            return last[0]

        def sleep(seconds):
            # Says where the job is ("queued", "running", how far), so a
            # front end can show it while it waits.
            p = last[0]
            state = p.get("workflow_state") or "pending"
            done = p.get("completion")
            self.wait(seconds, f"waiting for Canvas to finish the job ({state})",
                      float(done) if isinstance(done, (int, float)) else None)

        progress, _ = poll_until(
            fetch, lambda p: p.get("workflow_state") in JOB_ENDED,
            timeout, sleep=sleep)
        return progress

    # ---- quiz content export -------------------------------------------------
    def new_quiz(self, course_id: int, assignment_id: int) -> dict:
        return self.get_json(
            f"{self.base}/api/quiz/v1/courses/{course_id}/quizzes/{assignment_id}")

    def new_quiz_items(self, course_id: int, assignment_id: int) -> list[dict]:
        """Every item in a New Quiz (questions, stimuli, bank entries, banks).

        No per_page is sent: the quiz API documents no paging parameters.
        Link headers are still followed in case a long quiz is paged.
        """
        return list(self.paginate_url(
            f"{self.base}/api/quiz/v1/courses/{course_id}/quizzes/"
            f"{assignment_id}/items"))

    def create_content_export(self, course_id: int, export_type: str,
                              select: dict[str, list]) -> dict:
        """POST a content export job. Never retried on a 5xx: each POST
        starts a new job, and a 5xx does not prove Canvas didn't start one."""
        form: list[tuple[str, str]] = [("export_type", export_type),
                                       ("skip_notifications", "true")]
        for kind, ids in select.items():
            form += [(f"select[{kind}][]", str(i)) for i in ids]
        return self._request(
            "POST", f"{self.base}/api/v1/courses/{course_id}/content_exports",
            data=form, retry_server_errors=False).json()

    def content_export(self, course_id: int, export_id: int) -> dict:
        return self.get_json(
            f"{self.base}/api/v1/courses/{course_id}/content_exports/{export_id}")

    def content_exports(self, course_id: int, limit: int = 20) -> list[dict]:
        """Most recent exports first; only the first page is needed."""
        return self.get_json(
            f"{self.base}/api/v1/courses/{course_id}/content_exports",
            {"per_page": limit})

    def create_quiz_report(self, course_id: int, assignment_id: int,
                           report_type: str = "student_analysis",
                           fmt: str = "csv") -> dict:
        """Start a New Quizzes report; returns its Progress object.

        Not retried on a 5xx (it starts a job). Canvas answers 409 while a
        report of the same type is already being generated.
        """
        return self._request(
            "POST", f"{self.base}/api/quiz/v1/courses/{course_id}/quizzes/"
                    f"{assignment_id}/reports",
            data={"quiz_report[report_type]": report_type,
                  "quiz_report[format]": fmt},
            retry_server_errors=False).json()

    def progress(self, progress_id) -> dict:
        return self.get_json(f"{self.base}/api/v1/progress/{progress_id}")

    def self_user(self) -> dict:
        return self.get_json(f"{self.base}/api/v1/users/self")

    def file(self, file_id) -> dict:
        """File metadata, including a pre-signed download url."""
        return self.get_json(f"{self.base}/api/v1/files/{file_id}")

    # ---- quiz authoring (push) ---------------------------------------------------
    # Quizzes and items are sent as JSON ({"quiz": {...}} / {"item": {...}}):
    # item data nests freely (interaction_data, scoring_data), which form fields
    # can't carry cleanly. POSTs create something and are never retried on a
    # 5xx; PATCH and DELETE set a state, so repeating one does no harm.
    def _quiz_url(self, course_id: int, assignment_id: int | None = None) -> str:
        url = f"{self.base}/api/quiz/v1/courses/{course_id}/quizzes"
        return url if assignment_id is None else f"{url}/{assignment_id}"

    def create_new_quiz(self, course_id: int, quiz: dict) -> dict:
        return self._request("POST", self._quiz_url(course_id), json={"quiz": quiz},
                             retry_server_errors=False).json()

    def update_new_quiz(self, course_id: int, assignment_id: int, quiz: dict) -> dict:
        return self._request("PATCH", self._quiz_url(course_id, assignment_id),
                             json={"quiz": quiz}).json()

    def create_quiz_item(self, course_id: int, assignment_id: int, item: dict) -> dict:
        return self._request("POST", self._quiz_url(course_id, assignment_id) + "/items",
                             json={"item": item}, retry_server_errors=False).json()

    def update_quiz_item(self, course_id: int, assignment_id: int, item_id,
                         item: dict) -> dict:
        return self._request("PATCH", self._quiz_url(course_id, assignment_id) +
                             f"/items/{item_id}", json={"item": item}).json()

    def delete_quiz_item(self, course_id: int, assignment_id: int, item_id) -> None:
        self._request("DELETE", self._quiz_url(course_id, assignment_id) + f"/items/{item_id}")

    def quiz_media_upload(self, course_id: int, assignment_id: int, data: bytes,
                          content_type: str) -> str:
        """A hot spot image: ask for a pre-signed URL, PUT the bytes there, and
        return the URL without its signature (what interaction_data.image_url takes)."""
        signed = self.get_json(self._quiz_url(course_id, assignment_id) +
                               "/items/media_upload_url")["url"]
        self._request("PUT", signed, auth=False, data=data,
                      headers={"Content-Type": content_type}, retry_server_errors=False)
        return signed.split("?", 1)[0]

    def upload_course_file(self, course_id: int, name: str, data: bytes,
                           content_type: str, folder: str) -> dict:
        """Upload a file to the course's files (Files API: announce, upload,
        confirm) and return the File object."""
        ticket = self._request(
            "POST", f"{self.base}/api/v1/courses/{course_id}/files",
            data={"name": name, "size": str(len(data)), "content_type": content_type,
                  "parent_folder_path": folder, "on_duplicate": "rename"},
            retry_server_errors=False).json()
        resp = self._request("POST", ticket["upload_url"], auth=False,
                             data=ticket.get("upload_params") or {},
                             files={"file": (name, data, content_type)},
                             allow_redirects=False, retry_server_errors=False)
        if resp.status_code in (301, 302, 303) and resp.headers.get("Location"):
            return self._request("GET", resp.headers["Location"]).json()
        return resp.json()

    # Access windows: one assignment override per section (quiz.windows).
    def _overrides_url(self, course_id: int, assignment_id: int) -> str:
        return f"{self.base}/api/v1/courses/{course_id}/assignments/{assignment_id}/overrides"

    def assignment_overrides(self, course_id: int, assignment_id: int) -> list[dict]:
        return list(self.paginate(f"/courses/{course_id}/assignments/{assignment_id}/"
                                  "overrides"))

    @staticmethod
    def _override_form(dates: dict, section_id=None) -> dict:
        """Dates as the overrides API takes them; an empty value clears one."""
        form = {f"assignment_override[{k}]": dates.get(k) or ""
                for k in ("unlock_at", "due_at", "lock_at")}
        if section_id is not None:
            form["assignment_override[course_section_id]"] = str(section_id)
        return form

    def create_assignment_override(self, course_id: int, assignment_id: int, section_id,
                                   dates: dict) -> dict:
        return self._request("POST", self._overrides_url(course_id, assignment_id),
                             data=self._override_form(dates, section_id),
                             retry_server_errors=False).json()

    def update_assignment_override(self, course_id: int, assignment_id: int, override_id,
                                   dates: dict) -> dict:
        return self._request("PUT", self._overrides_url(course_id, assignment_id) +
                             f"/{override_id}", data=self._override_form(dates)).json()

    def delete_assignment_override(self, course_id: int, assignment_id: int,
                                   override_id) -> None:
        self._request("DELETE", self._overrides_url(course_id, assignment_id) +
                      f"/{override_id}")

    def assignment_groups(self, course_id: int) -> list[dict]:
        return list(self.paginate(f"/courses/{course_id}/assignment_groups"))

    def create_assignment_group(self, course_id: int, name: str) -> dict:
        return self._request("POST", f"{self.base}/api/v1/courses/{course_id}/"
                             "assignment_groups", data={"name": name},
                             retry_server_errors=False).json()

    def set_assignment_published(self, course_id: int, assignment_id: int,
                                 published: bool) -> dict:
        return self._request(
            "PUT", f"{self.base}/api/v1/courses/{course_id}/assignments/{assignment_id}",
            data={"assignment[published]": "true" if published else "false"}).json()
