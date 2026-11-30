"""Convert one handbook PDF into a staging folder, check it, and write a report.

    data/staging/<academic year>/
        handbook/student_handbook_english_structured.md     track A
        handbook/ugc_*_<year>.md                            track B (the files the table parser reads)
        tables/*.csv                                        track B, exactly as printed (C* kept)
        cutoffs/COP_<cut-off year>_ZScores.csv              track C (the z_scores.db import format)
        pages.json                                          pymupdf4llm cache
        sources.json                                        PDF page of every table row and cut-off row
        report.json, report.md                              checks, comparison, items for review

Nothing outside the staging folder is written.
"""

from __future__ import annotations

import csv
import json
import time
from pathlib import Path
from typing import Any

from campusyamu.core import paths

from . import compare
from .body import build_markdown, course_codes, known_subjects, page_markdown, subject_list_suspects
from .book import Book, year_key
from .cutoffs import DISTRICTS, check_year, extract_cutoffs
from .tables import Vocabulary, extract_tables, render_files, write_csvs


def live_year() -> str:
    from campusyamu.knowledge_graph.source_registry import ACADEMIC_YEAR

    return ACADEMIC_YEAR


def convert(book_path: str | Path, *, out_root: Path | None = None, live_root: Path | None = None,
            zscore_db: Path | None = None, compare_live: bool = True) -> dict[str, Any]:
    started = time.monotonic()
    live_root = Path(live_root or paths.PROJECT_ROOT)
    live_dir = live_root / "data/raw/handbook"
    zscore_db = Path(zscore_db or paths.ZSCORE_DB)
    book = Book.open(book_path)
    year = book.academic_year
    out = Path(out_root or paths.STAGING_DIR) / year_key(year)
    (out / "handbook").mkdir(parents=True, exist_ok=True)
    template_year = live_year()
    report: dict[str, Any] = {"book": str(book.path), "pages": book.page_count, "academic_year": year,
                              "live_academic_year": template_year, "staging": str(out),
                              "mode": "answer_key" if year == template_year else "change_report"}

    # Track A: body
    texts = page_markdown(book, out / "pages.json")
    restored: list[str] = []
    markdown = build_markdown(book, texts, restored)
    body_path = out / "handbook/student_handbook_english_structured.md"
    body_path.write_text(markdown, encoding="utf-8")
    report["body"] = {"file": str(body_path), "course_codes_found": len(course_codes(markdown)),
                      "page_markers": markdown.count("<!-- PDF page "),
                      "suspended_notices": compare.suspended_courses(markdown),
                      "review": subject_list_suspects(markdown, known_subjects(paths.REFERENCE_DIR / "doe_al_subjects.json"))
                      + [f"{x} (dropped by the PDF reader; check the PDF)" for x in restored]}

    # Track B: tables
    vocab = Vocabulary.from_files(*sorted(live_dir.glob(f"ugc_*_{year_key(template_year)}.md")))
    tables = extract_tables(book, vocab)
    files = render_files(tables, live_dir, template_year, out / "handbook")
    csvs = write_csvs(tables, out / "tables")
    report["tables"] = {
        "files": {k: str(v) for k, v in files.items()}, "csv": [str(p) for p in csvs], "pages": tables.pages,
        "counts": {"uni_codes": len(tables.uni_codes), "ol_requirements": len(tables.ol),
                   "aptitude_tests": len(tables.aptitude), "course_intakes": len(tables.course_intake),
                   "institution_intakes": len(tables.offering_intake), "total_intake": tables.total_intake},
        "problems": tables.problems, "review": tables.review,
        "new_names": sorted(vocab.new), "spelling_corrected": vocab.corrected}
    missing = sorted({r["code"] for r in tables.course_intake} - course_codes(markdown))
    if missing:
        report["body"]["problems"] = [f"course codes in Annex (a) with no section in the body: {missing}"]

    # Track C: previous year's cut-offs
    cutoffs = extract_cutoffs(book)
    cut_path = out / "cutoffs" / f"COP_{year_key(cutoffs.year)}_ZScores.csv"
    cut_path.parent.mkdir(parents=True, exist_ok=True)
    with cut_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["Course of Study", *DISTRICTS])
        writer.writeheader()
        writer.writerows(cutoffs.rows)
    report["cutoffs"] = {"file": str(cut_path), "year": cutoffs.year, "rows": len(cutoffs.rows),
                         "pages": [cutoffs.pages[0], cutoffs.pages[-1]],
                         "problems": cutoffs.problems + check_year(book, cutoffs),
                         "database": compare.cutoffs_vs_db(cutoffs, zscore_db)}

    # Comparison with the live data
    if compare_live:
        live_md = (live_dir / "student_handbook_english_structured.md").read_text(encoding="utf-8")
        if report["mode"] == "answer_key":
            graph = json.loads((live_root / "data/processed/knowledge_graph/normalized_graph_data.json")
                               .read_text(encoding="utf-8"))
            report["answer_key"] = {"tables": compare.tables_answer_key(out / "handbook", live_root),
                                    "body": compare.body_answer_key(markdown, live_md, graph),
                                    "structure": compare.structure_answer_key(markdown, live_md)}
        else:
            # Body changes: this book vs last year's book, both through this converter, so formatting
            # differences from the hand-made file do not show up as changes.
            baseline = _converted_live_body(live_dir, Path(out_root or paths.STAGING_DIR) / year_key(template_year))
            report["changes"] = {"tables": compare.tables_changes(tables, live_dir, template_year),
                                 "body": compare.body_changes(markdown, baseline or live_md)}
            report["changes"]["body"]["baseline"] = "last year's PDF, converted" if baseline else "live Markdown"

    # Where each staged row came from (the verifier shows the AI that page)
    (out / "sources.json").write_text(json.dumps(
        {"book": str(book.path), "academic_year": year, "tables": tables.row_pages, "table_pages": tables.pages,
         "cutoffs": {"year": cutoffs.year, "rows": cutoffs.row_pages}}, indent=1, ensure_ascii=False), encoding="utf-8")

    report["seconds"] = round(time.monotonic() - started, 1)
    (out / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    (out / "report.md").write_text(render_report(report), encoding="utf-8")
    return report


def _converted_live_body(live_dir: Path, staging: Path) -> str | None:
    pdf = live_dir / "student_handbook_english.pdf"
    if not pdf.is_file():
        return None
    book = Book.open(pdf)
    return build_markdown(book, page_markdown(book, staging / "pages.json"))


# --- the human-readable report ---------------------------------------------------------------------------
def _ok(flag: bool) -> str:
    return "PASS" if flag else "CHECK"


def render_report(r: dict[str, Any]) -> str:
    L = [f"# Handbook conversion — {r['academic_year']}", "",
         f"- Book: `{r['book']}` ({r['pages']} pages)",
         f"- Live data is {r['live_academic_year']}; mode: **{r['mode'].replace('_', ' ')}**",
         f"- Staging folder: `{r['staging']}` (nothing live was changed)", ""]
    b, t, c = r["body"], r["tables"], r["cutoffs"]
    L += ["## Extraction", "",
          f"- **Body:** {b['page_markers']} pages, {b['course_codes_found']} course codes with a section",
          f"- **Tables:** " + ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in t["counts"].items()),
          f"- **Cut-offs:** {c['rows']} courses for {c['year']} (pages {c['pages'][0]}–{c['pages'][1]})", ""]
    problems = b.get("problems", []) + t["problems"] + c["problems"]
    L += ["### Problems found by the checks", ""] + ([f"- {p}" for p in problems] or ["- none"]) + [""]
    review = list(b.get("review", [])) + list(t["review"])
    review += [f"Name spelled differently from last year, last year's spelling used: “{k}” → “{v}”"
               for k, v in t["spelling_corrected"].items()]
    review += [f"Name not seen last year (check it and add it to the name mappings): “{n}”" for n in t["new_names"]]
    L += ["### For review", ""] + ([f"- {x}" for x in review] or ["- nothing"]) + [""]
    if b["suspended_notices"]:
        L += ["### Courses the book says are suspended this year", ""] + [f"- {n}" for n in b["suspended_notices"]] + [""]

    db = c["database"]
    L += ["## Cut-offs vs z_scores.db", ""]
    if db["status"] == "in_database":
        L += [f"- {c['year']} is already in the database: {db['rows_matched']} of {db['rows_in_book']} courses matched, "
              f"{db['cells_compared']} values compared, **{db['cells_differing']} differ** → {_ok(db['identical'])}"]
        L += [f"- Same values, different name — book: “{x['book']}” / database: “{x['db']}”"
              for x in db["names_differ_same_values"]]
        L += [f"- Only in the book: {n}" for n in db["only_in_book"]] + [f"- Only in the database: {n}" for n in db["only_in_db"]]
        L += [f"- {d['course']} / {d['district']}: book {d['book']}, database {d['db']}" for d in db["differences"][:20]]
    else:
        L += [f"- {db.get('message', db['status'])}"]
    L += [""]

    if "answer_key" in r:
        ak = r["answer_key"]
        L += ["## Answer key (same year as the live data)", "",
              f"- **Tables → knowledge-graph table parser:** {_ok(ak['tables']['identical'])}"]
        L += [f"  - {k}: live {v['live']}, converted {v['converted']}, {'identical' if v['identical'] else 'DIFFERENT'}"
              for k, v in ak["tables"]["records"].items()]
        body = ak["body"]
        if "error" in body:
            L += [f"- **Body:** the rule parser refused the converted file: {body['error']}"]
        else:
            L += [f"- **Body → rule parser:** {_ok(body['identical'])} — {body['converted_sections']} of "
                  f"{body['sections']} sections, target differences {len(body['target_differences'])}, "
                  f"clause differences {len(body['clause_differences'])}, text identical in "
                  f"{body['text_identical']} of {body['sections']}"]
            for d in body["text_differences"]:
                L += [f"  - {d['section']} (similarity {d['similarity']}):"] + [f"    - `{x}`" for x in d["diff"]]
        st = ak.get("structure")
        if st:
            ss, cb = st["search_sections"], st["course_blocks"]
            L += [f"- **Search sections and course cards:** {_ok(st['identical'])} — search sections "
                  f"{ss['converted']} (hand-made {ss['live']}), course blocks differing "
                  f"{len(cb['differences'])} of {cb['courses']}"]
            L += [f"  - only in the hand-made file: {x}" for x in ss["only_live"]]
            L += [f"  - only in the converted file: {x}" for x in ss["only_converted"]]
            L += [f"  - course {code}: hand-made {d['live']}, converted {d['converted']}"
                  for code, d in cb["differences"].items()]
        L += [""]
    if "changes" in r:
        ch = r["changes"]
        tc, bc = ch["tables"], ch["body"]
        L += ["## Changes compared with the live data", "", "### Courses", ""]
        L += [f"- **New:** {x['code']} {x['course']} (intake {x['intake']})" for x in tc["courses"]["added"]]
        L += [f"- **Removed:** {x['code']} {x['course']}" for x in tc["courses"]["removed"]]
        L += ["", f"### Uni-codes ({tc['uni_codes']['live']} → {tc['uni_codes']['new']})", ""]
        L += [f"- added {x['uni_code']} {x['course']} — {x['university']}" for x in tc["uni_codes"]["added"]]
        L += [f"- removed {x['uni_code']} {x['course']} — {x['university']}" for x in tc["uni_codes"]["removed"]]
        L += ["", f"### Intakes (total {tc['total_intake']['live']:,} → {tc['total_intake']['new']:,})", ""]
        L += [f"- {x['code']} {x['course']}: {x['from']} → {x['to']}" for x in tc["courses"]["intake_changed"]] or ["- no changes"]
        L += ["", "### O/L requirements and aptitude tests", ""]
        ol, apt = tc["ol_requirements"], tc["aptitude_tests"]
        L += [f"- O/L added: {', '.join(ol['added']) or 'none'}; removed: {', '.join(ol['removed']) or 'none'}"]
        L += [f"- O/L changed {x['uni_codes']}: {x['from']} → {x['to']}" for x in ol["changed"]]
        L += [f"- Aptitude test added: {', '.join(apt['added']) or 'none'}; removed: {', '.join(apt['removed']) or 'none'}"]
        L += ["", f"### Course sections in the body ({bc['sections_live']} → {bc['sections_new']})", "",
              f"- unchanged: {bc['unchanged']}; changed: {len(bc['changed'])}; new: {len(bc['added'])}; removed: {len(bc['removed'])}"]
        L += [f"- new section {x['section']} {x['title']} (codes {x['course_codes']})" for x in bc["added"]]
        L += [f"- removed section {x['section']} {x['title']} (codes {x['course_codes']})" for x in bc["removed"]]
        for x in bc["changed"]:
            L += [f"- changed {x['section']} {x['title']} (codes {x['course_codes']}):"] + [f"    - `{d}`" for d in x["diff"]]
        L += [""]
    L += [f"_Converted in {r['seconds']} s._", ""]
    return "\n".join(L)


__all__ = ["convert", "render_report"]
