# Planning documents

Plans and decisions behind Painter, kept with the code so work can be picked up
from the repository alone. They mirror the documents in the "Painter" claude.ai
project; when one changes, update both.

| Document | What it is |
|---|---|
| [painter-refactor-status.md](painter-refactor-status.md) | **Start here.** Decisions, the status of every phase, known gaps, and how work is moved onto the Windows machine. |
| [painter-rubric-grading-roadmap.md](painter-rubric-grading-roadmap.md) | Rubric grading G0-G6, as built (complete), and what is still to check on Windows. |
| [painter-rubric-authoring-plan.md](painter-rubric-authoring-plan.md) | Rubric authoring R1-R4. R1, R2 and R3 (Try it) are built; R4 (import and export) is planned. |
| [painter-rubric-authoring-design.md](painter-rubric-authoring-design.md) | Rubric authoring in detail: the structure, the screens, the modules. As built for R1 and R2. |
| [painter-rubric-model-proposal.md](painter-rubric-model-proposal.md) | Why the rubric format (`painter.rubric/1`) is the way it is. The format itself is in `painter/formats/rubric.md`. |
| [painter-code-review-and-architecture.md](painter-code-review-and-architecture.md) | The original review and target architecture (phases 0-4). |
| [painter-question-bank-plan.md](painter-question-bank-plan.md) | The local question bank: stored by type, custom tags, search and filter. Plan for review (15 Dec); refines section 6 of the quiz workbench plan. |

Order of work: the ordered list of pending work is `painter-implementation-list.md`
in the claude.ai project. In short: critical fixes, the recheck of interrupted posts
and pushes, accepting Canvas's changes to a quiz, warning colours, the late-points
question, rubric Try it and the file format documents are done (29 Dec 2026). Next:
asking a model for help from the window, then rubric import and export, then the
question bank. The test against a real course is optional.
