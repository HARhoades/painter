# Painter

Automates Canvas chores for instructors: bulk submission downloads, rosters,
grade files, grading with a rubric, grade posting, and quiz export.

## Use

```
set CANVAS_API_TOKEN=...            (macOS/Linux: export CANVAS_API_TOKEN='...')
pip install -e .[xlsx]              (add ,browser for `painter quiz uploads`)
painter list assignments --base-url https://school.instructure.com --course 12345
painter download --base-url https://school.instructure.com --course 12345 --assignment 67890
```

`download` fetches 4 files at a time by default (`--jobs 1` for one at a
time, in order; the window has the same setting under Settings › Downloads).

There's also a window for downloading submissions, making grade files,
writing rubrics, grading a section against a rubric (with each student's submitted files
beside the rubric, groups, and a section summary), posting grades, and
writing quiz drafts (offline, in a library folder you choose):
`pip install -e .[gui]`, then `painter-gui` (see "The window" in the manual).
Grading works offline too; it replaces the standalone browser grader.

Commands: `list`, `download`, `roster`, `organize`, `grades new`, `grades post`,
`rubric check`, `rubric new`, `rubric show`, `rubric try`, `quiz export`, `quiz uploads`. `painter --help` and `painter <command> --help`
list every option; [docs/manual.md](docs/manual.md) is the full manual, with
file formats, output layout, exit codes, and a table from the old `--flag`
options to the new commands. `python -m painter` and `python
canvas_fetch_submissions.py` run the same commands.

## Layout

```
painter/
  canvas/     client.py (HTTP, retry, pacing, cancellable waits), jobs.py (polling, ResumableJob)
  domain/     roster, selection (--section/--student), matching (every ID and name rule),
              due dates, naming, assignments
  qti/        QTI 1.2 builder and package check
  quiz/       quiz drafts, no I/O: document.py, items.py (cards <-> Canvas items),
              types/ (one module per question type), validate.py, fields.py
  rubric/     deduction rubrics, no I/O: model, load (both formats, checks, the
              version), score, comment (write and read back), summary, late,
              edit (rubric editing operations), lint (authoring checks), cases
              (saved test cases)
  storage/    atomic.py (write-then-rename), tabular.py (CSV), files.py (downloads,
              archives), runlog_xlsx.py (Excel log), quizlib.py (the quiz library),
              rubricfile.py, rubriclib.py (the rubric folder), notebank.py (saved
              notes), grading_store.py (grading sessions and records)
  services/   one module per workflow: submissions, roster_export, organize,
              grade_files, grading, quiz_plan, quiz_export, quiz_uploads,
              quiz_authoring; grading with a rubric: grading_session (open, score,
              export, time), grading_actions (code rules), grading_groups,
              grading_records, grading_rebuild, submission_files (a student's
              downloaded files), saved_grading (Settings › Saved grading);
              writing rubrics: rubric_authoring, rubric_usage (where a rubric
              is used), rubric_tryit (a pretend student)
  events.py   Reporter, typed events (Stage, ItemDone, Waiting, ActionNeeded),
              QueueReporter for a GUI, watch() for the Canvas client
  errors.py   PainterError and subclasses (AuthFailed, NotFound, InvalidInput, Cancelled, ...)
  config.py   token variable, local app-data folders
  cli/        main.py (subcommands), commands.py (options -> requests),
              console.py (printing reporter, Ctrl+C), exit_codes.py (one table)
  gui/        the window (PySide6): app.py (main window), session.py, worker.py
              (TaskRunner), style.py (palette, stylesheet), views/ (one per screen;
              grade_setup, grade_session and grade_grouping for grading;
              rubrics_library and rubric_editor for writing rubrics),
              widgets.py, student_picker.py, grade_widgets.py and grade_summary.py
              (rubric rows, the summary strip), submissions_pane.py and
              file_viewers.py (submitted files), *_prefs.py (Settings cards),
              quiz_*.py and rich_text.py (the quiz editor's forms),
              rubric_outline.py, rubric_forms.py and rubric_rules.py (the rubric
              editor's outline, forms and rule chips); fonts/ (OFL)
  credentials.py  saved tokens in the OS credential store (keyring)
  crash.py    crash reports, shared by the CLI and the window
canvas_fetch_submissions.py   the old script name; runs the same commands
docs/manual.md                the manual
docs/plans/                   plans and decisions: start with its README
                              (status, the rubric grading roadmap, rubric
                              authoring next)
tests/                        pytest suite; a fake Canvas, no network; golden/ holds
                              fixed references, including the retired browser
                              grader's own results for rubrics and grade files
```

Only `cli/` prints, prompts, exits or reads command-line options, and only
`gui/` imports Qt; tests enforce both, and others enforce that each piece of shared logic has one
home and no function is over 80 lines. Everything else takes a request
dataclass, reports through a `Reporter`, returns a result dataclass and raises
`painter.errors` exceptions, so another front end (a GUI) can call it
directly (painter/gui does exactly this):

```python
from pathlib import Path
import threading
from painter.canvas.client import Canvas
from painter.domain.selection import Selection
from painter.events import QueueReporter
from painter.services.submissions import DownloadRequest, download_submissions

canvas = Canvas("https://school.instructure.com", token)
req = DownloadRequest(course_id=12345, out_root=Path("submissions"),
                      assignment_ids=(67890,), selection=Selection.of(["Lab 002"]))
reporter = QueueReporter()          # the GUI thread reads reporter.queue; reporter.cancel() stops
threading.Thread(target=download_submissions, args=(canvas, req, reporter)).start()
```

Typed events say what a GUI needs to show: `Stage` (a step starts, with its
item count), `ItemDone` (a file, grade, folder or upload finished), `Waiting`
(rate limit, retry or a Canvas job still running, with its percent) and
`ActionNeeded` (sign in in the browser window). Every long wait can be
cancelled; a service that has already changed something still writes its log
and raises `Cancelled` with what it did on `.result`.

Anything that changes Canvas or moves files is two calls: `plan_grades` then
`post_grade_plans`, `plan_organize` then `execute_organize`. Confirming is the
caller's job.

## Tests

```
pip install -e .[dev]
pytest
```

The window's tests (tests/gui) need `pip install -e .[gui-test]` and run
headless with `QT_QPA_PLATFORM=offscreen`; without PySide6 they are skipped.
