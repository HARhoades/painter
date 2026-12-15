# Painter rubric authoring: plan

Status (15 Dec 2026): **R1a, R1b and R2 built** on the branch `rubric-authoring` (commits on `master` at `392b036`, not merged; differences from the design in design 5.3-5.6, where 5.6 is the 15 Dec revision: course-number ids, card outline, form at most a third, coloured problems); **next: R3, Try it and test cases.** Review answered, code checked (`master` at `392b036`) and every open decision made on 14 Dec. The rubric grading track (G0-G11, `painter-rubric-grading-roadmap.md` and `painter-grading-improvements-plan.md`) is complete, so this starts now, before quiz phase 10. Phases **R1a, R1b, R2, R3, R4**.

The detailed design (structure, screens, modules, acceptance tests) is in `painter-rubric-authoring-design.md`. The two were checked against each other on 14 Dec; the design holds the detail, this doc the what and the decisions.

## What it is

A **Rubrics** screen for writing, checking and trying out the deduction rubrics that the Grade screen uses, instead of hand-editing JSON.

**Where rubrics live:** their own **rubric folder, at the same level as the quiz library folder** (grading decision 4). Rubrics and quizzes are separate features: a separate setting (`Settings.rubric_library`, Settings › Rubrics › Rubric folder, built in G3), a separate storage module, nothing of the quiz library inside it. Painter already suggests a `Rubrics` folder beside the quiz library (`gui/rubric_prefs.suggested_folder`). One file per rubric; no student data. Saved notes (G10) sit beside it in `_notes/<rubric id>.json`.

## Decisions

**10 Dec 2026**
1. **Try-it test cases are saved inside the rubric file** (a `tests` list), so they travel with it.
2. **Printable export is for instructors only**, not students: codes, point values, caps, rules, descriptions, examples and notes, headed "Instructor copy".
3. **No Canvas rubric import.** Not needed today.

**14 Dec 2026 (review of plan and design)**
4. **The version (`rubric_hash`) covers only what affects scoring and comments.** Today it hashes the whole file; R1a changes that (design 1.6). Saving a test case, a tag, the title or a description fix no longer makes a new version. Moving over needs no migration: sessions already re-hash their stored copy, and rebuild will re-hash a record's stored snapshot instead of comparing hash strings.
5. **A rubric is in use (pinned) as soon as it is chosen for an assignment** in Grade setup (`rubric_choices`, written on Start), as well as when a session or record uses it. Pinned: `id` locked, Renumber and Move to category refused, deleting a code retires it. **A pin held only by choices is released** when the assignment's choice moves to another rubric and no session or record uses the replaced one.
6. **Two rubric files with the same `id` and different hashes:** a warning, which the user may override (library, Grade setup). The warning says they will share sessions and saved notes. Same id and same hash: noted as a copy.
7. **Keys in the outline:** `Alt+↑/↓` moves the selection; `Alt+Shift+↑/↓` moves the selected item (reordering without a mouse).
8. **Spreadsheets:** the Excel workbook has Rubric, Categories, Subcategories, Codes and Rules sheets, so export then import gives the same rubric (design 2.6); written with openpyxl, already an optional dependency. **CSV import takes the Codes sheet only.**
9. **Instructor copy:** built as HTML by a module without Qt; the window prints it to PDF; **the CLI writes the HTML only.**
10. **Code numbering:**
    - Move to category gives a new id, keeps the old one in the code's `aliases`, and retires it in the source category.
    - A deleted code is retired, even in an unused rubric; restoring it (Undo) takes its id off `retired`.
    - Duplicate keeps `tests` and `retired`, drops `aliases`, copies the saved notes to the new id, and records `derived_from` with **`copied_on`** (the date).
    - **Closing gaps at the first pin:** pressing Start in Grade setup with an unused rubric that has gaps offers "Close the gaps in code numbers first?" with the Renumber preview; never automatic. In a copied rubric the old → new mapping is kept in `derived_from.renumbered`.
    - A saved case that names a deleted or retired code is shown as broken, not silently dropped.
11. **Lifecycle on two axes:** problems (Draft: has errors / Ready) and use (Unused / In use). An in-use rubric can still gain errors.
12. **Build order:** R1 split into R1a (engine) and R1b (storage, services, CLI); the Grade screen's score pane moved into its own widget as the first commit of R3; rubric usage scanned once when the library opens, refreshed after a save.
13. **The design's eight "to confirm" items are approved** with the changes above (design 5.1).
14. **Property tests use Hypothesis** (added to the `dev` extra).
15. **The CLI stays thin:** `rubric check` (exists), `new`, `show`, `try`, `export`. No `--json`, no `apply`.
16. **R1a acceptance tests are based on USMA Dashboard**, a real rubric with 60 recorded page cases, plus additions for what it doesn't use (design 4.1).

## What already exists to build on

- **The rubric engine** (G1, `painter/rubric/`, no I/O): `model` (dataclasses), `load` (both formats, every check, warnings vs errors), `score`, `comment` (write and read back), `summary`, `late` (G11); `rubric_to_data` (lossless round trip, confirmed on all seven goldens), `rubric_hash` (the version). `storage/rubricfile.py` reads and writes rubric files; `painter rubric check` exists. The editor never re-implements a rule.
- **Generic window pieces from the quiz composer** (phase 9): card lists with drag to reorder, forms generated from field specs, live checks that don't block saving, atomic save, undo stack. Reused as widgets only; rubric storage and screens are their own modules.
- **Grade screen widgets** (G3): `gui/grade_widgets.py` (`CodeRow`, `CategoryBox`, `AdjustmentsBox`), the score pane in `gui/views/grade_session.py`, `services/grading_actions.py` (the `Editor` with every selection rule, and `describe`). Reused as the Try-it panel.
- **Saved notes** (G10): `storage/notebank.py`, `_notes/<rubric id>.json`, keyed by code. R1b keeps them with the rubric: Duplicate copies them, an id change moves them, Renumber rewrites their codes.
- **Where a rubric is used:** `Settings.rubric_choices` (assignment → rubric **file path**; `last_grading` also holds the path), sessions (`_sessions/`, named by assignment, section and rubric id, each with a copy of its rubric) and records (`_records/`, rubric snapshots by hash in `_records/_rubrics/`); `services/saved_grading.py` already lists both.
- **Spreadsheets:** `storage/tabular.py` (CSV only) and `storage/runlog_xlsx.py` (openpyxl).
- **Golden rubrics and page results:** `tests/golden/rubrics/` (seven rubrics) and `tests/golden/rubrics/page/*.cases.json` (recorded scores and comments).

## The rubric document

Painter's format, `painter.rubric/1` (decided in G1; the manual's "Rubric files" is the reference, `painter-rubric-model-proposal.md` the reasoning). The editor always saves in it: pretty-printed, stable key order, UTF-8, LF, trailing newline, default values left out. A browser grader rubric (`schemaVersion: 1`) opens as it is and is saved in Painter's format as a new file beside it.

| Level | Fields |
|---|---|
| Rubric | `schema`, `id`, `title`, `total_points`, `deduction_rules` (`minimum`, `increment`), `notes`; new in R1a: `derived_from` (`id`, `title`, `hash`, `copied_on`, `renumbered`), `tests` |
| Category | `id`, `name`, `scoring` (`capped` with `cap`, or `off_the_top`), `subcategories[]`, `exclusive[][]`, `limits[]`, `codes[]`; new in R1a: `tags`, `objective`, `retired` |
| Subcategory | `id`, `name`, `cap` (omitted: shares the category's cap) |
| Code | `code`, `name`, `sub`, `deduction` (`fixed` / `per` with `max_count`, `max_points` / `instructor` with `min`, `max`, `default`, `comment_required`), `covers[]` (ranges allowed), `zeroes_category`, `review_flag`, `aliases`, `desc`, `example`, `note`, `tags`, `objective` |

- New fields, their shapes, checks and order in the file: design 1.3. What the version covers: design 1.6.
- `id` is fixed once the rubric is in use; sessions, records and saved notes are keyed by it. The editor keeps it to letters, digits, `.`, `_` and `-` (sessions and notes name their files from it).
- The rubric's *version* is `rubric_hash`; no version number to maintain by hand.
- **For analytics later:**
  - `derived_from`: set by Duplicate to the source's `id`, title, hash and the date, so a rubric can be followed across terms; `renumbered` maps codes if gaps were closed after copying.
  - `tags` and `objective`: optional free text on codes and categories (e.g. a course outcome). Ignored by scoring and by the version.
  - `retired` kept on Duplicate, so a code id never means two things in one line of rubrics.

## Screens

1. **Library:** rubrics in the rubric folder: title, total points, categories, codes, status (problems; in use), the assignments it is chosen for. New, Duplicate (e.g. last term's), Rename (choices follow the new file name), Delete (to `_deleted/` inside the rubric folder, not removed), Import, Export.
2. **Editor:**
   - Left: an outline: categories → subcategories → codes, drag (or `Alt+Shift+↑/↓`) to reorder, with each category's cap and the sum of its subcategory caps shown live.
   - Middle: the form for the selected item, generated from field specs. Fields appear only when they apply.
   - Top: title, status, version, total points (with "categories add up to 92 of 100" while they don't), undo, Try it, Save.
   - "＋ Code" gives the next free code (`A7`), skipping retired codes; "＋ Category" the next letter.
   - Exclusive groups and shared limits edited as chips of codes, with the limit's note.
   - Checks inline, never blocking save; a rubric with errors can't be picked in Grade setup (as today).
3. **Try it** (a panel in the editor): the Grade screen's rubric and score panes on a pretend student. Saved cases (decision 1) are re-run on every save; a case whose totals move is flagged.
4. **Grade setup** (exists) gains the close-gaps offer on Start (decision 10) and the same-id warning (decision 6).

## Checks beyond the engine's validation

Warnings unless marked:
- A code whose deduction is larger than its subcategory or category cap (the engine already warns for fixed codes).
- A `per` code whose `max_points` is less than one deduction, or whose `max_count` × deduction never reaches `max_points`.
- `covers` cycles (A covers B covers A), and a code that covers a code in its own exclusive group.
- Two codes with the same name, a code with no `desc`, an instructor code when `deduction_rules` is empty.
- **Error:** a retired id that is still a live code.
- An `id` with characters other than letters, digits, `.`, `_`, `-`, or longer than 60.
- Another rubric file with the same `id` and a different hash (overridable).
- Test cases: unknown or retired codes, values of the wrong shape, no expected total. Never errors: a broken case never stops grading.
- The rubric is in use (see below).

## Editing a rubric in use

- Sessions keep a copy of the rubric and records keep it by hash (G2), so editing never changes grades already given or recorded.
- The editor lists where the rubric is used (assignments it is chosen for, sessions, records). Opening one of the sessions in the Grade screen afterwards offers "Use the new rubric?" (built in G3) — only when the version changed.
- **Codes are never renumbered automatically.** Codes appear in posted comments, records and saved notes, and rebuilding needs them stable. Renumber is an explicit action, refused once the rubric is in use (Duplicate first); it is offered once more at the first pin. A deleted code's id goes to `retired` and isn't handed out again; a moved code keeps its old id in `aliases`.

## Import and export

- **Import:**
  - A browser grader rubric JSON: opened as is, saved as a new Painter file beside it.
  - An Excel workbook with sheets **Rubric**, **Categories**, **Subcategories**, **Codes**, **Rules** (design 2.6), from a template. For rubrics kept in Excel or Word today.
  - CSV: the Codes sheet's columns only; categories made from the code letters with default caps and flagged for review.
  - A preview (categories, codes, problems) before anything is written; unreadable rows listed by sheet and row.
- **Export:**
  - **Instructor copy:** HTML built without Qt, printed to PDF by the window; HTML from the CLI.
  - The workbook (the same sheets as import), so export then import gives the same rubric.

## CLI

Thin (decision 15): `painter rubric check FILE` (exists). R1b: `rubric new`, `rubric show FILE` (outline and totals), `rubric try FILE CODES…` (score and comment). R4: `rubric export FILE` (the workbook, or the instructor copy as HTML).

## Phases

| Phase | Work | Done when |
|---|---|---|
| **R1a. Engine** (built 14 Dec) | New model fields; `Problem` with a location; version hash on scoring and comment fields; `edit.py` (pure operations); `lint.py`; `cases.py`; Hypothesis in the `dev` extra; rebuild compares re-hashed record copies | The acceptance tests in design 4.1: **USMA Dashboard rebuilt from blank with `edit.py` operations equals its converted golden and grades all 60 recorded page cases word for word**; a moved code's old comments still read back; the every-feature fixture matches byte for byte; the other goldens rebuild; the version unchanged by title, notes, descriptions, tests and tags, changed by caps, names, aliases and deductions; random operation sequences round-trip |
| **R1b. Folder, services, CLI** (built 14 Dec) | `storage/rubriclib.py` (list, new, duplicate with `derived_from` and notes, rename with choices, delete to `_deleted/`, save); `rubric_usage` (with pin release); `rubric_authoring`; CLI; manual "Rubric files" updated (the new fields and the version rule). The rebuild comparison was done in R1a | Library lists, duplicates (with `derived_from`, `copied_on` and notes), renames and deletes; usage finds choices by path and sessions and records by id; a pin is released when the choice moves and nothing else uses the rubric; same-id warning |
| **R2. Editor** (built 14 Dec) | Sidebar task and home button; library and New dialog; editor with outline, forms, rule chips, problems strip, undo, save, in-use banner; keyboard reordering; "Edit" from Grade setup and the Grade screen; close-gaps offer on Start | A new rubric with subcategories, a shared-cap subcategory, an exclusive group, a shared limit and covers is written in the window without touching JSON, and Grade setup accepts it; the close-gaps offer appears only for an unused rubric with gaps; fits at 1366 and 1100 px |
| **R3. Try it and test cases** | Score pane moved into its own widget (first); Try-it panel from the G3 widgets; saved cases; re-run on save | A change to a cap flags the saved case whose total moves; Try it's comment equals the Grade screen's |
| **R4. Import and export** | Workbook import and export (`storage/rubricbook.py`), CSV (Codes only) import, template, instructor copy | A rubric kept in Excel today is imported, graded with, and printed as an instructor copy; export then import gives the same rubric |

Ground rules as everywhere: only `gui/` imports Qt, only `cli/` prints, no function over 80 lines, `painter/rubric/` does no I/O, request/result dataclasses for services. Check the window at 1366 and 1100 pixels wide (the Grade screen's two layouts) and with the stacked layout's narrow panes in mind.

## Code checks (14 Dec, `master` at `392b036`)

Results in design 5.2:
- **C1.** `rubric_choices` stores the rubric's file path, written on Start; `last_grading` too.
- **C2.** Scoring and comments read the fields listed in design 1.6; title, notes, desc, example, note, tags, objective, limit notes and `extra` are not read. Hashes are compared on opening a session, in rebuild, and in snapshot names.
- **C3.** `tabular.py` is CSV only; openpyxl is already an optional dependency.
- **C4.** Saved notes and sessions clean the id into a file name, so an odd id can't escape the folder but two ids can share a file.

Nothing is open. Anything found during the build is added to design 5 with its date.
