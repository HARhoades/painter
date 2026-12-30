# Painter quiz draft format

Version: `painter.quiz/1`
File: JSON, UTF-8, named `quiz.json`, in a folder of its own in the quiz library.
Student information: none.

A quiz written in Painter, to be pushed to Canvas as a New Quiz: its settings, and
its questions in order.

## Rules that are easy to miss

1. Write every key shown in the example, even when it is null or empty. The
   question types below show every key of their `body`.
2. Every `id` is a UUID, such as `3f0c6c1e-5a55-4c0e-9a51-0d6f1f2b7a01`, used once
   in the file. The short ids in the snippets below only save space.
3. Keys ending in `_html` hold HTML: `<p>What is 2 + 2?</p>`. Other text is plain.
4. Every question is worth more than 0 points and has a question text.
5. Dates are UTC: `2027-02-01T14:00:00Z`, or null.
6. Numbers in answers, ranges and margins are written as text: "3.50" stays "3.50".
7. A question that needs several things at once (a passage with questions, an item
   from an item bank) can't be written in a draft.

## The quiz

| Key | Meaning |
|---|---|
| `schema` | always `painter.quiz/1` |
| `id` | a UUID for the draft |
| `title` | needed |
| `instructions_html` | shown to students before they start; may be "" |
| `gradebook` | `grading_type`: `points`, `percent`, `pass_fail`, `letter_grade` or `gpa_scale`. `points_possible`: `"auto"` (the questions added up) or a number. `target_points`: a total to aim for, or null. `assignment_group`: the group's name in Canvas, or null |
| `dates` | `unlock_at` (available from), `due_at`, `lock_at` (until). In that order, or null |
| `settings` | below |
| `items` | the questions, in order |
| `point_plan` | shares points out among categories of questions: `auto_split` (true to divide each category's points over its questions) and `categories`, each with `name` and `points` |
| `windows` | optional: other dates for some sections. Each has `id`, `name`, `sections` (their names) and the three dates |

**`settings`**

| Key | Meaning |
|---|---|
| `time_limit_minutes` | a whole number, or null for no limit |
| `shuffle_questions`, `shuffle_answers` | true or false |
| `one_at_a_time` | `"question"` to show one question at a time, or null |
| `allow_backtracking` | whether students may go back, with one question at a time |
| `calculator` | `none`, `basic` or `scientific` |
| `access_code` | a text, or null |
| `ip_filter` | a list of addresses, ranges or networks: "10.0.0.0/8". Usually [] |
| `attempts` | `allowed`: a number, or null for unlimited. `score_to_keep`: `highest`, `latest`, `average` or `first`. `wait_minutes`: between attempts, or null |
| `results` | what students see afterwards. {} for Canvas's own default. The true-or-false keys: `result_view_restricted`, `display_points_awarded`, `display_points_possible`, `display_items`, `display_item_response`, `display_item_response_correctness`, `display_item_correct_answer`, `display_item_feedback`. After which attempts: `display_item_response_qualifier` (`always`, `once_per_attempt`, `after_last_attempt`, `once_after_last_attempt`) and `display_item_response_correctness_qualifier` (`always`, `after_last_attempt`). Between which dates: `show_item_responses_at`, `hide_item_responses_at`, `show_item_response_correctness_at`, `hide_item_response_correctness_at` |
| `set_in_canvas` | settings Canvas only takes by hand; Painter reminds you. `detect_multiple_sessions`, `allow_clear_choice`, `disable_document_uploads`: true or false. `results_feedback_html` and `default_font` (`family`, `size_pt`): null when off |

## A question

| Key | Meaning |
|---|---|
| `id` | a UUID |
| `type` | one of the types below |
| `points` | a number, more than 0 |
| `title` | a short name for the teacher; may be "" |
| `stem_html` | the question itself, needed |
| `feedback` | `correct`, `incorrect` and `neutral`: HTML shown afterwards, or null |
| `calculator` | `basic`, `scientific` or null |
| `category` | optional: a category's name in `point_plan` |
| `body` | the answers, by type |

## Question types

The snippet under each type is its whole `body`.

### `choice`

Multiple choice. Exactly one choice is `correct`. `locked` lists the places (from 0)
of choices that stay put when the rest are shuffled, such as "All of the above".
With `vary_points_by_answer`, each choice has its own `points`; otherwise null.

```json
{"choices": [
   {"id": "a", "html": "<p>3</p>", "correct": false, "feedback_html": "<p>That is 2 + 1.</p>", "points": null},
   {"id": "b", "html": "<p>4</p>", "correct": true, "feedback_html": null, "points": null}],
 "shuffle": true, "locked": [], "vary_points_by_answer": false}
```

### `multi-answer`

Students tick every right choice; at least one is `correct`. `scoring` is
`all_or_nothing` or `partial`.

```json
{"choices": [
   {"id": "a", "html": "<p>2</p>", "correct": true},
   {"id": "b", "html": "<p>3</p>", "correct": true},
   {"id": "c", "html": "<p>4</p>", "correct": false}],
 "shuffle": true, "locked": [], "scoring": "partial"}
```

### `true-false`

`answer` is whether the statement is true.

```json
{"answer": false, "true_label": "True", "false_label": "False"}
```

### `essay`

Graded by hand. Only graders see `grader_notes_html`. `word_limit` is null, or
`min` and `max` (either may be null).

```json
{"grader_notes_html": "<p>Look for a claim and two pieces of evidence.</p>",
 "rich_text": true, "word_count": true, "spell_check": false,
 "word_limit": {"min": 100, "max": 300}}
```

### `numeric`

Any one of the `answers` is right. The four kinds are shown. `margin_type` is
`absolute` or `percent`. `precision_type` is `decimals` or `significant_digits`.

```json
{"answers": [
   {"id": "a", "kind": "exact", "value": "42"},
   {"id": "b", "kind": "margin", "value": "3.14", "margin": "0.01", "margin_type": "absolute"},
   {"id": "c", "kind": "range", "start": "10", "end": "12.5"},
   {"id": "d", "kind": "precise", "value": "2.72", "precision": "2", "precision_type": "decimals"}]}
```

### `rich-fill-blank`

Fill in the blank. In `stem_html`, each missing word is in double square brackets,
with no formatting inside them and no backticks anywhere. There is one entry in
`blanks` for each, in the same order. This body goes with the question text
`<p>[[Paris]] is the capital of [[France]], in [[Europe]].</p>`.

Kinds: `open` (typed), `dropdown` (one choice is `correct`) and `wordbank`, where
`answer` is the id of a word in `word_bank`. An open blank's `match` is `exact`
(any of the `answers`), `close` (up to `edit_distance` letters off), `contains` or
`regex`; these last three use only the first answer. Add words that are nobody's
answer to the word bank, so the last blank isn't a giveaway.

```json
{"blanks": [
   {"id": "a", "kind": "open", "match": "exact", "answers": ["Paris"], "ignore_case": true, "edit_distance": 1},
   {"id": "b", "kind": "dropdown", "shuffle": true, "choices": [
      {"id": "c", "text": "France", "correct": true},
      {"id": "d", "text": "Spain", "correct": false}]},
   {"id": "e", "kind": "wordbank", "answer": "f", "shuffle": true}],
 "word_bank": [{"id": "f", "text": "Europe"}, {"id": "g", "text": "Asia"}],
 "reuse_word_bank": false}
```

### `matching`

Each item on the left has one `answer`. `distractors` are extra answers that match
nothing.

```json
{"pairs": [
   {"id": "a", "question_html": "<p>Dog</p>", "answer": "Puppy"},
   {"id": "b", "question_html": "<p>Cat</p>", "answer": "Kitten"}],
 "distractors": ["Calf"], "shuffle": true, "scoring": "partial"}
```

### `ordering`

`items` are in the right order; students see them shuffled. The two labels name the
ends of the list, and are used when `include_labels` is true.

```json
{"items": [
   {"id": "a", "html": "<p>Plan</p>"},
   {"id": "b", "html": "<p>Build</p>"},
   {"id": "c", "html": "<p>Test</p>"}],
 "include_labels": true, "top_label": "First", "bottom_label": "Last", "paragraph": false}
```

### `categorization`

Each category lists the answers that belong in it, as `members`. `distractors`
belong in none. An answer appears once in the whole question.

```json
{"categories": [
   {"id": "a", "text": "Fruit", "members": [{"id": "b", "text": "Apple"}]},
   {"id": "c", "text": "Vegetable", "members": [{"id": "d", "text": "Carrot"}]}],
 "distractors": [{"id": "e", "text": "Bread"}]}
```

### `file-upload`

Graded by hand. `allowed_types` is a list of endings in one text, used when
`limit_types` is true.

```json
{"limit_count": true, "files_count": 2, "limit_types": true, "allowed_types": ".pdf,.docx"}
```

### `formula`

Each student gets different numbers, and the answer is worked out from `formula`.
It may use the variables, numbers, brackets, + - * / ^ %, pi, e, and sqrt, abs, sin,
cos, tan, asin, acos, atan, ln, log (base 10), exp, floor, ceil and round.
`precision` is the number of decimals of a variable, and `answer_count` how many
different sets of numbers to make, from 1 to 200.

**Leave `solutions` empty and `solutions_for` null.** Painter works them out:
open the question in the quiz editor and generate the solutions. Until then the
question can't be pushed.

```json
{"formula": "2 * x + y",
 "variables": [{"name": "x", "min": "1", "max": "10", "precision": 0},
               {"name": "y", "min": "0", "max": "1", "precision": 1}],
 "margin": "0.1", "margin_type": "absolute", "answer_count": 10,
 "solutions": [], "solutions_for": null}
```

### `hot-spot`

Students click the right place on an image. `image_file` is a picture in the draft's
`media` folder; `image_url` is one already in Canvas. `points` are places on the image
from 0 to 1, across and down. For a `square`, the top-left and bottom-right corners;
for an `oval`, its centre and then its width and height; for a `polygon`, three
corners or more. The picture has to be added by hand, so this type is easier to make
in the quiz editor.

```json
{"image_url": null, "image_file": "media/map.png", "shape": "square",
 "points": [{"x": 0.2, "y": 0.3}, {"x": 0.4, "y": 0.5}]}
```

## Images

An image in any HTML is `<img src="media/castle.png" alt="A castle on a hill">`,
with the file in the draft's `media` folder. Always give `alt`: it is what a screen
reader says.

## Keys only Painter writes

Leave these empty in a new draft, and unchanged in one that exists: `canvas_extra`
(what Canvas sent that Painter doesn't use; {}), `from_bank` (null), and in a
question Painter keeps as it came, `canvas_item`.

When you change a draft that exists, keep every `id`: Painter uses them to match
questions with the ones already in Canvas.

## Example

```json
{
  "schema": "painter.quiz/1",
  "id": "3f0c6c1e-5a55-4c0e-9a51-0d6f1f2b7a01",
  "title": "Week 3 check",
  "instructions_html": "<p>Answer all three questions.</p>",
  "gradebook": {"assignment_group": null, "grading_type": "points",
                "points_possible": "auto", "target_points": 10},
  "point_plan": {"auto_split": false, "categories": []},
  "dates": {"unlock_at": "2027-02-01T14:00:00Z", "due_at": "2027-02-05T22:00:00Z",
            "lock_at": null},
  "settings": {
    "time_limit_minutes": 20,
    "shuffle_questions": false,
    "shuffle_answers": false,
    "one_at_a_time": null,
    "allow_backtracking": true,
    "calculator": "none",
    "access_code": null,
    "ip_filter": [],
    "attempts": {"allowed": 1, "score_to_keep": "highest", "wait_minutes": null},
    "results": {},
    "set_in_canvas": {"detect_multiple_sessions": false, "allow_clear_choice": false,
                      "results_feedback_html": null, "default_font": null,
                      "disable_document_uploads": false}
  },
  "items": [
    {
      "id": "3f0c6c1e-5a55-4c0e-9a51-0d6f1f2b7a02",
      "type": "choice",
      "points": 2,
      "title": "Loop count",
      "stem_html": "<p>How many times does a loop over range(4) run?</p>",
      "feedback": {"correct": null, "incorrect": "<p>range(4) gives 0, 1, 2, 3.</p>",
                   "neutral": null},
      "calculator": null,
      "body": {
        "choices": [
          {"id": "3f0c6c1e-5a55-4c0e-9a51-0d6f1f2b7a03", "html": "<p>3</p>",
           "correct": false, "feedback_html": null, "points": null},
          {"id": "3f0c6c1e-5a55-4c0e-9a51-0d6f1f2b7a04", "html": "<p>4</p>",
           "correct": true, "feedback_html": null, "points": null},
          {"id": "3f0c6c1e-5a55-4c0e-9a51-0d6f1f2b7a05", "html": "<p>5</p>",
           "correct": false, "feedback_html": null, "points": null}
        ],
        "shuffle": false,
        "locked": [],
        "vary_points_by_answer": false
      },
      "from_bank": null,
      "canvas_extra": {}
    },
    {
      "id": "3f0c6c1e-5a55-4c0e-9a51-0d6f1f2b7a06",
      "type": "true-false",
      "points": 1,
      "title": "",
      "stem_html": "<p>A list can hold values of different types.</p>",
      "feedback": {"correct": null, "incorrect": null, "neutral": null},
      "calculator": null,
      "body": {"answer": true, "true_label": "True", "false_label": "False"},
      "from_bank": null,
      "canvas_extra": {}
    },
    {
      "id": "3f0c6c1e-5a55-4c0e-9a51-0d6f1f2b7a07",
      "type": "essay",
      "points": 7,
      "title": "When to use a function",
      "stem_html": "<p>Explain when you would put code in a function.</p>",
      "feedback": {"correct": null, "incorrect": null, "neutral": null},
      "calculator": null,
      "body": {"grader_notes_html": "<p>Reuse, naming, testing: two of the three.</p>",
               "rich_text": true, "word_count": false, "spell_check": false,
               "word_limit": null},
      "from_bank": null,
      "canvas_extra": {}
    }
  ],
  "canvas_extra": {}
}
```

## Checking a draft

`painter quiz validate DRAFT` lists what must be fixed before a push, and what is
only worth a look. The quiz editor shows the same.
