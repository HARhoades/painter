# Painter rubric grading: build roadmap

Status (12 Dec 2026): **track complete, G0-G6 built** (branch `feat/grade-contract`, see `painter-refactor-status.md`). The standalone browser grader is retired. Next track: rubric authoring (`painter-rubric-authoring-plan.md`, R1-R4); then quiz phase 10; analytics later. Follows the integration assessment of 10 Dec 2026 (option C, a native port; in the claude.ai project as `painter-grader-integration-assessment.md`). The rubric format is in `painter-rubric-model-proposal.md` (decided).

Phases are numbered **G0-G6** so they don't collide with the quiz workbench phases (9-14).

## Decisions (10 Dec 2026)

1. **Submissions pane:** PDF, images, audio and video, text, code and CSV inside Painter; "Open in Word/Excel/PowerPoint" for Office files only (an allowlist); "Open folder" for everything else; downloads get the internet mark (`Zone.Identifier`, `ZoneId=3`) so Office opens them in Protected View with macros blocked.
2. **Grading sessions** live in the git-ignored grade-files folder (`_sessions/`), never in `.painter-cache/`.
3. **After posting, Painter offers to delete the session**; a **grading record** (`_records/`) is kept. A session can be rebuilt from the record, or from a properly formatted grade file.
4. **Rubric files** live in their own rubric folder, at the same level as the quiz library folder, not inside it (`rubric_library` setting).
5. **Order:** G0 → G1 → G2 → G3 → **G5** → G4 → G6.
6. **The standalone browser grader is retired** once G6 ships (done), and was not changed meanwhile.
7. **This track is finished before quiz phase 10 starts.**
8. **Analytics-ready adjustments** are part of this track (section below).
9. **Grade files carry their course** (`course=` in `[ASSIGNMENT]`).
10. **Time spent per student is recorded** (`active_seconds`).
11. **Rubric model** (`painter-rubric-model-proposal.md`): subcategories with or without a cap, codes straight in a category, exclusive groups, shared limits (enforced and shown), instructor-entered points with optional limits, off the top per category, signed adjustments, totals above the rubric's allowed with a warning; the comment format is the page's plus `+`.

## Ground rules

- Only `gui/` imports Qt and only `cli/` prints; request/result dataclasses, `Reporter` events, `painter.errors`; no function over 80 lines.
- **What is posted is always what is saved:** the Grade screen writes the grade file through `grade_edits.save_edits`; posting stays in Post grades.
- Scoring in integer hundredths. Summaries and statistics are computed outside views.

---

## G0. Grade-file contract — built (`71528f0`)

Golden grade files and the page parity run; `course=` (written by `grades new`, optional when reading, a mismatch with `--course` refused); the manual's "Grade file format".

## G1. Rubric engine — built (`165646f`)

`painter/rubric/` (no I/O): model, both formats with checks, `rubric_to_data`, `rubric_hash`, scoring, `format_comment`, `parse_comment`, `summarize`, `ENGINE_VERSION = 1`; `storage/rubricfile.py`; `painter rubric check`; manual "Rubric files". 380 parity cases match the page word for word.

## G2. Sessions and records — built (`bccbadb`)

`services/grading_session.py` (open, save, delete, use a changed rubric, score, mark done, export, reload, `TimeKeeper`), `services/grading_records.py` (`write_record` after a clean post), `services/grading_rebuild.py` (`rebuild_session`), `storage/grading_store.py` (`_sessions`, `_records`, `_records/_rubrics`, `read_records`, `delete_records`). Differences from the plan: rebuild takes the opened session; a group member without codes of their own reads back as a student on their own; a record from another rubric version isn't used. (`import_page_backup` was removed in G6.)

## G3. Grade screen — built (`5fdaa37`), revised after first use

As built:
- **Sidebar** "Grade with a rubric" between Make grade files and Post grades; **works offline** (`needs_canvas = False`): the course comes from the file's `course=`, else from the course open in the window.
- **Setup** (`views/grade_setup.py`): grade files from the grades root and course folders, rubrics from the rubric folder (Settings › Rubrics, `gui/rubric_prefs.py`), "Choose file…" for either; the rubric remembered per assignment (`Settings.rubric_choices`). Start: rebuild offer with its report; changed-rubric prompt; students no longer in the file listed.
- **Grade screen** (`views/grade_session.py`, `gui/grade_widgets.py`): panes in a splitter (students; rubric rows with tick / −+ count / instructor points and note, "?" details, what applies, quick entry, adjustments taken off or added; score with category bars, problems, flags, warnings, the comment, notes). Keys: Ctrl+Enter, Alt+↓/↑, `/`. Debounced autosave; `TimeKeeper`. Word count. Export with confirm and the changed-file prompt, then "Post these grades".
- **Rules without Qt** in `services/grading_actions.py` (`Editor`).
- **After Post grades:** `GradePostJobs` calls `grading_records.record_posts`; the result screen shows "Grading record kept" and "Delete the working session".

Revisions after first use (`0bf25a7`, `920827d`, `d9d5c2e`, `08ab834`, `311822c`, `67953e1`, `c9789fd`):
- Home screen: a button per task under the course list. Setup: **Resume grading** (`Settings.last_grading`).
- A click anywhere on a code card toggles it ("?" and the controls excepted).
- **Section summary** (`gui/grade_summary.py`), a folding strip (`Settings.grade_summary_open`), counting done students: left, average / median / SD / range in points and %, time, most common code (vertically centred); right, a table per category: letter, name, average in points (lowest share in rose; off-the-top as the plain average taken off), most missed code (one line, full on hover), and a dot plot. `summarize` gained `median_c`, `sd_c` (population), `max_c`, per-category `values_c` and `top_code`.
- **Fitting the window** (`311822c`): wrapping labels may narrow (`WRAP_MIN_WIDTH`); compact code-card buttons; rows split so narrow panes fit; page and pane scroll bars "as needed", never off (nothing clipped); a test checks the page fits and no pane's content is wider than the pane.
- **Layouts** (`67953e1`): Settings › Rubrics › Grade screen layout (`Settings.grade_layout`): **Side by side** (four columns; needs about 1,366 px; pane minimums 180/200/330/250 measured from content) or **Stacked** (students, rubric, score in a row; the submissions full width underneath, file list beside the viewer, the file name centred over it; down to about 1,100 px). Pop out / Dock follow the layout.
- **Look** (`67953e1`, `c9789fd`): one scroll bar style everywhere (slim, no arrows, fully rounded handle on a rounded clear track); dividers between panes are a 2 px line in `field_border` (#A89C85) centred in a 14 px gap (sage on hover); 10 px padding inside panes; Grade screen page margins 24 px.

## G5. Submissions pane — built (`7dfb1c4`, `5c6093b`)

- **Internet mark** (`storage/files.py`): `mark_from_internet` / `mark_tree` on every downloaded file and everything unpacked; Windows only; failures are warnings. Settings › Downloads › Advanced: "Mark files downloaded earlier…".
- **Finding files** (`services/submission_files.py`): `index_submissions(root, aid)` by Canvas id across default, by-section and flat layouts; a folder chosen for the assignment (`Settings.submission_folders`) used as it is; else the assignment's folder in the course folder (`Settings.submission_roots`), the last download's folder, or course folders under the default download folder; else **other assignments' downloads** are offered (a separate grading assignment, confirmed working by the user on real data). Hidden files, unpacked archives as folders, archive members extracted alone to a marked temp copy.
- **Viewers** (`gui/file_viewers.py`): PDF, images, audio and video, text and code (read only, 5 MB), CSV/TSV (5,000 rows); each degrades to a message if its Qt module is missing.
- **Other programs:** `open_externally` only for Office, PDF, images, audio, video, by the last suffix; scripts, programs, web pages, unknown types and `report.docx.exe` refused.
- **Pane** (`gui/submissions_pane.py`): tree and viewer; Refresh; Change folder…; Hide submissions (`Settings.grade_files_open`); Pop out / Dock.

## G4. Groups — built (`560a91b`)

Following the browser grader's own rules: `services/grading_groups.py` (`create_group` — join an existing group or a new "Group N", blank or from one student's grading; `remove_member` / `ungroup` — codes merged, notes joined, not done, a group of one ungrouped; `rename_group`; `regroup` — the rebuild's likely groups, only if every comment stays exact, undone otherwise). Grade screen (`views/grade_grouping.py`): Group students… picking, Make group, whose grading to start from; the group card with Rename, Ungroup, Remove; Regroup on the rebuild banner. 20 page group cases built through `create_group` comment exactly as the page; records restore groups.

## G6. Finish and retire the page — built (`bba5637`)

- **Settings › Saved grading** (`services/saved_grading.py`, `gui/saved_grading_prefs.py`): working sessions and grading records with counts and sizes, the oldest record's date, Open folder for each. A session is "posted" when a record for its assignment and section was posted at or after its last change. **Delete posted sessions…** (records stay), **Delete all sessions…** (says how many were never posted), **Delete** records *older than a year / 6 months / 30 days / all* (rubric copies no record uses go too). Unreadable files are reported and never deleted.
- **The page is retired:** `import_page_backup` and its tests, both `page_parity.js` scripts and the copied `grading-core.js` are removed. The page's recorded results stay as fixed goldens (`tests/golden/rubrics/page/*.cases.json`, `tests/golden/grade_files/page/`), so rubric parity and the grade-file contract still run; `make_painter_exports.py` stays (the contract test imports it). Its "Back up" files aren't read; a session is rebuilt from the grade file instead.
- **Docs:** README (grading in the intro, `rubric check`, the layout of the grading modules); manual (Saved grading; what retiring the page means); these plans in `docs/plans/`.
- **Tests:** `tests/test_saved_grading.py` (7), `tests/gui/test_saved_grading_prefs.py` (4). 870 non-GUI tests pass on the device.

## Ready for analytics (adjustments made now)

| Need | Provided by |
|---|---|
| Per-code and per-category deductions | Records: selections and category scores per student |
| Results stable when the engine or rubric changes | `rubric_hash`, `ENGINE_VERSION`, rubric snapshots, stored scores |
| A rubric across terms | `derived_from` and stable codes (authoring plan, R1) |
| Outcomes reporting | `tags` / `objective` on codes (built) and categories (R1) |
| Course on every file and record | `course=`, course in sessions and records |
| Joining with lateness data | Records keyed by (host, course, assignment, user id), as the manifest and run log |
| Regrade history | One record per post |
| Grading effort | `done_at`, `active_seconds` |
| Shared figures | `summarize` in `painter/rubric/` (with median, SD and per-category values) |
| Privacy | Records hold Canvas ids, not names |

## Not now

Rendering Office files inside Painter; the read-only attribute on downloads (fallback only); posting from the Grade screen; groups from Canvas group sets (after quiz phase 12).

## Still to check on Windows

The OneDrive folder keeps `Zone.Identifier`; a downloaded `.docm` opens in Protected View with macros blocked; a real video plays; a real team graded as a group, exported and posted; Remove / Ungroup on a graded group; Regroup after a rebuild; Saved grading on real sessions and records; both layouts at the work screen's resolution and scaling.
