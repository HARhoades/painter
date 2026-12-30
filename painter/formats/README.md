# Painter's file formats

What each file Painter reads and writes looks like. The first four can be written by
hand, by another program or by a model, and each has a document of its own. The rest
are Painter's own records: read them if you like, but never write them.

`painter format` lists the first four, and `painter format rubric` prints one.

## Formats you can write

| Format | Version line | Document | Student information |
|---|---|---|---|
| Rubric | `painter.rubric/1` | [rubric.md](rubric.md) | none |
| Grade file | none | [grade-file.md](grade-file.md) | always |
| Quiz draft | `painter.quiz/1` | [quiz.md](quiz.md) | none |
| Class list | none | [class-list.md](class-list.md) | always |

**A saved prompt** for a model (`painter.prompt/1`) is a text file too, `<name>.md` in
the prompt folder, written by `storage/promptlib.py`. It should hold no student information and no keys:

```
---
format: painter.prompt/1
name: Draft a rubric
category: rubric
attach: instructions
---
Draft a rubric for {assignment} in {course}, worth {points} points.
```

`category` is `rubric`, or left out for a general message. `attach: instructions` asks
for an assignment each time and adds its instructions. `{course}`, `{assignment}` and
`{points}` are filled in from it. A file without the lines at the top isn't listed.

## Painter's own records

| File | Version line | Where | Written by | Student information |
|---|---|---|---|---|
| Saved notes | `painter.notes/1` | `_notes/` in the rubric folder | `storage/notebank.py` | shouldn't: Painter asks before saving a note that names a student |
| Grading session | `painter.grading-session/1` | `_sessions/` in the grade files folder | `services/grading_session.py` | yes |
| Grading record | `painter.grading-record/1` | `_records/` in the grade files folder | `services/grading_records.py` | Canvas user IDs and codes; no student names |
| Quiz binding | `painter.quiz-binding/1` | `.canvas/` in a quiz draft | `storage/quizbind.py` | none |
| Conversation with a model | `painter.conversation/1` | `%LOCALAPPDATA%\painter\chats` | `storage/chats.py` | can: the conversation says so |
| Saved course data | `"schema": 1` | `.painter-cache/`, or `%LOCALAPPDATA%\painter\cache` | `storage/cache.py` | the class lists: yes |
| Posts under way | none | `%LOCALAPPDATA%\painter\pending` | `storage/pending_posts.py` | none: IDs of courses and assignments, and file paths |
| Settings | none | `%LOCALAPPDATA%\painter\settings.json` | `config.py` | none |
| Browser grader rubric | `"schemaVersion": 1` | wherever you keep it | the older browser grader; Painter only reads it | none |

The logs and the download's `manifest.csv` are output, described in the manual.

## Versions

The version line is `painter.<format>/<number>`. The number goes up only when an
older Painter could misread the new files. A file with a newer number isn't opened,
and Painter says why; nothing is guessed. Adding an optional key doesn't change the
number, because Painter keeps keys it doesn't know.

## When a format changes

These documents are also what Painter gives a model that is asked to write a file, so
they have to be right. `tests/test_formats.py` checks that each example loads with no
problems, that every key the code reads is described, and that the versions match.
