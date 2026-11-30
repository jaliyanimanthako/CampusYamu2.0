"""Put a converted and checked handbook live: the yearly update, in two free steps around one paid one.

    make handbook-publish YEAR=2025_2026            # 1. prepare (free)
    uv run python -m campusyamu.knowledge_graph.handbook_prose --propose --only-open   # 2. AI rules (paid)
    make handbook-publish YEAR=2025_2026 FINISH=1   # 3. finish (free; stops until the AI rules are approved)
    make handbook-review YEAR=2025_2026             #    approve / reject each AI rule
    make handbook-rollback                          # put the previous edition back

1. prepare
   * refuses when the converter's checks found problems (FORCE=1 to override); warns when the AI check
     (verify) was not run or still has findings;
   * rehearses the whole free pipeline in a temporary copy first (registry, tables, names, programmes,
     handbook sections, rules by the code parsers), so a failure changes nothing live;
   * backs up everything it will change into data/archive/<year>__<time>/;
   * installs the staged files and the new data/raw/handbook/edition.json (year, page count, row counts
     the parsers must find), drops name-mapping aliases for courses that are gone, writes the rehearsed
     outputs, and imports the cut-offs into z_scores.db when the book's year is not there yet;
   * lists the rule sections the code parsers cannot read: those need the paid AI extraction (step 2).
3. finish
   * re-applies the owner interpretations; carries over last year's rule for every section whose requirement
     text is unchanged; sends AI rules that fail the automatic checks back to the AI; stops until every
     remaining AI rule is approved (make handbook-review, admin_panel/rules_review.py);
   * builds and validates the knowledge graph (must pass), the graph viewer, the travel-time database and
     the handbook search chunks;
   * lists what still needs a person: courses without interest categories, offerings without a confirmed
     campus, an Arts section that changed (its rules are code), the paid search embedding and Neo4j load.

Rollback restores the files from a backup exactly as they were (files the publish added are removed).
"""

from __future__ import annotations

import csv
import json
import re
import shutil
import sqlite3
import tempfile
import time
from contextlib import closing, contextmanager, redirect_stdout
from io import StringIO
from pathlib import Path
from typing import Any, Iterator

from campusyamu.core import edition, paths

ARCHIVE_DIR = paths.DATA_DIR / "archive"
HANDBOOK_DIR = Path("data/raw/handbook")
KG_DIR = Path("data/processed/knowledge_graph")
MAPPINGS = Path("data/reference/name_mappings.json")
ZSCORE_DB = Path("data/raw/zscores/z_scores.db")
MANAGED_DIRS = (HANDBOOK_DIR, KG_DIR, Path("data/processed/travel"))
# where files kept in older backups live now
MOVED = {"src/campusyamu/knowledge_graph/name_mappings.json": "data/reference/name_mappings.json"}
MANAGED_FILES = (MAPPINGS, ZSCORE_DB)
REHEARSED_OUTPUTS = ("source_registry.json", "graph_data.json", "normalized_graph_data.json",
                     "normalization_report.json", "programme_requirements.json", "handbook_structure.json",
                     "al_extraction_requests.json", "al_rule_proposals.json", "al_rule_validation_report.json",
                     "al_review_queue.json")
# A rule is accepted only when a second, independent model agrees (without --verifier-model the results stay
# "unverified" and count as open). The models last used are in al_rule_proposals.json ("model", "verifier_model").
RULES_COMMAND = ("uv run python -m campusyamu.knowledge_graph.handbook_prose --propose --only-open "
                 "--model <model> --verifier-model <second model>")
REVIEW_COMMAND = "make handbook-review YEAR={key}"
# A fixed student whose results are recorded for each live edition; the tests compare against the record.
REFERENCE_STUDENT = dict(stream="Physical Science", al=["Combined Mathematics:A", "Physics:B", "Chemistry:C"],
                         cgt=40, admission_district="Gampaha", home="Minuwangoda",
                         ol=["Science:B", "English:B", "Maths:A"], z_score=1.56)


class PublishError(RuntimeError):
    pass


def _key(year: str) -> str:
    return year.replace("/", "_")


def _say(message: str) -> None:
    print(message, flush=True)


@contextmanager
def _quiet() -> Iterator[StringIO]:
    """Keep a pipeline stage's own prints out of the way (shown only if the stage fails)."""

    buffer = StringIO()
    with redirect_stdout(buffer):
        yield buffer


def _run(stage: str, main: Any, argv: list[str]) -> None:
    with _quiet() as out:
        code = main(argv)
    if code:
        raise PublishError(f"{stage} failed:\n{out.getvalue().strip()}")
    _say(f"  ✓ {stage}" + (f": {out.getvalue().strip().splitlines()[-1][:150]}" if out.getvalue().strip() else ""))


# --- the staging folder and the new edition ------------------------------------------------------------
def load_stage(year: str, staging_root: Path | None = None) -> dict[str, Any]:
    stage = Path(staging_root or paths.STAGING_DIR) / _key(year)
    for name in ("report.json", "sources.json"):
        if not (stage / name).is_file():
            raise PublishError(f"{stage / name} is missing: run make handbook-convert first")
    report = json.loads((stage / "report.json").read_text(encoding="utf-8"))
    verify = stage / "verify.json"
    return {"stage": stage, "report": report,
            "sources": json.loads((stage / "sources.json").read_text(encoding="utf-8")),
            "verify": json.loads(verify.read_text(encoding="utf-8")) if verify.is_file() else None}


def _csv_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def new_edition(data: dict[str, Any]) -> dict[str, Any]:
    """edition.json for the staged book: the row counts come from the converter's tables, so the
    knowledge-graph parser (a second, independent reader of the same files) must agree with them."""

    report, stage = data["report"], data["stage"]
    tables = {name: _csv_rows(stage / "tables" / f"{name}.csv")
              for name in ("uni_codes", "ol_requirements", "aptitude_tests", "course_intake", "offering_intake")}
    pages = report["tables"]["pages"]

    def span(kind: str) -> list[int]:
        found = pages.get(kind) or []
        return [min(found), max(found)] if found else [1, report["pages"]]

    offerings = len(tables["uni_codes"])
    return {
        "academic_year": report["academic_year"],
        "pdf_pages": report["pages"],
        "datasets": {
            "handbook-narrative": {"pages": [1, report["pages"]]},
            "course-offerings": {"pages": span("uni_codes"), "records": offerings},
            "ol-requirements": {"pages": span("ol"), "records": len(tables["ol_requirements"])},
            "aptitude-test-requirements": {"pages": span("aptitude"), "records": len(tables["aptitude_tests"])},
            "course-intake": {"pages": span("course_intake"), "records": len(tables["course_intake"])},
            "offering-intake": {"pages": span("offering_intake"), "records": offerings},
            "additional-intake": {"pages": span("offering_intake")[1:] * 2,
                                  "records": len(tables["offering_intake"]) - offerings},
        },
        "printed_total_intake": int(report["tables"]["counts"]["total_intake"] or 0),
        "new_courses": sorted(x["code"] for x in report.get("changes", {}).get("tables", {})
                              .get("courses", {}).get("added", [])),
    }


def preflight(data: dict[str, Any], force: bool) -> list[str]:
    """Problems block the publish (unless forced); the returned warnings are shown."""

    report = data["report"]
    problems = (report["body"].get("problems", []) + report["tables"]["problems"] + report["cutoffs"]["problems"])
    if problems and not force:
        raise PublishError("the converter found problems (see report.md); fix them or use FORCE=1:\n  - "
                           + "\n  - ".join(problems))
    live = edition.academic_year()
    if report["academic_year"] == live and not force:
        raise PublishError(f"{live} is already the live edition (use FORCE=1 to publish it again)")
    warnings = [f"forced past: {p}" for p in problems]
    verify = data["verify"]
    if verify is None:
        warnings.append("the AI check was not run (make handbook-verify YEAR=…)")
    else:
        found = sum(len(r["findings"]) for r in verify["results"])
        failed = sum(bool(r["error"]) for r in verify["results"])
        if found or failed:
            warnings.append(f"the AI check has {found} finding(s) and {failed} failed check(s) in verify.md: "
                            "make sure each was looked at")
    return warnings


# --- last year's rules (for the carry-over) ------------------------------------------------------------
def _save_previous(data: dict[str, Any]) -> None:
    """Keep the live edition's rule files next to the staged year (before they are replaced)."""

    if edition.academic_year() == data["report"]["academic_year"]:
        return                                                         # already live: keep what was saved
    target = data["stage"] / "previous"
    target.mkdir(parents=True, exist_ok=True)
    for name in ("al_extraction_requests.json", "al_rule_proposals.json"):
        if (paths.PROJECT_ROOT / KG_DIR / name).is_file():
            shutil.copy2(paths.PROJECT_ROOT / KG_DIR / name, target / name)
    (target / "edition.json").write_text(json.dumps({"academic_year": edition.academic_year()}), encoding="utf-8")


def previous_edition(data: dict[str, Any], state: dict[str, Any] | None = None) -> tuple[list, dict, str] | None:
    """(requests, proposals, academic year) of the edition before the staged one, or None."""

    folder, year = data["stage"] / "previous", None
    if (folder / "edition.json").is_file():
        year = json.loads((folder / "edition.json").read_text(encoding="utf-8"))["academic_year"]
    elif state and state.get("backup") and (Path(state["backup"]) / "manifest.json").is_file():
        folder = Path(state["backup"]) / KG_DIR
        year = json.loads((Path(state["backup"]) / "manifest.json").read_text(encoding="utf-8"))["academic_year"]
    if not year or not (folder / "al_rule_proposals.json").is_file():
        return None
    return (json.loads((folder / "al_extraction_requests.json").read_text(encoding="utf-8"))["requests"],
            json.loads((folder / "al_rule_proposals.json").read_text(encoding="utf-8")), year)


def _carry_over(root: Path, previous: tuple[list, dict, str] | None) -> list[dict[str, Any]]:
    from campusyamu.admin_panel.rules_review import carry_over

    if previous is None:
        return []
    proposals_path = root / KG_DIR / "al_rule_proposals.json"
    requests = json.loads((root / KG_DIR / "al_extraction_requests.json").read_text(encoding="utf-8"))["requests"]
    merged, carried = carry_over(requests, json.loads(proposals_path.read_text(encoding="utf-8")), *previous)
    if carried:
        proposals_path.write_text(json.dumps(merged, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return carried


# --- the rehearsal (a temporary copy of the project's data) --------------------------------------------
def _install_handbook(data: dict[str, Any], ed: dict[str, Any], root: Path) -> None:
    target = root / HANDBOOK_DIR
    target.mkdir(parents=True, exist_ok=True)
    staged = data["stage"] / "handbook"
    for path in staged.glob("*.md"):
        shutil.copy2(path, target / path.name)
    book = Path(data["sources"]["book"])
    if not book.is_file():
        raise PublishError(f"the handbook PDF is not at {book} any more (it is copied into the project)")
    shutil.copy2(book, target / "student_handbook_english.pdf")
    edition.write({k: v for k, v in ed.items() if k != "printed_total_intake"}, root)


def _prune_mappings(root: Path) -> list[str]:
    """Drop name-mapping aliases whose course or institution is not in this edition (the normalizer
    refuses aliases it cannot find)."""

    from campusyamu.knowledge_graph.name_normalization import load_name_mappings
    from campusyamu.knowledge_graph.normalize_names import GraphNormalizationError, normalize_graph_data
    import re

    path = root / MAPPINGS
    graph_data = json.loads((root / KG_DIR / "graph_data.json").read_text(encoding="utf-8"))
    mappings = load_name_mappings(path)
    dropped: list[str] = []
    for _ in range(200):
        try:
            normalize_graph_data(graph_data, mappings)
            break
        except GraphNormalizationError as exc:
            match = re.search(r"alias '(.+?)' (?:was not found|targets unknown)", str(exc))
            if not match:
                raise PublishError(f"name normalization: {exc} (add the name to {MAPPINGS})") from exc
            for group in ("course_aliases", "institution_aliases"):
                mappings.get(group, {}).pop(match.group(1), None)
            dropped.append(match.group(1))
    if dropped:
        raw = json.loads(path.read_text(encoding="utf-8"))
        for group in ("course_aliases", "institution_aliases"):
            for alias in dropped:
                raw.get(group, {}).pop(alias, None)
        path.write_text(json.dumps(raw, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return dropped


def rehearse(data: dict[str, Any], ed: dict[str, Any], root: Path) -> dict[str, Any]:
    """Run the free pipeline on the staged book inside `root` (a copy of the live generated files is
    used for the earlier rule results, which are kept where they still validate)."""

    from campusyamu.knowledge_graph import (
        handbook_prose,
        normalize_names,
        parse_tables,
        programme_requirements,
        source_registry,
    )

    (root / KG_DIR).mkdir(parents=True, exist_ok=True)
    for name in REHEARSED_OUTPUTS:
        if (paths.PROJECT_ROOT / KG_DIR / name).is_file():
            shutil.copy2(paths.PROJECT_ROOT / KG_DIR / name, root / KG_DIR / name)
    (root / MAPPINGS).parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(paths.PROJECT_ROOT / MAPPINGS, root / MAPPINGS)
    _install_handbook(data, ed, root)

    argv = ["--project-root", str(root)]
    _run("source registry", source_registry.main, argv)
    _run("tables", parse_tables.main, argv)
    graph_data = json.loads((root / KG_DIR / "graph_data.json").read_text(encoding="utf-8"))
    totals = graph_data["validation_summary"]["intake_totals"]
    if ed["printed_total_intake"] and totals["course_total"] != ed["printed_total_intake"]:
        raise PublishError(f"the table parser's intake total {totals['course_total']} is not the printed total "
                           f"{ed['printed_total_intake']}")
    dropped = _prune_mappings(root)
    _run("names", normalize_names.main, argv + ["--mappings", str(root / MAPPINGS)])
    _run("degree programmes", programme_requirements.main, argv)
    _run("handbook sections and rules (code parsers)", handbook_prose.main, argv + ["--refresh-deterministic"])
    carried = _carry_over(root, previous_edition(data))
    if carried:
        _run(f"carried over {len(carried)} unchanged section(s) from last year", handbook_prose.main,
             argv + ["--refresh-deterministic"])

    requests = json.loads((root / KG_DIR / "al_extraction_requests.json").read_text(encoding="utf-8"))["requests"]
    proposals = json.loads((root / KG_DIR / "al_rule_proposals.json").read_text(encoding="utf-8"))
    open_units = handbook_prose.open_requests(requests, proposals)
    methods: dict[str, int] = {}
    for result in proposals["results"]:
        methods[result["extraction_method"]] = methods.get(result["extraction_method"], 0) + 1
    # the expected parser output becomes part of the edition (the tests check it)
    ed_final = {k: v for k, v in ed.items() if k != "printed_total_intake"}
    ed_final["checks"] = {"graph_counts": graph_data["validation_summary"]["counts"], "intake_totals": totals}
    edition.write(ed_final, root)
    return {"dropped_aliases": dropped, "rule_sections": len(requests), "rules_by_method": methods,
            "carried_over": [c["request_id"] for c in carried],
            "open_units": [{"id": r["id"], "section": r["section_number"], "title": r["section_title"]}
                           for r in open_units],
            "graph_counts": graph_data["validation_summary"]["counts"], "edition": ed_final}


# --- backup, install, rollback -------------------------------------------------------------------------
def backup(reason: str, root: Path | None = None, archive: Path | None = None) -> Path:
    root = Path(root or paths.PROJECT_ROOT)
    base = Path(archive or ARCHIVE_DIR) / f"{edition.file_key(root)}__{time.strftime('%Y%m%d-%H%M%S')}"
    target, n = base, 1
    while target.exists():                                   # two saves in the same second: never overwrite one
        n += 1
        target = base.with_name(f"{base.name}-{n}")
    files: list[str] = []
    for item in MANAGED_DIRS + MANAGED_FILES:
        source = root / item
        if source.is_dir():
            for path in sorted(p for p in source.rglob("*") if p.is_file()):
                files.append(path.relative_to(root).as_posix())
        elif source.is_file():
            files.append(item.as_posix())
    for rel in files:
        (target / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / rel, target / rel)
    (target / "manifest.json").write_text(json.dumps(
        {"academic_year": edition.academic_year(root), "created": time.strftime("%Y-%m-%d %H:%M:%S"),
         "reason": reason, "files": files}, indent=1), encoding="utf-8")
    return target


def latest_backup(archive: Path | None = None) -> Path | None:
    found = sorted(p for p in Path(archive or ARCHIVE_DIR).glob("*__*") if (p / "manifest.json").is_file())
    return found[-1] if found else None


def editions(archive: Path | None = None) -> list[dict[str, Any]]:
    """The saved editions in data/archive, newest first (what the admin page lists to switch to)."""

    out = []
    for folder in Path(archive or ARCHIVE_DIR).glob("*__*"):
        try:
            manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        out.append({"name": folder.name, "academic_year": manifest.get("academic_year"),
                    "created": manifest.get("created") or folder.name.split("__")[-1],
                    "reason": manifest.get("reason", ""), "files": len(manifest.get("files", []))})
    return sorted(out, key=lambda e: e["name"].split("__")[-1], reverse=True)


def rollback(backup_dir: Path | None = None, root: Path | None = None, archive: Path | None = None,
             save_current: bool = True) -> dict[str, Any]:
    """Put the managed files back exactly as the backup holds them. The live edition is saved first (into
    data/archive), so switching back is never one-way."""

    root = Path(root or paths.PROJECT_ROOT)
    backup_dir = Path(backup_dir) if backup_dir else latest_backup(archive)
    if backup_dir is None or not (backup_dir / "manifest.json").is_file():
        raise PublishError("no backup found in data/archive")
    manifest = json.loads((backup_dir / "manifest.json").read_text(encoding="utf-8"))
    saved = None
    if save_current:
        saved = backup(f"live before switching to {manifest['academic_year']} (saved {manifest.get('created', '?')})",
                       root=root, archive=archive or backup_dir.parent)
    kept = set(manifest["files"])
    removed = []
    for item in MANAGED_DIRS:
        for path in sorted((root / item).rglob("*")) if (root / item).is_dir() else []:
            if path.is_file() and path.relative_to(root).as_posix() not in kept:
                path.unlink()
                removed.append(path.relative_to(root).as_posix())
    for rel in manifest["files"]:
        target = MOVED.get(rel, rel)                                  # older backups: files that moved since
        (root / target).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(backup_dir / rel, root / target)
    return {"backup": str(backup_dir), "academic_year": manifest["academic_year"], "restored": len(kept),
            "removed": removed, "saved_current": str(saved) if saved else None}


def _install(rehearsal: Path, root: Path) -> list[str]:
    """Copy the rehearsed edition into the project (after the backup)."""

    live_handbook = root / HANDBOOK_DIR
    removed = []
    for path in sorted(live_handbook.glob("*")):
        if path.is_file():
            removed.append(path.name)
            path.unlink()
    for path in (rehearsal / HANDBOOK_DIR).glob("*"):
        shutil.copy2(path, live_handbook / path.name)
    for name in REHEARSED_OUTPUTS:
        shutil.copy2(rehearsal / KG_DIR / name, root / KG_DIR / name)
    shutil.copy2(rehearsal / MAPPINGS, root / MAPPINGS)
    return sorted(set(removed) - {p.name for p in (rehearsal / HANDBOOK_DIR).glob("*")})


def import_cutoffs(csv_path: Path, db_path: Path) -> int:
    """Add one year's cut-offs to z_scores.db the way the earlier years are stored (records_<year> and
    z_scores_all)."""

    year = csv_path.stem.removeprefix("COP_").removesuffix("_ZScores")
    rows = _csv_rows(csv_path)
    columns = list(rows[0])
    quoted = ", ".join(f'"{c}"' for c in columns)
    with closing(sqlite3.connect(db_path)) as db, db:
        if db.execute("SELECT 1 FROM z_scores_all WHERE academic_year = ? LIMIT 1", (year,)).fetchone():
            raise PublishError(f"{year} is already in {db_path}")
        db.execute(f'CREATE TABLE "records_{year}" ({", ".join(f"{q} TEXT" for q in quoted.split(", "))})')
        db.executemany(f'INSERT INTO "records_{year}" ({quoted}) VALUES ({", ".join("?" * len(columns))})',
                       [[r[c] for c in columns] for r in rows])
        db.executemany(f'INSERT INTO z_scores_all (academic_year, source_file, {quoted}) '
                       f'VALUES (?, ?, {", ".join("?" * len(columns))})',
                       [[year, csv_path.name, *[r[c] for c in columns]] for r in rows])
    return len(rows)


# --- the two steps -------------------------------------------------------------------------------------
def _state_path(data: dict[str, Any]) -> Path:
    return data["stage"] / "publish.json"


def prepare(year: str, *, dry_run: bool = False, force: bool = False, staging_root: Path | None = None) -> dict[str, Any]:
    data = load_stage(year, staging_root)
    warnings = preflight(data, force)
    for warning in warnings:
        _say(f"  ! {warning}")
    ed = new_edition(data)
    _save_previous(data)
    _say(f"Rehearsing {ed['academic_year']} in a temporary copy (nothing live changes yet)…")
    with tempfile.TemporaryDirectory(prefix="campusyamu-publish-") as tmp:
        rehearsal = Path(tmp)
        result = rehearse(data, ed, rehearsal)
        result.update({"academic_year": ed["academic_year"], "warnings": warnings, "dry_run": dry_run,
                       "live_before": edition.academic_year()})
        cut = data["report"]["cutoffs"]
        db = cut["database"]
        result["cutoffs"] = {"year": cut["year"], "status": db["status"], "identical": db.get("identical"),
                             "cells_differing": db.get("cells_differing", 0),
                             "names_differ": len(db.get("names_differ_same_values", []))}
        if dry_run:
            return result
        result["backup"] = str(backup(f"before publishing {ed['academic_year']}"))
        _say(f"  ✓ backup: {result['backup']}")
        result["removed_files"] = _install(rehearsal, paths.PROJECT_ROOT)
        _say(f"  ✓ installed {ed['academic_year']} (edition.json, handbook files, knowledge-graph inputs)")
    if cut["database"]["status"] == "new_year":
        result["cutoffs"]["imported_rows"] = import_cutoffs(Path(cut["file"]), paths.PROJECT_ROOT / ZSCORE_DB)
        _say(f"  ✓ cut-offs {cut['year']} added to z_scores.db ({result['cutoffs']['imported_rows']} courses)")
    result["stage"] = "prepared"
    result["at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    _state_path(data).write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    return result


def finish(year: str, *, force: bool = False, staging_root: Path | None = None) -> dict[str, Any]:
    from campusyamu.knowledge_graph import build_graph, graph_viewer, handbook_prose

    data = load_stage(year, staging_root)
    state_path = _state_path(data)
    if not state_path.is_file():
        raise PublishError("run the prepare step first (make handbook-publish YEAR=…)")
    state = json.loads(state_path.read_text(encoding="utf-8"))
    if edition.academic_year() != data["report"]["academic_year"]:
        raise PublishError(f"the live edition is {edition.academic_year()}, not {data['report']['academic_year']}")
    root = paths.PROJECT_ROOT
    argv = ["--project-root", str(root)]
    _say(f"Finishing {data['report']['academic_year']}…")
    _run("owner interpretations and rules", handbook_prose.main, argv + ["--refresh-deterministic"])
    carried = _carry_over(root, previous_edition(data, state))
    if carried:
        _run(f"carried over {len(carried)} unchanged section(s) from last year", handbook_prose.main,
             argv + ["--refresh-deterministic"])
        for item in carried:
            if item["replaced"] == "llm_harness" and item["this_years_ai_agreed"] is False:
                _say(f"  ! {item['title']}: this year's AI rule differed from last year's for the same text; "
                     "last year's rule is used")
    review = _rule_review(data, root, carried)
    requests = json.loads((root / KG_DIR / "al_extraction_requests.json").read_text(encoding="utf-8"))["requests"]
    proposals = json.loads((root / KG_DIR / "al_rule_proposals.json").read_text(encoding="utf-8"))
    still_open = handbook_prose.open_requests(requests, proposals)
    key = data["report"]["academic_year"].replace("/", "_")
    if (still_open or review["pending"]) and not force:
        lines = []
        if review["auto_rejected"]:
            lines.append("failed the automatic checks and were sent back to the AI: " + ", ".join(review["auto_rejected"]))
        if still_open:
            lines.append(f"{len(still_open)} rule section(s) need the AI extraction: "
                         + ", ".join(r["section_number"] for r in still_open) + f"\n  run (paid): {RULES_COMMAND}")
        if review["pending"]:
            lines.append(f"{len(review['pending'])} AI rule(s) need your decision: {REVIEW_COMMAND.format(key=key)}"
                         f"\n  (cards: {review['file']})")
        raise PublishError("not finished yet:\n  - " + "\n  - ".join(lines)
                           + f"\n  then: make handbook-publish YEAR={key} FINISH=1")
    _run("knowledge graph", build_graph.main, argv)
    _run("graph viewer", graph_viewer.main, [])
    snapshot = record_reference_results() if not still_open and not review["pending"] else None
    todo = _people_todo(data, root)
    _run("travel-time database", _travel_main, [])
    todo += _travel_todo(root)
    _run("handbook search chunks", _search_main, ["chunk"])
    if snapshot is None:
        todo.append("the reference student's results were not recorded (rule sections still open): run the "
                    "paid rule extraction, then this step again")
    result = {**state, "stage": "finished", "finished_at": time.strftime("%Y-%m-%d %H:%M:%S"), "todo": todo,
              "still_open": [r["id"] for r in still_open], "reference_results": snapshot}
    state_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    return result


def record_reference_results(root: Path | None = None) -> dict[str, Any]:
    """The reference student's results on the new graph, written into edition.json (the tests compare
    against them; review them in the finish output)."""

    from campusyamu.agents.course_finder.finder import CourseFinder, StudentProfile
    from campusyamu.knowledge_graph.build_graph import DEFAULT_OUTPUT, load_graph
    from campusyamu.knowledge_graph.neo4j_export import stream_eligibility

    root = Path(root or paths.PROJECT_ROOT)
    finder = CourseFinder()
    try:
        groups = finder.find_courses(StudentProfile.from_inputs(**REFERENCE_STUDENT)).by_group()
    finally:
        finder.close()
    graph = load_graph(root / DEFAULT_OUTPUT)
    stream = {r["target"] for r in stream_eligibility(graph) if r["source"] == "stream:physical-science"}
    snapshot = {"reference_student": {"eligible": len(groups["can_apply"]) + len(groups["with_conditions"]),
                                      "not_eligible": len(groups["not_eligible"])},
                "physical_science_courses": len(stream)}
    data = dict(edition.load(root))
    data["checks"] = {**data.get("checks", {}), **snapshot}
    edition.write(data, root)
    _say(f"  ✓ reference student recorded: eligible {snapshot['reference_student']['eligible']}, not eligible "
         f"{snapshot['reference_student']['not_eligible']}; Physical Science can apply for "
         f"{snapshot['physical_science_courses']} courses (review these numbers)")
    return snapshot


def _rule_review(data: dict[str, Any], root: Path, carried: list[dict[str, Any]]) -> dict[str, Any]:
    """AI rules: send back the ones failing the automatic checks, write the review page, list the pending."""

    from campusyamu.admin_panel import rules_review

    auto_rejected = []
    all_cards = rules_review.cards(root)
    for card in all_cards:
        if card.blocked and card.status != "rejected":
            rules_review.decide(card.request_id, "rejected", "failed the automatic checks: " +
                                "; ".join(i.message for i in card.issues if i.level == "blocking"), root, card=card)
            auto_rejected.append(card.title)
    page = data["stage"] / "rule_review.md"
    page.write_text(rules_review.render(all_cards, carried), encoding="utf-8")
    pending = [c for c in all_cards if c.status not in ("approved", "rejected")]
    return {"pending": [c.request_id for c in pending], "auto_rejected": auto_rejected, "file": str(page),
            "approved": [c.request_id for c in all_cards if c.status == "approved"]}


def _travel_main(argv: list[str]) -> int:
    from campusyamu.agents.travel_time import build_db

    return build_db.main(argv)


def _search_main(argv: list[str]) -> int:
    from campusyamu.handbook_search.__main__ import main

    return main(argv)


def _people_todo(data: dict[str, Any], root: Path) -> list[str]:
    todo = []
    graph = json.loads((root / KG_DIR / "normalized_graph_data.json").read_text(encoding="utf-8"))
    categories = json.loads(paths.COURSE_CATEGORIES.read_text(encoding="utf-8")).get("courses", {})
    missing = [f"{c['code']} {c['name']}" for c in graph["courses"] if str(c["code"]) not in categories]
    if missing:
        todo.append("add interest categories to data/reference/course_categories.json for: " + "; ".join(missing))
    if _arts_rules_wording_changed(data, root):
        todo.append("the Arts basket rules (2.2.1.1) are worded differently from last year: they are code "
                    "(knowledge_graph/arts_rules.py); compare them with the new text")
    return todo


def _arts_rules_wording_changed(data: dict[str, Any], root: Path) -> bool:
    """Do the Arts general units (baskets, exceptions; not the special course blocks) read differently from
    last year? Layout (dashes, numbering) does not count. Without last year's files: assume they changed."""

    from campusyamu.admin_panel.rules_review import requirement_key

    state_path = _state_path(data)
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.is_file() else None
    previous = previous_edition(data, state)
    if previous is None:
        return True

    def general(requests: list[dict[str, Any]]) -> dict[str, str]:
        return {r["id"]: re.sub(r"\d", "", requirement_key(r)) for r in requests
                if r["id"].startswith("al-extraction:2.2.1.1:") and ":special-" not in r["id"]}

    now = general(json.loads((root / KG_DIR / "al_extraction_requests.json").read_text(encoding="utf-8"))["requests"])
    return now != general(previous[0])


def _travel_todo(root: Path) -> list[str]:
    review = root / "data/processed/travel/offering_sites_review.csv"
    if not review.is_file():
        return []
    rows = _csv_rows(review)
    flagged = [r for r in rows if str(r.get("needs_review", "")).strip() in ("1", "True", "true")]
    if not flagged:
        return []
    names = "; ".join(f"{r.get('uni_code')} {r.get('course_name', '')}".strip() for r in flagged[:12])
    return [f"{len(flagged)} offering(s) have no confirmed campus (data/processed/travel/offering_sites_review.csv; "
            f"decide them in data/reference/travel_decisions.json, then make travel-db): {names}"]


__all__ = ["PublishError", "backup", "finish", "import_cutoffs", "latest_backup", "load_stage", "new_edition",
           "prepare", "preflight", "rehearse", "rollback"]
