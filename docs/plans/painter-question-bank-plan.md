# Painter question bank: plan

Status (15 Dec 2026): **plan, not built.** Refines section 6 of
`painter-phase9-quiz-workbench-plan.md` (phase 14) with what the instructor asked
for on 15 Dec: questions stored locally **by type**, and **custom tags** that can
be searched and filtered. Decisions still to make are in section 9.

Built on what exists on `quiz-editor-polish` (`8181e6b` and the duplicate-quiz
commit after it): the item format (`quiz/items.py`), the twelve types
(`quiz/types`), the checks (`quiz/validate.check_item`), the card form
(`gui/quiz_card.CardForm`), images in `media/` (`storage/quizlib.add_media`), and
the library folder.

---

## 1. What it is

A local store of questions, kept apart from any quiz, that a question can be
saved into from a draft and inserted from into any draft. Nothing in it is ever
sent to Canvas or linked to Canvas's own item banks (decided 24 Nov).

- **Save to bank:** a card in the quiz editor, or several at once from a draft,
  with tags chosen as it is saved.
- **Insert from bank:** in the quiz editor, pick questions by search, type and
  tag, and insert them as new cards at a chosen position.
- **Browse and tidy:** a Question bank screen to search, filter, preview, edit,
  tag, retag and delete.

A question in the bank and a card made from it are **copies**: editing one never
changes the other. The card records where it came from (`from_bank`, already in
the item format).

## 2. Where and how it is stored

Inside the quiz library folder, so it moves, syncs and backs up with the drafts.
The library's draft list already skips folders starting with `_`.

```
<library>/_bank/
  bank.json                    {"schema": "painter.bank/1", "created": …}
  choice/                      one folder per question type (the type's slug)
    7f3c9a1e….json             one file per question
  essay/
  numeric/
  rich-fill-blank/
  …                            (only the types that have questions)
  media/                       images the questions use, named by content
    3b1f0c9d2e7a.png
  _deleted/<type>/…            deleted questions, kept until removed by hand
```

**By type, on disk.** A question's folder is its type's slug (the twelve in
`quiz.types.PICKER`). Browsing the folder shows them grouped. The type filter
reads the folder names, and a type's count is its number of files. Painter's
editor can't change a question's type, so a file never has to move between
folders.

**One file per question.** OneDrive and git then see small, separate changes,
and two computers editing different questions never collide. The file name is
the question's id, which never changes.

**A question file:**

```json
{
  "schema": "painter.bank-question/1",
  "id": "7f3c9a1e-…",
  "item": { …the quiz item exactly as a draft holds it: type, title, stem_html,
            points, feedback, calculator, body, canvas_extra… },
  "tags": ["AI105", "Unit 3", "excel", "difficulty: hard"],
  "notes": "Used on the AY27-1 TEE; 62% got it right.",
  "source": {"draft": "TEE - Part B", "card": "Q2", "saved": "2026-12-15T19:40:00Z"},
  "created": "2026-12-15T19:40:00Z",
  "updated": "2026-12-15T19:40:00Z",
  "hash": "sha256 of the item's content (section 6)"
}
```

- The `item` is the quiz item **unchanged**, so saving and inserting are copies
  with no conversion. The card's own `id`, `category` and `from_bank` are left
  out (they belong to a draft); `points` is kept as a suggestion.
- **Images:** an image a question uses (`<img src="media/…">`, a hot spot image)
  is copied into `_bank/media/` under a name made from its content
  (`3b1f0c9d2e7a.png`), so the same picture is stored once however many
  questions use it. The question's HTML refers to it as `media/3b1f0c9d2e7a.png`,
  the same form a draft uses. Inserting a question copies its images into the
  draft's `media/` with `add_media` and rewrites the `src` if the draft needed
  another name.
- Writes are atomic (`atomic_write`), as for drafts.

## 3. Tags

**Free text, made up by the instructor.** A question has any number of tags, and
there is no list to set up first. Typing a tag suggests the ones already in the
bank, which keeps spelling consistent.

- **Matching ignores case and extra spaces**: "Excel", "excel" and " excel " are
  one tag. A tag is shown as it was first typed.
- **Optional groups with a colon:** `difficulty: hard`, `course: AI105`,
  `topic: pivot tables`. A tag with a colon is filed under its group in the
  filter pane, so one click can filter by "difficulty" or show its values. Tags
  without a colon are listed on their own. Nothing else about tags depends on
  this; it is only how the filter pane arranges them.
- **Tag management** on the bank screen:
  - rename a tag across the bank (merging if the new name exists);
  - delete a tag from every question;
  - add or remove tags on many questions at once (the ticked ones, or everything
    a search shows).
- Tags are stored on each question only. The tag list is worked out from the
  questions, so it can never disagree with them.

## 4. Search and filter

One search box and a filter pane, combined with AND, updating as you type:

| Filter | How |
|---|---|
| **Text** | Words anywhere in the title, question text, choices, answers, feedback, notes and tags, with HTML stripped (`strip_html`, which now keeps words whole across coloured spans). All words must appear, in any order; `"quoted phrase"` matches exactly. |
| **Type** | Tick one or more of the twelve types; each shows its count. |
| **Tags** | Click tags to require them. **All of** (default) or **any of** these tags. A tag can also be excluded ("not: retired"). Counts update with the other filters. |
| **Untagged** | Only questions with no tags, to find ones still to sort. |
| **Points** | From–to. |
| **Problems** | Only questions with something to fix (`check_item`), or only clean ones. |
| **Images** | Only questions with images, or only without. |
| **Source** | The draft a question was saved from. |
| **Added / changed** | Since a date. |

- **Sort by:** recently changed (default), title, type, points.
- **Speed:** the bank is read once when the screen opens, as an in-memory index,
  and kept up to date as the screen changes it. Measure loading a few thousand
  question files on OneDrive in B1; if it is slow, add a cache
  (`_bank/.index.json`, keyed by each file's modification time).
- **Search code has no Qt:** `quiz/bank_search.py` takes the index and a
  `BankQuery` and returns the matches and the facet counts, so the CLI and the
  tests use the same rules.

## 5. Screens

**Question bank screen** (sidebar, under Quiz drafts; works offline):

```
┌ Question bank ─────────────────────────────── 214 questions ── [Import…] ┐
│ [ search: pivot                                 ]   Sort: recently changed │
├────────────────────┬───────────────────────────────┬─────────────────────┤
│ TYPE               │ ☐ Q · Multiple choice · 2 pt  │ PREVIEW             │
│ ☑ Multiple choice 41│   Which formula counts…       │ (as students see    │
│ ☐ Essay          18│   AI105 · excel · Unit 3      │  it; "Show the      │
│ ☐ Numeric        12│ ☐ Q · Fill in the blank · 3 pt│  answers")          │
│ …                  │   Restrict the Company column │                     │
│ TAGS   (all of ▾)  │   excel · difficulty: hard    │ Tags [AI105] [excel]│
│ AI105          120 │ …                             │      [+ tag]        │
│ excel           33 │                               │ Notes …             │
│ difficulty ▸       │                               │ From TEE - Part B Q2│
│   easy 40 hard 12  │                               │ [Edit] [Duplicate]  │
│ ☐ untagged      9  │ [Tag ticked…] [Delete ticked] │ [Delete]            │
└────────────────────┴───────────────────────────────┴─────────────────────┘
```

- **Edit** opens the question in the same `CardForm` the quiz editor uses, with
  live checks and undo, and a Tags and Notes section added. Saving writes the
  question file and updates `updated` and `hash`.
- **Import…** saves questions from a draft, or from a `painter quiz export` file,
  into the bank (section 7).

**In the quiz editor:**
- **Save to bank…** on a card: shows the tags already suggested (the draft's
  title and the card's category, as suggestions only) and lets you add more. If
  the bank already has the same question, it says so and offers *Update it*,
  *Save as a new question* or *Cancel*.
- **＋ From bank…** beside ＋ Question: a picker with the same search and filters,
  multiple selection, and "insert as question N" (after the selected card by
  default). Each inserted card is a copy with a new id, `from_bank` filled in
  (`{"id", "hash", "inserted"}`), and its images copied in.
- A card that came from the bank shows a small "from the bank" note. If the
  bank's question has changed since it was inserted (its hash differs), the note
  says so and offers *Show the differences*. Nothing is ever updated on its own.

## 6. Duplicates and versions

- **Content hash:** SHA-256 of the item with ids, `points`, `title` and
  `canvas_extra` left out, after the same normalizing push uses (`quiz/sync.canon`:
  whitespace and character references), with images by content. Two questions
  with the same hash are the same question.
- Saving a question the bank already has offers *Update it* or *Save as a new
  question*, never a silent second copy. Import shows "already in the bank" and
  leaves it unticked.
- No version history in the bank beyond `updated`; the library folder's git or
  OneDrive history is the backup. (Section 9, question 4.)

## 7. Getting questions in

1. **From a draft:** pick a draft, see its cards with previews, tick some, add
   tags for all of them, then Import. Same as *Save to bank…* for many cards.
2. **From a quiz export** (`*_new-quiz.json`), so past terms' quizzes come in
   offline. `draft_from_export` already reads these.
3. **From Canvas (later):** a one-time read of a course's quiz with the existing
   `new_quiz_items`. The source is recorded and no link is kept.

Read-only cards (stimuli, bank entries, types Painter can't edit) are skipped,
with a note saying how many.

## 8. How it is built

| Module | Layer | Holds |
|---|---|---|
| `painter/quiz/bank.py` | domain, no I/O | the question file format, `question_from_item`, `item_from_question` (new ids, `from_bank`), `content_hash`, tag normalizing (`tag_key`, groups) |
| `painter/quiz/bank_search.py` | domain, no I/O | `BankIndex`, `BankQuery`, `search(index, query) -> (matches, facets)` |
| `painter/storage/banklib.py` | storage | `QuestionBank(library)`: `questions()`, `get`, `save`, `delete` (to `_deleted/`), `add_image` (content-named), `copy_images_into(draft, question)`; atomic writes |
| `painter/services/question_bank.py` | service | request/result dataclasses: `save_cards`, `insert_questions`, `import_from_draft`, `import_from_export`, `retag`, `rename_tag`, `delete_questions` |
| `painter/gui/views/question_bank.py` | GUI | the bank screen |
| `painter/gui/bank_picker.py` | GUI | the "＋ From bank…" picker and the Save to bank dialog |
| `painter/gui/tag_field.py` | GUI | the tag chips input with suggestions |
| `painter/cli/bank.py` | CLI | `painter bank list [--type] [--tag] [--search]`, `bank import DRAFT|EXPORT [--tag]`, `bank show ID` |

The project rules apply as usual: only `gui/` imports Qt, only `cli/` prints, no
function over 80 lines, and services use request/result dataclasses.

## 9. Decisions to make

1. **One bank or several?** This plan has **one bank per library**, with tags
   (e.g. `course: AI105`, `unit: 3`) doing what separate banks would. Section 6
   of the workbench plan had several named banks (`_banks/ai105-unit3/`).
   Several banks would add a bank picker everywhere and "move between banks";
   tags filter across everything. *Recommended: one bank.*
2. **Points in the bank:** keep a question's points as a suggestion that is used
   on insert (*recommended*), or always insert at the draft's default?
3. **Tag groups with a colon:** worth having (*recommended*), or plain tags only?
4. **History:** is `updated` plus OneDrive or git history enough, or should the
   bank keep earlier versions of a question (`_history/`)?
5. **Canvas import** (7.3): in the first release, or later?
6. **Sidebar:** its own task, "Question bank" (*recommended*), or a tab on the
   Quiz drafts screen?

## 10. Phases

| Phase | Work | Done when |
|---|---|---|
| **B1. Store and search** | `quiz/bank.py`, `quiz/bank_search.py`, `storage/banklib.py`, images by content, hash, tags | Unit tests: save, load and delete by type folder; images shared by content; the hash ignores ids, title and points; every filter in section 4 alone and combined, facet counts, tag matching ignoring case and spaces, groups |
| **B2. Bank screen** | Browse, search, filter, preview, edit with `CardForm`, tag chips, bulk tag, rename and delete tags, delete | GUI tests: filter by type and tags (all/any/not), rename a tag across the bank, edit a question and see the list update; fits at 1366 and 1100 px |
| **B3. Into and out of drafts** | Save to bank… (one card, a whole draft), ＋ From bank… (position, several at once), `from_bank`, the changed-since note | A card saved to the bank, edited there, and inserted into a new draft as Q3 pushes cleanly; images come across |
| **B4. Import and CLI** | From a draft, from an export file, duplicates shown, `painter bank …`, manual | Last term's export imports with tags; questions already in the bank are unticked |
| **Later** | Canvas import, history if wanted, import from Markdown | |

Tests follow the existing style: domain and storage tests without Qt, GUI tests
with pytest-qt and the `window` fixture, the CLI covered by the manual test.
