# Painter rubric format

Version: `painter.rubric/1`
File: JSON, UTF-8, named `<anything>.json`, in the rubric folder.
Student information: none. Never put a student's name or work in a rubric.

A rubric lists what can go wrong in an assignment and what each problem costs.
It has **categories** (parts of the assignment). Each category has **codes**:
one deficiency each, with its deduction. A student starts with full marks. The
grader picks the codes that apply, and Painter takes the points off, applies
the limits and writes the comment.

## Rules that are easy to miss

1. `total_points` must equal the caps of all `capped` categories added up.
2. Points are deductions, written as positive numbers: 2.5, never -2.5. At most
   two decimals.
3. A category's `id` is one capital letter: A, B, C, in order. Its codes are that
   letter and a number, from 1 with no gaps: A1, A2, A3. A code is used once in
   the whole rubric.
4. In a category with subcategories, the subcategories' caps may not add up to
   more than the category's cap.
5. `covers`, `exclusive` and `limits` may only name codes of the same category.
   Only `covers` may use a range such as `B2-B10`.
6. An `off_the_top` category has no `cap` and no `subcategories`, and doesn't
   count toward `total_points`.
7. The code's `name` goes into the comment the student reads. Write it as a short
   statement of what is wrong ("Missing citation"), not as a goal ("Citations").
8. Don't write a code for doing something right. Points only come off.
9. Leave out any key you don't need, rather than writing it empty.

## The rubric

| Key | Type | Needed | Meaning |
|---|---|---|---|
| `schema` | text | yes | always `painter.rubric/1` |
| `id` | text | yes | a short name for this rubric: letters, digits, `.`, `_`, `-`; at most 60. For example `SI105-AY27-2-project-2` |
| `title` | text | yes | the name people see |
| `total_points` | number | yes | what the assignment is worth (rule 1) |
| `deduction_rules` | object | if any code is `instructor` | `minimum`: the smallest deduction a grader may type. `increment`: deductions go up in steps of this. Both more than 0 |
| `notes` | list of texts | no | shown to the grader while grading, about the whole rubric |
| `categories` | list | yes | at least one, below |

## A category

| Key | Type | Needed | Meaning |
|---|---|---|---|
| `id` | text | yes | one capital letter (rule 3) |
| `name` | text | yes | the part of the assignment, such as "Testing" |
| `scoring` | text | yes | `capped`: worth `cap` points, and can't lose more than that. `off_the_top`: worth nothing itself; its deductions come off the total, for things like a late or misnamed file |
| `cap` | number | for `capped` | what the category is worth, more than 0 |
| `subcategories` | list | no | parts of the category, each with its own limit: `id` (a short text, such as "style"), `name`, and `cap`. Leave `cap` out to let it share the category's |
| `exclusive` | list of lists of codes | no | each inner list is a group of two or more codes of which only one may be chosen, such as [["B2", "B3"]] for "some missing" and "all missing" |
| `limits` | list | no | codes that may be charged at most `max` times between them: `codes` (two or more), `max` (a whole number, 1 or more), `note` (why, shown to the grader) |
| `codes` | list | yes | below |
| `tags` | list of texts | no | labels for reports |
| `objective` | text | no | the course objective it measures |

## A code

| Key | Type | Needed | Meaning |
|---|---|---|---|
| `code` | text | yes | the category's letter and a number (rule 3) |
| `name` | text | yes | what is wrong, in a few words; the student reads it (rule 7) |
| `deduction` | object | yes | below |
| `sub` | text | no | the `id` of the subcategory it belongs to |
| `desc` | text | recommended | when to use this code, for the grader |
| `example` | text | no | an example of the problem |
| `note` | text | no | a reminder for the grader, such as what not to charge twice |
| `covers` | list of texts | no | codes that no longer apply when this one is chosen. "Report missing" covers every other problem with the report |
| `zeroes_category` | true | no | choosing it sets the category to 0. Not in an `off_the_top` category |
| `review_flag` | true | no | flags the student for another look; not shown in the comment |
| `tags` | list of texts | no | labels for reports |
| `objective` | text | no | the course objective it measures |

**`deduction`** has a `kind`, and the keys that go with it:

| `kind` | Use it when | Keys |
|---|---|---|
| `fixed` | the problem happens once and always costs the same | `points` (needed) |
| `per` | it can happen several times | `points` for each time (needed); `max_count`: count it at most this many times; `max_points`: take at most this much |
| `instructor` | the grader decides how much | `min`, `max`, `default`: limits and a suggestion, all optional; `comment_required`: `false` if the grader needn't explain. Otherwise a note is required |

No code should cost more than its category's cap, or its subcategory's if it has
one.

## Keys only Painter writes

Leave these out of a new rubric. When you change an existing rubric, keep them
exactly as they are.

| Key | Where | What it is |
|---|---|---|
| `aliases` | a code | its earlier codes, so old comments can still be read |
| `retired` | a category | deleted codes, never used again |
| `derived_from` | the rubric | the rubric it was copied from: `id`, `title`, `hash`, `copied_on`, `renumbered` |
| `tests` | the rubric | saved try-outs: `name`, `sel` (the codes chosen), `adjustments` (each with `points` and a `reason`), and `expect` with `total` and `categories` |

When you change an existing rubric, also keep every code that already exists
under the same code. Give new ones the next free number that isn't in `retired`.

## Example

```json
{
  "schema": "painter.rubric/1",
  "id": "EX100-lab-report",
  "title": "Lab report",
  "total_points": 50,
  "deduction_rules": {"minimum": 0.5, "increment": 0.5},
  "notes": ["Charge a problem once, under the first code that fits."],
  "categories": [
    {
      "id": "A",
      "name": "Report",
      "scoring": "capped",
      "cap": 30,
      "subcategories": [
        {"id": "content", "name": "Content", "cap": 22},
        {"id": "writing", "name": "Writing", "cap": 8}
      ],
      "exclusive": [["A2", "A3"]],
      "codes": [
        {
          "code": "A1",
          "name": "Report missing",
          "deduction": {"kind": "fixed", "points": 30},
          "covers": ["A2-A6"],
          "zeroes_category": true,
          "desc": "Nothing was handed in, or the file can't be opened."
        },
        {
          "code": "A2",
          "name": "Conclusion not supported by the data",
          "sub": "content",
          "deduction": {"kind": "fixed", "points": 5},
          "desc": "There is a conclusion, but the results don't show it.",
          "example": "Says the rate doubled; the table shows a 20% rise."
        },
        {
          "code": "A3",
          "name": "Conclusion missing",
          "sub": "content",
          "deduction": {"kind": "fixed", "points": 10},
          "desc": "The report stops at the results."
        },
        {
          "code": "A4",
          "name": "Figure without a label",
          "sub": "content",
          "deduction": {"kind": "per", "points": 1.5, "max_count": 4},
          "desc": "A figure or table with no caption, or axes with no units."
        },
        {
          "code": "A5",
          "name": "Other content problem",
          "sub": "content",
          "deduction": {"kind": "instructor", "min": 0.5, "max": 8},
          "desc": "Something no other code covers. Say what it is."
        },
        {
          "code": "A6",
          "name": "Spelling or grammar",
          "sub": "writing",
          "deduction": {"kind": "per", "points": 0.5, "max_points": 4},
          "desc": "Each different mistake counts once."
        }
      ]
    },
    {
      "id": "B",
      "name": "Data",
      "scoring": "capped",
      "cap": 20,
      "limits": [
        {"codes": ["B1", "B2"], "max": 5, "note": "There are five trials."}
      ],
      "codes": [
        {
          "code": "B1",
          "name": "Trial missing",
          "deduction": {"kind": "per", "points": 4, "max_count": 5},
          "desc": "No readings for the trial."
        },
        {
          "code": "B2",
          "name": "Trial incomplete",
          "deduction": {"kind": "per", "points": 2, "max_count": 5},
          "desc": "Some readings are missing.",
          "note": "Don't charge this for a trial already charged as missing."
        },
        {
          "code": "B3",
          "name": "Readings look copied",
          "deduction": {"kind": "fixed", "points": 1},
          "review_flag": true,
          "desc": "The same values as another group's. Look again before deciding."
        }
      ]
    },
    {
      "id": "C",
      "name": "Administrative",
      "scoring": "off_the_top",
      "codes": [
        {
          "code": "C1",
          "name": "File not named as instructed",
          "deduction": {"kind": "fixed", "points": 1},
          "desc": "The name doesn't follow the assignment's pattern."
        }
      ]
    }
  ]
}
```

Here A and B add up to `total_points` (30 + 20 = 50), and C adds nothing.

## Checking a rubric

`painter rubric check FILE` lists what stops a rubric being used, and what is only
worth a look. The rubric editor shows the same, and opens a rubric that still has
problems.
