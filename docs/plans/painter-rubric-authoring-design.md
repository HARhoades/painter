# Painter rubric authoring: design

Status (15 Dec 2026): **R1a, R1b and R2 built** on the branch `rubric-authoring` (not merged; what changed from this design is in 5.3-5.6, 5.6 being the 15 Dec revision of the editor). Next: R3, Try it and test cases. Reviewed 14 Dec; every decision recorded in section 5; code checks done against `master` at `392b036`. Fills in `painter-rubric-authoring-plan.md` (the what and the decisions; phases R1a, R1b, R2-R4). This doc covers the **structure** of a rubric as the editor sees it, the **interface**, and **how it is built** (modules, data flow, tests). Checked against the plan on 14 Dec.

Written after reading the engine (`painter/rubric/`), `storage/rubricfile.py`, the quiz editor (`gui/views/quiz_editor.py`, `quiz_card.py`, `quiz_fields.py`, `quiz_picker.History`), the Grade screen widgets and `services/grading_actions.Editor`, and the five golden rubrics. Updated for G10 (saved notes, `_notes/<rubric id>.json`) and G11 (`painter/rubric/late.py`), and after reading `comment.py`, `score.py`, `load.rubric_hash`, `grading_session.py`, `grading_rebuild.py`, `grading_store.py`, `notebank.py`, `tabular.py` and `grade_setup.py` on 14 Dec.

---

## 1. Structure

### 1.1 The shape

```
Rubric  (id, title, total_points, deduction_rules, notes, derived_from, tests)
└─ Category  A, B, C…  (name, scoring: capped | off_the_top, cap, tags, objective, retired)
   ├─ Subcategory  (id, name, cap | shares the category's cap)
   ├─ Code  A1, A2…  (name, sub?, deduction, covers, flags, text, tags, objective, aliases)
   ├─ Exclusive groups   [[A1, A2], [A3, A4, A5]]
   └─ Shared limits      [{codes: [A1, A6, A7], max: 3, note}]
```

Three kinds of thing live under a category: the subcategories (headings with optional caps), the codes, and the **rules** (exclusive groups, shared limits) that connect codes. Coverage (`covers`) is a rule too, but it belongs to one code and is edited on that code.

### 1.2 Fields: what the editor shows and checks

Points are typed as numbers with at most two decimals and kept in hundredths by the engine; the editor never lets a non-number into the document (3.3).

**Rubric**

| Field | Editor | Default for a new rubric | Checks (E error, W warning) |
|---|---|---|---|
| `id` | Shown read-only under the title; editable while the rubric is unused, locked once in use (1.5). The editor accepts only letters, digits, `.`, `_` and `-` | Suggested on the New card: the course number, academic year and semester, then the title, e.g. `AI105-AY27-1-create-an-application`, cut at a word to stay within 60 | E: empty. W: other characters, or longer than 60 (sessions and saved notes name their files from a cleaned-up id, `slug(id, 60)` and `notes_path`, so two ids could land on the same file). W (overridable): another file in the rubric folder has the same id and a different hash |
| `title` | Text | From the New dialog | W: empty |
| `total_points` | Number, with "Categories add up to 92 of 100" beside it until they match | 100 | E: caps don't add up (engine) |
| `deduction_rules.minimum`, `.increment` | Two numbers under "Instructor-entered points" | 0.25 / 0.25 | E: ≤ 0 (engine). W: instructor codes exist and the rules are empty |
| `notes` | List of short paragraphs | none | — |
| `derived_from` | Read-only line: "Copied from *AI105 Digital Footprint* on 2026-12-14", with the hash on hover | Set by Duplicate | W: `id` or `hash` missing |
| `tests` | Try-it panel only (2.5) | none | Warnings only (1.3) |

**Category**

| Field | Editor | Default | Checks |
|---|---|---|---|
| `id` | Letter badge, not typed | Next free letter (A…Z, then AA) | E: duplicate (engine) |
| `name` | Text | "Category B" | W: empty |
| `scoring` | Two-way switch: **Within its value** / **Off the top** | Within its value | E: off-the-top with a cap or subcategories (engine). The switch refuses to go off-the-top while either exists and says why |
| `cap` | Number (hidden for off-the-top) | 10 | E: ≤ 0 (engine) |
| `tags`, `objective` | Under a folded "For reports" | none | — |
| `retired` | Read-only line "Retired: A7, A9" | none | E: a retired id is still a live code. W: another category's letter; listed twice |

**Subcategory**

| Field | Editor | Default | Checks |
|---|---|---|---|
| `id` | Hidden; a slug of the name made when it's added (`brand_quality`), never changed afterwards; existing ids kept as they are | slug | E: duplicate (engine) |
| `name` | Text | "Subcategory 1" | — |
| `cap` | Number, or the tick **Shares the category's cap** (the old "Miscellaneous") | Shares | E: ≤ 0, or capped subcategories total more than the category (engine). W: they total less and every code is in a subcategory (engine) |

**Code**

| Field | Editor | Default | Checks |
|---|---|---|---|
| `code` | Badge, not typed (2.4) | Next free in the category, skipping `retired` and `aliases` | E: duplicate (engine) |
| `name` | Text | empty | W: empty; W: same name as another code in the rubric |
| `sub` | Drop-down of the category's subcategories plus "None (straight in the category)"; hidden when the category has none | The subcategory selected in the outline | E: unknown subcategory (engine) |
| `deduction.kind` | Three-way switch: **Fixed** / **Per occurrence** / **Instructor enters points** | Fixed | — |
| Fixed: `points` | Number | 1 | E: ≤ 0. W: more than its cap |
| Per: `points`, `max_count`, `max_points` | Number; two optional numbers "At most __ times", "At most __ points" | 1, none, none | W: `max_points` less than one deduction; W: `max_count` × points never reaches `max_points`; W: one occurrence exceeds its cap |
| Instructor: `min`, `max`, `default`, `comment_required` | Three optional numbers; tick "A note is required" (on) | none, none, none, on | E: min > max, default outside (engine). W: `max` above the code's cap |
| `covers` | Chips; typing `B2-B10` previews the codes it expands to | none | E: unknown or other-category code (engine). W: cycle; W: covers a code in its own exclusive group |
| `zeroes_category`, `review_flag` | Two ticks under "When chosen" | off | E: zeroes an off-the-top category (engine) |
| `desc`, `example`, `note` | Three plain multi-line fields; `note` labelled "Note for graders" | empty | W: no `desc` |
| `aliases` | Read-only list "Formerly: A7" with a remove (×) | none | E: clash with a code (engine) |
| `tags`, `objective` | Under "For reports" | none | — |
| Saved notes (G10, not in the rubric file) | Read-only list under the form for instructor codes, "Manage…" as in the Grade screen | — | — |

A one-line **summary** under every code's form and in its outline row says what the deduction does, in the words the Grade screen uses: "−1.50 each, at most 3 times (−4.50)"; "instructor enters 0.25-4.00, note required"; "zeroes the category".

**Rules (in the category's form)**

| Rule | Editor | Checks |
|---|---|---|
| Exclusive group | A row of code chips; "＋ Group" opens a checklist of the category's codes | E: unknown or other-category code (engine). W: fewer than two codes (engine) |
| Shared limit | Code chips, "At most __ in total", a note | E: max < 1 (engine). W: fewer than two codes (engine) |

### 1.3 New in R1a: the engine's model

**Types.** Additions to `painter/rubric/model.py`, in its style: plain `@dataclass`, lists, points in hundredths (`_c`), unknown keys in `extra`. Today `Category` has no `tags`/`objective` (they sit in `extra`); `Code` has them.

```python
@dataclass
class DerivedFrom:
    id: str                 # source rubric's id
    title: str              # its title when copied (for display; the id is the key)
    hash: str               # its rubric_hash when copied
    copied_on: str = ""     # ISO date, set by Duplicate
    renumbered: dict[str, str] = field(default_factory=dict)  # old -> new code, if gaps
                                                              # were closed after copying (2.4)

@dataclass
class Expect:
    total_c: int
    categories_c: dict[str, int] = field(default_factory=dict)   # every category

@dataclass
class RubricCase:                         # not "TestCase": pytest would try to collect it
    name: str
    sel: dict = field(default_factory=dict)            # as a session's sel / score() takes
    adjustments: list[dict] = field(default_factory=list)  # {"points", "reason"}, as sessions
    expect: Expect | None = None          # None: shown, but can't be checked

# Rubric   + derived_from: DerivedFrom | None = None
#          + tests: list[RubricCase] = field(default_factory=list)
# Category + tags: list[str] = field(default_factory=list)
#          + objective: str = ""
#          + retired: list[str] = field(default_factory=list)
# Code, SubCategory: no new fields
# As built, DerivedFrom and RubricCase also keep an `extra` dict (unknown keys, written back).
```

**In the file, defaults and checks**

| Field | In the file | Default (left out of the file) | Checks |
|---|---|---|---|
| `derived_from` | `{"id", "title", "hash", "copied_on", "renumbered"}` (`renumbered` left out when empty) | absent | W: `id` or `hash` missing |
| `tests[]` | `{"name", "sel", "adjustments", "expect": {"total", "categories"}}`, points as decimals | absent | Warnings only, each naming the case: empty or duplicate name; unknown or retired code in `sel`; a value of the wrong shape for the code's kind (a count on a fixed code, `true` on an instructor code); an adjustment with no reason; no `expect.total` (can't be checked) |
| Category `tags` | list of strings | absent | Anything not a string dropped, with a warning |
| Category `objective` | string | absent | — |
| Category `retired` | list of code ids | absent | E: still a live code anywhere in the rubric. W: another category's letter; listed twice. Matching an `alias` is expected (a moved code is retired in its old category and aliased in its new one) |
| Rubric `id` (new checks) | — | — | W: characters other than letters, digits, `.`, `_`, `-`; W: longer than 60 (1.2) |

A test case:

```json
{
  "name": "Missing one item, citation off",
  "sel": {"A1": 1, "A5": true, "C3": {"points": 1.5, "note": "Late video"}},
  "adjustments": [{"points": -0.5, "reason": "Formatting"}],
  "expect": {"total": 66.75, "categories": {"A": 11.25, "C": 18.5}}
}
```

The comment text isn't stored: it's shown in Try it, and the parity tests already lock its format.

**One firm rule:** nothing in `tests`, `derived_from`, `tags`, `objective` or `retired` can stop grading, except a retired id that clashes with a live code. A broken test case is a warning on the case; it never turns the rubric into a Draft.

**Out of `extra`.** Today these keys load into `extra` and are written back unchanged. R1a reads them as fields and removes them from `extra`, so a key is never held twice. A hand-written `tests` key loads as real cases; a case that can't be read stays in `extra` with a warning. Browser grader files have none of these keys and convert to the defaults; `codeMapping` still maps to `aliases`.

**Writing (`rubric_to_data`).**
- Defaults are left out: empty `tags`, `objective`, `retired`, no `derived_from`, no `tests`. Every existing golden rubric stays byte-identical after R1a (today all seven goldens round-trip exactly, harness of 14 Dec).
- Key order. Rubric: `schema, id, title, total_points, deduction_rules, notes, derived_from, categories, tests` (tests last, so their diffs sit below the scoring content). Category: `id, name, scoring, cap, tags, objective, subcategories, exclusive, limits, codes, retired`. Code: unchanged.
- Points: hundredths inside, written as the shortest decimal (`1.5`, `2`, `0.25`), in `expect` and case adjustments too.

### 1.4 What the editor computes but doesn't store

Shown live, never written: the sum of category caps against `total_points`; each category's sum of subcategory caps against its cap; per-code "largest it can take" (min of its own maximum and its cap); code counts; the version (hash).

### 1.5 Lifecycle

Shown on two axes, because a rubric in use can still gain errors.

| Axis | State | How it's known | Effect |
|---|---|---|---|
| Problems | **Draft** | Has errors | Saves fine; badge "Can't grade with yet: 3 problems"; not offered in Grade setup (as today); saved cases not run ("rubric has errors") |
| | **Ready** | No errors | Offered in Grade setup |
| Use | **Unused** | Nothing uses it | Everything editable, including `id`, Renumber and Move to category |
| | **In use (pinned)** | An assignment's choice (`rubric_choices`) is this file, or a session or record names its id | Banner listing where it's used. `id` locked; Renumber and Move to category refused; deleting a code retires it and removes it from groups, limits and `covers`. Other edits are fine: sessions keep their copy and offer "Use the new rubric?" when the version changed |

Also shown, locking nothing: **Copied** (another rubric's `derived_from` names it: "Copied to *… AY27-2*").

`rubric_choices` (and `last_grading`) store the rubric's **file path**, not its id, and Grade setup writes the choice when you press Start, not when you only pick (`grade_setup.py`). So a pin by choice is matched by path; sessions and records are matched by id.

**Releasing a pin (decided).** A pin that comes only from choices ends by itself: when an assignment's choice moves to another rubric, the replaced rubric is unpinned if no other assignment chooses it and no session or record names its id. Nothing extra is stored; usage is worked out from choices, sessions and records each time (`rubric_usage`).

### 1.6 The version (`rubric_hash`)

**Today** (`load.rubric_hash`): SHA-256 of the whole `rubric_to_data` output, so any edit (a description, the title, a test case, a tag) is a new version. Confirmed on all seven golden rubrics on 14 Dec.

**From R1a** it hashes a canonical copy holding only what scoring and comments read (decision 4 of 14 Dec). Read from `score.py` and `comment.py` at `392b036`:

| In the version | Why | Not in the version |
|---|---|---|
| `minimum`, `increment` | score checks instructor points against them | `title`, `notes` |
| `total_points` | decides whether the rubric can be graded with | `tests`, `derived_from`, `retired` |
| Categories: `id`, `name`, `scoring`, `cap` | category lines in the comment ("… deductions capped at", "category score set to 0") | `tags`, `objective` (categories and codes) |
| Categories: `exclusive`, `limits` (`codes`, `max`) | selection rules | limit `note` |
| Subcategories: `id`, `name`, `cap` | "*name* deductions capped at …" | `desc`, `example`, `note` |
| Codes: `code`, `name`, category, `sub`, `deduction` (all of it) | code lines and points | `extra` at every level |
| Codes: `covers` (expanded), `zeroes_category`, `review_flag` | scoring and flags | |
| Codes: `aliases` | `parse_comment` reads former codes (`Rubric.resolve`) | |
| Rubric `id` | sessions, records and notes are keyed by it | |

`ENGINE_VERSION` stays 1: no scoring or comment rule changes.

**Where hashes are compared** (14 Dec): `open_session` (the rubric file against the session's copy, for "Use the new rubric?"), `grading_rebuild._from_record` (a record's stored hash against the session's), and `_records/_rubrics/<hash>.json` (record snapshots, named by hash).

**Moving over (decided).** No prefix and no index are needed:
- Sessions already re-hash their stored copy when read (`_saved_session` calls `rubric_hash(check.rubric)`), so they follow the new function by themselves.
- Rebuild compared the record's stored hash string. R1a (built) changed it to load the record's snapshot (`_records/_rubrics/<stored hash>.json`, found by the old name as today) and compare `rubric_hash` of that copy, falling back to the stored string when the snapshot is missing. New records are written with the new hash and snapshot name.
- Old snapshot files keep their old names; two old versions that differ only in description text become the same version, which is harmless.
- Test: a session and a record written before R1a still match after it.

---

## 2. Interface

### 2.1 Where it sits

- A sidebar task **Rubrics**, offline (`needs_canvas = False`), between **Make grade files** and **Grade with a rubric**; a button for it on the home screen with the others.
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

- One row per `.json` file at the top of the folder (not `_deleted/`, not `_notes/`). A file that isn't a rubric is listed greyed out with the reason, never hidden.
- Usage ("Used for", "In use") is scanned once when the library opens and refreshed after a save or on Refresh.
- Two files with the same `id`: same hash → "Same rubric as *…*"; different hashes → a warning on both rows. Grade setup shows the same warning when one is chosen, with **Use it anyway**. The warning says what sharing an id means: sessions are named by assignment, section and rubric id (`session_path`), and saved notes by rubric id, so the two rubrics share the session for the same assignment and section, and share saved notes.
- Double-click or Open goes to the editor. **Rename** changes the title and the file name, not the `id`; because choices store the file path, Rename also updates every `rubric_choices` entry and `last_grading` that names the old path. (Today Grade setup silently skips a choice whose file is gone.)
- **Duplicate…** asks for the new title and suggests the id with the term bumped (`AY27-1` → `AY27-2`); sets `derived_from` (id, title, hash, `copied_on` = today); copies `tests` and `retired`; drops `aliases`; copies `_notes/<old id>.json` to the new id.
- **Delete** moves the file to `_deleted/` with a time stamp in its name; the confirmation says so and, if the rubric is in use, says that too. Choices that named it are left as they are (Grade setup then asks for a rubric, as today). Its saved notes stay where they are.

**New rubric dialog**

```
Title           [ SI105 Lab 4                    ]
Id              [ SI105-AY27-1-lab-4             ]  (suggested; fixed once used)
Total points    [ 50 ]
Start from      (•) Blank: deduction codes in capped categories
                ( ) Blank: instructor-scored categories (like Create an Application)
                ( ) A copy of… [ choose a rubric ▾ ]
                ( ) A workbook… (R4)
                                                     [Cancel] [Create]
```

The two blank shapes come from the five rubrics in use: code-based (Footprint, Proposal, Dashboard) and instructor-scored with an off-the-top Administrative category (Incremental Game, Create an Application).

### 2.3 Editor

Three panes in a splitter, styled like the Grade screen's (2 px divider in a 14 px gap).

```
┌ ← Rubrics   SI105 Strategic Proposal   ● Ready · In use · v3f9a…  [↶][↷] [Try it ▸] [Save] ┐
│ ⚠ Chosen for 1 assignment; used by 2 grading sessions and 1 record. Grades already │
│   given don't change. Sessions will offer the new version. [Show where] [Duplicate instead] │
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
- (Built as cards rather than a tree, 5.6.) Rubric settings, then categories → subcategories → codes; codes straight in a category sit after its subcategories, under a quiet "In the category" label.
- Each row shows the id, name and points (or kind: "instr.", "off top"). Category rows add "subcaps 12 of 15". A red dot marks errors, an amber triangle warnings.
- Reorder by drag or by keyboard:
  - codes within a category, including onto another subcategory (which changes `sub`);
  - subcategories within their category;
  - categories among themselves (their letters stay).
- Keys: `Alt+↑/↓` moves the selection; `Alt+Shift+↑/↓` moves the selected item one place (across a subcategory boundary it changes `sub`, as a drag does); `Delete` deletes it (with undo). Every move is one undo step.
- Moving a code to **another category** is not a drag: "Move to category…" gives the code the next id there, keeps the old id in its `aliases` and retires it in the source category. Refused while the rubric is in use.
- Filter box: by code, name or text.

**Form (middle).** The selected item's form (tables in 1.2). Only the fields that apply are shown. Problems appear under the field they're about, as in the quiz editor. The category form has a **Rules** section with the exclusive groups and limits, and the retired list. The rubric settings form has the title, id, total, deduction rules, notes and `derived_from`.

**Top bar.** Title, the two status badges, a short hash ("v3f9a…") so you can tell versions apart, Undo/Redo (whole-document snapshots, `quiz_picker.History`), Try it (shows or hides the right pane), Save (`Ctrl+S`).

**Problems strip (bottom).** Folds open to the full list; clicking a problem selects its item and field (from the problem's location, 3.4).

**Saving.**
- Explicit, like the quiz editor: Save, "Unsaved changes" on leaving, and the "file changed by another program" check (`_stamp`).
- A rubric with errors saves; the badge says it can't be graded with.
- After saving, the saved test cases are re-run; any case whose totals moved shows in a banner: "2 test cases changed: *Missing one item* 66.75 → 65.25. [Review in Try it]".
- A browser-grader file is saved as a new `.painter.json` beside it; the original isn't overwritten. If an assignment's choice points at the original's path, the editor offers to point it at the new file and move the original to `_deleted/`.

**Widths.** At 1366 px and wider, three panes (outline 300, form at least 420, Try it 360). Below that, Try it becomes a tab beside the form ("Edit | Try it") so the form never squeezes under 420. At 1100 px: outline 260 + form. Checked by a test as the Grade screen is.

### 2.4 Code numbering

- **+ Code** gives the next number after the highest code in the category, its `retired` list and any `aliases` in it: A1…A6 with A7 retired gives A8.
- **Delete code:** the code is removed and its id goes to `retired`, in any rubric. Undo (before or after a save) brings the code back and takes its id off `retired`. In a rubric in use, the code is also removed from every exclusive group, limit and `covers`; the editor lists what it removed. Saved cases that named it are shown as broken.
- **Renumber** (rubric settings, unused rubrics only): closes gaps in each category in outline order. A preview lists "A8 → A7, A9 → A8…" before anything changes. Every reference (`covers`, groups, limits, saved test cases, and the codes in `_notes/<id>.json`) follows. `retired` and `aliases` are cleared. In a copied rubric, the mapping is added to `derived_from.renumbered`, so a code can still be followed back to the source term.
- **Closing gaps at the first pin (decided):** when you press Start in Grade setup with a rubric that is still unused and has gaps in its code numbers, Grade setup offers "Close the gaps in code numbers first?" with the Renumber preview. Choosing **Not now** starts grading as it is (the rubric is then pinned and gaps stay). Never automatic.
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
│ ⚠ Old layout                names retired A7          │
└──────────────────────────────────────────────┘
```

- Updates on every edit in the form, debounced (150 ms; measured on Strategic Proposal, 110 codes, before it's settled). Selections that stop making sense (a deleted code, a code now covered) are dropped from the live panel with a message, as the Grade screen does; saved cases are never changed silently, they show as broken.
- **Save as case…** asks for a name and stores the current `sel`, adjustments and results as `expect`.
- Clicking a case loads it into the panel. **Accept** takes the new totals as expected; **Delete** removes the case.
- Cases are part of the rubric, so Undo covers them too. They don't change the version (1.6).

### 2.6 Import and export (R4)

**Workbook** (Excel; the template from "Download template"):

| Sheet | One row per | Columns |
|---|---|---|
| Rubric | field | `field`, `value` (id, title, total_points, minimum, increment, notes) |
| Categories | category | `category`, `name`, `scoring` (capped / off_the_top), `cap`, `tags`, `objective` |
| Subcategories | subcategory | `category`, `subcategory` (id), `name`, `cap` (empty: shares the category's cap) |
| Codes | code | `code`, `name`, `subcategory`, `kind` (fixed / per / instructor), `points`, `max_count`, `max_points`, `min`, `max`, `default`, `note_required`, `covers` (e.g. `B2-B10, B12`), `zeroes_category`, `review_flag`, `aliases`, `description`, `example`, `note`, `tags`, `objective` |
| Rules | rule | `category`, `type` (exclusive / limit), `codes`, `max` (limits), `note` |

- The category of a code is its letter. `retired` and `tests` aren't in the workbook: an imported rubric starts without them, so the import test compares everything else.
- **Files:** `storage/tabular.py` is CSV only (14 Dec). The workbook is read and written with openpyxl in a new `storage/rubricbook.py`, as `storage/runlog_xlsx.py` already does. openpyxl is already in the `xlsx`, `gui` and `dev` extras, so no new dependency; the window's Import/Export always has it.
- **CSV** (decided: Codes only, through `tabular.py`): the Codes sheet's columns, for rubrics kept as a single table today; categories are made from the letters with default caps and flagged for review. No rules, subcategory caps or rubric settings come from a CSV; the preview says so.
- **Browser grader JSON:** opened as is.
- The import shows a preview (categories, codes, problems) before it writes anything. Rows that can't be read are listed by sheet and row number, and the import goes ahead without them only when you say so.
- **Export ▾:** Instructor copy (PDF), Workbook.

**Instructor copy.** `painter/rubric/printout.py` (no Qt, no I/O) builds the HTML: categories, caps, subcategories, exclusive groups, shared limits and coverage, every code with its deduction, limits, description, example and note, headed "Instructor copy". `gui/rubric_print.py` prints it to PDF through Qt. The CLI writes the HTML only (decided).

---

## 3. How it's built

### 3.1 Modules

| Module | Layer | What it holds |
|---|---|---|
| `painter/rubric/model.py`, `load.py` | engine (exists) | R1a: the fields in 1.3; `Problem` (3.4); new checks; `rubric_to_data` writes the new fields; `rubric_hash` on the version fields (1.6) |
| `painter/rubric/edit.py` | engine, new, no I/O | Pure operations on the **document** (the `painter.rubric/1` dict): `new_rubric`, `add_category`, `add_subcategory`, `add_code`, `next_code`, `move`, `delete_code`, `restore_code`, `move_to_category`, `renumber` (returns the plan and the new doc; records the mapping in `derived_from.renumbered` for a copy), `duplicate`, `set_field`, `convert`. Each takes a doc and returns `EditResult(doc, messages)`; the input is never changed |
| `painter/rubric/lint.py` | engine, new | The checks beyond the engine (plan) as `Problem`s with a location |
| `painter/rubric/cases.py` | engine, new | `run_cases(rubric, cases) -> list[CaseResult]`: name, state (passed / changed / broken / can't run), expected and actual totals, the categories that moved, the reason |
| `painter/rubric/sheet.py` | engine, R4 | Workbook and CSV rows ↔ document, no I/O |
| `painter/rubric/printout.py` | engine, R4 | Instructor copy as HTML |
| `painter/storage/rubriclib.py` | storage, built (R1b) | `RubricLibrary(folder)`: `rubrics() -> [RubricSummary]` (path, id, title, points, counts, errors, warnings, hash, gaps, mtime), `new`, `duplicate` (with notes), `rename`, `delete` (to `_deleted/`), `save(path, doc)` (pretty, stable order, LF, atomic, reads back); keeps `_notes/` in step on duplicate, id change and renumber |
| `painter/storage/rubricbook.py` | storage, R4 | Workbook files with openpyxl (2.6) |
| `painter/services/grading_rebuild.py` | service (exists) | R1a (built): `record_version` compares a record's rubric by re-hashing its snapshot (1.6) |
| `painter/services/rubric_usage.py` | service, new | `usage(settings, grades_roots, rubric_file, rubric_id) -> Usage`: choices (by path), sessions and records (by id); same-id files; whether a choice change releases a pin (1.5) |
| `painter/services/rubric_authoring.py` | service, new | Requests and results: `open_rubric` (checks, converts, usage), `save_rubric` (writes, re-runs cases, returns which moved), `duplicate_rubric`, `rename_rubric` (updates `rubric_choices` and `last_grading`), `delete_rubric`, `close_gaps` (the first-pin offer, 2.4) |
| `painter/services/rubric_tryit.py` | service, built (R1b, for `rubric try`) | `scratch_session(rubric) -> Session`: an in-memory session with one pretend student and no files, so `grading_actions.Editor` is used unchanged |
| `painter/gui/views/rubrics_library.py` | GUI | Library and New dialog |
| `painter/gui/views/rubric_editor.py` | GUI | The screen: top bar, splitter, save and undo, problems strip |
| `painter/gui/rubric_outline.py` | GUI | The category cards, drag and keyboard moves, marks (5.6) |
| `painter/gui/rubric_forms.py` | GUI | Forms for rubric, category, subcategory, code from field specs, reusing `quiz_fields` widgets (`TextField`, `NumberField`, `BoolField`, `EnumField`, `ProblemLabel`) |
| `painter/gui/rubric_rules.py` | GUI | Chip editors for exclusive groups, limits, covers |
| `painter/gui/rubric_tryit.py` | GUI | The Try-it pane from `grade_widgets` |
| `painter/gui/rubric_print.py` | GUI, R4 | Instructor copy HTML → PDF |
| `painter/cli/rubrics.py` | CLI | Kept thin (decided): `rubric new`, `show`, `try` (R1b); `export` (R4: workbook, or the instructor copy as HTML). `rubric check` exists. No `--json`, no `apply` |

The score pane in `views/grade_session.py` is moved into its own widget as the first commit of R3, with the Grade screen tests passing, before Try it uses it. A move, not a rewrite.

### 3.2 Data flow

```
 file ──read──▶ doc (dict) ──edit.op()──▶ doc' ──History.record──▶ undo stack
                                 │
                                 └──load_rubric(doc')──▶ RubricCheck ─┬─▶ outline badges, form problems
                                                       + lint()      ├─▶ Try it (scratch session)
                                                                     └─▶ run_cases ─▶ case marks
 Save: rubriclib.save(path, doc') ─▶ read back ─▶ run_cases ─▶ "cases changed" banner
```

- The editor holds the **document**, as the quiz editor does; the `Rubric` model is rebuilt from it after each edit (debounced) for checks and Try it.
- One source of truth: the form writes to the doc, never to the model.

### 3.3 Two rules that keep the document safe

1. **No bad values in the document.** `load_rubric` drops a value it can't read (points `"abc"` → `None`), and saving writes what was loaded. So a typo could silently vanish on save. Number fields accept only numbers with at most two decimals, and an empty number field is stored as "absent", never as text.
2. **Round trip is exact.** For any document the editor writes, `rubric_to_data(load_rubric(doc).rubric) == doc`. Tested on every golden rubric after conversion, and on random documents built from random sequences of `edit.py` operations with **Hypothesis** (decided; added to the `dev` extra, a fixed profile in CI so runs repeat). This is what makes "edit, save, reopen" safe, and the hash a fair version.

### 3.4 Problems with a place (built)

```python
class Problem(str):          # model.py
    level: str               # "error" | "warning"
    where: tuple             # ("rubric", field?) · ("category", cid, field?) · ("sub", cid, sid, field?)
                             # ("code", code, field?) · ("rule", cid, "exclusive"|"limit", i) · ("case", i, field?)
```

A `Problem` **is** its message (a `str` subclass), so it compares equal to the plain text the parity tests, the CLI and every caller use; nothing outside the engine had to change. `RubricCheck.errors` and `.warnings` stay lists (now of `Problem`s), and `RubricCheck.problems` gives both in order with their levels. `lint.py` returns the same type.

### 3.5 Rules this follows

The project's rules as everywhere: only `gui/` imports Qt; only `cli/` prints; no function over 80 lines; `painter/rubric/` does no I/O; request/result dataclasses for services. Rubric authoring writes only the rubric folder (rubrics, `_deleted/`, `_notes/`) and Settings (`rubric_choices`, `last_grading` on rename); it reads sessions and records only to find usage. The one change outside it is the rebuild comparison in `grading_rebuild.py` (1.6).

---

## 4. Phases, refined

| Phase | Build | Tests that say it's done |
|---|---|---|
| **R1a. Engine** (built 14 Dec) | Model fields (1.3); `Problem` (3.4); version hash (1.6); `edit.py`; `lint.py`; `cases.py`; rebuild by re-hashed record copies (1.6) | The R1a acceptance tests below; plus: each `edit.py` operation; next code skips retired codes and aliases; restore takes an id off `retired`; Renumber moves every reference and fills `derived_from.renumbered` in a copy; Move to category retires the old id; lint cases, one per warning; `run_cases` flags a moved total and a broken case |
| **R1b. Folder, services, CLI** (built 14 Dec) | `rubriclib.py`; `rubric_usage.py`; `rubric_authoring.py`; CLI; manual "Rubric files" updated | Library lists, duplicates (with `derived_from`, `copied_on` and notes), renames (choices and last grading follow) and deletes to `_deleted/`; usage finds choices by path and sessions and records by id; a pin is released when the choice moves and nothing else uses the rubric; same-id warning; Renumber rewrites the notes file |
| **R2. Editor** (built 14 Dec) | Sidebar task and home button; library and New dialog; editor with outline (drag and keys), forms, rules chips, problems strip, undo, save, in-use banner; "Edit" from Grade setup and the Grade screen; the close-gaps offer on Start | GUI tests: build a rubric with subcategories, a shared-cap subcategory, an exclusive group, a shared limit and covers without typing JSON; Grade setup accepts it; reorder by keyboard; delete with undo; Move to category refused when in use; the close-gaps offer appears only for an unused rubric with gaps; fits at 1366 and 1100 |
| **R3. Try it and cases** | Score pane moved (first); `scratch_session`; Try-it pane; save, accept and delete cases; re-run on save | Changing a cap flags the case whose total moves; a deleted code marks its case broken; the comment in Try it equals the Grade screen's for the same codes |
| **R4. Import and export** | `sheet.py`; `rubricbook.py`; template; import preview; `printout.py` and `rubric_print.py`; workbook export; CSV (Codes only) import | A rubric kept in Excel today is imported, graded with and printed; export then import gives the same rubric (apart from `retired` and `tests`) |

### 4.1 R1a acceptance tests (decided: based on USMA Dashboard, with additions)

USMA Dashboard is the base because it is a real rubric that was graded with and has recorded page results. What it uses and lacks (feature count on the goldens, 14 Dec):

| Feature | Dashboard | Covered instead by |
|---|---|---|
| Subcategories (8), a shared-cap subcategory, exclusive pairs (10), aliases (10), rubric notes, per with max count and max points, an instructor code, grader notes | yes | — |
| Shared limits, `covers` with ranges, zeroes-category, review flags | no | Digital Footprint (Painter copy) |
| Off-the-top category, 0.01 increment, all-instructor codes | no | Create an Application |
| Codes straight in a category beside subcategories, several shared-cap subcategories | no | Strategic Proposal |
| An exclusive group of three or more | no | Digital Footprint |
| New R1a fields (`tests`, `derived_from`, category `tags`/`objective`, `retired`) | no | the feature fixture (4) |

The tests:
1. **Dashboard rebuilt from blank.** A sequence of `edit.py` operations, kept as data in `tests/golden/rubrics/authoring/si105-usma-dashboard.ops.json` and applied by the test, gives a document equal to the converted golden (`rubric_to_data`), with the same version under the new hash.
2. **Same grading as recorded.** The rebuilt Dashboard scores and comments all 60 recorded page cases (`tests/golden/rubrics/page/si105-usma-dashboard.cases.json`) word for word. Equal documents should already guarantee this; the test proves it end to end.
3. **Aliases keep old comments readable.** A code from a recorded Dashboard comment is moved to another category; `parse_comment` still reads the old comment to the same selections.
4. **One feature fixture, built by operations.** A small rubric, `tests/golden/rubrics/authoring/every-feature.painter.json`, built from `every-feature.ops.json`, with what Dashboard lacks: a shared limit, `covers` with a range, zeroes-category, a review flag, an off-the-top category, a three-way exclusive group, codes straight in a category beside a subcategory, instructor min/max/default, an example, and every R1a field (two test cases, one broken; `derived_from` with `copied_on` and `renumbered`; category tags and objective; a retired code; an alias from Move to category). Compared **byte for byte** with the checked-in file, which locks the new key order and the leaving-out of defaults.
5. **Ops files for the others, as a smoke test.** The same data-driven rebuild for the other four goldens (generated once from them by a helper, then checked in), so every real rubric shape is reachable through `edit.py`. Equality only; their page cases already run in the parity tests.
6. **The version.** For every golden: unchanged by title, notes, `desc`, `example`, `note`, tags, objective, tests and `extra`; changed by a cap, a code name, a subcategory name, an alias and a deduction.
7. **Round trip, random.** Hypothesis builds documents from random operation sequences; each loads, writes and loads to the same document, the next code never reuses a retired id, and a retired id is never a live code.

---

## 5. Decisions

### 5.1 Decided (14 Dec 2026)

The eight items this draft asked to confirm, with the review's changes:
1. **Sidebar:** "Rubrics" between Make grade files and Grade with a rubric.
2. **Rubric id:** suggested as `COURSE#-AYyy-s-title` (course number, academic year, semester; see 5.6); editable while unused, locked once in use (chosen for an assignment, or used by a session or record). Kept to letters, digits, `.`, `_`, `-`.
3. **`retired` on categories:** every deleted code is retired; restoring it takes its id off the list.
4. **Move to category:** new id, old id kept in `aliases` and retired in the source category; refused when in use.
5. **Duplicate:** keeps test cases and `retired`, drops `aliases`, copies saved notes, bumps the term in the suggested id.
6. **Browser-grader files** are saved as a new `.painter.json` beside the original, never over it; the editor offers to repoint choices and retire the original.
7. **`Problem` with a location in the engine**, message text unchanged.
8. **Try it updates live** (debounce measured on the largest rubric); saved cases checked on save and shown live in the pane.

Also decided on 14 Dec:
- The version covers only scoring and comment fields (1.6), moved over by re-hashing stored copies.
- In use includes `rubric_choices`; a pin held only by choices is released when the choice moves to another rubric and no session or record uses the replaced one (1.5).
- Same id with different hashes is an overridable warning.
- `Alt+↑/↓` moves the selection and `Alt+Shift+↑/↓` the item.
- The workbook has a Rules sheet (2.6), written with openpyxl (already a dependency); CSV import takes the Codes sheet only.
- The instructor copy is HTML printed to PDF; the CLI writes HTML only.
- `derived_from.copied_on` is kept; gaps in code numbers are offered to be closed at the first pin, with the mapping kept for copies (2.4).
- Property tests use Hypothesis.
- The CLI stays thin: `check`, `new`, `show`, `try`, `export`; no `--json`, no `apply`.
- The R1a acceptance tests are based on USMA Dashboard, with the additions in 4.1.
- The lifecycle has two axes; R1 is split; the score pane moves first in R3; usage is scanned once per library open.

### 5.2 Checked in the code (14 Dec, `master` at `392b036`)

- **C1. `rubric_choices` stores a file path** (`grade_setup.py`: `choices[assignment] = str(self.rubric_file)`), written when you press Start; `last_grading` stores the path too. Grade setup silently skips a choice whose file is gone. → Rename updates choices and last grading; usage matches choices by path (1.5, 2.2).
- **C2. What scoring and comments read:** listed in 1.6. Not read: title, notes, desc, example, note, tags, objective, limit notes, `extra`. Hashes are compared in `open_session`, `grading_rebuild._from_record` and the snapshot file names; sessions already re-hash their stored copy. A harness on all seven goldens confirmed that today a test case, a category tag, a description or the title each change the hash, and that every golden round-trips exactly.
- **C3. `tabular.py` is CSV only.** openpyxl is already an optional dependency (`xlsx`, `gui`, `dev` extras; used by `runlog_xlsx.py`). → `storage/rubricbook.py` (2.6). Hypothesis is added to the `dev` extra.
- **C4. `notebank.notes_path` cleans the id** (anything outside `A-Za-z0-9._-` becomes `-`, leading and trailing `-`/`.` stripped), and `session_path` uses `slug(id, 60)`. Ids can't escape the folder, but two ids can share a file. → the id check is a warning, and the editor only types safe ids (1.2).

### 5.3 Found while building R1a (14 Dec 2026)

Built as designed, with these differences:
- **`Problem` is a `str` subclass** (3.4), not a dataclass beside the strings: no caller changes, and the parity tests compare the same text.
- **`edit.py` also has** `save_case` (saves or replaces a case, expecting what it scores now; replacing is how new totals are accepted), `delete_case`, `next_letter`, `EditError`, and `EditResult.made` (the id of what was added) and `.plan` (Renumber's mapping). Every operation returns the document in saved form (the order a file is written in). `version_data()` in `load.py` is public, so the version's contents can be read.
- **Renumber drops deleted codes from `derived_from.renumbered`** when it chains a second renumbering onto a first (found by a test).
- **A saved case's category figures** are a capped category's score and an off-the-top category's deduction (`cases.category_scores`).
- **The rebuild fix moved from R1b into R1a** (`grading_rebuild.record_version`): changing the version rule without it would have stopped existing records from being used for rebuilding until R1b.
- **USMA Dashboard's golden has a stray `"misc": true` on code G8** (left by the page; meaningless on a code). Painter keeps it as an unknown key; the editor never writes unknown keys, so the rebuild test drops that one key, after checking it is the only one.
- **Fixtures** in `tests/golden/rubrics/authoring/`: `make_ops.py`, one `.ops.json` per golden (six), and `every-feature.ops.json` with `every-feature.painter.json`. Tests: `tests/test_rubric_rebuild.py` (acceptance, 4.1), `tests/test_rubric_authoring.py` (units), one more in `tests/test_grading_session.py` (an old record still rebuilds).
- **Lint on the goldens** finds real duplicate code names (e.g. Dashboard D5 = C4, F6 = E7; Create an Application B5, C6, D6 = A8). Content, for the instructor to look at; not errors.

### 5.4 Found while building R1b (14 Dec 2026)

Built as designed, with these differences:
- **`RubricLibrary.rubrics()`**, not `list()` (a method called `list` hides the built-in inside the class). `RubricSummary` also says whether the file is in Painter's format and whether its codes have gaps. `next_term_id` (AY27-1 → AY27-2 → AY28-1) gives Duplicate's suggested id; `move_notes` and `renumber_notes` keep `_notes/` in step.
- **`services/rubric_tryit.py` was built now** (planned for R3) so `painter rubric try` uses the Grade screen's own rules (`grading_actions.Editor`) and comment (`grading_session.comment_for`) on a scratch session. An instructor code takes its points as `CODE=POINTS` or `CODE=POINTS:note`.
- **`rubric_usage`** reads every session and record once (`scan_usage` → `UsageIndex`); `UsageIndex.of(file, id)` gives a rubric's `Usage` (choices by path, compared as Windows compares paths; sessions and records by id), `pinned_after_choice_moves` answers the pin-release question, `repoint_choices` moves choices and the last grading to a renamed or converted file, `grades_roots` lists where to look.
- **`rubric_authoring`** has `new_document` (the three starting shapes: `codes`, `instructor`, `empty`), `suggest_id`, `open_rubric` (checks, lint, saved cases, usage, other files with the same id), `save_rubric` (refuses a file changed since it was opened; refuses an id change or a renumbering once in use; moves or renumbers saved notes; returns the cases whose totals moved), `adopt_converted` (repoint choices to the converted file, original to `_deleted/`), `duplicate_rubric`, `rename_rubric`, `delete_rubric` and `close_gaps`. A browser grader file is saved as `<name>.painter.json` beside it.
- **`deduction_text`** in `model.py` says what a deduction does in a few words, for `rubric show` now and the editor's summary line in R2. It uses a plain hyphen, so it prints in any Windows console.
- **CLI:** `rubric new TITLE --folder DIR [--id] [--points] [--start codes|instructor|empty]`, `rubric show FILE` (exit 1 if it can't be graded with), `rubric try FILE CODE...` (exit 1 if a code isn't one or the codes can't go together; `--` before codes when the first starts with `-`). Manual and README updated.
- **Tests:** `tests/test_rubric_library.py` (22).

### 5.5 Found while building R2 (14 Dec 2026)

Built as designed, with these differences:
- **New rubric is a card on the Rubrics screen** (title, id suggested from the course, term and title until you type one, total, how it starts), as the Quiz drafts screen has it, not a dialog. "A copy of…" is the row's **Duplicate…** (title, then id, suggested with the term moved on); "A workbook…" comes with R4. Import and Export buttons come with R4.
- **The editor has two panes in R2**, the outline and the form; Try it is R3's third pane. Outline at least 260 pixels, form at least 420; on a narrow form the labels go above their fields (`QFormLayout.WrapLongRows`) and "When chosen" stacks its two ticks. Tested at 1100 and 1366 pixels wide.
- **The outline** (`gui/rubric_outline.py`) never moves items itself: a drop or Alt+Shift+↑/↓ becomes `edit.move`, so the document stays the one source; a code dropped on another category is refused with a pointer to Move to category….
- **Covers** is typed (`B2-B10, B12`) with a line showing the codes it means, rather than chips; exclusive groups and shared limits are chips (`gui/rubric_rules.py`).
- **Closing gaps in the editor saves at once** (preview, confirm, `close_gaps`), because the saved-notes renumbering can't follow an Undo.
- **Deleting:** a subcategory keeps its codes (straight in the category); a category must have no codes and is locked while the rubric is in use (`edit.delete_subcategory`, `edit.delete_category`, added).
- **In use** also locks deleting categories, beside the id, closing gaps and Move to category; the banner offers **Duplicate instead**.
- **Saved notes** are listed read-only under an instructor code's form; managing them stays on the Grade screen (★ › Manage…).
- **Problems** are a list under the panes; clicking one selects its item. Under each field, the problems whose location names that field.
- **The Grade screen's Edit rubric…** saves the session, opens the editor, and on the way back goes through Grade setup, which starts the session again; the existing "The rubric file has changed" prompt then offers the new version. Grade setup has **Edit** beside the rubric list, and before Start it says when another file has the same id (Use it anyway / Cancel) and, for a rubric no grading has used yet with gaps in its codes, offers to close them.
- **Tests:** `tests/gui/test_rubric_editor.py` (20); `test_home_has_a_button_for_every_task` lists the new Rubrics button.

Anything else found during the build is added here with its date.

### 5.6 Revised after the first look at R2 (15 Dec 2026)

Changed at the instructor's request; the rest of R2 stands.
- **Suggested id:** only the course number, academic year and semester before the title: `course_prefix(code, name, term)` takes the course number (`AI105`, `SI 105` → `SI105`) from the course code or name, and the year and semester from the term, code or name (`2027-1`, `AY27-1`, `AY 27-1` → `AY27-1`); `suggest_id(prefix, title)` adds the title in lower case, cut at a word so the whole id is at most 60. `AI105-COMPUTING-FUNDAMENTALS-2027-1-MERG` gives `AI105-AY27-1-…`. A part that can't be found is left out.
- **The form is at most a third of the row** and the outline takes the rest, since the settings rarely change once authoring starts. The splitter keeps the form at `min(dragged width, a third)` as the window resizes (form at least 320, outline at least 420). Every form puts its labels above the fields (`QFormLayout.WrapAllRows`), and drop-downs shrink (`narrow_combo`) so a long subcategory name doesn't widen the form. **R3 must place Try it with this in mind** (2.3's three-pane widths no longer hold): a tab beside the form, or a pane that takes from the outline, not from the form.
- **The outline is cards, not a tree.** Rubric settings, then one rounded card per category (dashed border for off the top) holding its header row (letter badge on sage, name, cap), then each subcategory and its codes, a line between subcategories and a fainter inset line between codes. Codes sit indented under their subcategory; codes straight in a category come last under "In the category". The chosen row is marigold with the brush corners. Rows are `Row` frames in a scroll area; drags carry the item's location and the same `_drop` rules decide the move. Category rows show the cap, plus "· subs N" only when the subcategory caps don't add up to it.
- **Outline buttons** are icon-and-word buttons like the side bar's, in two labelled rows: ADD (Category, Subcategory, Code) and CHOSEN ITEM (Duplicate, Move to…, Delete). Icons `outline-*.svg`.
- **Problems are colour-coded**: raspberry for what stops grading (✕), marigold for what is worth a look (▲), sage for the all-clear lines ("Ready to grade with: nothing stops grading", "Nothing else to look at"), each with a tint and a stripe down its left edge.
