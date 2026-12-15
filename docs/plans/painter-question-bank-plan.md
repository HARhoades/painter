# Painter question bank: plan

Status (15 Dec 2026): **plan, decisions made, not built.** Refines section 6 of
`painter-phase9-quiz-workbench-plan.md` (phase 14) with what the instructor asked
for on 15 Dec: questions stored locally **by type**, and **custom tags** that can
be searched and filtered. The six decisions were answered the same day
(section 9): one bank; points shown against the source quiz's total; tag
groups; no old versions; import (drafts, export files and Canvas) in the first
release; its own sidebar task.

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
  "points_history": [
    {"quiz": "SI105 TEE - Part B", "card": "Q2", "points": 10, "quiz_total": 50,
     "from": "draft", "saved": "2026-12-15T19:40:00Z"},
    {"quiz": "SI105 TEE - Part B (AY27-2)", "card": "Q4", "points": 8, "quiz_total": 40,
     "from": "canvas: westpoint.instructure.com/12290", "saved": "2027-05-02T14:10:00Z"}
  ],
  "created": "2026-12-15T19:40:00Z",
  "updated": "2026-12-15T19:40:00Z",
  "hash": "sha256 of the item's content (section 6)"
}
```

- The `item` is the quiz item **unchanged**, so saving and inserting are copies
  with no conversion. The card's own `id`, `category` and `from_bank` are left
  out (they belong to a draft); `points` is kept and used when the question is
  inserted.
- **Points history (decision 2):** each time the question is saved or imported
  from a quiz, one line is added: the quiz, the card, the question's points
  and **the quiz's total points then**. The bank shows it as "10 / 50 pt in
  SI105 TEE - Part B" (newest first, the rest on hover), so a question's weight
  is seen against the quiz it came from. Saving the same question again from
  the same quiz updates that line instead of adding one. This is the only
  history kept: the question itself has one version (decision 4).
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
| **Source** | A quiz in its points history (saved or imported from it). |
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

**Question bank screen** (its own sidebar task, below Quizzes; works offline except for importing from Canvas):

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
│ difficulty ▸       │                               │ 10/50 pt, TEE Part B│
│   easy 40 hard 12  │                               │ [Edit] [Duplicate]  │
│ ☐ untagged      9  │ [Tag ticked…] [Delete ticked] │ [Delete]            │
└────────────────────┴───────────────────────────────┴─────────────────────┘
```

- **Edit** opens the question in the same `CardForm` the quiz editor uses, with
  live checks and undo, and a Tags and Notes section added. Saving **replaces**
  the question file (no earlier versions are kept, decision 4) and updates
  `updated` and `hash`.
- Each row and the preview show the points history ("10 / 50 pt in SI105 TEE -
  Part B").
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
- **One version only (decision 4):** editing a question in the bank replaces it;
  no earlier versions are kept. The library folder's OneDrive or git history is
  the only backup.

## 7. Getting questions in (first release, decision 5)

One **Import questions** window, opened from the bank screen (**Import…**) and
from a draft (**Save to bank…**), with the same four ways to choose:

| Way | How |
|---|---|
| **Bulk** | Tick whole quizzes in the source list; every question in them is chosen. Several quizzes at once. |
| **A whole category** | The questions are listed under their quiz's categories (as in the quiz editor's grouped list); a tick on a category heading chooses all its questions. |
| **Picked questions** | Tick any questions, across categories and quizzes. Shift-click ticks a run. |
| **One question** | **Save to bank…** on a card in the quiz editor, or tick just one. |

Then, before anything is written: tags to add to all of them (the quiz's title
and each question's category are suggested and can be removed), and a summary:
"23 to import · 4 already in the bank (left out) · 2 kept as is in the quiz,
which the bank can't take". **Import** writes them and adds each one's points
history line (section 2).

**Sources:**
1. **Drafts** in the library (one or many).
2. **Quiz export files** (`*_new-quiz.json` from `painter quiz export`), read
   with `draft_from_export`, so past terms' quizzes come in offline.
3. **Canvas:** choose a course (the courses list the window already has), then
   its New Quizzes; each is read once with `new_quiz` and `new_quiz_items` and
   converted with `item_from_canvas`. No link is kept; the points history
   records the course. Needs a Canvas connection; the other two don't.

Read-only cards (stimuli, Canvas bank entries, types Painter can't edit) are
listed greyed out with the reason and can't be ticked. Questions already in
the bank (same hash, section 6) are shown as "already in the bank", unticked;
ticking one adds a points history line to the bank's copy instead of a second
copy. Images come with their questions; an image a Canvas question links to is
downloaded into `_bank/media/` so the bank works offline.

## 8. How it is built

| Module | Layer | Holds |
|---|---|---|
| `painter/quiz/bank.py` | domain, no I/O | the question file format, `question_from_item`, `item_from_question` (new ids, `from_bank`), `content_hash`, tag normalizing (`tag_key`, groups) |
| `painter/quiz/bank_search.py` | domain, no I/O | `BankIndex`, `BankQuery`, `search(index, query) -> (matches, facets)` |
| `painter/storage/banklib.py` | storage | `QuestionBank(library)`: `questions()`, `get`, `save`, `delete` (to `_deleted/`), `add_image` (content-named), `copy_images_into(draft, question)`; atomic writes |
| `painter/services/question_bank.py` | service | request/result dataclasses: `plan_import` (sources → candidates with state: new / already in the bank / can't be taken) and `run_import`, `insert_questions`, `retag`, `rename_tag`, `delete_questions` |
| `painter/services/bank_sources.py` | service | candidates from drafts, export files and a Canvas course's quizzes (read only), each with its quiz's total points |
| `painter/gui/views/question_bank.py` | GUI | the bank screen |
| `painter/gui/bank_picker.py` | GUI | the "＋ From bank…" picker |
| `painter/gui/bank_import.py` | GUI | the Import questions window: sources, the grouped tick list (all / category / picked / one), tags, summary |
| `painter/gui/tag_field.py` | GUI | the tag chips input with suggestions |
| `painter/cli/bank.py` | CLI | `painter bank list [--type] [--tag] [--search]`, `bank import DRAFT|EXPORT... [--category NAME] [--tag]`, `bank show ID` |

The project rules apply as usual: only `gui/` imports Qt, only `cli/` prints, no
function over 80 lines, and services use request/result dataclasses.

## 9. Decisions (made 15 Dec 2026)

1. **One bank per library**, with tags (e.g. `course: AI105`, `unit: 3`) doing
   what separate banks would. No bank picker.
2. **Points:** a question keeps its points, and the bank shows its points
   history: its points over the total of the quiz it came from ("10 / 50 pt in
   SI105 TEE - Part B"), one line per quiz (section 2).
3. **Tag groups with a colon:** yes.
4. **No earlier versions:** editing a question in the bank keeps only the new
   version.
5. **Import is in the first release**, from drafts, export files and Canvas,
   with bulk, whole-category, picked and single-question selection (section 7).
6. **Its own sidebar task**, "Question bank", below Quizzes.

## 10. Phases

All four make up the first release (decision 5 brings import into it).

| Phase | Work | Done when |
|---|---|---|
| **B1. Store and search** | `quiz/bank.py`, `quiz/bank_search.py`, `storage/banklib.py`, images by content, hash, tags, points history | Unit tests: save, load and delete by type folder; images shared by content; the hash ignores ids, title and points; a second save from the same quiz updates its history line, from another quiz adds one; every filter in section 4 alone and combined, facet counts, tag matching ignoring case and spaces, groups. Loading time measured on a few thousand files |
| **B2. Bank screen** | Sidebar task, browse, search, filter, preview with points history, edit with `CardForm` (replaces), tag chips, bulk tag, rename and delete tags, delete | GUI tests: filter by type and tags (all/any/not), rename a tag across the bank, edit a question and see the list update; fits at 1366 and 1100 px |
| **B3. Import** | The Import questions window: drafts, export files, Canvas; bulk, whole category, picked, one; tags; duplicates; read-only cards; Canvas images downloaded | Two drafts imported in one go; one category of a third chosen with one tick; a Canvas quiz (fake Canvas in tests, then the sandbox) imported with its images; questions already in the bank add history lines instead of copies |
| **B4. Into drafts, and the CLI** | Save to bank… on a card, ＋ From bank… (position, several at once), `from_bank`, the changed-since note; `painter bank …`; manual | A card saved to the bank, edited there, and inserted into a new draft as Q3 pushes cleanly; images come across; the CLI imports a category from an export file |
| **Later** | Import from Markdown | |

Tests follow the existing style: domain and storage tests without Qt, GUI tests
with pytest-qt and the `window` fixture, the CLI covered by the manual test.
