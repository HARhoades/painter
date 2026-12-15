# Painter rubric authoring: design

Status (12 Dec 2026): **design draft, for review before R1 starts.** Fills in `painter-rubric-authoring-plan.md` (the what, the decisions of 10 Dec, phases R1-R4). This doc covers three things: the **structure** of a rubric as the editor sees it, the **interface**, and **how it is built** (modules, data flow, tests). Items marked **(to confirm)** are new decisions that need a yes or no; they are listed together at the end.

Written after reading the engine (`painter/rubric/`), `storage/rubricfile.py`, the quiz editor (`gui/views/quiz_editor.py`, `quiz_card.py`, `quiz_fields.py`, `quiz_picker.History`), the Grade screen widgets and `services/grading_actions.Editor`, and the five golden rubrics.

---

## 1. Structure

### 1.1 The shape

```
Rubric  (id, title, total_points, deduction_rules, notes, derived_from, tests)
└─ Category  A, B, C…  (name, scoring: capped | off_the_top, cap, tags, objective)
   ├─ Subcategory  (id, name, cap | shares the category's cap)
   ├─ Code  A1, A2…  (name, sub?, deduction, covers, flags, text, tags, objective, aliases)
   ├─ Exclusive groups   [[A1, A2], [A3, A4, A5]]
   └─ Shared limits      [{codes: [A1, A6, A7], max: 3, note}]
```

Three kinds of thing live under a category: the subcategories (headings with optional caps), the codes, and the **rules** (exclusive groups, shared limits) that connect codes. Coverage (`covers`) is a rule too, but it belongs to one code and is edited on that code.

### 1.2 Fields: what the editor shows and checks

Points are typed as numbers with at most two decimals and kept in hundredths by the engine; the editor never lets a non-number into the document (see 3.3 for why).

**Rubric**

| Field | Editor | Default for a new rubric | Checks (E error, W warning) |
|---|---|---|---|
| `id` | Shown read-only under the title; editable only while the rubric is unused **(to confirm)** | Suggested from the New dialog: `COURSE-TERM-slug`, e.g. `SI105-AY27-1-create-an-application` | E: empty. W: another file in the rubric folder has the same id (sessions and records are keyed by it) |
| `title` | Text | From the New dialog | W: empty |
| `total_points` | Number, with "Categories add up to 92 of 100" beside it until they match | 100 | E: caps don't add up (engine) |
| `deduction_rules.minimum`, `.increment` | Two numbers under "Instructor-entered points" | 0.25 / 0.25 | E: ≤ 0 (engine). W: instructor codes exist and the rules are empty |
| `notes` | List of short paragraphs | none | — |
| `derived_from` | Read-only line: "Copied from *AI105 Digital Footprint* (AY26-2)", with the hash on hover | Set by Duplicate | — |
| `tests` | Try-it panel only (section 2.5) | none | W: a saved case's totals no longer match |

**Category**

| Field | Editor | Default | Checks |
|---|---|---|---|
| `id` | Letter badge, not typed | Next free letter (A…Z, then AA) | E: duplicate (engine) |
| `name` | Text | "Category B" | W: empty |
| `scoring` | Two-way switch: **Within its value** / **Off the top** | Within its value | E: off-the-top with a cap or subcategories (engine). The switch refuses to go off-the-top while either exists and says why |
| `cap` | Number (hidden for off-the-top) | 10 | E: ≤ 0 (engine) |
| `tags`, `objective` | Under a folded "For reports" | none | — |

**Subcategory**

| Field | Editor | Default | Checks |
|---|---|---|---|
| `id` | Hidden; a slug of the name made when it's added (`brand_quality`), never changed afterwards; existing ids kept as they are | slug | E: duplicate (engine) |
| `name` | Text | "Subcategory 1" | — |
| `cap` | Number, or the tick **Shares the category's cap** (the old "Miscellaneous") | Shares | E: ≤ 0, or capped subcategories total more than the category (engine). W: they total less and every code is in a subcategory (engine) |

**Code**

| Field | Editor | Default | Checks |
|---|---|---|---|
| `code` | Badge, not typed (2.4: "Codes are never renumbered") | Next free in the category | E: duplicate (engine) |
| `name` | Text | empty | W: empty; W: same name as another code in the rubric |
| `sub` | Drop-down of the category's subcategories plus "None (straight in the category)"; hidden when the category has none | The subcategory selected in the outline | E: unknown subcategory (engine) |
| `deduction.kind` | Three-way switch: **Fixed** / **Per occurrence** / **Instructor enters points** | Fixed | — |
| Fixed: `points` | Number | 1 | E: ≤ 0. W: more than its cap |
| Per: `points`, `max_count`, `max_points` | Number; two optional numbers "At most __ times", "At most __ points" | 1, none, none | W: `max_points` less than one deduction; W: `max_count` × points never reaches `max_points` (the limit is unreachable); W: one occurrence exceeds its cap |
| Instructor: `min`, `max`, `default`, `comment_required` | Three optional numbers; tick "A note is required" (on) | none, none, none, on | E: min > max, default outside (engine). W: `max` above the code's cap |
| `covers` | Chips; typing `B2-B10` previews the codes it expands to | none | E: unknown or other-category code (engine). W: cycle (A covers B covers A); W: covers a code in its own exclusive group |
| `zeroes_category`, `review_flag` | Two ticks under "When chosen" | off | E: zeroes an off-the-top category (engine) |
| `desc`, `example`, `note` | Three plain multi-line fields; `note` labelled "Note for graders" | empty | W: no `desc` |
| `aliases` | Read-only list "Formerly: A7" with a remove (×) | none | E: clash with a code (engine) |
| `tags`, `objective` | Under "For reports" | none | — |

A one-line **summary** under every code's form and in its outline row says what the deduction does, in the words the Grade screen uses: "−1.50 each, at most 3 times (−4.50)"; "instructor enters 0.25-4.00, note required"; "zeroes the category".

**Rules (in the category's form)**

| Rule | Editor | Checks |
|---|---|---|
| Exclusive group | A row of code chips; "＋ Group" opens a checklist of the category's codes | E: unknown or other-category code (engine). W: fewer than two codes (engine) |
| Shared limit | Code chips, "At most __ in total", a note | E: max < 1 (engine). W: fewer than two codes (engine) |

### 1.3 New in R1, precisely

| Key | Where | Shape |
|---|---|---|
| `derived_from` | Rubric | `{"id": "...", "title": "...", "hash": "sha256…"}` |
| `tests` | Rubric | list of cases (below) |
| `retired` **(to confirm)** | Category | `["A7", "A9"]`: codes deleted from this rubric, never handed out again. Today nothing in the file remembers a deleted code, so "a deleted code's id isn't reused" needs this |
| `tags`, `objective` | Category | as on codes |

A test case, stored in the same shape the engine already scores (a session's `sel` and `adjustments`):

```json
{
  "name": "Missing one item, citation off",
  "sel": {"A1": 1, "A5": true, "C3": {"points": 1.5, "note": "Late video"}},
  "adjustments": [{"points": -0.5, "reason": "Formatting"}],
  "expect": {"total": 66.75, "categories": {"A": 11.25, "C": 18.5}}
}
```

`expect.total` is required; `expect.categories` is filled for every category when the case is saved, so a change inside one category is reported by name. The comment text isn't stored: it's shown in Try it, and the parity tests already lock its format.

### 1.4 What the editor computes but doesn't store

Shown live, never written: the sum of category caps against `total_points`; each category's sum of subcategory caps against its cap; per-code "largest it can take" (min of its own maximum and its cap); code counts; the hash (the version).

### 1.5 Lifecycle

| State | How it's known | What changes in the editor |
|---|---|---|
| **Draft** | Has errors | Saves fine; badge "Can't grade with yet: 3 problems"; not offered in Grade setup (as today) |
| **Ready** | No errors, not used | Everything editable, including `id` and Renumber |
| **In use** | A session, a record or `rubric_choices` names its id | Banner listing where it's used. `id` locked; Renumber refused; deleting a code retires it; moving a code between categories refused (2.4). Other edits are fine: sessions keep their copy and offer "Use the new rubric?" |
| **Copied** | Another rubric's `derived_from` names it | Shown in the library ("Copied to *… AY27-2*"); nothing locked |

---

## 2. Interface

### 2.1 Where it sits

- A sidebar task **Rubrics**, offline (`needs_canvas = False`), between **Make grade files** and **Grade with a rubric** (you write the rubric before you grade with it) **(to confirm)**; a button for it on the home screen with the others.
- From **Grade setup**: "Edit" beside the chosen rubric. From the **Grade screen**: "Edit rubric…" in its menu; on return, the existing "Use the new rubric?" prompt does the rest.
- If no rubric folder is set, the library shows the Settings › Rubrics folder picker inline, with the suggested `Rubrics` folder beside the quiz library.

### 2.2 Library

```
┌ Rubrics ──────────────────────────────────────────── [Import…] [＋ New rubric] ┐
│ Folder: …\Tools\Rubrics   [Open folder] [Change…]                  [ filter  ] │
├────────────────────────────────────────────────────────────────────────────────┤
│ Title                           Points  Cat. Codes  Status          Used for    │
│ AI105 Digital Footprint            75     4    85   ● Ready         A1-8 Footpr.│
│ SI105 Create an Application        75     4    30   ● In use (3)    Build an App│
│ SI105 Strategic Proposal (copy)    75     5   110   ▲ 2 warnings    —           │
│ Draft: Lab 4                       50     2     6   ✕ 3 problems    —           │
├────────────────────────────────────────────────────────────────────────────────┤
│ [Open]  [Duplicate…]  [Rename…]  [Export ▾]  [Delete]        Shown: 4 of 4      │
└────────────────────────────────────────────────────────────────────────────────┘
```

- One row per `.json` file in the folder (not `_deleted/`). A file that isn't a rubric is listed greyed out with the reason, never hidden.
- Double-click or Open goes to the editor. Rename changes the title and the file name, not the `id`.
- **Duplicate…** asks for the new title and suggests the id with the term bumped (`AY27-1` → `AY27-2`); sets `derived_from`; copies `tests`; drops `aliases` and `retired` (a new rubric has no history) **(to confirm)**.
- **Delete** moves the file to `_deleted/` with a time stamp in its name; the confirmation says so and, if the rubric is in use, says that too.

**New rubric dialog**

```
Title           [ SI105 Lab 4                    ]
Id              [ SI105-AY27-1-lab-4             ]  (suggested; fixed once used)
Total points    [ 50 ]
Start from      (•) Blank: deduction codes in capped categories
                ( ) Blank: instructor-scored categories (like Create an Application)
                ( ) A copy of… [ choose a rubric ▾ ]
                ( ) A spreadsheet… (R4)
                                                     [Cancel] [Create]
```

The two blank shapes come from the five rubrics in use: code-based (Footprint, Proposal, Dashboard) and instructor-scored with an off-the-top Administrative category (Incremental Game, Create an Application).

### 2.3 Editor

Three panes in a splitter, styled like the Grade screen's (2 px divider in a 14 px gap).

```
┌ ← Rubrics   SI105 Strategic Proposal   ● Ready · v3f9a…   [↶][↷] [Try it ▸] [Save] ┐
│ ⚠ Used by 2 grading sessions and 1 record. Grades already given don't change.    │
│   Sessions will offer the new version. [Show where]  [Duplicate instead]         │
│ Total 75 · categories add up to 75 ✓ · instructor points: min 0.25, step 0.25    │
├──────────────────────────────┬────────────────────────────────┬───────────────────┤
│ OUTLINE            [filter]  │  Code B4                       │ TRY IT            │
│ ⚙ Rubric settings            │  Name  [Source missing      ]  │ (2.5)             │
│ ▾ A  Vision & Branding  15   │  Subcategory [Citations   ▾]   │                   │
│     subcaps 15 of 15 ✓       │  Deduction  [Fixed|Per|Instr]  │                   │
│   ▾ Introduction       2     │    Points [1.50] each          │                   │
│       A1 Intro partial −0.75 │    At most [3] times           │                   │
│       A2 Intro missing −2.00 │    At most [  ] points         │                   │
│   ▸ Theme              4     │  −1.50 each, at most 3 (−4.50) │                   │
│ ▾ B  Research          20    │  When chosen ☐ zeroes ☐ flag  │                   │
│   ▾ Citations          5     │  Covers [B5] [B6] [+]          │                   │
│     ● B4 Source missing −1.5 │  Description  [............]   │                   │
│       B5 …              ▲    │  Example      [............]   │                   │
│ ▸ X  Administrative  off top │  Note for graders [.......]    │                   │
│ [＋ Category] [＋ Sub] [＋ Code]│  ▸ For reports                │                   │
│                              │  [Duplicate code] [Delete code]│                   │
└──────────────────────────────┴────────────────────────────────┴───────────────────┘
  Problems: 0 errors, 1 warning ▾   B5: covers B4, which is in its own exclusive group
```

**Outline (left).**
- A tree: Rubric settings, then categories → subcategories → codes; codes straight in a category sit after its subcategories, under a quiet "In the category" label.
- Each row shows the id, name and points (or kind: "instr.", "off top"). Category rows add "subcaps 12 of 15". A red dot marks errors, an amber triangle warnings.
- Drag to reorder:
  - codes within a category, including onto another subcategory (which changes `sub`);
  - subcategories within their category;
  - categories among themselves (their letters stay).
- Moving a code to **another category** is not a drag. It's "Move to category…", which gives the code the next id there and keeps the old one in `aliases`, and is refused while the rubric is in use **(to confirm)**.
- Filter box: by code, name or text. `Alt+↑/↓` moves the selection, `Delete` deletes it (with undo).

**Form (middle).** The selected item's form (tables in 1.2). Only the fields that apply are shown. Problems appear under the field they're about, as in the quiz editor. The category form has a **Rules** section with the exclusive groups and limits. The rubric settings form has the title, id, total, deduction rules, notes and `derived_from`.

**Top bar.** Title, the status badge, a short hash ("v3f9a…") so you can tell versions apart, Undo/Redo (whole-document snapshots, `quiz_picker.History`), Try it (shows or hides the right pane), Save (`Ctrl+S`).

**Problems strip (bottom).** Folds open to the full list; clicking a problem selects its item and field.

**Saving.**
- Explicit, like the quiz editor: Save, "Unsaved changes" on leaving, and the "file changed by another program" check (`_stamp`).
- A rubric with errors saves; the badge says it can't be graded with.
- After saving, the saved test cases are re-run; any case whose totals moved shows in a banner: "2 test cases changed: *Missing one item* 66.75 → 65.25. [Review in Try it]".
- A browser-grader file is saved as a new `.painter.json` beside it; the original isn't overwritten **(to confirm)**.

**Widths.** At 1366 px and wider, three panes (outline 300, form at least 420, Try it 360). Below that, Try it becomes a tab beside the form ("Edit | Try it") so the form never squeezes under 420. At 1100 px: outline 260 + form. Checked by a test as the Grade screen is.

### 2.4 Code numbering

- **+ Code** gives the next number after the highest code in the category *and* its `retired` list: A1…A6 with A7 retired gives A8.
- **Delete code**: in a Ready rubric the code is simply removed. Undo brings it back; after saving, its id goes to `retired` all the same, so a later code never takes it **(to confirm: or only retire when in use)**. In a rubric in use, the code is retired and also removed from every exclusive group, limit and `covers`. The editor lists what it removed.
- **Renumber** (rubric settings, Ready only): closes gaps in each category in outline order. A preview lists "A8 → A7, A9 → A8…" before anything changes. Every reference (`covers`, groups, limits, saved test cases) follows. `retired` and `aliases` are cleared.
- Renaming a code changes only its `name`. The id never changes outside Renumber and Move to category.

### 2.5 Try it

The Grade screen's rubric pane and score pane on a pretend student, built from the same widgets (`CategoryBox`, `CodeRow`, the score pane) and the same rules (`grading_actions.Editor`), so what's shown is what grading does.

```
┌ TRY IT ──────────────────────────────────────┐
│ Quick entry [ A1 B4x2 C3 ]        [Clear]     │
│ ▾ A Vision & Branding     13.25 / 15         │
│   ☑ A1 Intro partial  −0.75                  │
│ ▾ B Research              17.00 / 20         │
│   [−] 2 [+] B4 Source missing  −3.00         │
│ Adjustments  [+ Add]                          │
│ ─────────────────────────────────────────────│
│ Total 66.75 / 75                              │
│ Comment (as the student gets it)   [Copy]    │
│ ┌──────────────────────────────────────────┐ │
│ │ A1 Introduction — partial: -0.75 …        │ │
│ └──────────────────────────────────────────┘ │
│ TEST CASES                [Save as case…]    │
│ ✓ Perfect paper             75.00            │
│ ✓ Missing one item          66.75            │
│ ✗ Late and short            60.00 → 58.50   [Accept] │
└──────────────────────────────────────────────┘
```

- Updates on every edit in the form, not only on save (scoring is cheap). Selections that stop making sense (a deleted code, a code now covered) are dropped with a message, as the Grade screen does.
- **Save as case…** asks for a name and stores the current `sel`, adjustments and results as `expect`.
- Clicking a case loads it into the panel. **Accept** takes the new totals as expected; **Delete** removes the case.
- Cases are part of the rubric, so Undo covers them too.

### 2.6 Import and export (R4)

As in the plan: Import… from a browser-grader JSON or a CSV/Excel sheet with the stated columns (a template from "Download template"); Export ▾ → Instructor copy (PDF), Spreadsheet. The import shows a preview (categories, codes, problems) before it writes anything. Sheet rows that can't be read are listed by row number, and the import goes ahead without them only when you say so.

---

## 3. How it's built

### 3.1 Modules

| Module | Layer | What it holds |
|---|---|---|
| `painter/rubric/model.py`, `load.py` | engine (exists) | R1: `derived_from`, `tests`, category `tags`/`objective`, `retired` as fields; `rubric_to_data` writes them |
| `painter/rubric/edit.py` | engine, new, no I/O | Pure operations on the **document** (the `painter.rubric/1` dict): `new_rubric`, `add_category`, `add_subcategory`, `add_code`, `next_code`, `move`, `delete_code`, `move_to_category`, `renumber` (returns the plan and the new doc), `duplicate`, `set_field`, `convert` (any file → Painter's format). Each takes a doc, returns a new one plus messages |
| `painter/rubric/lint.py` | engine, new | The checks beyond the engine (plan, "Checks beyond the engine's validation") as warnings with a location |
| `painter/rubric/cases.py` | engine, new | `run_cases(rubric, cases) -> [CaseResult]`: score each case with `score_member`, compare with `expect` |
| `painter/rubric/sheet.py` | engine, R4 | Rows ↔ document, no I/O; CSV/Excel through `storage/tabular.py` |
| `painter/storage/rubriclib.py` | storage, new | `RubricLibrary(folder)`: `list() -> [RubricSummary]` (path, id, title, points, counts, errors, warnings, mtime), `new`, `duplicate`, `rename`, `delete` (to `_deleted/`), `save(path, doc)` (pretty, stable order, LF, atomic, reads back) |
| `painter/services/rubric_usage.py` | service, new | `usage(settings, grades_roots, rubric_id) -> Usage` (choices, sessions, records), from `rubric_choices` and `saved_grading` |
| `painter/services/rubric_authoring.py` | service, new | Requests and results: `open_rubric` (checks, converts, usage), `save_rubric` (writes, re-runs cases, returns which moved), `duplicate_rubric`, `delete_rubric` |
| `painter/services/rubric_tryit.py` | service, new | `scratch_session(rubric) -> Session`: an in-memory session with one pretend student and no files, so `grading_actions.Editor` is used unchanged |
| `painter/gui/views/rubrics_library.py` | GUI | Library and New dialog |
| `painter/gui/views/rubric_editor.py` | GUI | The screen: top bar, splitter, save and undo, problems strip |
| `painter/gui/rubric_outline.py` | GUI | The tree, drag rules, badges |
| `painter/gui/rubric_forms.py` | GUI | Forms for rubric, category, subcategory, code from field specs, reusing `quiz_fields` widgets (`TextField`, `NumberField`, `BoolField`, `EnumField`, `ProblemLabel`) |
| `painter/gui/rubric_rules.py` | GUI | Chip editors for exclusive groups, limits, covers |
| `painter/gui/rubric_tryit.py` | GUI | The Try-it pane from `grade_widgets` |
| `painter/cli/rubrics.py` | CLI | `rubric new/show/try` (R1), `export` (R4) |

`gui/grade_widgets.py` and the score pane in `views/grade_session.py` may need the score pane pulled into its own widget so both screens use it. That's a move, not a rewrite.

### 3.2 Data flow

```
 file ──read──▶ doc (dict) ──edit.op()──▶ doc' ──History.record──▶ undo stack
                                 │
                                 └──load_rubric(doc')──▶ RubricCheck ─┬─▶ outline badges, form problems
                                                       + lint()      ├─▶ Try it (scratch session)
                                                                     └─▶ run_cases ─▶ case marks
 Save: rubriclib.save(path, doc') ─▶ read back ─▶ run_cases ─▶ "cases changed" banner
```

- The editor holds the **document**, as the quiz editor does; the `Rubric` model is rebuilt from it after each edit (debounced 150 ms) for checks and Try it.
- One source of truth: the form writes to the doc, never to the model.

### 3.3 Two rules that keep the document safe

1. **No bad values in the document.** `load_rubric` drops a value it can't read (points `"abc"` → `None`), and saving writes what was loaded. So a typo could silently vanish on save. Number fields accept only numbers with at most two decimals, and an empty number field is stored as "absent", never as text.
2. **Round trip is exact.** For any document the editor writes, `rubric_to_data(load_rubric(doc).rubric) == doc`. Tested on every golden rubric after conversion, and on random documents built with `edit.py`. This is what makes "edit, save, reopen" safe, and what makes the hash a fair version.

### 3.4 Problems with a place

The engine's messages are plain strings, word for word the page's (parity tests compare them). The editor needs to know *where* each problem is.

- **Proposed (to confirm):** add a small `Problem(level, text, where)` in `load.py`. `where` is `("rubric",)`, `("category", "A")`, `("sub", "A", "intro")`, `("code", "A7", "deduction")`, and so on. `RubricCheck.errors` and `.warnings` stay lists of strings built from it, so the parity tests and the CLI don't change.
- The alternative is to read the place back from the text prefix ("A7:", "Category A:"). That needs no engine change but breaks quietly when a message changes.

### 3.5 Rules this follows

The project's rules as everywhere: only `gui/` imports Qt; only `cli/` prints; no function over 80 lines; `painter/rubric/` does no I/O; request/result dataclasses for services. Nothing in rubric authoring touches the cache, sessions or records except to read their usage.

---

## 4. Phases, refined

| Phase | Build | Tests that say it's done |
|---|---|---|
| **R1. Document and folder** | Model fields (1.3); `Problem` with `where` (3.4); `edit.py`; `lint.py`; `cases.py`; `rubriclib.py`; `rubric_usage.py`; `rubric_authoring.py`; CLI `rubric new/show/try`; manual "Rubric files" updated | Round trip exact on all five goldens converted (3.3); each `edit.py` operation; next code skips retired codes; Renumber moves every reference; lint cases, one per warning; `run_cases` flags a moved total; library lists, duplicates (with `derived_from`) and deletes to `_deleted/`; **the SI105 rubric rebuilt with CLI operations saves byte-identical to a hand-written copy** |
| **R2. Editor** | Sidebar task and home button; library and New dialog; editor with outline, forms, rules chips, problems strip, undo, save, in-use banner; "Edit" from Grade setup and the Grade screen | GUI tests: build a rubric with subcategories, a shared-cap subcategory, an exclusive group, a shared limit and covers without typing JSON; Grade setup accepts it; delete with undo; Move to category refused when in use; fits at 1366 and 1100 |
| **R3. Try it and cases** | `scratch_session`; Try-it pane (score pane shared with the Grade screen); save, accept and delete cases; re-run on save | Changing a cap flags the case whose total moves; the comment in Try it equals the Grade screen's for the same codes |
| **R4. Import and export** | `sheet.py`; import preview; template; instructor PDF; spreadsheet export | A rubric kept in Excel today is imported, graded with and printed; export then import gives the same rubric |

---

## 5. To confirm

1. **Sidebar:** "Rubrics" goes between Make grade files and Grade with a rubric.
2. **Rubric id:** suggested as `COURSE-TERM-slug`; editable until the rubric is used, then locked.
3. **`retired` on categories**, so deleted codes are never reused; a code deleted from an unused rubric is retired too (simplest; the alternative retires only when in use).
4. **Move to category** gives a new id and keeps the old one in `aliases`; refused when in use.
5. **Duplicate** keeps test cases, drops `aliases` and `retired`, bumps the term in the suggested id.
6. **Browser-grader files** are saved as a new `.painter.json` beside the original, never over it.
7. **`Problem` with a location in the engine** (3.4), keeping the message text unchanged.
8. **Try it updates live**; saved cases are checked on save (and shown live in the pane).
