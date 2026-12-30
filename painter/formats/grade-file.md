# Painter grade file format

Version: none. The file has no version line.
File: plain text, UTF-8, named `<anything>.txt`.
Student information: always. It holds names, Canvas IDs, grades and comments.

One assignment and one section, with a grade and a comment for each student.
Painter makes these files, the Grade screen fills them in, and Post grades sends
them to Canvas.

## Blocks

A file is a list of blocks. Each starts with its name in square brackets on a line
of its own, followed by `key=value` lines.

| Block | How many | Keys |
|---|---|---|
| `[ASSIGNMENT]` | exactly one | `title`, `id` (the Canvas assignment ID, needed), `course` (the Canvas course ID) |
| `[SECTION]` | at most one | `title`, `instructor`, `id` (the Canvas section ID) |
| `[STUDENT]` | one for each student | `name`, `id`, `grade`, `comments` |

| Student key | Meaning |
|---|---|
| `name` | as Canvas has it: "Last, First" |
| `id` | the Canvas user ID. A SIS ID or a login also works. Give `id`, `name` or both; if both, they must be the same person |
| `grade` | what Canvas accepts for the assignment: points (`9`, `8.5`), a percentage (`85%`), a letter (`A-`), `complete` or `incomplete`. `EX` excuses the student. Blank sends no grade |
| `comments` | the comment the student reads. Blank sends no comment |

## Rules that are easy to miss

1. A key may appear once in a block. A key that isn't in the table for that block
   is an error, except inside a comment.
2. A comment can continue over several lines. Every line after `comments=` belongs
   to it until the next key or block. Indenting those lines is optional, and isn't
   sent.
3. So no line of a comment may start with `name=`, `id=`, `grade=` or `comments=`
   (in any capitals, with or without spaces before the `=`), or be a word in square
   brackets on its own, such as `[Note]`. Put a word in front of it.
4. `grade` is one line.
5. Nothing may come before the first block.
6. A percentage needs its `%`. On an assignment graded in percent, Canvas may read
   a plain `95` as 95 points.
7. A student with neither a grade nor a comment is skipped when posting.

## Changing a file that exists

Change only `grade` and `comments`. Keep every student, their order, and every
name and ID exactly as they are: the IDs decide whose grade is changed.

A comment written by Painter's Grade screen starts with `Score:`, followed by a
line for each code. Painter reads those lines back, so keep them as they are. Only
the free text at the end, and the notes inside a code's line, can be reworded.

## Example

```
[ASSIGNMENT]
title=Lab report
id=280869
course=24463

[SECTION]
title=A1-8
instructor=Example
id=27440

[STUDENT]
name=Example, Casey
id=884321
grade=46.5
comments=Score: 46.5/50
A4 Figure without a label (x2): -3.00
A6 Spelling or grammar: -0.50
Clear conclusion. Label every axis next time.

[STUDENT]
name=Example, Jordan
id=884322
grade=EX
comments=Excused: away with the team.

[STUDENT]
name=Example, Riley
id=884323
grade=
comments=
```

Riley has no grade or comment yet, so nothing is sent for Riley.

## Checking a grade file

`painter grades post FILE --course ID --dry-run` reads the file, compares it with
Canvas and shows what would change, without posting. A line Painter can't read is
reported with its line number. In the window, Post grades does the same.
