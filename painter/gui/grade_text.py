"""How a planned grade reads on screen (pure functions, easy to test)."""
from __future__ import annotations

from painter.services.grade_files import overlapping
from painter.services.grading import NEW_QUIZ_ALLOWED, GradePlan, GradePlanSet, PlannedGrade


def sent_grade(it: PlannedGrade) -> str:
    if "excuse" in it.fields:
        return "EXCUSED"
    return it.fields.get("posted_grade", "")


def comment_text(it: PlannedGrade) -> str:
    if it.fields.get("text_comment"):
        return it.fields["text_comment"]
    if it.comment_skipped:
        return "Already on Canvas, not re-sent"
    return ""


def plan_meta(plan: GradePlan) -> str:
    a = plan.assignment
    gt = (a.get("grading_type") or "points").replace("_", " ")
    out_of = f", out of {a['points_possible']:g}" if a.get("points_possible") else ""
    sec = (plan.section or {}).get("name") or plan.source.section_title or "no section"
    who = f" · instructor {plan.source.instructor}" if plan.source.instructor else ""
    return f"{a.get('name', plan.source.assignment_title)} · {gt}{out_of} · section {sec}{who}"


def manual_posting(plan: GradePlan) -> bool:
    return bool(plan.assignment.get("post_manually"))


def other_notes(plan: GradePlan) -> list[str]:
    """Notes not shown elsewhere (manual posting and New Quiz have their own banners)."""
    return [n for n in plan.notes if "posted manually" not in n and n != NEW_QUIZ_ALLOWED]


def warnings(plans: GradePlanSet) -> int:
    return sum(len(p.checks) + sum(len(it.warnings) for it in p.to_send) for p in plans.plans)


def summary(plans: GradePlanSet) -> dict:
    items = [it for p in plans.plans for it in p.to_send]
    return {
        "updates": len(items),
        "grades": sum("posted_grade" in it.fields or "excuse" in it.fields for it in items),
        "excused": sum("excuse" in it.fields for it in items),
        "comments": sum("text_comment" in it.fields for it in items),
        "changes": [(it.student, it.grade_before, sent_grade(it)) for it in items
                    if any(w.startswith("replaces existing grade") for w in it.warnings)],
        "flags": [(p.source.path.name, c) for p in plans.plans for c in p.checks] +
                 [(it.student, w) for it in items for w in it.warnings
                  if not w.startswith("replaces existing grade")],
        "assignments": sorted({p.assignment.get("name", "") for p in plans.plans}),
        "sections": sorted({(p.section or {}).get("name", "") for p in plans.plans} - {""}),
        "manual": any(manual_posting(p) for p in plans.plans),
        "new_quizzes": sorted({p.assignment.get("name", "") for p in plans.plans if p.new_quiz}),
        "files": len(plans.plans),
    }


def overlap_text(files) -> str:
    """Words for grade files that cover the same assignment and section, or ""."""
    lines = []
    for group in overlapping(files):
        names = ", ".join(gf.path.name for gf in group)
        g = group[0]
        lines.append(f"{names}: all for {g.assignment_title or g.assignment_id}, section "
                     f"{g.section_title or g.section_id or '(none)'}.")
    if not lines:
        return ""
    return ("<br>".join(lines) + "<br>All of them would be posted: for a student in more "
            "than one, the later file's grade replaces the earlier, and different comments "
            "are all added. Remove the files you don't mean to post.")
