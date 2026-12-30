# Painter refactor: status and decisions

The planning documents are in `docs/plans/` (this folder; see its README) and in the "Painter" claude.ai project; keep both in step. Companions:
- In this folder: `painter-code-review-and-architecture.md`, `painter-rubric-grading-roadmap.md` (G0-G6, as built), `painter-rubric-authoring-plan.md` (R1-R4, next), `painter-rubric-model-proposal.md` (the rubric format's reasoning).
- In the claude.ai project only: `painter-phase2-findings-check.md`, `painter-phase3-plan.md`, `painter-phase4-plan.md`, `painter-phase5-mvp-plan.md`, `painter-phase6-cache-plan.md`, `painter-phase7-parallel-download-plan.md` (parallel downloads; listed as phase 8 below), `painter-phase9-quiz-workbench-plan.md` (quiz workbench, phase 10 next after rubric authoring), `painter-grader-integration-assessment.md`.

Last updated 29 Dec 2026. The ordered list of pending work is `painter-implementation-list.md` in the claude.ai project.

## Decisions

- **Target:** a local machine, used by one person at a time. No hosted service.
- **Where things are now (29 Dec 2026):** `origin/master` is `392b036` (everything through the Grade screen's G7-G11). Rubric authoring R1-R2, the quiz push and the critical fixes are on local branches, not pushed: `quiz-editor-polish`, then `critical-fixes`, then `checks-and-try-it`, each on top of the last. The branch notes below are from 12 Dec, kept for the commit numbers.
- **Repository:** https://github.com/HARhoades/painter.
  - `origin/master` at `bf731cf` includes phases 1–8.
  - Local `master` at `5c0c2c1` (not pushed): phase 9 documents and window (`9d981fe`, `276420f`), a list-styling fix (`0a77b07`), background grade posting (`5c0c2c1`).
  - `feat/new-quiz-guard` (`e1007e4`): phase 9.0a, not merged into `master` on its own.
  - `feat/grade-contract` (not pushed): the guard, `master` merged in (`e5a4302`), then G0 (`71528f0`), G1 (`165646f`), G2 (`bccbadb`), G3 (`5fdaa37`) and its revisions (`0bf25a7`, `920827d`, `d9d5c2e`, `08ab834`, `311822c`, `67953e1`, `c9789fd`), G5 (`7dfb1c4`, `5c6093b`), G4 (`560a91b`), G6 (`bba5637`), then these plans in `docs/plans/`. Merging it into `master` brings the guard and the whole rubric grading track together.
- **Order:** the rubric grading track (G0-G11) is **complete**; rubric authoring R1-R2 and the quiz push (phase 10) are built; the critical fixes, the recheck and the first new functionality (list items 2.1, 3.1-3.4) were done on 29 Dec. Next: rubric import and export, then the question bank. The test against a real course is optional. The standalone browser grader is retired.
- **Critical fixes (29 Dec):**
  - *Late penalties:* a decision survives a rebuild, from the record or from the late line in the comment (`adopt_late_line` in `services/grading_session.py`).
  - *Errors:* `gui/error_hub.py` takes every error nobody handled; `gui/message_bar.py` shows it on any screen, most serious first. Reports and `logs/painter.log` have tokens and signed links removed.
  - *Saving a grading session:* `gui/views/grade_saving.py`: retries, a safety copy in `%LOCALAPPDATA%\painter\recovery`, a message that stays, and a question before leaving.
  - *Settings:* a file that can't be read is never written over without asking.
  - *Quiz push:* what is sent is recorded as `unverified` first and settled against Canvas by the next plan (`settle` in `quiz/sync.py`); a published quiz is published again even when a later step fails.
  - *Posting:* `services/grade_check.py` checks each way of grading; a row is verified, wrong or couldn't check; the log is written before and after each file.
  - *Canvas clients:* one per task (`Session.task_canvas`), sharing one allowance per token (`canvas/allowance.py`), 8 requests at once unless changed in Settings.
- **New on 29 Dec:**
  - *Recheck:* `services/grade_recheck.py` compares unconfirmed grades with Canvas from the post log, reading only; a note per post in `%LOCALAPPDATA%\painter\pending` lets the next run offer it.
  - *Accepting Canvas's version of a quiz:* `quiz/accept.py` and `services/quiz_accept.py`; the record keeps the questions' order, so an order changed in Canvas isn't overwritten.
  - *Yellow flags:* `services/grade_flags.py`, wherever the assignment's points are known (the saved assignment list keeps them).
  - *Late points:* `late_policies[course]["who"]` is "canvas" or "painter".
  - *Try it:* `gui/rubric_tryit.py`, from the Grade screen's own panes (`gui/grade_panes.py`).
- **Quiz and rubric folders** belong outside the source tree; Settings and the library screens say so when they aren't.
- **GUI:** PySide6, `painter-gui` after `pip install -e .[gui]` (PySide6 6.12 brings `PySide6_Pdf` and `PySide6_Addons`, needed for the PDF and media viewers). Tasks: download submissions, make grade files, grade with a rubric, post grades, quiz drafts; the rest is "later" in the sidebar. The home screen has a button for each task under the course list. Views can be offline (`View.needs_canvas = False`): Quiz drafts and Grade with a rubric. One scroll bar style everywhere (slim, rounded, no arrows); splitter dividers a `field_border` line in a 14 px gap.
- **Palette:** background #EFE7D5, ink #252525, marigold #F4BE4F (main actions, selection), sage #8A9C72, raspberry #B82D58. In messages, badges and marks (since 29 Dec): green (sage) is done, yellow (marigold) is "check this", raspberry is a problem, news is plain; always an icon and words too. Fonts: Bricolage Grotesque and Work Sans (OFL).
- **Token:** Windows Credential Manager via `keyring`, one per Canvas host; `CANVAS_API_TOKEN` wins; never written to a file. Settings in `%LOCALAPPDATA%\painter\settings.json`.
- **Command line:** `painter list|download|roster|organize|grades new|grades post|quiz export|quiz uploads|quiz new|validate|show|rubric check`; `--exclude` (phase 5); `grades new --base/--prefix/--no-term`; `download --jobs N`; `grades post --unsafe-allow-new-quiz`. `docs/manual.md` is the full manual, window included.
- **Grade file names:** `<prefix>-<base>[-<AY>-<semester>].txt`; the prefix from the section (short `A1`, full `A1-8`, instructor `A1-Rhoades`; longer forms when prefixes clash); base from the assignment name (max 40 chars); choices remembered per course.
- **Grade file contents (G0):** `[ASSIGNMENT]` carries `course=`; a mismatch with `--course` is refused. Rules in the manual's "Grade file format".
- **Editing grade files:** only changed students' `grade=` and `comments=` lines are rewritten; key-lookalike comment lines are refused; a file changed elsewhere is never silently overwritten. What is posted is always what is saved.
- **Rubrics (G1):** `painter/rubric/`, format `painter.rubric/1`; the browser grader's files are read as they are; comments as the page wrote them, plus `+` for added points.
- **Grading sessions and records (G2-G6):** under the git-ignored grades folder (`_sessions/`, `_records/`, `_records/_rubrics/`), never in the cache; records hold Canvas ids, no names, no comment text; Settings › Saved grading lists and deletes them. Settings gains `rubric_library`, `rubric_choices`, `last_grading`, `grade_summary_open`, `grade_files_open`, `grade_layout` ("columns" / "stacked"), `submission_roots` (course → folder downloaded to) and `submission_folders` (assignment → folder graded from).
- **Groups (G4):** the browser grader's rules (`services/grading_groups.py`).
- **Downloads are marked (G5):** every downloaded or unpacked file gets `Zone.Identifier` (`ZoneId=3`, Canvas `HostUrl`) on Windows, so Office opens students' files in Protected View with macros blocked. Painter opens a student's file in another program only from an allowlist (Office, PDF, images, media); it never runs one.
- **New Quizzes (9.0a):** grade posting refused unless allowed for that run (`--unsafe-allow-new-quiz` or an unticked, never-saved box on Review); logged per row.
- **Background grade posting (`5c0c2c1`):** each post on its own runner and client while Canvas confirms; posting the same assignment waits. After a post, a grading record is kept for files graded in a session.
- **Parallel downloads (phase 8):** thread pool, listing pipelined; `DEFAULT_WORKERS = 4`, `MAX_WORKERS = 8`; per-assignment progress; rate limiting and run time reported.
- **Quiz drafts (phase 9):** a user-chosen library folder; `quiz.json` (`painter.quiz/1`) per draft; a missing folder is `LibraryUnavailable` (exit 5).
- **Exit status:** 0 done; 1 problems (`quiz validate`, `rubric check`); 2 bad input; 3 nothing matched; 4 Canvas unusable; 5 local setup; 6 unknown (crash report); 130 Ctrl+C.
- **Service contract:** request dataclass in, result dataclass out; `Reporter` events; `painter.errors`; changes stop at a safe point and raise `Cancelled` with `.result`.
- **Boundaries, enforced by tests:** only `cli/` does terminal I/O; only `gui/` imports Qt; `gui/` never imports `painter.cli`, `requests` or `urllib3`; no function over 80 lines; `painter/quiz/` and `painter/rubric/` do no I/O; the grading modules never use the cache; `.part` files and CSV handled in one place each (`storage/atomic.py`, `storage/tabular.py`).

## Status

| Phase | State | Notes |
|---|---|---|
| 0-4 | Done, merged and pushed | |
| 5. GUI MVP | Merged to `master` | |
| 6. Local cache | Done | |
| 7. Grade file naming + Preview and edit | Merged, pushed (`6ba60d5`) | |
| 8. Parallel downloads | Merged, pushed (`bf731cf`) | Not yet timed against real Canvas. |
| 9.0a New Quiz guard | Merged, pushed | `e1007e4`. |
| 9.0 Sandbox test | Optional (29 Dec) | Needs a sandbox course. |
| 9. Composer: documents + window | Merged, pushed | |
| Background grade posting | Merged, pushed | `5c0c2c1`. |
| **G0-G2** | **Built**, `feat/grade-contract` | Grade-file contract, rubric engine, sessions and records. |
| **G3. Grade screen** | **Built**, revised after first use | Home task buttons; Resume grading; click a card to toggle; section summary strip with category table and dot plots; fits the window; side-by-side and stacked layouts; one scroll bar style; darker dividers. |
| **G5. Submissions pane** | **Built** (`7dfb1c4`, `5c6093b`) | Internet mark; files by Canvas id; other assignments' downloads offered (confirmed on real data); viewers; allowlisted Open in default app; Hide / Pop out. |
| **G4. Groups** | **Built** (`560a91b`) | Group students… / Make group; Rename, Ungroup, Remove; Regroup after a rebuild. |
| **G6. Finish, retire the page** | **Built** (`bba5637`) | Settings › Saved grading; the browser grader's import and scripts removed, its results kept as goldens; README and manual. 870 non-GUI tests pass on the device; GUI suite passes in the container. |
| **G7-G11** | **Built**, pushed (`392b036`) | Time left, video speed, open-first rules, saved notes, late penalties. |
| **R1-R2. Rubric authoring** | **Built**, not pushed | `0374b4d`, `b4b034b`, `26852e8`, `76a0fd0`. |
| **R3. Try it** | **Built**, not pushed | Pretend student and test cases. |
| R4. Import and export | To do | `painter-rubric-authoring-plan.md`. |
| **10. Quiz push** | **Built**, not pushed | From `3e78c01`. Works on a real course for file-upload questions; other types still to check. |
| **Critical fixes** | **Built**, not pushed | Branch `critical-fixes`, one commit per fix. |
| **Recheck, 3.1-3.4** | **Built**, not pushed | Branch `checks-and-try-it`. |

Details of G0-G6 as built: `painter-rubric-grading-roadmap.md`.

## Housekeeping notes

- `Claude outputs/SI105_Game_Browser_Grader.html` (untracked; the page is retired) can be deleted.

## Known gaps

**All work of 29 Dec (tested with a simulated Canvas and on Linux only):** taking Canvas's version of each question type into a draft; the message bar's look on Windows; a session file really locked by OneDrive; how Canvas reports percent, letter, GPA and pass/fail grades, rounding and late deductions; whether updating a published quiz unpublishes it.

**Rubric grading (not yet run on Windows):** the OneDrive folder keeps `Zone.Identifier`; a downloaded `.docm` opens in Protected View with macros blocked; QtPdf and QtMultimedia present in the installed PySide6; a real video plays; Mark files downloaded earlier; Pop out on a second screen; a real team graded as a group, exported and posted; Remove / Ungroup on a graded group; Regroup after a rebuild; Saved grading on real sessions and records; both layouts at the work screen's resolution and scaling; keyboard shortcuts; the time count when switching to Word and back; Resume grading after a restart; fonts and spacing (checked offscreen on Linux only).

**Grade files (G0):** make grade files and check `course=`; post a file with `course=` from the CLI (with and without `--course`) and from the window; `painter rubric check` on the rubric files kept on Windows.

**Phase 9:** fixtures follow the API appendix until the sandbox test; the window not yet used on Windows (types, paste from Word, drag, Ctrl+S/Z/Y, unsaved prompts, editing `quiz.json` while open, library on OneDrive, a draft from a real export); the preview approximates Canvas.

**Phase 8:** not yet run against real Canvas (`--jobs 1/4/8` timings and the rate-limit report; whether file downloads count against the throttle; Stop and Ctrl+C mid-file; OneDrive with many files).

**Phase 7:** not yet run on Windows (prefix styles, AY/semester off, a renamed base, editing with Notepad open, the save prompt off, overlapping prefixes).

**Phase 5:** not yet run on Windows or against real Canvas (install, Credential Manager, teacher and TA courses, Stop and rerun, flat layout, a grade file with an error, a real small post, Post again); Work Sans semi-bold to check; QFileDialog, drag-and-drop and `QDesktopServices` untested.

**Carried over from phase 4:** `PlaywrightQuizBrowser` untested offline; `qti/builder.py` coverage 61%; `quiz uploads` reads files into memory. (The two planning docs that sat in the repo root are now in `docs/plans/`.)

**Working from the Linux VM on the user's machine:**
- The VM has no `libEGL`: run non-GUI tests there (with PySide6 and pytest-qt uninstalled), GUI tests in the cloud container (which needs `PySide6_Addons` and `PySide6_Pdf` installed for the G5 tests).
- Bring files over as a tarball at the repo root (remote tools can't write into `.git/`) and write them in place (python, not `tar x`, which needs deletion); delete the tarball after; files removed or moved in a commit are handled with `git rm` / `git mv` on the device.
- Deletion approval is per session and needed for git (lock files) and for removing the tarball.
- Restore CRLF in the working tree for LF-only `text=auto` files after any VM git operation or transfer (OneDrive may briefly lock a file just written: retry).
- No git identity on the VM: commit with `GIT_AUTHOR_*` / `GIT_COMMITTER_*` set to the repo's author.
- Container: Python 3.13 and no Playwright, so 12 non-GUI tests fail there for environment reasons; all pass on the device.
