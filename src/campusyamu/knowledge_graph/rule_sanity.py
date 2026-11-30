"""Behavioural sanity checks for a course's A/L rule set (no model calls).

Used inside the AI extraction loop (a rule that fails goes back to the model with the reason, like any
validation error) and on the owner's review cards. A valid-looking rule can still be impossible: in 2025/26
two models agreed on a Law rule asking for 5 graded subjects, so nobody qualified.
"""

from __future__ import annotations

import itertools
from typing import Any, Iterable, Sequence

from .al_clause_parsers import AL_SUBJECTS
from .al_rule_semantics import NotEvaluable, Student, evaluate_rules

MAX_UNIVERSE = 18
GRADE_PATTERNS = (("A", "A", "A"), ("S", "S", "S"), ("C", "C", "C"), ("C", "C", "S"), ("C", "S", "S"),
                  ("B", "B", "B"), ("A", "B", "C"), ("A", "S", "S"))
NON_AL_TYPES = {"other_admission_requirement"}


def grade_total(rule: dict[str, Any]) -> int:
    grades = rule.get("minimum_grades") or {}
    return sum(int(grades.get(f"required_{g}_grades") or 0) for g in "abcs")


def subjects_named(rules: Sequence[dict[str, Any]]) -> list[str]:
    """Subjects the rules name, the deciding ones first (required, graded, the start of each list)."""

    first: list[str] = []
    rest: list[str] = []

    def add(names: Iterable[str | None], bucket: list[str]) -> None:
        for name in names:
            if name and name not in first and name not in rest:
                bucket.append(name)

    for rule in rules:
        add(rule.get("subjects") or [], first)
        for item in rule.get("subject_grade_requirements") or []:
            add([item.get("subject"), *(item.get("alternatives") or [])], first)
    for rule in rules:
        for group in rule.get("subject_groups") or []:
            add(group.get("subjects", [])[:6], first)
            add(group.get("subjects", [])[6:], rest)
        for constraint in rule.get("selection_constraints") or []:
            add(constraint.get("subjects", [])[:6], first)
            add(constraint.get("subjects", [])[6:], rest)
    return first + rest


def test_students(rules: Sequence[dict[str, Any]], stream: str | None = None) -> Iterable[Student]:
    """Three-subject results over the subjects the rules name (plus two others), in several grade patterns,
    for each stream the rules mention (and the section's own stream)."""

    named = subjects_named(rules)[:MAX_UNIVERSE]
    # other subjects too, and enough of them that "any three subjects" rules get real students
    fillers = [s for s in sorted(AL_SUBJECTS) if s not in named][:max(3, 8 - len(named))]
    universe = named + fillers
    streams = sorted({s for rule in rules for s in rule.get("eligible_streams") or []} | ({stream} if stream else set()))
    for subjects in itertools.combinations(universe, 3):
        for grades in GRADE_PATTERNS:
            for st in streams or [None]:
                yield Student(tuple(zip(subjects, grades)), st, 60)


def by_target(rules: Sequence[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """A unit can cover several courses (one rule each, e.g. Music / Dance / Drama): rules apply per course."""

    out: dict[str, list[dict[str, Any]]] = {}
    for rule in rules:
        if rule.get("requirement_type") not in NON_AL_TYPES:
            out.setdefault(str(rule.get("target_id") or ""), []).append(rule)
    return out


def split(rules: Sequence[dict[str, Any]], stream: str | None = None) -> tuple[list[Student], list[Student]]:
    """(eligible, not eligible) test students for ONE course's rules; raises NotEvaluable when the rules cannot
    be executed."""

    evaluable = [r for r in rules if r.get("requirement_type") not in NON_AL_TYPES]
    eligible, rejected = [], []
    for student in test_students(evaluable, stream):
        (eligible if evaluate_rules(evaluable, student) else rejected).append(student)
    return eligible, rejected


def sanity_errors(rules: Sequence[dict[str, Any]], stream: str | None = None) -> list[str]:
    """Reasons a rule set cannot be right, worded for the model that wrote it (empty = no problem found)."""

    errors = []
    for rule in rules:
        total = grade_total(rule)
        if total > 3:
            grades = rule.get("minimum_grades") or {}
            given = ", ".join(f"required_{g}_grades: {grades.get(f'required_{g}_grades')}" for g in "abcs"
                              if grades.get(f"required_{g}_grades"))
            errors.append(
                f"A rule's minimum_grades add up to {total} subjects ({given}), but a student sits three. The counts "
                "are cumulative: required_c_grades: 2 with required_s_grades: 1 means two C-or-better plus one more "
                "pass (three subjects); do not count the C grades again in required_s_grades.")
    if errors:
        return errors
    for target, target_rules in by_target(rules).items():
        try:
            eligible, _ = split(target_rules, stream)
        except NotEvaluable:
            continue
        if not eligible:
            name = f" for {target}" if len(by_target(rules)) > 1 else ""
            errors.append(
                f"No three-subject G.C.E. (A/L) result satisfies the rules{name} (every combination of the subjects "
                "they name was tested, with grades from S to A), so no student could apply. Re-read the requirement: "
                "\"N other subjects\" must not be counted again with the subject already graded, and alternatives "
                "('or') must be separate alternative options, not all required together.")
    return errors

__all__ = ["by_target", "grade_total", "sanity_errors", "split", "subjects_named", "test_students"]
