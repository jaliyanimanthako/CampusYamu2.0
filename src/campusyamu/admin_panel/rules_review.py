"""The human gate for A/L rules written by the AI, and the checks that run before it.

A rule decides whether a student may apply for a course, so a wrong one silently hides (or offers) a course.
Two models agreeing is not enough (in 2025/26 both accepted a Law rule that nobody could satisfy), so:

1. carry-over: a section whose requirement text is word for word last year's reuses last year's accepted
   rule (pointed at the new lines and validated again); it beats a different new AI answer;
2. automatic checks on every AI rule: someone must qualify; the grade counts must fit in three subjects;
   someone must be turned away (unless the text says "any three subjects"); a subject the text says the
   three must include must really be required;
3. you approve each remaining AI rule, reading it in plain English next to the handbook text with example
   students. Rules from the code parsers and carried-over rules need no approval. A rejected rule goes back
   to the AI (the next ``--only-open`` run picks it up); an approval stops counting when the rule changes.

Approvals are kept in data/processed/knowledge_graph/rule_approvals.json (backed up by publish, in git).
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

from campusyamu.core import edition, paths

KG_DIR = Path("data/processed/knowledge_graph")
APPROVALS = KG_DIR / "rule_approvals.json"
REQUESTS = KG_DIR / "al_extraction_requests.json"
PROPOSALS = KG_DIR / "al_rule_proposals.json"
CHECK_CACHE = KG_DIR / "rule_check_cache.json"        # automatic-check results per rule version (speed only)
VOLATILE = {"id", "validation_status", "review_status", "confidence", "source"}
ANY_SUBJECTS_RE = re.compile(r"\bany\s+(?:three|3|other|two|one)?\s*(?:other\s+)?subjects?\b", re.I)
INCLUDING_RE = re.compile(r"\b(?:including|must include|should include)\s+(.+?)(?:\s+and the (?:third|other)\b|[.;:]|$)", re.I)


def _load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").casefold())


# --- the requirement text of a unit ---------------------------------------------------------------------
END_RE = re.compile(r"^[-*]?\s*\**\s*(?:Degree Programmes?|Available Universit|Duration|Medium|Location|"
                    r"Fields? of|In addition to that, candidates should have satisfied the following requirements "
                    r"at the G\.C\.E\. \(Ordinary)", re.I)
HEADER_RE = re.compile(r"^(?:#+\s|\**\(?(?:Course Codes?|Proposed Intake)\b)", re.I)


def requirement_lines(request: dict[str, Any]) -> list[dict[str, Any]]:
    """The unit's A/L requirement block: after "Minimum eligibility requirements" up to the degree list."""

    lines = request["evidence_lines"]
    start = next((i + 1 for i, line in enumerate(lines) if "minimum eligibility" in line["text"].casefold()), None)
    if start is None:
        start = next((i for i, line in enumerate(lines) if line["text"].strip()
                      and not HEADER_RE.match(line["text"].strip())), 0)
    out = []
    for line in lines[start:]:
        text = line["text"].strip()
        if END_RE.match(text) or (text.startswith("#") and out):
            break
        out.append(line)
    return out


def requirement_text(request: dict[str, Any]) -> str:
    return "\n".join(line["text"] for line in requirement_lines(request) if line["text"].strip())


def requirement_key(request: dict[str, Any]) -> str:
    """Letters and digits of the requirement block: equal means word for word the same requirement."""

    return _norm(requirement_text(request))


# --- carry-over -----------------------------------------------------------------------------------------
def _remap(rule: dict[str, Any], request: dict[str, Any]) -> dict[str, Any] | None:
    """Point a rule's evidence at the lines of the new section where the same words are."""

    target = _norm(rule.get("evidence_text", ""))
    if not target:
        return None
    lines = request["evidence_lines"]
    best = None
    for i in range(len(lines)):
        joined = ""
        for j in range(i, min(i + 60, len(lines))):
            joined += _norm(lines[j]["text"])
            if target in joined:
                if best is None or j - i < best[1] - best[0]:
                    best = (i, j)
                break
    if best is None:
        return None
    first, last = lines[best[0]], lines[best[1]]
    source = {**(rule.get("source") or {}), "section": request["section_number"], "pdf_page": first["pdf_page"],
              "markdown_line_start": first["markdown_line"], "markdown_line_end": last["markdown_line"]}
    return {**{k: v for k, v in rule.items() if k not in {"id", "validation_status"}}, "source": source}


def carry_over(requests: Sequence[dict[str, Any]], proposals: dict[str, Any], previous_requests: Sequence[dict[str, Any]],
               previous_proposals: dict[str, Any], previous_year: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Reuse last year's accepted rule for every unit whose requirement text is unchanged (units the code
    parsers handle this year keep their fresh result). Returns (proposals, what was carried)."""

    from campusyamu.knowledge_graph import handbook_prose as hp
    from campusyamu.knowledge_graph.al_rule_semantics import equivalent_rule_sets

    previous_results = {r["request_id"]: r for r in previous_proposals.get("results", [])}
    previous_by_targets: dict[tuple, list[dict[str, Any]]] = {}
    for request in previous_requests:
        previous_by_targets.setdefault((tuple(sorted(request["candidate_target_ids"])), request.get("unit_key")),
                                       []).append(request)
    results = {r["request_id"]: r for r in proposals.get("results", [])}
    carried = []
    for request in requests:
        current = results.get(request["id"])
        if current and current.get("extraction_method") == "deterministic":
            continue
        if current and current.get("extraction_method") == "carried_over":
            continue
        key = requirement_key(request)
        match = next((p for p in previous_by_targets.get((tuple(sorted(request["candidate_target_ids"])),
                                                           request.get("unit_key")), [])
                      if requirement_key(p) == key and key), None)
        old = previous_results.get(match["id"]) if match else None
        if not old or old.get("review_status") != "auto_accepted":
            continue
        rules = [_remap(rule, request) for rule in old["rules"]]
        if any(rule is None for rule in rules):
            continue
        old_clauses = [c["id"] for c in match.get("eligibility_clauses", [])]
        new_clauses = [c["id"] for c in request.get("eligibility_clauses", [])]
        if len(old_clauses) != len(new_clauses):
            continue
        rename = dict(zip(old_clauses, new_clauses))
        accounting = [{**item, "clause_id": rename.get(item.get("clause_id"), item.get("clause_id"))}
                      for item in old.get("clause_accounting", [])]
        raw = {"section_id": request["section_id"], "extraction_status": old["extraction_status"], "rules": rules,
               "clause_accounting": accounting, "unresolved_text": old.get("unresolved_text", [])}
        try:
            validated = hp.validate_proposal(request, raw)
        except Exception:                                             # noqa: BLE001  keep the AI result
            continue
        agreed = None
        if current and current.get("rules"):
            try:
                agreed = equivalent_rule_sets(validated, current["rules"])
            except Exception:                                         # noqa: BLE001
                agreed = None
        results[request["id"]] = {
            **{k: v for k, v in old.items() if k not in {"rules", "clause_accounting", "harness", "verification"}},
            "request_id": request["id"], "section_id": request["section_id"],
            "section_number": request["section_number"], "rules": validated, "clause_accounting": accounting,
            "extraction_method": "carried_over", "review_status": "auto_accepted", "review_basis": "carried_over",
            "carried_from": {"academic_year": previous_year, "request_id": match["id"],
                             "extraction_method": old.get("extraction_method"),
                             "replaced_this_years_ai": bool(current and current.get("extraction_method") == "llm_harness"),
                             "this_years_ai_agreed": agreed}}
        carried.append({"request_id": request["id"], "title": request["section_title"], "from": match["id"],
                        "this_years_ai_agreed": agreed,
                        "replaced": current.get("extraction_method") if current else None})
    order = [r["id"] for r in requests]
    merged = {**proposals, "results": [results[i] for i in order if i in results]
              + [r for i, r in results.items() if i not in set(order)]}
    return merged, carried


# --- automatic checks and examples ----------------------------------------------------------------------
@dataclass
class Issue:
    level: str                  # "blocking" (cannot be approved) | "warning" | "note"
    message: str


@dataclass
class Card:
    request_id: str
    title: str
    text: str
    rules: list[dict[str, Any]]
    plain: list[str]
    eligible: list[str] = field(default_factory=list)
    not_eligible: list[str] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    status: str = "pending"     # pending | approved | rejected | stale (approved, then the rule changed)
    review_status: str = ""
    review_basis: str = ""
    fingerprint: str = ""

    @property
    def blocked(self) -> bool:
        return any(i.level == "blocking" for i in self.issues)


def fingerprint(rules: Sequence[dict[str, Any]]) -> str:
    content = [{k: v for k, v in rule.items() if k not in VOLATILE} for rule in rules]
    return hashlib.sha256(json.dumps(content, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def _describe_student(student: Any, named: set[str] | None = None) -> str:
    """'Combined Mathematics S, Chemistry S, Agro Technology* S' (* = a subject this section does not name)."""

    text = ", ".join(f"{subject}{'*' if named is not None and subject not in named else ''} {grade}"
                     for subject, grade in student.grades)
    return text + (f" ({student.stream} stream)" if student.stream else "")


def _required_by_text(text: str) -> tuple[list[str], list[list[str]]]:
    """'including Physics and Combined Mathematics or Higher Mathematics' -> (['Physics'],
    [['Combined Mathematics', 'Higher Mathematics']])."""

    from campusyamu.knowledge_graph.al_clause_parsers import canonical_subject

    required: list[str] = []
    one_of: list[list[str]] = []
    for match in INCLUDING_RE.finditer(" ".join(text.split())):
        for part in re.split(r"\s+and\s+|,\s*", match.group(1)):
            options = [canonical_subject(o.strip(" *")) for o in re.split(r"\s+or\s+|/", part) if o.strip()]
            options = [o for o in options if o]
            if len(options) == 1:
                required.append(options[0])
            elif len(options) > 1:
                one_of.append(options)
    return required, one_of


def check(request: dict[str, Any], result: dict[str, Any], stream: str | None = None) -> tuple[list[Issue], list[str], list[str]]:
    """Automatic checks on one unit's rules, course by course; returns (issues, eligible examples,
    not-eligible examples)."""

    from campusyamu.knowledge_graph.al_rule_semantics import NotEvaluable
    from campusyamu.knowledge_graph.rule_sanity import by_target, grade_total, split

    rules = result.get("rules") or []
    issues: list[Issue] = []
    for rule in rules:
        total = grade_total(rule)
        if total > 3:
            issues.append(Issue("blocking", f"the grade counts in one rule add up to {total} subjects; a student "
                                            "takes three"))
    targets = by_target(rules)
    if not targets:
        if result.get("extraction_status") == "rules_found":
            issues.append(Issue("blocking", "no A/L rule at all"))
        else:
            issues.append(Issue("note", "no A/L rule: the text has no A/L requirement of its own "
                                        f"({result.get('extraction_status')})"))
        return issues, [], []
    names = dict(zip(request.get("candidate_target_ids", []), request.get("candidate_target_names", [])))
    text = requirement_text(request)
    required, one_of = _required_by_text(text)
    examples_yes: list[str] = []
    examples_no: list[str] = []
    for target, target_rules in targets.items():
        label = f"{names.get(target, target)}: " if len(targets) > 1 else ""
        try:
            eligible, rejected = split(target_rules, stream)
        except NotEvaluable as exc:
            issues.append(Issue("warning", f"{label}cannot be tested automatically ({exc}); read the rule carefully"))
            continue
        if not eligible:
            issues.append(Issue("blocking", f"{label}no student qualifies under this rule"))
        if eligible and not rejected and not ANY_SUBJECTS_RE.search(text):
            issues.append(Issue("note", f"{label}every student tested qualifies (no subject restriction): check "
                                        "that the text really allows any subjects"))
        if len(targets) == 1:                         # "including X" is about one course's subjects
            for subject in required:
                missing = [s for s in eligible if subject not in {name for name, _ in s.grades}]
                if missing:
                    issues.append(Issue("warning", f"the text says the subjects must include {subject}, but the rule "
                                                   f"accepts e.g. {_describe_student(missing[0])}"))
            for options in one_of:
                missing = [s for s in eligible if not {name for name, _ in s.grades} & set(options)]
                if missing:
                    issues.append(Issue("warning", f"the text says the subjects must include {' or '.join(options)}, "
                                                   f"but the rule accepts e.g. {_describe_student(missing[0])}"))
        per = 3 if len(targets) == 1 else 1
        from campusyamu.knowledge_graph.rule_sanity import subjects_named

        named = set(subjects_named(target_rules))
        examples_yes += [label + x for x in _pick(eligible, per, named=named)]
        examples_no += [label + x for x in _pick(rejected, per, near=True, named=named)]
    return issues, examples_yes[:6], examples_no[:6]


def _pick(students: Sequence[Any], n: int, near: bool = False, named: set[str] | None = None) -> list[str]:
    """A few varied examples: different subject sets, best grades first (near misses for rejections)."""

    order = sorted(students, key=lambda s: (sum("ABCS".index(g) for _, g in s.grades) * (-1 if near else 1)))
    picked, seen = [], set()
    for student in order:
        names = frozenset(name for name, _ in student.grades)
        if names in seen:
            continue
        seen.add(names)
        picked.append(_describe_student(student, named))
        if len(picked) == n:
            break
    return picked


# --- plain English ----------------------------------------------------------------------------------------
def _grades_sentence(grades: dict[str, Any]) -> str | None:
    counts = [(g, int(grades.get(f"required_{g.lower()}_grades") or 0)) for g in "ABCS"]
    parts, so_far = [], 0
    for grade, count in counts:
        if not count:
            continue
        label = {"A": "A", "B": "B or better", "C": "C or better", "S": "a pass (S) or better"}[grade]
        parts.append(f"{count} {'more ' if so_far else ''}at {label}")
        so_far += count
    if not parts:
        return None
    total = so_far
    note = f" — {total} subjects in total" + (" (MORE THAN THE THREE A STUDENT TAKES)" if total > 3 else "")
    return "Grades: " + ", then ".join(parts) + note


def describe(rules: Sequence[dict[str, Any]]) -> list[str]:
    """The rule set in plain English (how the app will apply it)."""

    lines: list[str] = []
    options: dict[str, list[dict[str, Any]]] = {}
    plain = []
    for rule in rules:
        if rule.get("alternative_group"):
            options.setdefault(rule["alternative_group"], []).append(rule)
        else:
            plain.append(rule)

    def one(rule: dict[str, Any]) -> list[str]:
        out = []
        if rule.get("requirement_type") == "other_admission_requirement":
            return ["Other condition (shown to students, not checked by the app): "
                    + "; ".join(rule.get("conditions") or [rule.get("evidence_text", "")])[:200]]
        if rule.get("eligible_streams"):
            out.append("Stream: " + " or ".join(rule["eligible_streams"]))
        covered = {s for g in rule.get("subject_groups") or [] for s in g.get("subjects", [])}
        covered |= {s for i in rule.get("subject_grade_requirements") or [] for s in [i.get("subject"), *(i.get("alternatives") or [])]}
        required = [s for s in rule.get("subjects") or [] if s not in covered]
        if required:
            out.append("Must take: " + ", ".join(required))
        for item in rule.get("subject_grade_requirements") or []:
            names = [n for n in [item.get("subject"), *(item.get("alternatives") or [])] if n]
            out.append(f"{item.get('minimum_grade', 'S')} or better in " + " or ".join(names)
                       + " (counted once; other clauses use different subjects)")
        sentence = _grades_sentence(rule.get("minimum_grades") or {})
        if sentence:
            out.append(sentence)
        for group in rule.get("subject_groups") or []:
            low, high = group.get("minimum_required") or 0, group.get("maximum_allowed") or 0
            span = f"{low}" if low == high else (f"at least {low}" if not high else f"{low} to {high}")
            out.append(f"{span} subject(s) from: " + ", ".join(group.get("subjects", [])))
        for c in rule.get("selection_constraints") or []:
            kind, names = c.get("constraint_type"), ", ".join(c.get("subjects", [])) or c.get("group_name", "any subject")
            text = {"only_from": f"Every subject must come from: {names}",
                    "minimum_count": f"At least {c.get('count')} subject(s) from: {names}",
                    "maximum_count": f"At most {c.get('count')} subject(s) from: {names}",
                    "required_one_of": f"At least one of: {names}",
                    "prohibited_combination": f"May not take together: {names}",
                    "allowed_combination": f"Allowed combination ({c.get('count') or 'all'}): {names}"}.get(kind, f"{kind}: {names}")
            out.append(text)
        cgp = rule.get("common_general_paper") or {}
        if cgp.get("required"):
            out.append(f"Common General Test: at least {cgp.get('minimum_percentage')}%")
        return out or [rule.get("requirement_type", "rule")]

    for rule in plain:
        lines += one(rule)
    for group, members in options.items():
        by_option: dict[int, list[str]] = {}
        for rule in members:
            by_option.setdefault(int(rule.get("alternative_option") or 0), []).extend(one(rule))
        for number, option_lines in sorted(by_option.items()):
            lines.append(f"{'EITHER' if number == min(by_option) else 'OR'} option {number}:")
            lines += [f"    {x}" for x in option_lines]
    return lines


# --- the cards and the approvals --------------------------------------------------------------------------
def load_approvals(root: Path | None = None) -> dict[str, Any]:
    path = Path(root or paths.PROJECT_ROOT) / APPROVALS
    return _load(path) if path.is_file() else {"schema_version": 1, "editions": {}}


def section_stream(request: dict[str, Any]) -> str | None:
    """The section's own stream when it is one of the five A/L streams (else None: no stream assumed)."""

    from campusyamu.knowledge_graph.al_clause_parsers import canonical_stream

    name = (request.get("stream_id") or "").removeprefix("subject-stream:").replace("-", " ")
    try:
        return canonical_stream(name) if name else None
    except Exception:                                                 # noqa: BLE001
        return None


def cards(root: Path | None = None) -> list[Card]:
    """One card per rule written by the AI in the live edition."""

    root = Path(root or paths.PROJECT_ROOT)
    requests = {r["id"]: r for r in _load(root / REQUESTS)["requests"]}
    results = _load(root / PROPOSALS)["results"]
    approvals = load_approvals(root)["editions"].get(edition.academic_year(root), {})
    # the checks test thousands of students per rule: keep the outcome until the rule or its text changes
    cache_path = root / CHECK_CACHE
    cache = _load(cache_path) if cache_path.is_file() else {}
    fresh: dict[str, Any] = {}
    out = []
    for result in results:
        if result.get("extraction_method") != "llm_harness":
            continue
        request = requests.get(result["request_id"])
        if request is None:
            continue
        key = hashlib.sha256((fingerprint(result.get("rules") or []) + requirement_key(request)
                              + str(section_stream(request))).encode()).hexdigest()[:20]
        if key not in cache:
            issues_, yes_, no_ = check(request, result, section_stream(request))
            cache[key] = {"issues": [[i.level, i.message] for i in issues_], "eligible": yes_, "not_eligible": no_}
        fresh[key] = cache[key]
        issues = [Issue(level, message) for level, message in cache[key]["issues"]]
        eligible, rejected = list(cache[key]["eligible"]), list(cache[key]["not_eligible"])
        card = Card(result["request_id"], request["section_title"], requirement_text(request), result.get("rules") or [],
                    describe(result.get("rules") or []), eligible, rejected, issues,
                    review_status=result.get("review_status", ""), review_basis=result.get("review_basis", ""),
                    fingerprint=fingerprint(result.get("rules") or []))
        decision = approvals.get(card.request_id)
        if decision and decision.get("fingerprint") == card.fingerprint:
            card.status = decision["decision"]                        # approved | rejected (this very rule)
        elif decision and decision["decision"] == "approved":
            card.status = "stale"                                     # approved, then the rule changed
        if result.get("review_status") != "auto_accepted" and not result.get("rules"):
            card.issues.append(Issue("blocking", f"no usable rule ({result.get('review_status')})"))
        out.append(card)
    try:
        cache_path.write_text(json.dumps(fresh, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return out


class UnknownRule(ValueError):
    """No rule written by the AI has this id."""


def decide(request_id: str, decision: str, note: str = "", root: Path | None = None, card: Card | None = None) -> Card:
    """Record your decision and apply it to the rule (approved -> accepted; rejected -> back to the AI).
    Pass the card when it was just built (building all cards takes a while)."""

    root = Path(root or paths.PROJECT_ROOT)
    if card is None or card.request_id != request_id:
        card = next((c for c in cards(root) if c.request_id == request_id), None)
    if card is None:
        raise UnknownRule(f"{request_id} is not a rule written by the AI in this edition")
    if decision == "approved" and card.blocked:
        raise ValueError("this rule fails an automatic check and cannot be approved: " +
                         "; ".join(i.message for i in card.issues if i.level == "blocking"))
    approvals = load_approvals(root)
    approvals["editions"].setdefault(edition.academic_year(root), {})[request_id] = {
        "decision": decision, "fingerprint": card.fingerprint, "at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "note": note, "title": card.title}
    (root / APPROVALS).write_text(json.dumps(approvals, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    proposals = _load(root / PROPOSALS)
    for result in proposals["results"]:
        if result["request_id"] != request_id:
            continue
        if decision == "approved" and result.get("review_status") != "auto_accepted":
            result.update(review_status="auto_accepted", review_basis="owner_approved")
        elif decision == "rejected":
            result.update(review_status="unresolved", review_basis="owner_rejected")
    (root / PROPOSALS).write_text(json.dumps(proposals, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    card.status = decision
    return card


def render(all_cards: Sequence[Card], carried: Sequence[dict[str, Any]] = ()) -> str:
    year = edition.academic_year()
    pending = [c for c in all_cards if c.status != "approved"]
    L = [f"# A/L rules written by the AI — {year}", "",
         f"- {len(all_cards)} rule(s) written by the AI; **{len(pending)} need your decision** "
         f"(make handbook-review YEAR={year.replace('/', '_')})",
         "- Rules from the code parsers and rules carried over from last year (same text) need no approval.", ""]
    if carried:
        L += ["## Carried over from last year (same requirement text)", ""]
        L += [f"- {x['title']}" + (" — replaced this year's AI rule, which " +
                                   ("agreed" if x["this_years_ai_agreed"] else "DID NOT AGREE") if x["replaced"] == "llm_harness" else "")
              for x in carried] + [""]
    for card in all_cards:
        L += [f"## {card.title}  [{card.status.upper()}]", "", "**Handbook says:**", ""]
        L += [f"> {line}" for line in card.text.splitlines() if line.strip()] + ["", "**The rule, as the app will apply it:**", ""]
        L += [f"  - {line.strip()}" if line.startswith("    ") else f"- {line}" for line in card.plain] + [""]
        if card.eligible or card.not_eligible:
            L += ["**Example students** (\\* = a subject this section does not list):", ""]
            L += [f"- ✓ {s}" for s in card.eligible] + [f"- ✗ {s}" for s in card.not_eligible] + [""]
        for issue in card.issues:
            L += [f"- {'⛔' if issue.level == 'blocking' else '⚠' if issue.level == 'warning' else 'ℹ'} {issue.message}"]
        L += [""]
    return "\n".join(L)


__all__ = ["Card", "Issue", "carry_over", "cards", "check", "decide", "describe", "fingerprint", "load_approvals",
           "render", "requirement_key", "requirement_text"]
