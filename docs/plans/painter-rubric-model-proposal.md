# Painter rubric model (`painter.rubric/1`)

Status (10 Dec 2026): **decided and built in G1** (`painter/rubric/`, commit `165646f` on `feat/grade-contract`). Reference for the format is the manual's "Rubric files" section; this doc keeps the reasoning. Written after reviewing five rubrics in use (AI105 Digital Footprint, AI105 Strategic Proposal, SI105 USMA Dashboard, SI105 Incremental Game Development, SI105 Create an Application).

User direction: keep the category + error-code concept; the implementation is open. Required features: subcategories, mutual exclusion between codes, instructor-entered deductions, a per-category choice between "off the top" and "within the category's value", and arbitrary bump points (taken off or added) with a comment.

## Decisions (10 Dec 2026)

1. **Comment format** stays exactly as the page writes it; bump points that add use the same line shape with `+`.
2. **Item-level rules** (Digital Footprint: A1 vs A4/A6/A7 for the missing item; A6 vs A7 for the same item) are **enforced and shown as exclusive while grading**, with their notes still shown, as **shared limits**.
3. **Subcategory caps adding up to less than the category's cap**, with no codes directly in the category: a **warning**, not an error.
4. **Bump points** (arbitrary points taken off or added, with a required comment) survive the conversion.
5. **A total above the rubric's total after added points** is allowed and posted as is, with a warning on the student.
6. A Painter-format copy of Digital Footprint with its two limits exists for testing only (`tests/golden/rubrics/ai105-digital-footprint.painter.json`); the user doesn't need it.

## 1. What the five rubrics use

| Rubric | Codes | Kinds | Features |
|---|---|---|---|
| Digital Footprint (75) | 85 | 63 fixed, 14 per-occurrence, 8 instructor | subcategories (one category), exclusive pairs and a 3-way group, "covers" with ranges, zeroes-category, review flags, max count, max points |
| Strategic Proposal (75) | 110 | 104 fixed, 1 per, 5 instructor | many small subcategories, a Miscellaneous subcategory per category, codes directly in a category beside its subcategories, partial/full pairs as exclusive groups, `requiresDeduction`/`requiresComment` |
| USMA Dashboard (50) | 55 | 53 fixed, 1 per, 1 instructor | one "section" subcategory per category, a Miscellaneous subcategory (`misc: true`), partial/full pairs, rubric notes, `codeMapping` (former code names) |
| Incremental Game (75) | 21 | all instructor | an off-the-top Administrative category, 0.01 increments |
| Create an Application (75) | 30 | all instructor | same shape as Incremental Game |

**Found while checking them with the page's own validator:**
- **Strategic Proposal doesn't load in the page**: 19 errors. Its Miscellaneous subcategories aren't marked `misc: true`, so each category's subcategories add up to twice its cap; and 15 codes (A16, B41, B42, E13-E23) sit directly in a category that has subcategories. Painter loads it unchanged.
- Dashboard: E9's description repeats D4's ("Companies missing or out of order"); A12 ("validation rules missing for both") overlaps A2 + A3 without an exclusive group or "covers". Content, not model.

## 2. Model

snake_case keys, as in quiz drafts (`painter.quiz/1`).

**Rubric:** `schema` ("painter.rubric/1"), `id`, `title`, `total_points`, `deduction_rules` (`minimum`, `increment`: for instructor-entered points; adjustments follow the increment), `notes`, `categories`.

**Category:** `id`, `name`, `scoring` (`"capped"` with `cap`, or `"off_the_top"`), `subcategories`, `exclusive`, `limits`, `codes`. `total_points` = sum of the capped categories' caps.

**Subcategory:** `id`, `name`, `cap` (omitted = shares the category's cap). Capped subcategories may add up to at most the category's cap; less is a warning. Codes may sit directly in the category.

**Exclusive groups:** lists of codes in one category, any size; choosing one clears the others.

**Shared limits:** `{"codes": [...], "max": N, "note": "..."}` in one category; the codes' counts together (a fixed or instructor code counts 1, a per-occurrence code its occurrences; covered codes don't count) may not exceed `max`. Item-level exclusivity without tracking items. Digital Footprint: `A1 + A4 ≤ 3` and `A1 + A6 + A7 ≤ 3`.

**Code:** `code`, `name`, `sub`, `deduction` (`{"kind": "fixed", "points"}`, `{"kind": "per", "points", "max_count", "max_points"}`, `{"kind": "instructor", "min", "max", "default", "comment_required"}`), `covers` (ranges allowed), `zeroes_category`, `review_flag`, `aliases` (former codes), `desc`, `example`, `note`, `tags`, `objective`. Unknown keys are kept.

**Adjustments:** per student, signed points plus a required reason; in the comment under "Adjustments:" (or "Individual adjustments:"), `reason: -0.50` or `reason: +2.00`.

**Order of scoring:** hundredths; per-occurrence limits; subcategory caps, then the category cap (codes straight in the category count against it); zeroes-category; off-the-top after the capped total; adjustments; the total never below 0, above the rubric's total allowed with a warning.

## 3. Reading the browser grader's files

Painter reads the page's format (`schemaVersion: 1`) as well as its own; the authoring tool will save in its own. Mapping: `mode` once/per/custom → fixed/per/instructor; `maxCount`, `maxPoints`; `absorbs` → `covers`; `flag` → `review_flag`; `offTop` → `off_the_top`; `codeMapping` → `aliases`; `requiresComment`; `notes`. A subcategory shares the category cap when `misc: true`, or when its cap equals the category's while the others already add up to it. The page format has no shared limits.

## 4. As built (G1) — differences from this proposal

- In a package `painter/rubric/` (`model`, `load`, `score`, `comment`, `summary`) rather than one module.
- Messages for everything the page also did are the page's own, word for word (parity tests compare them), including "absorbed by" for covered codes.
- New checks beyond the page: a fixed deduction larger than its cap (warning), instructor min/max/default consistency, former codes clashing with codes, limits naming unknown or other-category codes.
- The page itself is retired (G6); its recorded results stay as the parity goldens (`tests/golden/rubrics/page/`).
