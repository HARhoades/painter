# Painter manual

Painter automates Canvas chores for instructors: downloading submissions,
rosters, grade files and grade posting, and quiz export. It runs on your own
machine with your own Canvas API token.

```
painter <command> [options]
python -m painter <command> [options]
python canvas_fetch_submissions.py <command> [options]     (the old script name)
```

`painter --help` and `painter <command> --help` list every option.

## Contents

1. [Setup](#setup)
2. [Commands at a glance](#commands-at-a-glance)
3. [Options every command takes](#options-every-command-takes)
4. [Choosing students: --section, --student and --exclude](#choosing-students---section---student-and---exclude)
5. [painter list](#painter-list)
6. [painter download](#painter-download)
7. [painter roster](#painter-roster)
8. [painter organize](#painter-organize)
9. [painter grades new](#painter-grades-new)
10. [painter grades post](#painter-grades-post)
11. [painter quiz export](#painter-quiz-export)
12. [painter quiz uploads](#painter-quiz-uploads)
13. [Quiz drafts: painter quiz new, validate, show](#quiz-drafts-painter-quiz-new-validate-show)
14. [Pushing a quiz: painter quiz diff, push](#pushing-a-quiz-painter-quiz-diff-push)
15. [Rubric files: painter rubric](#rubric-files-painter-rubric)
16. [File formats: painter format](#file-formats-painter-format)
17. [Exit status](#exit-status)
18. [Stopping a run, errors, rate limits](#stopping-a-run-errors-rate-limits)
19. [Old options to new commands](#old-options-to-new-commands)
20. [The window: painter-gui](#the-window-painter-gui)

## Setup

1. In Canvas: Account > Settings > "+ New Access Token". Copy the token.
2. Put it in the environment:
   `set CANVAS_API_TOKEN=...` (Windows) or `export CANVAS_API_TOKEN='...'`.
3. Install: `pip install -e .[xlsx]` (add `,browser` for `painter quiz uploads`,
   which also needs `playwright install chromium` if you use `--channel chromium`).

The token is only ever sent to your Canvas host, and only over https.

## Commands at a glance

| Command | What it does |
|---|---|
| `painter list assignments` | assignment IDs and names |
| `painter list sections` | section IDs, SIS IDs, sizes, names |
| `painter list students` | the roster: Canvas IDs, SIS IDs or logins, names, sections |
| `painter download` | download submission files, unpack archives, write a manifest and an Excel log |
| `painter roster FILE` | write the roster as a CSV (used by `organize`) |
| `painter organize FOLDER --roster FILE` | sort downloaded folders into one folder per section (offline) |
| `painter grades new` | write a blank grade file per section |
| `painter grades post FILE...` | post grade files: plan, confirm, post, verify |
| `painter quiz export` | a quiz's content and the students' answers |
| `painter quiz uploads` | a New Quiz's File Upload answers, through a browser |
| `painter quiz new` | make a quiz draft in the library (offline) |
| `painter quiz validate DRAFT...` | check drafts before a push (offline) |
| `painter quiz show DRAFT` | a draft at a glance (offline) |
| `painter quiz diff DRAFT` | what a push of a draft would change in a course |
| `painter quiz push DRAFT` | make or update a draft's quiz in a course: plan, confirm, push, verify |
| `painter rubric check FILE...` | check rubric files for grading with a rubric (offline) |
| `painter rubric new TITLE --folder DIR` | make a rubric file in the rubric folder (offline) |
| `painter rubric show FILE` | a rubric at a glance (offline) |
| `painter rubric try FILE CODE...` | the score and comment some codes give (offline) |
| `painter format [NAME]` | what Painter's files look like (offline) |

## Options every command takes

| Option | Meaning |
|---|---|
| `--base-url URL` | your Canvas address, e.g. `https://school.instructure.com` (https only) |
| `--course ID` | the course (optional for `grades post`; not used by `organize`) |
| `--tz ZONE` | IANA time zone for times shown and logged, e.g. `America/New_York` (default: UTC, as Canvas returns them) |
| `--debug` | on an unexpected error, print the full traceback instead of saving a crash report |

These may go before or after the command: `painter --course 12345 download`
and `painter download --course 12345` are the same. Every other option belongs
to one command and must come after it; an option a command doesn't take is an
error. A single-valued option such as `--assignment` on `quiz export` may be
given only once.

## Choosing students: --section, --student and --exclude

`download`, `list students`, `roster`, `quiz export` and `quiz uploads` take:

- `--section SPEC` (repeatable): a section's Canvas ID, SIS section ID or name.
- `--student SPEC` (repeatable): a student's Canvas ID, SIS user ID, login or name.
- `--exclude SPEC` (repeatable): a student to leave out, matched like `--student`.

Specs are matched in tiers, stopping at the first tier with a hit: exact ID,
then exact name (ignoring case), then part of a name. So `A1` selects section
"A1" and not "A1-8" or "A10-3"; `ann` selects the student whose login is `ann`
rather than everyone named Ann. An empty spec is an error. A spec that matches
nothing stops the run and says so.

With both options, everyone in either is selected (a union). `--exclude` then
removes students from that selection; on its own it means everyone except
them. An `--exclude` that matches nobody is an error, like any other spec. Commands that
take `--assignment` also narrow the selection to students who have that
assignment (including "assign to" overrides).

When a student is in several sections, `--by-section` and `organize` file them
under the section you selected, otherwise their first real section. A
course-wide default section that holds every student never wins over a real
one.

## painter list

```
painter list assignments --base-url URL --course 12345
painter list sections    --base-url URL --course 12345
painter list students    --base-url URL --course 12345 [--section SPEC] [--student SPEC] [--assignment ID]
```

`list students` honours the same selection as a download: this lists everyone
in "Lab 002" plus Nguyen, among students assigned 67890:

```
painter list students --base-url URL --course 12345 --section "Lab 002" --student Nguyen --assignment 67890
```

## painter download

```
painter download --base-url URL --course 12345 [--assignment ID ...] [--section SPEC ...] [--student SPEC ...]
                 [--out DIR] [--by-section] [--flat] [--no-extract] [--history] [--no-xlsx] [--log-dir DIR]
                 [--jobs N]
```

| Option | Meaning |
|---|---|
| `--assignment ID` | only this assignment (repeatable; default: every assignment) |
| `--section`, `--student` | only these students (see above) |
| `--out DIR` | output folder (default `./submissions`) |
| `--by-section` | a folder per section inside each assignment folder |
| `--flat` | no folder per student: files go straight into the assignment (or section) folder, prefixed with the student |
| `--no-extract` | leave .zip/.tar/.gz/.bz2/.xz attachments packed |
| `--history` | also fetch earlier attempts (resubmissions) |
| `--no-xlsx` | skip the Excel run log |
| `--log-dir DIR` | where the Excel log goes (default `--out`) |
| `--jobs N` | files to download at once, 1-8 (default 4); `--jobs 1` downloads one at a time, in order |

Output layout:

```
out/
  manifest.csv                     every file of every run, one row each
  submission_log_20261112_143005.xlsx
  Homework-1_67890/                <Assignment name>_<assignment id>
    Doe-Jane_884321/               <Last-First>_<Canvas user id>
      analysis.zip
      analysis/                    unpacked archive
        main.py
```

With `--by-section --flat`:

```
out/
  Homework-1_67890/
    Lab-002/
      Doe-Jane_884321__analysis.zip
      Doe-Jane_884321__analysis/
      Roe-Rick_884399__analysis.zip
```

- Assignment folders are named `<Name>_<assignment id>`, the same in every run
  whatever the filters, and different for two assignments with the same name.
  An old `NN_<Name>` folder from an earlier version is renamed the first time
  if exactly one matches; several are left alone with a note.
- Two attachments with the same name in one student folder get the attachment
  ID added (`essay__a123.pdf`, `essay__a456.pdf`) instead of overwriting each
  other.
- Reruns are cheap: a file already there at the size Canvas lists is kept
  ("cached"), and an archive unpacked before is not unpacked again. Files are
  written to `<name>.part` and renamed when complete, so an interrupted run
  never leaves a truncated file.
- Archive members that would land outside their folder are skipped.
- On Windows every file downloaded or unpacked is marked as coming from the
  internet (the `Zone.Identifier` stream, with the Canvas address). Word,
  Excel and PowerPoint then open students' files in Protected View with
  macros blocked, and Windows warns before running a downloaded program. A
  file that can't be marked is reported; the download carries on.
- New Quiz submissions have no attachments (the files stay inside New
  Quizzes); the run says so and suggests `painter quiz export --uploads`.

### Several files at once

By default Painter downloads 4 files at a time (`--jobs`; in the window,
Settings › Files to download at once). While the files of one assignment
download, Painter already lists the next assignment's submissions, so
there is no pause between assignments. Within an assignment the largest
files start first.

What changes with more than one at a time:

- Each student's lines (the "submitted" line and their files) are printed
  together once all their files are in, so students finish in any order.
  When a student's lines belong to an earlier assignment than the last
  heading printed, the heading is repeated with "(continued)". Each
  assignment ends with `[id] done: N file(s)`, plus how many failed.
- `manifest.csv` and the Excel log are in the same order as a one-at-a-time
  run.
- If Canvas starts rate-limiting, every download waits, not only the one
  that was refused. At the end of a run where that happened (or where
  Painter slowed down before the limit ran out), a line on stderr gives the
  totals: `Canvas rate limiting during this run: 2 request(s) refused,
  waited 7s; paused 10s to stay under the limit; lowest remaining 12 (4
  file(s) at a time).` Runs without it print nothing extra, so comparing a
  few runs at different `--jobs` shows where the limit starts.
- Ctrl+C once stops after the files in progress (a large file stops
  part-way and is not kept); the manifest and log are still written and a
  rerun picks up where it left off. Ctrl+C twice stops at once.

Use `--jobs 1` for the old behaviour, or a lower number if Canvas reports
rate limiting or the network is slow.

### Run time

Every download ends with how long it took and how much it fetched:

```
Finished in 3 min 42 s: 412 new file(s) (1.20 GB, 5.5 MB/s), 3 already here, 1 failed; 4 files at a time.
```

("Stopped in …" after a Ctrl+C.) The time runs from the start, listing
included, to the end. Data and speed count only files fetched this time:
files already in the folder are skipped, so a rerun into the same folder is
much faster. To compare worker counts fairly, download into a new folder each
time. The Excel log's Run Summary sheet records the same figures (run time,
also in seconds, new data, also in MB, average speed, files at a time, and
any rate limiting), so each run's log is a record you can compare later.

`manifest.csv` has one row per attachment, including failures, with a
`status` column: `downloaded`, `cached`, `failed: <reason>`, or with
`; extract failed` added. Each row also has the student's effective due date
(`due_at`, `due_source`), `submitted_at`, `attempt`, `late`, `late_by`,
`seconds_late` (Canvas's own figure) and the `timezone` the times are shown
in; the Grade screen reads these for late penalties. Each run merges its rows into the existing manifest
(a file fetched again replaces its row), so a run of one assignment doesn't
erase the others. If any file fails, the run still finishes and exits with
status 1.

The Excel log (needs openpyxl) has four sheets: Files (one row per
attachment), By Student, By Section and Run Summary. Counts are formulas over
the Files sheet, so they follow any rows you sort, filter or delete there.
Failed files are listed but not counted as downloaded.

All CSVs Painter writes are UTF-8 with a BOM, so Excel shows accented names
correctly.

## painter roster

```
painter roster roster.csv --base-url URL --course 12345 [--section SPEC ...] [--student SPEC ...] [--assignment ID ...]
```

One line per student per section, sorted by last name. Columns: Student Full
Name, Student Canvas ID, Student First Name, Student Last Name, Instructor
Last Name, Section Name, Section Canvas ID. A section with several teachers
lists their surnames separated by "; "; TAs are used only for a section with
no teacher.

## painter organize

```
painter organize FOLDER --roster roster.csv [--to DIR] [--section SPEC ...] [--dry-run]
```

Sorts a folder of student sub-folders (or an `--out` folder of assignment
folders) into one folder per section, using a CSV from `painter roster`. It
needs no Canvas access.

| Option | Meaning |
|---|---|
| `--roster FILE` | the roster CSV (required) |
| `--to DIR` | copy into this folder instead of moving in place |
| `--section SPEC` | only these sections (repeatable) |
| `--dry-run` | show where everything would go; change nothing |

Every section in the roster gets a folder, except a course-wide default
section. A student folder or `--flat` file is matched by the Canvas ID in its
name (`Last-First_884321`, or Canvas's own bulk-download names such as
`lastfirst_884321_...`), and failing that by the student's name (letters
only, so punctuation and spacing don't matter). Anything unmatched, or
matching several students, is left in place and reported. Each run writes
`organize_log_<time>.csv`.

## painter grades new

```
painter grades new --base-url URL --course 12345 [--assignment ID] [--section SPEC ...]
                   [--label NAME] [--prefix short|full|instructor]
                   [--ay YY] [--term N] [--no-term] [--dir DIR] [--force]
```

Writes one grade file per section (default: every section), with each
student's name and Canvas ID filled in. Files for a New Quiz can be made (for
notes), with a warning: posting them is refused unless you allow it (see
[New Quizzes](#new-quizzes-are-refused) under `painter grades post`).

### File names

A grade file is named `<prefix>-<base>[-<AY>-<semester>].txt`:

| Part | What it is | Example for section "A1-8", assignment "DATE Scenario", AY27-1 |
|---|---|---|
| prefix | always there; from the section (`--prefix`) | `A1` (short, the default), `A1-8` (full), `A1-Rhoades` (instructor) |
| base | the assignment name, or what `--label` gives | `DATE-Scenario` |
| AY and semester | optional; left out with `--no-term` | `-27-1` |

So the default is `A1-DATE-Scenario-27-1.txt`; with `--prefix full --no-term`
it is `A1-8-DATE-Scenario.txt`. Names are made safe for Windows: characters
such as `: / ? *` are dropped, spaces become `-`, and the base is cut to 40
characters. The instructor prefix uses the section's teacher's surname (a TA
only where there is no teacher), and just the short prefix when a section has
neither.

The prefix comes from the section itself. A Canvas section name such as
`AI105    A1 8  - RHOADES, H` has the course code in front and the
instructor behind; both are left out, so short is `A1` and full is `A1-8`.
The course code is recognised as the word every section in the course starts
with, or a course-number shape such as `AI105`.

Names never clash. When chosen sections would share a prefix (A1 5 and A1 8
are both "A1"), every one of them uses the longer form (`A1-5`, `A1-8`; with
the instructor style `A1-5-Hicks`), so no file is named differently from the
others; if even that is shared, the section ID is added. Names that differ
only in capitals count as the same, as they do on Windows.

| Option | Meaning |
|---|---|
| `--assignment ID` | fills in the assignment's title and id; without it they are left blank |
| `--section SPEC` | only these sections (repeatable) |
| `--label NAME`, `--base NAME` | the base of the file name (default: the assignment name; required without `--assignment`) |
| `--prefix STYLE` | the section part of the file name: `short` (default), `full` or `instructor` |
| `--ay YY`, `--term N` | academic year and semester (default: read from the course's term name) |
| `--no-term` | leave the academic year and semester out of the file names (`--ay`/`--term` are then not needed) |
| `--dir DIR` | where to write the files (default: current folder) |
| `--force` | overwrite existing files |

`instructor=` in the file is the section's teacher (TAs only where there is
no teacher), and `course=` is the course the file was made for (see
[Grade file format](#grade-file-format)). An existing file is never overwritten without `--force`. What a
file is for comes from its contents, not its name, so renaming a grade file
never changes what is posted.

## painter grades post

```
painter grades post FILE... --base-url URL [--course 12345] [--dry-run] [--yes]
                            [--allow-duplicate-comments] [--unsafe-allow-new-quiz]
                            [--log-dir DIR]
```

Checks every file against Canvas and shows what would change; nothing is
posted if any file has an error (exit status 2). Then it asks for
confirmation (`--yes` skips it; without a terminal `--yes` is required), posts
each file with one bulk request, reads the grades back and verifies them.
Lines starting with `!` are **worth a check**: the grade can be posted, but Canvas
may read it differently from what you meant. They never block. Examples: `95` on a
percent assignment (Canvas reads a number without `%` as points), a grade above
the points possible, a number on a letter-graded assignment, a rubric out of 75
on an assignment out of 100 (66/75 posts as 66 of 100), and a late student when
the course has Canvas's own late policy on. Each says how the grade will be read.

Each run writes `grade_post_log_<time>.csv` next to the first file (or in
`--log-dir`), kept up to date as each file is sent and checked.

Every kind of grade is checked: points, percentages (against the points
possible), letters and GPA names, and pass/fail. The log's `result` is
`verified`, `wrong` (Canvas holds something else) or `couldn't check` (Canvas
couldn't be read, so the grade may or may not be there); the last two count as
problems. It also has the score as entered and the final score, and `note` says
when Canvas's own late policy took points off, which isn't a problem.

If the connection drops, the grades already sent are read back when Canvas
answers again. If it doesn't, that file's rows say `couldn't check`, and the
files after it aren't sent. Posting the same files again is safe: comments
already on Canvas are skipped.

| Option | Meaning |
|---|---|
| `--dry-run` | check and show the plan; post nothing |
| `--yes` | post without asking |
| `--allow-duplicate-comments` | post a comment even if the same text is already on the submission |
| `--unsafe-allow-new-quiz` | post to New Quiz assignments anyway (see below); `--yes` does not imply it |
| `--log-dir DIR` | where the post log goes |

### New Quizzes are refused

A grade file for a New Quiz assignment is an error, so nothing is posted
(exit status 2). A grade posted through the API replaces the score New
Quizzes calculated, and a later regrade or a score entered in SpeedGrader can
overwrite it, or be overwritten by it, so the gradebook and the quiz may
disagree. Grade New Quizzes in SpeedGrader. Painter will post per-question
scores once Canvas offers an API for them.

To post anyway, pass `--unsafe-allow-new-quiz` for that run. The plan then
shows a note on each New Quiz file instead of the error, and every row of the
post log for those files has `new_quiz_override` set to `yes`. No setting or
environment variable turns this on, and `--yes` does not imply it.

### Grade file format

The whole format in one page: [painter/formats/grade-file.md](../painter/formats/grade-file.md),
or `painter format grade-file`.

One assignment and one section per file:

```
[ASSIGNMENT]
title=DATE Scenario
id=280869
course=24463

[SECTION]
title=A2-8
instructor=Rhoades
id=27440

[STUDENT]
name=Doe, Jane
id=884321
grade=9
comments=Clear analysis. Tighten the
  recommendation section next time.
```

- `id=` may be the Canvas user ID, SIS user ID or login. If it is blank the
  student is found by name (every word of the name must appear in the Canvas
  name, so "Jane Doe" and "Doe, Jane" both work); if both are given they must
  agree.
- `grade=` is whatever Canvas accepts for the grading type (points, 85%, A-,
  pass/complete...). `EX` or `excused` excuses the student. Blank sends only a
  comment.
- `comments=` may continue onto following lines. Blank sends only a grade.
- Unused `[STUDENT]` blocks are ignored.
- `course=` is the Canvas course ID. `grades new` writes it; files made
  before it existed don't have it and still work. A file whose `course=`
  differs from `--course` is refused, so it can't be posted to another
  course. `--course` is optional: without it the course is the file's
  `course=`, else the one the section is in.
- A comment line can't start with a `[STUDENT]` key (`name=`, `id=`,
  `grade=`, `comments=`, in any capitals and with spaces before the `=`, such
  as `Grade = 0 because…`): the file would read it as that field. Nor can it
  be a block header on its own, such as `[Note]`. The window refuses to save
  such a comment; put a word before it ("The grade = 0 because…").
- Indenting the lines after `comments=` is optional and isn't sent to Canvas.
- Any other line Painter doesn't know is an error, with its line number.
  Files with or without a byte-order mark, and with Windows or Unix line
  endings, all work; Painter keeps whichever the file has when it saves.
- A comment already on the submission word for word is not posted again, so a
  rerun doesn't duplicate comments. "Replaces existing grade" is only flagged
  when the value really changes (9 and 9.0 are the same).

## painter quiz export

```
painter quiz export --base-url URL --course 12345 --assignment ID [--section SPEC ...] [--student SPEC ...]
                    [--by-section] [--out DIR] [--no-answers] [--uploads] [--no-course-export]
                    [--timeout SECONDS] [--dry-run]
```

Exports one quiz into its assignment folder under `--out` (the folder
`painter download` uses for that assignment).

| Option | Meaning |
|---|---|
| `--assignment ID` | the quiz's assignment ID (required) |
| `--section`, `--student` | whose answers are kept |
| `--by-section` | a folder per section, each with its students' answers and its own copy of the content |
| `--out DIR` | output folder (default `./submissions`) |
| `--no-answers` | content only |
| `--uploads` | also download File Upload answers linked from the answers report |
| `--no-course-export` | skip the Common Cartridge course export (the slowest part) |
| `--timeout SECONDS` | how long to wait for each Canvas job (default 900); a rerun resumes a job that timed out |
| `--dry-run` | read the quiz and show how each question converts and where files would go; write nothing, start no job |

Every output folder gets:

| File | What it is |
|---|---|
| `<Quiz>_student-answers.csv` | Canvas's New Quizzes "student analysis" report; with filters only the selected students' rows are kept |
| `<Quiz>_new-quiz.json` | every question, choice, answer and feedback as the New Quizzes API returns them, plus the settings |
| `<Quiz>_qti.zip` | a QTI 1.2 package built from that JSON, in the Classic Quizzes layout Canvas imports |
| `<Quiz>_qti-report.csv` | one line per question: converted or not, and why |
| `<Quiz>_course-export.imscc` | a Common Cartridge export of the quiz's assignment, kept only if it really holds the quiz |

- The answers report's columns are undocumented, so rows are matched to
  students by value: whichever column best matches the roster's Canvas IDs,
  then SIS IDs, logins, names. The unfiltered report is deleted once split.
- Converted to QTI: multiple choice, true/false, multiple answer, essay, file
  upload, numeric, matching, fill in the blank (typed and drop-down), and
  stimuli (as text). Ordering, categorization, hot spot and formula questions
  have no Classic equivalent and stay in the JSON only. Questions drawn from
  an item bank can't be exported (the API returns only the bank's name).
- A Classic Quiz is exported with Canvas's own QTI export; student answers are
  only implemented for New Quizzes.
- `--uploads` saves files linked from the report into
  `<Quiz>_uploads/<Last-First>_<id>/` with `uploads_log.csv`. Only links to
  your Canvas host or Instructure's file stores, over https, are fetched;
  anything else students typed is ignored. New Quizzes has no API for these
  files, so this is best effort; `painter quiz uploads` is the reliable route.
- Canvas jobs are never started twice: report and export job IDs are saved in
  the quiz folder (`.quiz_export_state.json`) as soon as Canvas returns them,
  and a rerun resumes them. If another report is being generated (Canvas
  answers 409), the run waits for it.

Exit status: 0 everything delivered; 1 the answers or the course export were
not delivered (the reason is printed; rerun to resume a job); 3 none of the
selected students has the quiz.

## painter quiz uploads

```
painter quiz uploads --base-url URL --course 12345 --assignment ID [--section SPEC ...] [--student SPEC ...]
                     [--by-section] [--out DIR] [--profile DIR] [--channel chrome|msedge|chromium]
                     [--connect URL] [--headless] [--signin-timeout SECONDS] [--page-timeout SECONDS]
                     [--delay SECONDS] [--limit N] [--dry-run]
```

Opens each submitted student in SpeedGrader in a real browser (needs
Playwright) and saves their File Upload answers as
`<Quiz>_uploads/<Last-First>_<id>/Q<n>__<file>`, with `uploads_log.csv`.
Files are matched to students by quiz session ID, not by name. Reruns skip
files already saved.

| Option | Meaning |
|---|---|
| `--assignment ID` | the New Quiz's assignment ID (required) |
| `--section`, `--student`, `--by-section`, `--out` | as for `quiz export` |
| `--profile DIR` | browser profile that keeps you signed in (default: a local, not synced app-data folder; on Windows `%LOCALAPPDATA%\painter\browser-profile`). Keep it private |
| `--channel` | installed Chrome (default), Edge, or Playwright's Chromium |
| `--connect URL` | attach to a browser you started with `--remote-debugging-port` |
| `--headless` | hide the window (only once the profile is signed in) |
| `--signin-timeout SECONDS` | how long to wait for you to sign in (default 600) |
| `--page-timeout SECONDS` | how long to wait for each student's quiz (default 45) |
| `--delay SECONDS` | pause between students (default 1) |
| `--limit N` | only the first N students (alphabetical), for a trial run |
| `--dry-run` | list who would be visited; open no browser |

The first run opens the browser; sign in to Canvas there (SSO, CAC, 2FA as
usual) and the run carries on once Canvas loads. If sign-in hangs (CAC
certificate prompts often never appear in a browser Playwright starts), start
the browser yourself and attach to it:

```
"C:\Program Files\Google\Chrome\Application\chrome.exe" --remote-debugging-port=9222 --user-data-dir=C:\canvas-browser-profile
painter quiz uploads ... --connect http://localhost:9222
```

Exit status: 0 done; 1 some students or files had problems (see the log);
3 no submitted students to visit.

## Quiz drafts: painter quiz new, validate, show

```
painter quiz new [TITLE] --library DIR [--from-export FILE]
painter quiz validate DRAFT...
painter quiz show DRAFT
```

A quiz draft is a New Quiz written in Painter, kept as a folder in your
**quiz library**: a folder you choose (in the window, Settings › Quizzes).
Each draft folder holds `quiz.json`. Drafts hold no student data, so the
library can live on OneDrive or in git. These commands work offline; nothing
is sent to Canvas by these; pushing is `painter quiz push` (next section).

- `painter quiz new TITLE --library DIR` makes a blank draft. The folder name
  comes from the title (`Hamlet: Act 3` → `hamlet-act-3`, then `-2`, `-3`…).
- `--from-export FILE` makes a draft from a `<Quiz>_new-quiz.json` written by
  `painter quiz export`, so a quiz exported in an earlier term can be reused
  without Canvas. A TITLE given as well replaces the exported title.
- `painter quiz validate` lists, for each draft, what must be fixed before a
  push (`x`) and what is only worth knowing (`i`). Exit status: 0 nothing to
  fix, 1 something to fix, 2 a file can't be read.
- `painter quiz show` prints the settings and one line per question.

| Option | Meaning |
|---|---|
| `--library DIR` | the quiz library folder (must already exist) |
| `--from-export FILE` | start from a `painter quiz export` file instead of a blank quiz |

Painter can edit every kind of question Canvas's API can create. What it can't
(stimuli, item-bank questions, and a question that uses something Painter
doesn't model) is kept as it came from Canvas, marked "kept as is", and goes
back unchanged. Anything Canvas sends
that Painter doesn't model is kept in the file too, so nothing is lost.

`quiz.json` is plain JSON, sorted and indented so changes are easy to see in
a diff. You can edit it by hand; `painter quiz validate` checks the result.
Its format is in [painter/formats/quiz.md](../painter/formats/quiz.md), or
`painter format quiz`.

## Pushing a quiz: painter quiz diff, push

```
painter quiz diff DRAFT --course ID
painter quiz push DRAFT --course ID [--dry-run] [--yes] [--overwrite-canvas-changes]
                  [--recreate-deleted] [--delete-with-attempts]
```

The first push makes the quiz in the course (unpublished); later pushes update
it. Painter keeps a record per course in the draft's `.canvas/` folder of
what it sent and what Canvas held afterwards, so it can tell apart what was
changed in the draft from what was changed in Canvas since the last push. In
the window it is **Push to Canvas…** in the quiz editor, with the same plan.

The plan groups every question (and the quiz's settings) by what happened,
and says what changed in words, for example "the question text: “Third”
became “Third, with a new final sentence.”", "the points: from 1 to 5" or
"the due date: from Mon 30 Nov 2026, 23:59 to Tue 1 Dec 2026, 23:59" (in
your computer's time zone):

- **Changed in Painter**: edited in the draft only. Pushed.
- **Changed in both Painter and Canvas**: each side's edits are listed ("In
  Painter: …", "In Canvas: …"). Canvas's version is kept unless you choose otherwise (or
  `--overwrite-canvas-changes`); then the draft's is sent and the Canvas edits
  are lost.
- **Changed in Canvas only**: the draft hasn't changed. Kept as Canvas has it
  unless you send the draft's version back.
- **Sent, but not checked**: the last push was interrupted before Painter could
  read these back, and Canvas doesn't hold exactly what was sent. Canvas may
  have tidied the text, or someone may have edited it. Kept as Canvas has it
  unless you send the draft's. What Canvas does hold as sent isn't listed at all.
- **New in Painter**, **Removed from the draft**, **Deleted in Canvas**, **Only in
  Canvas**, **Not pushed** (a kind the API can't create), then the
  other steps (gradebook group, images, access windows, order).

In the window each question changed in Canvas (or on both sides) has three
answers: **Leave for now** (what a push does if you say nothing), **Use Canvas's
version** (in your draft), or **Send the draft's version** (to Canvas). The quiz's
settings have the same three, and so does the order of the questions when it was
changed in Canvas; a question deleted in Canvas can be removed from the draft, and
one made in Canvas can be added to it. **Update my draft (N)** makes the changes
you took from Canvas: it writes the draft on this computer and sends nothing, and
**Undo** puts the draft back as long as it hasn't been edited since. Categories,
bank origins and the draft's own image files are kept. If the question's category
splits its points evenly, taking points from Canvas turns the split off, and says
so. Then the draft is compared again, and what's left can be pushed. **Compare with
Canvas**, beside Push to Canvas in the editor, opens the same screen just to look.

After a push, everything sent is read back; anything Canvas holds differently
is reported by question and in words ("Q3 'Discuss': Canvas holds a different
question text from what was sent").

If Canvas stops answering partway, the push says what was done and where it
stopped, and pushing again does only what's left; a question Canvas made
although its answer was lost is recognized, not made twice. Canvas can unpublish
a published quiz when it's updated: Painter publishes it again at the end, also
when a later step failed, and if Canvas can't be reached then, the next push's
plan has "publish the quiz again".

| Option | Meaning |
|---|---|
| `--dry-run` | show the plan; change nothing |
| `--yes` | push without asking |
| `--overwrite-canvas-changes` | replace what was changed in Canvas (or in both) with the draft's version |
| `--recreate-deleted` | add again the questions deleted in Canvas |
| `--delete-with-attempts` | remove questions taken out of the draft even after students have taken the quiz |

`painter quiz diff` shows the same plan and exits 0 when Canvas matches the
draft, 1 when they differ, 2 when something was changed in both or the draft
has something to fix.

## Rubric files: painter rubric

```
painter rubric check FILE...
painter rubric new TITLE --folder DIR [--id ID] [--points N] [--start codes|instructor|empty]
painter rubric show FILE
painter rubric try FILE CODE...
```

A rubric is a list of **categories**, each with **codes**: one deficiency
each, and what it costs. Grading with a rubric (in the window)
means picking codes for each student; Painter adds up the points, applies the
caps, and writes the comment. Rubrics hold no student data.

`painter rubric check` reads each file and lists what stops grading with it
(`x`) and what is only worth knowing (`i`). Exit status: 0 every rubric can be
graded with, 1 one has problems, 2 a file can't be read. It reads both
Painter's format and the browser grader's (files with `"schemaVersion": 1`),
which Painter keeps reading as they are.

`painter rubric new` makes a rubric file in the rubric folder given by
`--folder` (Settings › Rubrics in the window), named from the title: `--start codes` (the default)
gives one category worth the total, for deduction codes; `--start
instructor` gives a category scored by points typed while grading and an
off-the-top Administrative category, as the rubrics graded that way have;
`--start empty` gives no categories. `--id` sets the rubric's id (default:
from the title); grading sessions, records and saved notes are kept by it, so
it is fixed once the rubric is used. `--points` is the total (default 100).
Write the rest in the window's Rubrics screen.

`painter rubric show` prints the rubric one line per category, subcategory,
code and rule, with its version. Exit status 1 if it can't be graded with yet.

`painter rubric try` scores a pretend student with the codes given, by the
Grade screen's own rules, and prints the comment the student would get:
`A4` ticks a code (one more occurrence for a per-occurrence code), `A4x2`
sets a count, `-A4` takes it off, and `A4=1.5` or `A4=1.5:note` enters an
instructor code's points. Choosing one code of an exclusive group clears
the others, as while grading; what was cleared or refused is listed. Put
`--` before the codes when the first starts with `-`. Exit status 1 if a
code isn't one or the codes can't go together.

**How a score is worked out**, in this order:

1. Each chosen code takes its points: a **fixed** amount; **per occurrence**
   (times the count, up to its maximum count and maximum points); or
   **instructor-entered** (points typed while grading, with a note).
2. A code that **covers** others makes them moot (`B1` "Email missing"
   covers `B2-B10`): they're ignored, with a note while grading.
3. **Subcategories** cap their codes; a subcategory without a cap (such as
   "Miscellaneous") is capped only by its category. Codes can also sit
   straight in a category, beside its subcategories.
4. Each **capped category** loses at most its value (its cap). A code that
   **zeroes the category** sets it to 0.
5. **Off-the-top** categories have no value: their points come off the
   total of the capped categories. Whether a category is capped or off the
   top is one setting on the category.
6. **Adjustments** for one student come last: points taken off (a late
   penalty) or added (a bump), each with a reason, which goes in the comment.
7. The total never goes below 0. Added points can take it above the
   rubric's total; that's allowed, with a warning on the student.

**Rules between codes:**

- An **exclusive group** allows one of its codes: choosing one clears the
  others (partial or full; occasional, frequent or excessive).
- A **shared limit** caps how many times its codes may be charged together.
  It is "one per item" without tracking items: with three research items,
  each missing (A1) or lacking a citation (A4) but not both, `A1` + `A4` may
  be charged at most 3 times between them. Going over is refused while
  grading, and the limit's note is shown with the codes.
- **Former codes** (the browser grader's `codeMapping`) are accepted when
  typed and when an old comment is read back.

**The comment** is one line per code, then the adjustments:

```
Score: 47.5/75
A1 Missing research item (x2): -7.50
A11 Other Part 1 issue: entry not identifiable: -1.25
B1 Email missing: -10.00
Adjustments:
Late submission (1 day): -0.50
Strong presentation: +3.00
Good effort.
```

Lines are added when a cap or a zeroed category changes the points ("Part 2:
Spear Phishing Email: deductions capped at 10.00."), and the instructor's
note goes last. A group member's own codes and adjustments come under
"Individual adjustments:" instead. Painter can read such a comment back into
the codes, counts and points that produced it.

**Painter's format** (`"schema": "painter.rubric/1"`) is described key by key,
with an example, in [painter/formats/rubric.md](../painter/formats/rubric.md);
`painter format rubric` prints it. A file whose version line is missing is read
as version 1, with a warning. A file in a newer version isn't opened: update
Painter first.

**The rubric's version** is a fingerprint of what scoring and the comment use:
the total, the deduction rules, each category's id, name, scoring and cap,
subcategories, exclusive groups and limits, and each code's id, name,
subcategory, deduction, covers, flags and former codes. Grading sessions and
records keep the version they were graded with, and a session offers the new
rubric when the version changes. Titles, notes, descriptions, examples,
notes for graders, tags, objectives, test cases and retired codes don't
change the version.

Keys Painter doesn't know are kept when it saves. In the browser grader's
format the same things are called `mode` (`once`, `per`, `custom`),
`deduction`, `maxCount`, `maxPoints`, `absorbs`, `zeroesCategory`, `flag`,
`offTop`, `subcaps` (a subcategory with `"misc": true`, or one worth the
whole category when the others already add up to it, shares the category's
cap), `requiresComment` and `codeMapping`. It has no shared limits.

## File formats: painter format

```
painter format
painter format rubric|grade-file|quiz|class-list
```

Without a name, lists the files that can be written by hand or by another
program, and whether they hold student information. With a name, prints that
format's document: every key, the rules that are easy to miss, and an example.
The documents are in [painter/formats/](../painter/formats/README.md), which also
lists the files only Painter writes. `painter format rubric > rubric-format.md`
saves one to give to someone, or to a model that will draft a rubric.

## Exit status

| Code | Meaning |
|---|---|
| 0 | done (also a dry run, nothing to post, or answering no at the prompt) |
| 1 | finished with problems: some files failed, grades not verified, quiz answers missing or the course export unfinished |
| 2 | bad input: wrong or misplaced options, a `--section`/`--student`/`--assignment` that matches nothing, errors in a grade file, `--yes` needed without a terminal |
| 3 | nothing matched: none of the selected students has the quiz |
| 4 | Canvas could not be used: bad token, no permission, not found, down or unreachable |
| 5 | local setup: `CANVAS_API_TOKEN` not set, a package (openpyxl, playwright) or the browser missing, a file that can't be written, the quiz library folder missing |
| 6 | failed, cause unknown: a crash report is saved and its path printed |
| 130 | interrupted with Ctrl+C |

## Stopping a run, errors, rate limits

- **Ctrl+C**: the first press asks the running task to stop at its next safe
  point. A download still writes its manifest and log, `organize` its log,
  grade posting finishes the file it is posting and writes its log, and saved
  Canvas jobs stay saved so a rerun resumes them. Exit status 130. A second
  Ctrl+C stops at once.
- **Unexpected errors** print one line and save the full details to
  `crash_<time>.txt` in Painter's local app-data folder (on Windows
  `%LOCALAPPDATA%\painter\logs`); the path is printed. `--debug` prints the
  details instead. Tokens and signed download links are taken out first; a
  report can still name a student, so look before sending it to anyone.
- **Canvas errors** say which kind: a rejected token (401), no permission
  (403), not found (404), or Canvas down. Only a 404 is reported as "not found".
- **Rate limits**: requests are sequential; throttled responses (429, or 403
  "Rate Limit Exceeded") are retried with backoff capped at 60 s, honouring
  Retry-After; requests slow down before Canvas's budget runs out; background
  jobs are polled at a growing interval capped at 30 s. A write (posting
  grades, starting an export) is retried only when it was throttled, never
  after a server error.

## Old options to new commands

The old single command with mode flags was replaced by subcommands in phase 4.

| Old | New |
|---|---|
| `--list-assignments` | `painter list assignments` |
| `--list-sections` | `painter list sections` |
| `--list-students` | `painter list students` |
| (no mode flag: download) | `painter download` |
| `--roster-csv FILE` | `painter roster FILE` |
| `--organize DIR --roster FILE` | `painter organize DIR --roster FILE` |
| `--organize-to DIR` | `painter organize ... --to DIR` |
| `--make-grade-files` | `painter grades new` |
| `--assignment-label NAME` | `painter grades new --label NAME` |
| `--grade-file-dir DIR` | `painter grades new --dir DIR` |
| `--post-grades FILE` (repeatable) | `painter grades post FILE...` |
| `--export-quiz` | `painter quiz export` |
| `--quiz-uploads` | `painter quiz export --uploads` |
| `--export-timeout SECONDS` | `painter quiz export --timeout SECONDS` |
| `--browser-uploads` | `painter quiz uploads` |
| `--browser-profile DIR` | `painter quiz uploads --profile DIR` |
| `--browser-channel NAME` | `painter quiz uploads --channel NAME` |
| `--connect-browser URL` | `painter quiz uploads --connect URL` |

Everything else (`--assignment`, `--section`, `--student`, `--out`,
`--by-section`, `--flat`, `--tz`, `--dry-run`, ...) keeps its name, but now
belongs to the commands that use it.

## The window: painter-gui

Downloading submissions, making grade files, writing rubrics, grading with a
rubric, posting grades and writing quizzes also run in a window. So does asking a
model for help, which is only there. Everything else (roster CSV, organizing by section, quiz export, quiz uploads) is on the
command line only.

```
pip install -e .[gui]
painter-gui
```

**Connect (Settings).** On first run, give your Canvas address and an access
token. Tick "Remember on this computer" to keep the token in Windows
Credential Manager (never in a file). You can save several tokens, each with
an optional name and expiration date; pick one from "Saved tokens", and use
Remove to forget an expired or invalid one. A saved token that has expired,
or expires within 7 days, shows a warning when you pick it. If
`CANVAS_API_TOKEN` is set, it is offered in the same list; you can still pick
a saved token or type a new one. The address, the last course, the token
last used (by its id, not the token), folders and download options are
remembered in `%LOCALAPPDATA%\painter\settings.json`. Settings (top right)
comes back here; the button is highlighted while you are on this page, and
pressing it again ("Close settings") returns to your courses.

If the settings file can't be read, Painter starts with defaults, says so, and
writes nothing to it until you choose: **Replace with defaults** (the damaged
file is kept beside it as `settings.damaged-<date>.json`), **Try again**, or
**Open folder**.

**Colours** mean one thing in every message, badge and mark: green is done or right,
yellow is worth a check, raspberry is a problem, and news is plain. There is always
an icon and words too. (Yellow is also the colour of main buttons and of what's
selected.)

**Messages.** A bar under the top bar, on every screen, has news that belongs to
no one screen: grading that isn't saved, errors, and grade posts and quiz pushes
finishing while you're elsewhere. The most serious shows first; "2 more" and
**Next** show the others, and ✕ closes one. An unexpected error is shown there
too, with **Copy details** and **Open logs folder**. A message that your grading
isn't saved can't be closed: it goes when the grading is saved. After you connect,
it also offers to check any grade post or quiz push that an earlier run of Painter
never saw confirmed; checking only reads.

Settings › **Grade files** holds the defaults for naming new grade files (the
prefix, and whether the academic year and semester are added) for courses
where you haven't chosen yet in Build grading templates, and "Ask before saving
changes to a grade file" (on at first). Two greyed-out boxes, the due date and
points possible in the preview, are placeholders for later; the preview
doesn't ask Canvas for anything today.

Settings › **Downloads**, folded under "Advanced", has "Files to download at
once" (1-8, 4 at first) and "Requests to Canvas at once" (1-12, 8 at first).
The second covers everything Painter asks Canvas for, over all tasks together
(lists, grades, quiz pushes), because Canvas's limit is per token; files don't
count, as they come from a separate file store. It applies from the next task.
The next download uses the value set when you press
Download; Settings can't be opened while a download runs. 1 downloads one
file at a time, in order. Lower it if Canvas reports rate limiting. On
Windows it also has **Mark files downloaded earlier…**: choose a folder of
files downloaded before Painter marked its downloads, and every file in it
is marked once.

Settings › **Models** lists the models Painter can ask for help: on this computer,
on your network, or at a service. **Ask a model** uses them.

- **A connection** is a service's address and how to sign in. The address is its
  API address, such as `https://models.example.edu/v1`, or
  `http://localhost:11434/v1` for a model on this computer. An unencrypted `http`
  address on another computer needs a tick to say you trust the network. The
  request format is the one most local model servers use (chat completions).
- **The key** is kept in Windows Credential Manager, never in a file, and is sent
  only to the address it was saved for: change the address and it has to be
  entered again. Painter doesn't follow a service that redirects elsewhere. It can
  come from an environment variable instead, whose name has to start with
  `PAINTER_KEY_`. "Goes in" is the header the service expects it in.
- **A model** is added under its connection, by name; **Get the list** asks the
  service which it has. You have to say whether it is **approved for PII**.
  Student information will only go to models marked Yes, and the answer holds for
  that address: if it changes, the question comes back. Painter can't check the
  answer for you. The context window is filled in if the service gives it.
- **Test** sends one fixed sentence, shown under the list, and nothing else. It
  shows the answer, the time and the tokens, or what went wrong. **Stop** works at
  any time, but the model may still finish what it was doing.
- **Advanced** has how long a silence to wait for (300 seconds at first) and extra
  headers some services need. Those are kept in `settings.json`, so one that looks
  like it holds a key is refused.

Settings › **Prompts** has the folder your saved prompts are kept in, a text file each
(see **Ask a model**).

**Choose a course.** Courses where you are a teacher or a TA, current term
first, with a filter by name, term and role. Under the list, a button for
each task (Download submissions, Build grading templates, Rubrics, Grade student
submissions, Post grades, Quizzes, Ask a model) opens it for the chosen course, as the sidebar does. A
TA can do whatever their Canvas role allows; when Canvas refuses something,
the window says so.

**Searching lists.** Every list you choose from has a search bar: the
assignments, the sections (by section name or instructor), the students under
"Choose individual students" (by name, SIS ID, login or Canvas ID), and the
saved grade files in Post grades. Type any words in any order; Esc or ✕
clears it. "Select all" then reads "Select all shown" and picks only what
matches, and a note says when something you chose is hidden by the search
("1 chosen not shown"); it stays chosen.

**Download submissions.**
1. Tick assignments. New Quizzes are listed but can't be ticked: their file
   uploads come via `painter quiz uploads`.
2. Pick sections (chips), add anyone else by name or ID ("Also include"), and
   open "Choose individual students" to leave someone out of a chosen section
   (the same as `--exclude`).
3. Choose the folder and the layout: "A folder per student" or "Flat: one
   folder", plus "A folder per section" (on by default; a line under it shows
   the result, such as Assignment › Section › Student › files). Choose
   whether to unpack archives. "More options" has earlier attempts, the Excel
   log and the time zone. The default folder is `submissions/` inside the
   Painter folder, which `.gitignore` keeps out of git; the window warns if
   you pick a folder inside the Painter folder that git would not ignore.

"Select all" above the section chips chooses every section at once (it
becomes "Clear all" when every section is chosen). Each chip shows the
section's instructor, and the "Instructor" list shows only that instructor's
sections; "Select all for <name>" then picks all of theirs. Sections chosen
earlier stay chosen while hidden, and a note says how many. If Canvas
doesn't list instructors to you, there is no filter.

While you choose, the window counts the files a download would fetch. The
running screen shows one progress bar for the whole download, filled by the
percent of files done, and under it an **Assignments** list with a bar for
each assignment: "waiting", "listing submissions…", "12 of 30 files",
"✓ 30 files", or "stopped at 12 of 30", with failures in the warning colour.
The list scrolls past six assignments. Several files download at once (see
Settings › Downloads), so assignments overlap: the next one is listed while
the current one downloads. With one file at a time, a thinner bar also shows
the student being downloaded. A clock under the file count shows the time since you pressed Download, and
the finished screen has a run-time tile with the new data, the average speed
and the files at a time. If Canvas refuses requests as over its rate
limit, or Painter has to slow down to stay under it, a yellow banner appears
and stays for the rest of the run, with the running totals (requests
refused, time waited, lowest remaining allowance) and the number of files
at a time; the finished screen repeats it. Use it to pick Settings ›
Downloads › Files to download at once: the highest number that doesn't
bring the banner up. The screen also shows each rate-limit pause as it
happens, every file (✓ downloaded, ↺ already here, ✕ failed) and, folded, the
same log the command line prints. "Stop" stops cleanly: files in progress
stop part-way and are not kept, the manifest and log are written, and running
again picks up where it left off (with one file at a time the button reads
"Stop after this file"). The finished screen lists what failed and why, and
opens the folder, Excel log and manifest.

When the download finishes, "Details: lateness and submissions" gives one
line (how many submissions, how many late and the longest, how many
submitted more than once) and opens to two tables: one row per assignment,
and one per student with the section, when they submitted, how many
submissions Canvas has from them, how late (or "excused") and how many
files. The student table sorts by any heading (latest first to start) and
has "Late only". It comes from the same rows as the manifest and Excel log;
scores are not shown. The progress bar starts at 0% and fills as files
arrive.

**Saved course data.** So screens open at once, Painter keeps the last
assignment list, roster and per-student file counts for each course on this
computer, and shows them straight away. A small tag by each says how old it
is: "✓ Up to date · checked 2 min ago", or "⟳ From 3 days ago · checking…"
while Painter asks Canvas in the background (the list updates in place; what
you ticked stays ticked), or "● From … · not checked yet", or "⚠ Couldn't
confirm" if Canvas could not be reached. A value is rechecked automatically
when it is older than 10 minutes (assignments and file counts) or 1 day
(rosters). The small ↻ button beside a tag checks with Canvas right now.
Changing which sections or students are chosen never asks Canvas again; the
counts are worked out from what is already saved. The course list on the
Choose-a-course page has the same tag (1 hour) and its own Refresh link.

The files live in `.painter-cache/` inside the Painter folder (or in
`%LOCALAPPDATA%\painter\cache` if Painter is installed elsewhere), one
folder per kind: `assignments/`, `rosters/` (student names and IDs, kept apart
from everything else) and `filecounts/`. They are in `.gitignore`, as is
`submissions/`. Grades and grade comments are never saved: they are asked for
each time and forgotten when Painter closes. Settings has "Clear saved course
data" to delete these files; downloaded submissions are not touched.

**Buttons** that use the beige colouring lighten or darken slightly when the
pointer is over them.

**Build grading templates.** Tick one or more assignments and one or more sections
(each list has "Select all"), and Painter writes one blank file per section
for each assignment, with every student's name and Canvas ID filled in. The
same "Instructor" filter narrows the sections.

File names follow the rules in [File names](#file-names), set in box 3:
- **File name** (a column in the assignment list) is the base, filled in with
  the assignment's name. Double-click it to change it for one assignment;
  clear it to go back to the name. It is cleaned for disk as you type.
- **Starts with** picks the prefix: the short section (A1), the full section
  name (A1-8), or the section and instructor (A1-Rhoades). A prefix is always
  there.
- **Add the academic year and semester** puts `-27-1` on the end. Painter
  fills them from the course's term name (as the command line does); when the
  name doesn't say (e.g. "Fall 2026") type them in, like `--ay 27 --term 1`,
  or untick the box.
- **These files will be made** lists the exact names before anything is
  written, including any section that had to use its full name to avoid a
  clash.

All of these are remembered for each course. A course you haven't set yet
starts from the defaults in Settings › Grade files. By
default they go in `grade-files/<course code>/` inside the Painter folder, which
`.gitignore` keeps out of git because filled-in files hold grades (outside a
checkout: `Documents\Painter\grade-files`). A file already there is kept
unless you tick "Replace files that already exist", so grades you have typed
in are never overwritten. "Saved to" takes any folder (Browse…); Painter
remembers it for that course, warns if it is inside the Painter folder where
git could commit it, and Post grades lists the files there too. "Use
Painter's grade-files folder" goes back to the default. Two chosen
assignments never get the same base: the later one gets its assignment ID
added. This is the window's version of `painter grades new`.

**Rubrics.** Write and check the rubrics you grade with, without editing
JSON (see [Rubric files](#rubric-files-painter-rubric) for what a rubric
holds). It works offline.

1. The first time, choose a **rubric folder** (also Settings › Rubrics), or
   use the `Rubrics` folder Painter offers beside the quiz library. If the
   folder is missing later, the screen says so; Painter never uses another.
2. The list shows each rubric with its points, categories, codes, file and
   id, and its status: Ready, N problems, or Can't be read (with why). "In
   use" means an assignment is set to grade with it or grading has used it;
   "Browser grader file" marks the old format; "Same id as another rubric"
   warns that two files would share grading sessions and saved notes.
   **Duplicate…** makes a copy for another term (its id with the term moved
   on, e.g. AY27-1 to AY27-2; the copy names its source and gets its saved
   notes). **Rename…** changes the title and file name, never the id, and
   assignments set to the file follow it. **Delete** moves the file to
   `_deleted` in the rubric folder; nothing is removed. **Draft with a model…**
   asks a model for a first version (see **Ask a model**).
3. **New rubric**: a title, an id (suggested as the course number, academic
   year and semester, then the title, e.g. `AI105-AY27-1-lab-4` for the
   course open in the window; at most 60 characters; fixed once the rubric
   is used), the total, and how it starts: one
   category for deduction codes, instructor-scored categories with an
   off-the-top Administrative category, or empty.
4. **The editor.** The outline takes most of the row: Rubric settings, then a
   rounded card per category (dashed for an off-the-top category) holding
   its subcategories and codes, with a line between subcategories and a
   fainter one between codes, their points, and a mark on anything with a
   problem (● stops grading, ▲ worth a look). Click a row to choose it. Drag
   to reorder, or press Alt+Shift+↑/↓ (Alt+↑/↓ moves the selection); moving
   a code onto another subcategory moves it there. Under the outline,
   **Category**, **Subcategory** and **Code** add after what is chosen; a
   new code gets the
   next free code, never one deleted before. **Duplicate**, **Move to…**
   (another category: the code gets the next code there and keeps its old one, so
   old comments still read) and **Delete** act on the selection; deleting a
   subcategory keeps its codes, and a category must be empty first.
5. The chosen item's form, at most a third of the row, shows only what
   applies (labels above their fields): a code's name,
   subcategory, deduction (fixed, per occurrence with its limits, or
   instructor-entered with its range), what it covers (`B2-B10, B12`, with
   the codes it means), whether it zeroes the category or flags the student,
   its description, example and note for graders, and tags and objective for
   reports. A category's form holds its scoring (within its value, or off
   the top), its cap and its rules: **one of** groups and **at most,
   together** limits, as chips of codes. Points take at most two decimals;
   an empty box means none.
6. **Checks run as you type**: under the field they're about, and all of them
   in **Problems** underneath (click one to go to it): red for what stops
   grading, yellow for what is worth a look, and a green line when there is
   nothing of either kind. A rubric with problems saves, but can't be graded
   with until they're fixed.
7. **Try it**, the tab beside **Edit**, grades a pretend student with the rubric
   as it is at that moment, saved or not, by the Grade screen's own rules: type
   or tick codes, add adjustments, and see the total, each category, and the
   comment as it would be written (**Copy**). It follows every edit, and the
   tab shows the score while you're editing. A code that no longer fits (deleted,
   or covered by another now) comes off, and Painter says so. The right side
   takes up to half the row while Try it is open.
   - **Save as case…** keeps the pretend student and its score as a **test case**
     in the rubric file. Every edit and every save checks the cases: **Changed**
     says what moved (60 → 58.50) and offers **Accept** if you meant it;
     **Broken** names a code that is gone. **Load** puts a case back on the
     pretend student. Cases never stop a rubric from being graded with, and they
     don't make a new version. `painter rubric show` says how many there are.
8. **Save** (Ctrl+S); Undo and Redo (Ctrl+Z, Ctrl+Y) go back step by step.
   Leaving with changes asks first, and a file changed by another program
   since it was opened asks before it's overwritten. A browser grader file
   is saved in Painter's format as `<name>.painter.json` beside it, and
   assignments set to the original can move to the new file.
9. **In use**, a banner says where. Grades already given never change, and a
   grading session offers the new version when you go back to it; but the
   id, closing gaps in code numbers, moving codes between categories and
   deleting categories are locked (**Duplicate instead** makes a copy).
   **Close the gaps in code numbers…** (in Rubric settings) numbers each
   category's codes 1, 2, 3… with a preview first, and saves straight away.
10. **Model assistance**, in the top bar while a rubric is open, puts a conversation
   with a model beside the editor. Ask about the rubric, or for a change to it. The
   model gets the rubric as it is when you send, saved or not, with Painter's rubric
   format; **Model and files** shows what else it gets and which model it is.
   - A changed rubric in the answer is marked in the outline at once, and **nothing
     changes until you accept it**. A row says New, Changed, Removed, Reordered or
     where the code moves to; choose it to read each change, old and new. Use ✓ or ✕
     on the row (**Accept** or **Dismiss** beside it), or **Accept all** or
     **Discard** above the outline. After ✓ or ✕ the next suggestion is chosen and comes
     to the same place, so you can go through them without moving the mouse.
   - Undo takes back each acceptance in one step, and what you undo is suggested
     again. Nothing is written to the file until you save.
   - Codes keep their numbers even if the model numbered them again: Painter knows a
     code by its name, then its description, then its number. A new code gets the next
     free number when you accept it. A removed one is retired. One that moves to
     another category gets a number there, and its old one still reads in old comments.
   - What you change yourself while the model answers isn't undone by its answer. The
     rubric's id and test cases always stay.
   - While the rubric is in use, codes can't move between categories and categories
     can't be removed; those rows say so, and the rest can still be accepted.
   - If the answer leaves out more than half of your codes, Painter warns that it may
     be only part of the rubric.
   - The conversations about a rubric are in the list at the top of the panel, and in
     Ask a model. **Full window** carries on with this one there, where **Show the
     changes in the rubric** on a rubric's card brings you back. One model answers at a
     time, in the panel or in Ask a model.
   - In a window narrower than 1500 pixels the task pane folds to icons while the panel
     is open, and in a small one the chosen item's form goes under the outline.

The quiz library and rubric folders should be folders of your own. If one is
inside Painter's own folder, Settings and its screen say so, because updating or
reinstalling Painter could remove what's in it.

**Grade student submissions.** Grade a section's grade file against a rubric
(see [Rubric files](#rubric-files-painter-rubric)), then post it with
Post grades. It works without connecting; the course comes from the file.
1. Pick the grade file (Painter's grade-files folder and any folder chosen
   for a course are listed; "Choose file…" takes any other) and the rubric
   (the files in the rubric folder, Settings › **Rubrics**, or "Choose
   file…"). The rubric folder is its own folder; when there's none yet and a
   quiz library is set, Painter offers a `Rubrics` folder beside it. The
   rubric is remembered for the assignment. **Edit** opens the chosen rubric in
   the editor and comes back here with both still picked.
   **Resume grading**, at the top, picks up the grade file and rubric you
   graded last.
2. **Start grading** opens your saved grading for that file and rubric, or
   starts it. A file that already has grades offers to **rebuild** the
   grading: from the latest grading record (exactly, groups and time
   included), then from each comment in the file. A student is restored only
   when the codes give back exactly the grade and comment in the file; the
   rest are listed with the reason and left not started. The first time a
   rubric is graded with, if its codes have gaps (A1, A3, A4), Painter offers
   to close them first; after that codes stay as they are, because they go
   into comments. If another rubric file has the same id, Painter says so
   first. If the rubric file
   changed since you started, Painter asks whether to grade with the new
   version (codes it no longer has are dropped, and listed) or keep the copy
   the grading started with.
   Late penalties already decided stay decided: a rebuilt student is never
   penalized a second time for the same lateness.

   Your grading is **saved as you go**. If the file is in use for a moment
   (OneDrive, a scanner), Painter tries again by itself. If it still can't be
   saved, a message says so on every screen, with **Save now** and **Save a
   copy…**, and a safety copy is kept in `%LOCALAPPDATA%\painter\recovery`
   until a save works. Leaving or closing then asks first (Try again, Save a
   copy, leave without saving, or stay), and the next time you start grading
   that file, Painter offers the safety copy if it's newer.
3. The Grade screen has four panes:
   - **Students:** how many are done, and each student's score and state
     (not started, in progress, done, review, needs fix), or the grade
     already in the file.
   - **Submissions:** the selected student's downloaded files, found by the
     Canvas ID in their folder name (or file names, for a flat download), and
     the first one shown. Painter looks for the grade file's assignment in the
     folder you chose for the course, then the folder of the last download,
     then the course folders in the default download folder. When you grade
     one assignment from another's submissions (a separate grading
     assignment), the pane lists the course's downloaded assignments: pick
     one. **Change folder…** takes a course folder, or an assignment, section
     or student folder, which is then used as it is. Either choice is
     remembered for the assignment. **Refresh** looks again
     after another download. Lock files (`~$…`), `Thumbs.db` and hidden files
     aren't listed; an unpacked archive is listed as its folder, and one that
     wasn't unpacked lists its files (choosing one opens a marked copy in a
     temporary folder).
     - Shown in the pane: PDF; images (fit to the pane, or actual size);
       audio and video (click the picture, or ▶, to play or pause; **−10**
       and **+10**, left of the bar, go back or forward ten seconds; the
       speed button plays at 1×, 1.25×, 1.5× or 2×, voices at their pitch,
       and Painter keeps the speed for the next recording and the next time;
       click the bar to go there, or drag it: playback pauses while you drag
       and plays on where you let go; with the player clicked, space plays or
       pauses and ←/→ go back or forward five seconds; in a narrow pane the
       time moves to the bar's tooltip and the speed button hides, the speed
       still applied); text and code, read only (the first 5 MB); CSV and
       TSV (the first 5,000 rows). **Open terminal**, beside **Open folder**,
       opens a terminal in the file's folder.
     - **Which file opens first:** the first file in the list, unless a rule
       says otherwise. Right-click a file › **Open files like this first**
       for this assignment: by its type (PDF files, Videos, Word documents…),
       by its name (Painter suggests a pattern such as `*report*`, leaving out
       the student's name and numbers), or both. **Open first…** under the
       list orders or removes this assignment's rules; Settings › Rubrics ›
       **Submissions: open first** holds the default for all assignments,
       tried after the assignment's own. The first rule that matches one of
       the student's files wins; among several matches, the one nearest the
       student's folder, then the largest, then by name. Under the list,
       "Opened first: … (rule: …)" says which rule chose it.
     - **Open in default app** is offered only for Word, Excel and
       PowerPoint files (which open in Protected View, macros blocked, since
       downloads are marked), and for PDF, images, audio and video. Scripts,
       programs, web pages and unknown types never are: **Open folder** shows
       them where they were downloaded. Painter never runs a student's file.
     - **Hide submissions** (above the summary) hides the pane; **Pop out**
       moves it to a window of its own, for a second screen; closing that
       window, or **Dock**, puts it back. Painter remembers whether the pane
       is hidden.
     - **Layout** (Settings › Rubrics › Grade screen layout): **Side by
       side** puts the four panes in columns, for windows about 1,366 pixels
       wide or more (best from about 1,600); **Stacked** puts students, rubric and score in a row
       with the submissions full width underneath (file list beside the
       viewer, the file's name centred over it), for narrower screens such as
       a laptop with display scaling (down to about 1,100 pixels); **Grid**
       puts students and the rubric in the top row and the submissions and
       score underneath (the file list beside the file when the pane is about
       600 pixels wide or more, above it when narrower), also down to about
       1,100 pixels. Drag the lines between panes to resize them.
       Scroll down to the submissions if the window is short.
   - **Rubric:** a row per code: click anywhere on it (or its tick box) to
     choose it or take it off, or count occurrences with − and +; an
     instructor-entered code then asks for the points and a note. "?" shows the description and an example. Rows say what applies:
     "Only one of …", "Shares 3 with …" (a shared limit, whose note is listed
     above the codes), "Covered by …". **Quick entry** takes codes typed in
     one go: `A4` ticks (or adds one occurrence), `A4x2` sets a count, `-F6`
     removes; former codes work too. **Adjustments** take points off (a late
     penalty) or add them (a bump), each with a reason.
   - **Saved notes.** An instructor-entered code's note, and an adjustment's
     reason, suggest saved notes as you type; **★** beside it lists them (with
     their points), then **☆ Save this note** and **Manage…** (change or
     delete). Choosing one fills it in as if typed; its points fill the
     points only when they're empty. Saved notes are kept by rubric and code
     in `_notes/<rubric id>.json` beside the rubric file, not in a session, so
     a note saved in one section is offered in every section and assignment
     graded with that rubric (and travels with the rubric on OneDrive or in
     git). Saving a note that names a student in the grade file asks first.
     Saving never changes the rubric or its version.
   - **Who takes off late points?** The first time you grade in a course, a
     banner asks whether Canvas does. If it does, Painter suggests no late
     penalties for that course and doesn't ask about them when you mark a student
     done, so nobody loses the points twice. If you handle it in Painter, it
     works as below. When connected, Painter reads the course's own setting and
     says once if it disagrees with your answer. Change the answer under
     **Policy…**; Apply asks first if you haven't answered.
   - **Late penalties.** For a student who submitted late, a **Late** card in
     the score pane shows when they submitted (and which attempt), when it was
     due and whose due date that is (everyone's, a section's, the student's
     own), how late, and what the late policy suggests. **Nothing is taken
     off until you choose:** **Apply −7.50** adds it as an adjustment ("Late 1
     day (submitted …, due …)"), **Other amount…** asks for the points and a
     reason, **No penalty…** asks why (kept with the grading record, not in
     the comment). The decision and the times it was based on are kept with
     the student and in the grading record. In "Whole group" scope a decision
     goes to each late member, each with their own lateness.
     - The times come from the download's `manifest.csv`, offline. **Check
       Canvas** (when connected) reads them again, read only, to catch a
       resubmission; a decision made before a new attempt is flagged.
     - **Policy…** sets the policy for the course, or for this assignment
       only: none, a percent of the rubric's total or points per day (or
       hour) late, at most so much, a grace period, whether part of a day
       counts as a whole one, and a zero after so many days.
     - Until a policy is set, Painter suggests **10% of the rubric's total per
       day late** (part of a day counts as a day), with no cap short of the
       total. Apply takes it off the top of the student's score.
     - If the course has **Canvas's own late policy** turned on, Check Canvas
       says so: Canvas may take points off again when grades are posted.
     - **Late (N)…** above the panes lists every late student with the times,
       the suggestion and the decision; each row is decided on its own (there
       is no "apply to all"). A late student shows "late 1 day" in the list.
   - **Score:** the total, a bar per category, problems to fix, review flags
     and warnings (such as a total above the rubric's), the comment exactly
     as it will be written (Copy), and the note at its end.
   - **Groups.** **Group students…** under the list turns on tick boxes
     (clicking a row ticks it); **Make group** groups the ticked students as
     "Group 1", "Group 2", … If one of them is already in a group, the others
     join that group instead. If more than one of them already has codes or a
     note, Painter asks whose grading the group starts from (or blank); point
     adjustments always stay with each student. A group member shows "Whole
     group" and "Only <name>": codes ticked for the whole group apply to every
     member; the other choice adds codes and adjustments for that student
     alone, under "Individual adjustments" in their comment. Marking one
     member done marks the group done.
   - The score pane's group card has **Rename**, **Ungroup**, and each member
     with **Remove**. A student taken out of a group keeps the group's codes
     (added to their own) and both notes, and is graded on their own from then
     on; they need marking done again. A group left with one student is
     ungrouped.
   - A grade file doesn't say who was grouped. After a rebuild from the file,
     students with exactly the same codes are listed as likely groups, and
     **Regroup** on the banner groups them again; it groups a set only if
     every member's comment stays exactly as it is in the file. A rebuild from
     a grading record restores the groups as they were.
4. **Mark done and go to next** (Ctrl+Enter) refuses while the student has a
   problem, including a comment line the grade file would misread. For a late
   student with no penalty decided, it asks first: apply the suggestion,
   another amount, or no penalty. Alt+↓ and
   Alt+↑ move between students; `/` jumps to quick entry.
5. Everything is saved as you go (in `grade-files/_sessions/`, which git
   ignores), with the time spent on each student while the window is active
   (it stops after 2 minutes without a key press or click). The **section
   summary** across the top counts the students marked done. On the left:
   the average, median, standard deviation and range, each in points and as
   a percentage of the rubric's total; the time spent (all students); the
   **time left at your pace** (the median time of the students marked done,
   a group counting once, times those still to grade; shown after three are
   done); and the most common code (hover for the full list). On the right, a row per
   category: its letter and name, the average in points (the category with
   the smallest share of its points in dark yellow), the code most students got
   there, and a dot per student from 0 to the category's points with a tick
   at the average. An off-the-top category shows the average taken off (for
   example −2.5, or 0) and how many students it was taken off for. Hover a category for its
   subcategories. **Hide** folds it to one line (average, SD, range,
   flagged, time left); Painter remembers the choice.
6. **Export grades…** writes the done students' grades and comments into the
   grade file; everyone else is left exactly as they are, and nothing is
   written while a done student has a problem. If another program changed the
   file meanwhile, Painter asks before writing over it. **Post these grades**
   then opens Post grades with the file. **Edit rubric…** saves your work, opens the
   rubric in the editor, and on the way back starts the grading again, which
   offers the new version if the rubric changed.
7. After Post grades has posted the file and every grade has been read back,
   Painter keeps a **grading record** of what was posted (in
   `grade-files/_records/`: Canvas IDs, codes, adjustments, notes, scores and
   time, but no names), and offers to delete the working session; the record
   is enough to rebuild it.
8. **Settings › Saved grading** shows how many working sessions and
   grading records are kept, their size, how many sessions are already posted
   (a record for the same assignment and section was posted after the
   session's last change), and the oldest record, with **Open folder** for
   each.
   - **Delete posted sessions…** removes the sessions already posted; their
     records stay, so each can be rebuilt.
   - **Delete all sessions…** removes every working session. It says how many
     have grading that was never posted: exported grades stay in the grade
     files, but codes, notes and anything not exported are lost.
   - **Delete** *records older than a year / 6 months / 30 days / all
     records* removes grading records posted before then, and the rubric
     copies no remaining record uses. Without its record, a session can
     only be rebuilt from the grade file's comments.
9. **Model assistance**, in the top bar while you grade, puts a conversation with a model
   beside the screen. It can help with the wording of your notes and answer questions
   about the grading. **It can't change a code, points or a grade.**
   - **This student** has a conversation of its own for each student, and one for each
     group graded together (a group whose members change gets another). It changes as you
     move between students, and is made when you send its first message. The model gets
     the rubric and the student's codes, score, comment and note, as they are when you
     send, and nothing about anyone else. What they submitted is offered under **Model
     and files**; it goes only if you add it.
   - **Section** is one conversation for the section. Each message takes along whichever
     student is open; **Everyone done so far** is offered there too. **Share across all
     sections** uses one for the whole assignment, and is remembered for it.
   - These conversations are marked **Contains student information** from the start, so
     only models approved for PII can be used. If you turn that off in the Section
     conversation, adding another student's grading turns it on again.
   - **Grading note**, beside the message box, asks for a wording. The answer appears
     under your note, beside your own words: **Use this wording**, **Edit it**, or **Keep
     mine**. Used, it is as if you had typed it: Ctrl+Z in the note or **Put mine back**
     undoes it, and exporting, posting and rebuilding work as always. For a group it goes
     into the group comment, or into one member's note while "Only…" is chosen. Choose
     **General** to ask a question.
   - **Grade file**, in Section, asks for everyone's comments at once. Add **Everyone done
     so far** first. The notes it words differently are then shown student by student:
     deciding on one goes on to the next, and **Use all** and **Put all mine back** do
     them together. A changed code, points or grade is shown and can't be used. The
     model's own file is never saved over yours.
   - In a narrower window (1366 pixels, say) the panel takes the place of the student
     list and the submissions. A drop-down picks the student, **Pop out submissions**
     puts the files in a window, and the section summary is folded. To make groups,
     close the panel.
10. **After posting**, if you talked with a model about these grades, Painter offers to
   put those conversations on the deletion list in Ask a model. It offers only students
   whose grades Canvas confirmed. The section's is ticked once everyone in it is
   confirmed, and one shared across sections is offered after the last section is
   posted. **Not now** changes nothing, and nothing is deleted until you do it there.

Grading with a rubric replaces the standalone browser grader (the HTML page),
which is retired: its rubric files open in Painter as they are, its grade
files read and post the same way, and its comments are written word for
word (the same checks that compared the two still run against its recorded
results). Its "Back up" files aren't read; rebuild from the grade file
instead.

**Post grades.**
1. Tick files under "Saved grade files" (the grade-files folder, this
   course first, each showing how many students are filled in), or drop or
   choose grade files kept elsewhere. Each is read at once; a file that can't be
   read shows the line and the problem, and must be fixed or removed first.
   When two of the chosen files are for the same assignment and section, a
   warning names them: both would be posted, the later file's grades
   replacing the earlier's. Remove the one you don't mean.
2. **Preview and edit** shows each file as it is saved, without asking
   Canvas: its assignment and section (with IDs), instructor, folder, when it
   was last changed and its size, then one card per student with name, Canvas
   ID, grade and comment. A student with no grade and no comment is shaded
   yellow and marked "No grade or comment"; a card you have changed has a dark
   outline until it is saved. With one file the cards are open; with several,
   "Show N students" opens each.
   - Type a new grade or comment straight into a card. Simple checks show on
     the card (e.g. "9o mixes digits and letters"); Review checks the grade
     properly against Canvas.
   - **Save changes to file…** asks first, then rewrites only those students'
     `grade=` and `comments=` lines; every other line of the file stays
     exactly as it was. "Undo changes" puts the saved values back. Settings ›
     Grade files › "Ask before saving changes to a grade file" turns the
     question off.
   - A comment line that the file would read as something else is refused
     with the reason: one that starts with `name=`, `id=`, `grade=` or
     `comments=`, or one that is a block header such as `[STUDENT]`. Reword
     it (e.g. "Your grade= …" is fine).
   - If another program (Notepad, OneDrive) changed the file after Painter
     read it, saving asks: reload it from disk (your changes here are
     dropped), or write your changes into it (its other changes are kept,
     except these students' grades and comments).
   - Leaving the screen, Back, or "Check against Canvas" with unsaved changes
     asks to save them, discard them, or stay; with the question turned off
     they are saved. Saving is written all the way to disk before Painter
     reads the files again for Review, so **what is posted is always what is
     saved in the files.**
3. "Check against Canvas" reads only. Review shows one card per file: every
   student's grade before and after, the comment, and what is worth a check, in
   yellow (a grade that will change, one Canvas may read differently, a student
   not in the file's section; see [painter grades post](#painter-grades-post)).
   Preview and Grade setup show the same flags where they can: once Painter has
   the assignment's points from Canvas (it saves them with the assignment list). Any error blocks
   posting. Back returns to Preview and edit, which shows any file changed
   on disk in the meantime.
   - A file for a New Quiz is an error (see
     [New Quizzes are refused](#new-quizzes-are-refused)). Review then shows
     the box "Post to New Quiz assignments anyway (unsafe: overrides the
     quiz's own score)". Ticking it checks the files against Canvas again with
     the override; the confirm dialog repeats the warning, and the log marks
     those rows. The box is never remembered: it starts unticked every time
     Review opens.
4. Confirm, and the window posts each file, reads every grade back and shows
   what Canvas has. A log is saved next to the grade files. If some grades
   couldn't be read back, **Check again** compares them with Canvas; it only
   reads. A grade that Canvas's late policy took points off is marked yellow,
   not ✓. For rows that
   didn't take, "Post again" checks just those students against Canvas again
   (so a comment that did arrive isn't sent twice) and asks you to confirm.

**Quizzes.** Write New Quizzes and check every question before they go
to Canvas; **Push to Canvas…** in the editor sends one to the chosen course
(see [Pushing a quiz](#pushing-a-quiz-painter-quiz-diff-push)). Writing works
offline, before connecting to Canvas.

1. The first time, choose a **quiz library folder** (also in Settings ›
   Quizzes). Each draft is a folder in it holding `quiz.json`; see
   [Quiz drafts](#quiz-drafts-painter-quiz-new-validate-show). If the folder
   is missing later (an unplugged drive, OneDrive not synced), the screen
   says so; Painter never uses another folder instead.
2. The list shows each draft with its number of questions, points and a
   status: Ready, N to fix, No questions yet, or Can't be read. Make a new
   draft from a title, or **From an export file…** to start from a quiz saved
   by `painter quiz export`. **Duplicate…** on a draft's row asks for the
   copy's title, then makes a whole copy (every question, setting, access
   window and image) in a folder of its own. The copy isn't linked to the
   original or to any course: pushing it makes a new quiz in Canvas.
   **Delete…** (red) removes a draft permanently, with its questions, images
   and records of what was pushed. It asks twice: first what will go (and the
   courses it was pushed to, whose quizzes stay in Canvas), then a last
   "Delete permanently" / "Keep it". There is no undo and no recycle bin.
3. **The editor.** Questions are cards on the left, numbered Q1, Q2… in
   quiz order; drag them (or use ↑ ↓) to reorder. Once any question has a
   category, the list is grouped under a heading per category (with its
   number of questions and points), in the order of Quiz settings › Points,
   then "No category". The numbers stay the quiz's own, so Q3 can sit under
   the first heading. Dragging reorders the quiz but never changes a
   question's category; set that on the card. **＋ Question** asks what kind (multiple
   choice, multiple answer, true or false, essay, numeric) and which number it
   should be, so "make this question 3" is one step. **Duplicate** and
   **Delete** act on the selected card. **⚙ Quiz settings** holds the title,
   instructions, gradebook group, grading, dates and access windows, time
   limit, shuffling, attempts, access code, IP filter and what students see
   after submitting.
   - **Dates** (available from, due, until) each have a date and a time box
     of their own, in your computer's time zone.
   - **Access windows** open the quiz at other times for some sections, such
     as a second test window: **＋ Add an access window**, then its name, the
     sections it is for (as Canvas names them, separated by commas) and its
     dates. The quiz's own dates then apply to everyone not in a window. A
     push gives each of those sections its own dates in Canvas (one
     assignment override per section), matching sections by name in the
     course being pushed to; a name the course doesn't have is listed in the
     push plan and skipped. Removing a window removes the dates Painter set;
     dates set in Canvas by hand for other sections are left alone, and
     those for a section a window names are replaced (the plan says so). A
     section can be in one window only.
4. The selected card's form shows only the inputs its kind needs: choices
   (A, B, C… with the correct one marked, feedback per choice, and points per
   choice if you want them), accepted numeric answers (exact, within a
   margin, in a range, to a precision), an essay's word limit and notes for
   graders, and so on. Each card starts with its **title**, which names the
   question in the list and in Canvas's build view (students don't see it).
   Feedback and a calculator are folded under "Feedback and calculator".
5. Question text is rich text: bold, italic, underline, sub- and superscript,
   lists, images, **text colour** (A ▾) and **highlight** (Highlight ▾), each
   from a few colours that stay readable, "No colour" / "No highlight", or
   "Other colour…". Colours are saved as Canvas's own editor writes them, so
   coloured text from Canvas opens as rich text too. Text that uses anything
   else (tables, links, other styles from Canvas) is shown and edited as
   HTML, so nothing is lost; the HTML button switches to the source at any
   time. Text you don't touch is saved exactly as it was.
   - **Tab** moves to the next field (title, question, points, category…),
     in the text boxes too; the formatting buttons are skipped (Ctrl+B, I and
     U still work).
   - **Scrolling never changes a value.** A number, drop-down, date or time
     takes the mouse wheel only once you have clicked or tabbed into it;
     otherwise the wheel scrolls the page. This holds on every screen.
6. **Checks run as you type.** What must be fixed before a push is marked ✕
   under the field and counted on the card in the list and at the top; notes
   are marked ⓘ. Checks never stop you saving.
7. **Preview** shows the card roughly as students see it; "Show the answers"
   marks the key, accepted answers, grader notes and feedback.
8. **Save** (Ctrl+S) writes `quiz.json`. Undo and Redo (Ctrl+Z, Ctrl+Y) step
   back through every change since the draft was opened; typing in one field
   counts as one step. Leaving with unsaved changes asks to save, discard or
   stay. If another program changed the file meanwhile, Painter asks whether
   to reload it or save over it.

Question kinds Painter can't edit yet (matching, ordering, fill in the blank,
formula, hot spot, stimuli, item-bank questions) appear as cards marked "kept
as is": you can move or delete them, and they go back to Canvas unchanged.

**One task at a time, except grade posts.** While a download or a check runs,
the other tasks wait. A grade post runs in the background instead: after the
file is sent, Canvas finishes the update as a job of its own, which can take
minutes. The Post and verify screen shows where that job is ("Canvas says:
queued", "running, 40%", the next check) and you can leave it: downloads,
grade files, quiz drafts and posting *other* assignments carry on meanwhile.
A banner at the top of the window says when Canvas confirms; "Show results"
opens the verification, ✕ closes the banner. Posting the *same* assignment
again waits until Canvas has confirmed the first post, and a review checked
before then must be checked again, because it compared against the grades
and comments Canvas had before the update, and could send a comment twice.

Closing the window during a download asks first and then stops cleanly;
during a grade post it asks, then closes once Canvas confirms and the log is
saved.

**Errors** are shown in words on the screen where they happened. Anything
unexpected also saves a crash report under `%LOCALAPPDATA%\painter\logs`
("Copy details" copies its path).

**Ask a model.** A conversation with a model set up in Settings › Models, about
anything, with any files. It works without a Canvas connection, and a model only
ever gets what you send it: it can't open files, use Canvas or change anything in
Painter.

1. Choose a model. Painter remembers the last one you used here.
2. **Add files…** if the question is about some. Text, CSV, Word, Excel and
   PowerPoint files are read as text, and so is a PDF; a picture, or a PDF that is a
   scan, goes only to a model marked in Settings as reading those. A file with
   nothing to read is refused with the reason. The file's name is sent, not its
   folder.
3. Write a message and press Enter or **Send**. Shift+Enter starts a new line, as in
   Claude and ChatGPT. The answer appears as it is
   written. **Stop** keeps what has come. An answer that broke off or reached its
   length limit says so, with **Continue** and **Try again**.

*Saved prompts.* **Saved prompts ▾** under the message box lists yours and the one
that comes with Painter, **Draft a rubric**; an empty conversation shows a few as
buttons. Choosing one fills in the message box, sets the category and, if the prompt
asks for it, lets you pick an assignment and adds its instructions. Nothing is sent
until you press Send, and changing the message doesn't change the prompt.

- `{course}`, `{assignment}` and `{points}` in a prompt are filled in from the open
  course and the assignment. One that isn't known stays as it is; a line under the box
  says what is still to fill in.
- **Save this message as a prompt…** keeps the message in the box, or the last one you
  sent. It goes in your prompt folder, which the first save asks for (later: Settings ›
  **Prompts**).
- A prompt is a text file, so it can be edited, shared and deleted like any other. A
  saved one called "Draft a rubric" takes the place of Painter's. Keep student
  information out of them.

*Changing a message.* **Edit** on a message lets you change it and send it again, with
the same files. What came after it isn't sent any more, but nothing is lost: the
conversation as it was becomes an **earlier version**, listed at the top of the
conversation, to read or to go back to. Its tokens stay in the totals, and Painter
still names a model that received it when that matters for student information.

*What goes with each message.* The service doesn't remember earlier messages, so
the whole conversation goes again every time, with every file ticked under "What the
model gets". Untick a file, or press **Leave out** on a message, and it stays here
but is no longer sent. **See what will be sent** shows the whole of it. If a file
has changed on disk since you added it, **Use the new one** takes it in again.

*Asking for a rubric.* The list beside **Add files…** is the message's **category**:
General, Rubric, or Grade file. For a rubric, Painter adds its rubric format document to the
files and a short header to the message, both shown by "See what will be sent". "What
the model gets" then lists what usually helps: the assignment instructions
(**From Canvas…** reads the points and instructions of an assignment in the open
course, or use a file) and an older rubric. Neither is required. **Draft with a
model…** in Rubrics opens such a conversation. To change a rubric you already have,
open it and use **Model assistance** (see **Rubrics**).

A rubric in the answer gets a card. It says Ready, or how many problems would stop
you grading with it, and what is worth a look, such as a key the model misspelled.
Painter changes nothing the model wrote, except for leaving out the keys only it
writes.

- **Open in the rubric editor** saves it to your rubric folder as a new rubric, with
  an id of its own, and opens it, problems and all. **Save to rubrics** only saves it.
- **Grade with it** is there when it has no problems.
- **Ask the model to fix this** writes a message with Painter's list of problems, for
  you to read and send.
- **Look** shows it as an outline and as written. **Copy** and **Save as…** work for
  any file in an answer.

Each new version gets its own card, so an earlier one isn't lost. **Newest rubric
only** (ticked at first) leaves the earlier versions out of what is sent, so the
model works from the last one and messages stay smaller. A rubric cut off by the
length limit can be read once **Continue** has brought the rest. If you asked under
General, **Read it as a rubric** on the answer does the same.

*From your course.* **Add from your course…** under "What the model gets" adds one of its
grade files, its class list (the whole course or a section), or submissions you have
downloaded: pick the assignment, then tick the students' files. Each turns on
**Contains student information**.

*A grade file in the answer.* Under the category Grade file, a grade file the model
returns gets a card. **Compare with your notes** opens the grading it is about in Grade
student submissions and shows, student by student, the notes it words differently.
Nothing goes in until you say so, and codes, points and grades stay yours. A copy you
save and post yourself has no grading record, so its grading can't be rebuilt.

*Student information.* While **Contains student information** is on, the
conversation can only go to models you marked as approved for PII; the others can't
be chosen. It covers the whole conversation. Painter turns it on, and says why, when
you add a grade file, a class list, or anything from the folders it keeps
submissions and grades in. It can't tell for other files, or for what you type: turn
it on yourself. If something had already gone to a model that isn't approved,
Painter names it. Turning it off asks first.

*Tokens.* Each answer shows the tokens sent and received, and the conversation its
totals. If the service doesn't count them, Painter estimates and says "about". "Next
message" is what the next one would send, beside the model's context window if that
is known. Above 80% of it Painter warns and offers **Leave out older messages** and
**Start fresh** (a new conversation with the ticked files). Above 100% it can't be
sent.

*Titles and pins.* A conversation is called after its first words. Click the title
above it to change it, at any time; Enter keeps the change and Esc drops it. **Pin**
keeps it at the top of the list, and the **Pinned** button over the list shows only
those. Right-clicking a conversation in the list has both.

*Groups.* **Group: none ▾** under the title puts a conversation in a group, or makes a
new one. The list then has a heading for each group, with the tokens its conversations
have sent and received; click a heading to fold it. If the instructions came from an
assignment, Painter offers that assignment's group, or a new one named after it. A
conversation is in one group or none. Right-click a heading to rename the group or
ungroup its conversations; that never deletes any. Conversations from grading go in
their assignment's group by themselves, those about students folded together under
**Students**.

An answer can be copied or saved to a file. Nothing in it is run, and its links and
pictures are never fetched.

Conversations are kept in `%LOCALAPPDATA%\painter\chats`, one folder each, with the
text of the files as sent. That is outside OneDrive and Painter's own folder,
because they can hold student information. Painter never deletes one by itself.

*The deletion list* is the second tab: conversations you mean to delete, until you
do. **Delete later** beside a conversation's name puts it there, as does
right-clicking it in the list. In the tab, tick some and choose:

- **Delete selected** or **Delete all** removes those conversations from this
  computer for good, after asking: their messages and the text of their files. They
  don't go to the Recycle Bin. Anything you saved from them stays, and so does any
  copy a model's service keeps. One that can't be removed (a file in it is open)
  stays on the list with the reason.
- **Clear selected** or **Clear all** takes them off the list and keeps them.

"All" is everything on the list, never every conversation. While the list isn't
empty, a line says how many are waiting each time Painter opens, with a link to it.
