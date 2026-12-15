# Painter rubric authoring: plan

Status (12 Dec 2026): **next; questions answered.** The rubric grading track (`painter-rubric-grading-roadmap.md`, G0-G6) is complete, so this starts now, before quiz phase 10. Phases **R1-R4**.

The detailed design (structure, screens, modules, open decisions) is in `painter-rubric-authoring-design.md`.

## What it is

A **Rubrics** screen for writing, checking and trying out the deduction rubrics that the Grade screen uses, instead of hand-editing JSON.

**Where rubrics live:** their own **rubric folder, at the same level as the quiz library folder** (grading decision 4). Rubrics and quizzes are separate features: a separate setting (`Settings.rubric_library`, Settings › Rubrics › Rubric folder, built in G3), a separate storage module, nothing of the quiz library inside it. Painter already suggests a `Rubrics` folder beside the quiz library (`gui/rubric_prefs.suggested_folder`). One file per rubric; no student data.

## Decisions (10 Dec 2026)

1. **Try-it test cases are saved inside the rubric file** (a `tests` list; unknown keys are kept, so the format needs no new version), so they travel with it.
2. **Printable export is for instructors only**, not students: it shows codes, point values, caps, rules, descriptions, examples and notes, headed "Instructor copy".
3. **No Canvas rubric import.** Not needed today.

## What already exists to build on

- **The rubric engine** (G1, `painter/rubric/`, no I/O): `model` (dataclasses), `load` (both formats, every check, warnings vs errors), `score`, `comment` (write and read back), `summary`; `rubric_to_data` (lossless round trip), `rubric_hash` (the version). `storage/rubricfile.py` reads and writes rubric files; `painter rubric check` exists. The editor never re-implements a rule.
- **Generic window pieces from the quiz composer** (phase 9): card lists with drag to reorder, forms generated from field specs, live checks that don't block saving, atomic save, undo stack. Reused as widgets only; rubric storage and screens are their own modules.
- **Grade screen widgets** (G3): `gui/grade_widgets.py` (`CodeRow`, `CategoryBox`, `AdjustmentsBox`), the score pane in `gui/views/grade_session.py`, `services/grading_actions.py` (the `Editor` with every selection rule, and `describe`). Reused as the Try-it panel.
- **Where a rubric is used:** `Settings.rubric_choices` (assignment → rubric file), sessions (`_sessions/`, each with a copy of its rubric) and records (`_records/`, rubric copies by hash in `_records/_rubrics/`); `services/saved_grading.py` already lists both.

## The rubric document

Painter's format, `painter.rubric/1` (decided in G1; the manual's "Rubric files" is the reference, `painter-rubric-model-proposal.md` the reasoning). The editor always saves in it, written like quiz drafts: pretty-printed, stable key order, UTF-8, LF, trailing newline. A browser grader rubric (`schemaVersion: 1`) opens as it is and is saved in Painter's format.

| Level | Fields |
|---|---|
| Rubric | `schema`, `id`, `title`, `total_points`, `deduction_rules` (`minimum`, `increment`), `notes`; new in R1: `derived_from`, `tests` |
| Category | `id`, `name`, `scoring` (`capped` with `cap`, or `off_the_top`), `subcategories[]`, `exclusive[][]`, `limits[]`, `codes[]`; new in R1: `tags`, `objective` |
| Subcategory | `id`, `name`, `cap` (omitted: shares the category's cap) |
| Code | `code`, `name`, `sub`, `deduction` (`fixed` / `per` with `max_count`, `max_points` / `instructor` with `min`, `max`, `default`, `comment_required`), `covers[]` (ranges allowed), `zeroes_category`, `review_flag`, `aliases`, `desc`, `example`, `note`, `tags`, `objective` |

- Keys marked "new in R1" are kept today as unknown keys (`extra`, written back unchanged); R1 makes them fields in `painter/rubric/model.py` and `load.py` (codes already have `tags` and `objective`).
- `id` is fixed for the rubric's life; sessions and records are keyed by it. The rubric's *version* is `rubric_hash`; no version number to maintain by hand.
- **For analytics later:**
  - `derived_from`: set by Duplicate to the source's `id` and hash, so a rubric can be followed across terms.
  - `tags` and `objective`: optional free text on codes and categories (e.g. a course outcome). Ignored by scoring.

## Screens

1. **Library:** rubrics in the rubric folder: title, total points, categories, codes, problem badge, the assignments it is remembered for. New, Duplicate (e.g. last term's), Rename, Delete (to `_deleted/` inside the rubric folder, not removed).
2. **Editor:**
   - Left: an outline: categories → subcategories → codes, drag to reorder, with each category's cap and the sum of its subcategory caps shown live.
   - Right: the form for the selected item, generated from field specs. Fields appear only when they apply (`max_count` only for `per`, `sub` only when the category has subcategories).
   - Top: title, total points (with "categories add up to 92 of 100" while they don't), deduction rules.
   - "＋ Code" in a category gives the next free code (`A7`); "＋ Category" gives the next letter.
   - Exclusive groups and shared limits edited as chips of codes, with the limit's note.
   - Checks inline, never blocking save; a rubric with problems can't be picked in the Grade screen (as today).
3. **Try it** (a panel in the editor): the Grade screen's rubric and score panes on a pretend student. Tick codes and see the total, caps, and the comment exactly as a student will get it. Saved cases (a name, codes ticked, expected total) are stored in the rubric (decision 1) and re-run on every save, so a later edit that changes an expected total is flagged.

## Checks beyond the engine's validation

Warnings, not errors:
- A code whose deduction is larger than its subcategory or category cap (can never take its full value). (The engine already warns for fixed codes.)
- A `per` code whose `max_points` is less than one deduction, or whose `max_count` × deduction never reaches `max_points`.
- `covers` cycles (A covers B covers A), and a code that covers a code in its own exclusive group.
- Two codes with the same name, a code with no `desc`, an instructor code when `deduction_rules` is empty.
- A rubric already used by a grading session or record (see below).

## Editing a rubric in use

- Sessions keep a copy of the rubric and records keep it by hash (G2), so editing never changes grades already given or recorded.
- The editor lists the sessions and records that use the rubric. Opening one of the sessions in the Grade screen afterwards offers "Use the new rubric?" with the changes (built in G3).
- **Codes are never renumbered automatically.** Codes appear in posted comments and records, and rebuilding needs them stable. "Renumber" is an explicit action, refused while any session or record uses the rubric (Duplicate first). A deleted code's id isn't reused in the same rubric; a renamed code keeps its old id in `aliases`.

## Import and export

- **Import:**
  - A browser grader rubric JSON (any existing rubric): opened as is.
  - A CSV/Excel sheet, one row per code: `category, category name, cap, subcategory, code, name, kind, points, max count, max points, description`. A template is offered. For rubrics kept in Excel or Word today. CSV through `storage/tabular.py` (the one CSV module).
- **Export:**
  - **Instructor copy** (PDF via Qt's printing, decision 2): categories, caps, subcategories, exclusive groups, shared limits and coverage rules, every code with deduction, limits, description, example and note.
  - The CSV/Excel sheet (the same columns as import).

## CLI

`painter rubric new TITLE --folder DIR`, `rubric check FILE` (exists), `rubric show FILE` (outline and totals), `rubric try FILE CODES…` (score and comment for those codes), `rubric export FILE --pdf/--xlsx`.

## Phases

| Phase | Work | Done when |
|---|---|---|
| **R1. Document and folder** | `storage/rubriclib.py` (list, new, duplicate with `derived_from`, safe delete in the `rubric_library` folder), editing operations as pure functions (add, move, delete, next code), extra checks, `rubric new/show/try` | The SI105 rubric is rebuilt with CLI operations and saves byte-identical to a hand-written copy |
| **R2. Editor** | Library and editor screens | A new rubric with subcategories, a shared-cap subcategory, an exclusive group, a shared limit and covers is written in the window without touching JSON, and the Grade screen accepts it |
| **R3. Try it and test cases** | Try-it panel from the G3 widgets, saved cases re-run on save | A change to a cap flags the saved case whose total moves |
| **R4. Import and export** | CSV/Excel import and export, instructor PDF | A rubric kept in Excel today is imported, graded with, and printed as an instructor copy |

Ground rules as everywhere: only `gui/` imports Qt, only `cli/` prints, no function over 80 lines, `painter/rubric/` does no I/O, request/result dataclasses for services. Check the window at 1366 and 1100 pixels wide (the Grade screen's two layouts) and with the stacked layout's narrow panes in mind.
