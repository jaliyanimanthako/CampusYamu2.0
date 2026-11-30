"""Comparing a converted handbook with what the project uses now.

Same academic year as the live data → an *answer key* check: the converter's files must give the
knowledge-graph parsers the same input the hand-made files give them.

    tables   parse_tables on the staged files == parse_tables on the live files (line numbers aside)
    body     handbook_prose: same course sections, same target courses, same eligibility clauses
    cut-offs every course × district value equal to z_scores.db

Newer academic year → a *change report* for review: courses and uni-codes added or removed, intake
changes, O/L and aptitude requirement changes, course sections whose text changed, courses the book
says are suspended, and whether the printed cut-offs are already in z_scores.db.
"""

from __future__ import annotations

import difflib
import json
import re
import shutil
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path
from typing import Any

from .body import course_codes
from .cutoffs import DISTRICTS, CutoffTable
from .tables import OL_COLUMNS, Tables

SECTION_HEADING_RE = re.compile(r"^#####\s+(2\.2\.\d+\.\d+)\s+(.*)$")


def _norm(text: str) -> str:
    text = re.sub(r"(?m)<!--.*?-->|[*#_]|^\s*-\s+", "", text)
    return " ".join(text.replace("’", "'").replace("‘", "'").split()).casefold()


# --- cut-offs ---------------------------------------------------------------------------------------------
def cutoffs_vs_db(table: CutoffTable, db_path: Path) -> dict[str, Any]:
    key = table.year.replace("/", "_")
    result: dict[str, Any] = {"year": table.year, "db": str(db_path), "rows_in_book": len(table.rows)}
    if not db_path.is_file():
        return {**result, "status": "no_database"}
    cols = ['"Course of Study"'] + [f'"{d}"' for d in DISTRICTS]
    with closing(sqlite3.connect(db_path)) as db:
        db_rows = {r[0]: list(r[1:]) for r in db.execute(
            f"SELECT {', '.join(cols)} FROM z_scores_all WHERE academic_year = ?", (key,))}
        years = [r[0] for r in db.execute("SELECT DISTINCT academic_year FROM z_scores_all ORDER BY 1")]
    result["years_in_db"] = years
    if not db_rows:
        return {**result, "status": "new_year", "message": f"{table.year} is not in z_scores.db yet: it can be added"}
    book = {r["Course of Study"]: [r.get(d) for d in DISTRICTS] for r in table.rows}
    common = set(book) & set(db_rows)
    differing = []
    for name in sorted(common):
        for district, a, b in zip(DISTRICTS, book[name], db_rows[name]):
            if a != b:
                differing.append({"course": name, "district": district, "book": a, "db": b})
    only_book, only_db = sorted(set(book) - common), sorted(set(db_rows) - common)
    renamed = []
    for name in list(only_book):                         # same 25 values, different name: a naming error
        twin = next((d for d in only_db if db_rows[d] == book[name]), None)
        if twin:
            renamed.append({"book": name, "db": twin})
            only_book.remove(name)
            only_db.remove(twin)
    cells = len(common) * len(DISTRICTS)
    return {**result, "status": "in_database", "rows_in_db": len(db_rows), "rows_matched": len(common),
            "cells_compared": cells, "cells_differing": len(differing), "differences": differing[:50],
            "names_differ_same_values": renamed, "only_in_book": only_book, "only_in_db": only_db,
            "identical": not differing and not only_book and not only_db and not renamed}


# --- tables -----------------------------------------------------------------------------------------------
def _strip_provenance(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _strip_provenance(v) for k, v in value.items()
                if k not in {"markdown_line", "line", "checksum", "sha256", "source_registry", "dataset"}}
    if isinstance(value, list):
        return [_strip_provenance(v) for v in value]
    return value


def tables_answer_key(staged_handbook: Path, live_root: Path) -> dict[str, Any]:
    """Run knowledge_graph.parse_tables on the staged and the live files; compare the parsed records."""

    from campusyamu.knowledge_graph.parse_tables import build_graph_data
    from campusyamu.knowledge_graph.source_registry import build_registry

    live_handbook = live_root / "data/raw/handbook"
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        target = root / "data/raw/handbook"
        target.mkdir(parents=True)
        for path in staged_handbook.glob("ugc_*.md"):
            shutil.copy(path, target / path.name)
        shutil.copy(live_handbook / "student_handbook_english_structured.md", target)
        (target / "student_handbook_english.pdf").symlink_to(live_handbook / "student_handbook_english.pdf")
        staged = _strip_provenance(build_graph_data(root, build_registry(root)))
    live = _strip_provenance(build_graph_data(live_root, build_registry(live_root)))
    sections = {}
    for key in sorted(set(live) | set(staged)):
        a, b = live.get(key), staged.get(key)
        if isinstance(a, list) and isinstance(b, list):
            sa = {json.dumps(x, sort_keys=True) for x in a}
            sb = {json.dumps(x, sort_keys=True) for x in b}
            sections[key] = {"live": len(a), "converted": len(b), "identical": sa == sb,
                             "only_live": sorted(sa - sb)[:5], "only_converted": sorted(sb - sa)[:5]}
        elif a != b:
            sections[key] = {"identical": False, "live": a, "converted": b}
    return {"identical": all(v.get("identical", True) for v in sections.values()),
            "records": {k: v for k, v in sections.items() if "live" in v and isinstance(v["live"], int)},
            "differences": {k: v for k, v in sections.items() if not v.get("identical", True)}}


def _md_rows(path: Path, heading: str) -> list[list[str]]:
    lines = path.read_text(encoding="utf-8").splitlines()
    start = next((i for i, line in enumerate(lines) if line.strip() == heading), None)
    if start is None:
        return []
    rows, seen_sep = [], False
    for line in lines[start + 1:]:
        if line.startswith("|---"):
            seen_sep = True
            continue
        if seen_sep and not line.startswith("|"):
            break
        if seen_sep:
            rows.append([c.strip().replace("**", "") for c in line.strip().strip("|").split("|")])
    return rows


def tables_changes(new: Tables, live_dir: Path, live_year: str) -> dict[str, Any]:
    key = live_year.replace("/", "_")
    uni = {r[2]: (r[0], r[1]) for r in _md_rows(live_dir / f"ugc_uni_codes_{key}.md",
                                                 "## “Uni-Codes” Assigned for Each Course of Study of University")}
    new_uni = {r["uni_code"]: (r["course"], r["university"]) for r in new.uni_codes}
    annex = live_dir / f"ugc_annex_a_b_intake_distribution_{key}.md"
    intake = {r[0]: (r[1], int(r[2])) for r in _md_rows(annex, "## Annex (a) — Places Available for Admission")}
    new_intake = {r["code"]: (r["course"], int(r["intake"])) for r in new.course_intake}
    ol_path = live_dir / f"ugc_ol_requirements_and_aptitude_tests_{key}.md"
    ol = {r[0]: r for r in _md_rows(ol_path, "### O/L Requirement Mapping")}
    new_ol = {r["uni_codes"]: [r["uni_codes"], r["course"], *[r[c] for c in OL_COLUMNS]] for r in new.ol}
    apt = {r[2] for r in _md_rows(ol_path, "### Practical / Aptitude Test Mapping")}
    new_apt = {r["uni_code"] for r in new.aptitude}

    def _name(code: str) -> str:
        return "Course " + code + (f" {new_intake.get(code, intake.get(code, ('',)))[0]}")

    return {
        "uni_codes": {"live": len(uni), "new": len(new_uni),
                      "added": [{"uni_code": c, "course": new_uni[c][0], "university": new_uni[c][1]}
                                for c in sorted(set(new_uni) - set(uni))],
                      "removed": [{"uni_code": c, "course": uni[c][0], "university": uni[c][1]}
                                  for c in sorted(set(uni) - set(new_uni))]},
        "courses": {"added": [{"code": c, "course": new_intake[c][0], "intake": new_intake[c][1]}
                              for c in sorted(set(new_intake) - set(intake))],
                    "removed": [{"code": c, "course": intake[c][0]} for c in sorted(set(intake) - set(new_intake))],
                    "intake_changed": [{"code": c, "course": new_intake[c][0], "from": intake[c][1],
                                        "to": new_intake[c][1]}
                                       for c in sorted(set(intake) & set(new_intake))
                                       if intake[c][1] != new_intake[c][1]]},
        "total_intake": {"live": sum(v[1] for v in intake.values()), "new": int(new.total_intake or 0)},
        "ol_requirements": {"added": sorted(set(new_ol) - set(ol)), "removed": sorted(set(ol) - set(new_ol)),
                            "changed": [{"uni_codes": k, "from": ol[k][2:], "to": new_ol[k][2:]}
                                        for k in sorted(set(ol) & set(new_ol))
                                        if [g.rstrip("*") for g in new_ol[k][2:]] != ol[k][2:]]},
        "aptitude_tests": {"added": sorted(new_apt - apt), "removed": sorted(apt - new_apt)},
    }


# --- body -------------------------------------------------------------------------------------------------
def _sections(markdown: str) -> dict[str, dict[str, Any]]:
    """Course sections keyed by their course code(s) (section numbers shift between years)."""

    lines = markdown.splitlines()
    starts = [(i, m.group(1), m.group(2)) for i, line in enumerate(lines)
              if (m := SECTION_HEADING_RE.match(line))]
    out = {}
    for n, (i, number, title) in enumerate(starts):
        end = starts[n + 1][0] if n + 1 < len(starts) else len(lines)
        for j in range(i + 1, end):                                    # stop at the next stream / section
            if re.match(r"^#{2,4}\s+\d", lines[j]) or lines[j].startswith("## Section"):
                end = j
                break
        text = "\n".join(lines[i:end])
        codes = sorted(course_codes(text)) or [f"untitled:{title}"]
        out[",".join(codes)] = {"section": number, "title": title, "text": text}
    return out


def suspended_courses(markdown: str) -> list[str]:
    """The book's own notices of courses not offered this year."""

    notes, lines = [], markdown.splitlines()
    for i, line in enumerate(lines):
        if "temporarily suspended" in line.casefold():
            names = []
            for nxt in lines[i + 1:i + 30]:                    # only the list right under the notice
                if nxt.startswith("- "):
                    names.append(nxt[2:].replace("**", "").strip())
                elif nxt.strip() and not nxt.startswith("<!--"):
                    break
            match = re.search(r"course of study in (.+?) offered by", line, re.I)
            if match:
                names.append(match.group(1).strip())
            notes.extend(n for n in names if n not in notes)
    return notes


def structure_answer_key(converted_md: str, live_md: str) -> dict[str, Any]:
    """What the handbook search and the course-detail cards see: search sections and each course's blocks."""

    from campusyamu.agents.course_details.handbook import HandbookCourseIndex
    from campusyamu.handbook_search.chunking import parse_sections

    def sections(text: str) -> set[str]:
        return {s.key for s in parse_sections(text.splitlines()) if s.blocks}

    def blocks(text: str) -> dict[str, list[str]]:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "handbook.md"
            path.write_text(text, encoding="utf-8")
            index = HandbookCourseIndex(path, chunks=None)
        return {code: [f"{b.section} (pages {b.pages[0] if b.pages else '-'}, "
                       f"{'text' if len(b.text.splitlines()) > 1 else 'heading only'})" for b in found]
                for code, found in index.by_code.items()}

    live_s, conv_s = sections(live_md), sections(converted_md)
    live_b, conv_b = blocks(live_md), blocks(converted_md)
    block_diff = {code: {"live": live_b.get(code), "converted": conv_b.get(code)}
                  for code in sorted(set(live_b) | set(conv_b)) if live_b.get(code) != conv_b.get(code)}
    return {"search_sections": {"live": len(live_s), "converted": len(conv_s),
                                "only_live": sorted(live_s - conv_s), "only_converted": sorted(conv_s - live_s)},
            "course_blocks": {"courses": len(live_b), "differences": block_diff},
            "identical": live_s == conv_s and not block_diff}


def body_answer_key(converted_md: str, live_md: str, normalized_graph: dict[str, Any]) -> dict[str, Any]:
    from campusyamu.knowledge_graph.handbook_prose import parse_handbook_structure

    def requests(text: str) -> dict[str, Any]:
        _, r = parse_handbook_structure(text, normalized_graph, source_path="x", source_checksum="y")
        return {q["id"]: q for q in r["requests"]}

    live = requests(live_md)
    try:
        conv = requests(converted_md)
    except Exception as exc:                                          # parser refused the converted file
        return {"identical": False, "error": str(exc)}
    common = sorted(set(live) & set(conv))
    targets = [k for k in common if live[k]["candidate_target_ids"] != conv[k]["candidate_target_ids"]]
    clauses = [k for k in common
               if [(_norm(c["text"]), c["scope_hint"]) for c in live[k]["eligibility_clauses"]]
               != [(_norm(c["text"]), c["scope_hint"]) for c in conv[k]["eligibility_clauses"]]]
    text_diff = []
    for k in common:
        a, b = _norm(live[k]["evidence_text"]), _norm(conv[k]["evidence_text"])
        if a != b:
            text_diff.append({"section": k, "similarity": round(difflib.SequenceMatcher(None, a, b).ratio(), 3),
                              "diff": _line_diff(live[k]["evidence_text"], conv[k]["evidence_text"])})
    return {"sections": len(live), "converted_sections": len(conv),
            "missing": sorted(set(live) - set(conv)), "extra": sorted(set(conv) - set(live)),
            "target_differences": targets, "clause_differences": clauses,
            "text_identical": len(common) - len(text_diff), "text_differences": text_diff,
            "identical": not targets and not clauses and set(live) == set(conv)}


def _line_diff(old: str, new: str, limit: int = 12) -> list[str]:
    clean = lambda t: [l for l in (_norm(x) for x in t.splitlines()) if l]   # noqa: E731
    return [l for l in difflib.unified_diff(clean(old), clean(new), lineterm="", n=0)
            if l[:1] in "+-" and not l.startswith(("+++", "---"))][:limit]


def _section_words(text: str) -> list[str]:
    """The section's words, without its heading number (numbers shift when courses are added)."""

    words = _norm(text).split()
    if words and re.fullmatch(r"\d+(?:\.\d+)+", words[0]):
        words = words[1:]
    return words


def _word_diff(old: str, new: str, limit: int = 12, context: int = 4) -> list[str]:
    """What changed, word by word: "was … / now …" with a few words of context. Line breaks and list
    marks are ignored, so a different page layout is not a change."""

    a, b = _section_words(old), _section_words(new)
    out = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        before = " ".join(a[max(0, i1 - context):i1])
        after = " ".join(a[i2:i2 + context])
        was, now = " ".join(a[i1:i2]) or "∅", " ".join(b[j1:j2]) or "∅"
        out.append(f"…{before} [was: {was[:200]}] [now: {now[:200]}] {after}…")
        if len(out) >= limit:
            break
    return out


def body_changes(converted_md: str, live_md: str) -> dict[str, Any]:
    old, new = _sections(live_md), _sections(converted_md)
    changed = []
    for key in sorted(set(old) & set(new)):
        if _section_words(old[key]["text"]) != _section_words(new[key]["text"]):
            changed.append({"course_codes": key, "section": new[key]["section"], "title": new[key]["title"],
                            "diff": _word_diff(old[key]["text"], new[key]["text"])})
    return {"sections_live": len(old), "sections_new": len(new),
            "added": [{"course_codes": k, "section": new[k]["section"], "title": new[k]["title"]}
                      for k in sorted(set(new) - set(old))],
            "removed": [{"course_codes": k, "section": old[k]["section"], "title": old[k]["title"]}
                        for k in sorted(set(old) - set(new))],
            "unchanged": len(set(old) & set(new)) - len(changed), "changed": changed,
            "suspended": suspended_courses(converted_md),
            "course_codes_live": len(course_codes(live_md)), "course_codes_new": len(course_codes(converted_md))}
