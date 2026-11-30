"""Admin panel: the publish step (backup, edition file, cut-off import, rollback, rehearsal).

The fast tests use temporary folders. The rehearsal test runs the whole free pipeline on the staged 2024/25
book in a temporary copy (nothing live changes); it needs data/staging/2024_2025 and runs only with
HANDBOOK_TESTS=1 (`make handbook-test`).
"""

from __future__ import annotations

import csv
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from campusyamu.admin_panel import publish
from campusyamu.admin_panel.handbook.cutoffs import DISTRICTS
from campusyamu.core import edition, paths


def _stage(root: Path, *, problems: list[str] | None = None, year: str = "2025/2026") -> dict:
    stage = root / "staging" / year.replace("/", "_")
    (stage / "tables").mkdir(parents=True)
    tables = {"uni_codes": [{"uni_code": "001A"}, {"uni_code": "141D"}],
              "ol_requirements": [{"uni_codes": "001A"}], "aptitude_tests": [],
              "course_intake": [{"code": "001"}, {"code": "141"}],
              "offering_intake": [{"x": "1"}, {"x": "2"}, {"x": "3"}]}               # 2 offerings + 1 additional
    for name, rows in tables.items():
        with (stage / "tables" / f"{name}.csv").open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]) if rows else ["x"])
            writer.writeheader()
            writer.writerows(rows)
    report = {"academic_year": year, "pages": 210,
              "body": {"review": []},
              "tables": {"pages": {"uni_codes": [149, 150], "ol": [156], "aptitude": [158],
                                   "course_intake": [200, 201], "offering_intake": [203, 206]},
                         "problems": problems or [], "counts": {"total_intake": "42937"}},
              "cutoffs": {"problems": [], "database": {"status": "in_database", "identical": True}},
              "changes": {"tables": {"courses": {"added": [{"code": "141", "course": "Sports Science"}]}}}}
    (stage / "report.json").write_text(json.dumps(report))
    (stage / "sources.json").write_text(json.dumps({"book": "x.pdf", "tables": {}, "cutoffs": {}}))
    return {"stage": stage, "report": report, "sources": {}, "verify": None}


class EditionTests(unittest.TestCase):
    def test_new_edition_counts_come_from_the_converter(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ed = publish.new_edition(_stage(Path(tmp)))
        self.assertEqual(ed["academic_year"], "2025/2026")
        self.assertEqual(ed["pdf_pages"], 210)
        self.assertEqual(ed["datasets"]["course-offerings"], {"pages": [149, 150], "records": 2})
        self.assertEqual(ed["datasets"]["offering-intake"]["records"], 2)
        self.assertEqual(ed["datasets"]["additional-intake"]["records"], 1)
        self.assertEqual(ed["datasets"]["course-intake"]["records"], 2)
        self.assertEqual(ed["new_courses"], ["141"])
        self.assertEqual(ed["printed_total_intake"], 42937)

    def test_edition_file_drives_the_registry(self) -> None:
        from campusyamu.knowledge_graph.source_registry import dataset_id, source_specs

        with tempfile.TemporaryDirectory() as tmp:
            edition.write({"academic_year": "2025/2026", "pdf_pages": 210,
                           "datasets": {"course-offerings": {"pages": [149, 150], "records": 255}}}, tmp)
            specs = {s.source_id: s for s in source_specs(tmp)}
            self.assertEqual(edition.file_key(tmp), "2025_2026")
        self.assertEqual(specs["uni-code-assignments"].relative_path, "data/raw/handbook/ugc_uni_codes_2025_2026.md")
        self.assertEqual(specs["uni-code-assignments"].logical_datasets[0].expected_records, 255)
        self.assertEqual(dataset_id("2025/2026"), "ugc-handbook-2025-2026")

    def test_preflight(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(publish.PublishError):
                publish.preflight(_stage(Path(tmp), problems=["no uni-codes found"]), force=False)
        with tempfile.TemporaryDirectory() as tmp:
            warnings = publish.preflight(_stage(Path(tmp), problems=["no uni-codes found"]), force=True)
        self.assertTrue(any("forced past" in w for w in warnings))
        self.assertTrue(any("AI check was not run" in w for w in warnings))
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(publish.PublishError):                   # already the live edition
                publish.preflight(_stage(Path(tmp), year=edition.academic_year()), force=False)


class CutoffImportTests(unittest.TestCase):
    def test_import_matches_the_existing_layout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path, csv_path = Path(tmp) / "z.db", Path(tmp) / "COP_2025_2026_ZScores.csv"
            cols = ", ".join(f'"{d}" TEXT' for d in DISTRICTS)
            with closing(sqlite3.connect(db_path)) as db, db:
                db.execute(f'CREATE TABLE z_scores_all (academic_year TEXT, source_file TEXT, "Course of Study" TEXT, {cols})')
            with csv_path.open("w", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=["Course of Study", *DISTRICTS])
                writer.writeheader()
                writer.writerow({"Course of Study": "MEDICINE (University of Colombo)", **{d: "2.1000" for d in DISTRICTS}})
            self.assertEqual(publish.import_cutoffs(csv_path, db_path), 1)
            with closing(sqlite3.connect(db_path)) as db:
                row = db.execute('SELECT academic_year, source_file, "Course of Study", "COLOMBO" FROM z_scores_all').fetchone()
                own = db.execute('SELECT COUNT(*) FROM "records_2025_2026"').fetchone()[0]
            self.assertEqual(row, ("2025_2026", "COP_2025_2026_ZScores.csv", "MEDICINE (University of Colombo)", "2.1000"))
            self.assertEqual(own, 1)
            with self.assertRaises(publish.PublishError):                   # never twice
                publish.import_cutoffs(csv_path, db_path)


class BackupRollbackTests(unittest.TestCase):
    def test_rollback_restores_exactly_and_removes_added_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, archive = Path(tmp) / "project", Path(tmp) / "archive"
            handbook = root / publish.HANDBOOK_DIR
            handbook.mkdir(parents=True)
            (handbook / "ugc_uni_codes_2024_2025.md").write_text("old table")
            (root / publish.MAPPINGS).parent.mkdir(parents=True)
            (root / publish.MAPPINGS).write_text('{"course_aliases": {"A (New)": "A"}}')
            backup = publish.backup("test", root=root, archive=archive)
            (handbook / "ugc_uni_codes_2024_2025.md").unlink()                # the publish replaces it
            (handbook / "ugc_uni_codes_2025_2026.md").write_text("new table")
            (root / publish.MAPPINGS).write_text('{"course_aliases": {}}')
            result = publish.rollback(root=root, archive=archive)
            self.assertEqual(result["backup"], str(backup))
            self.assertEqual((handbook / "ugc_uni_codes_2024_2025.md").read_text(), "old table")
            self.assertFalse((handbook / "ugc_uni_codes_2025_2026.md").exists())
            self.assertIn("A (New)", (root / publish.MAPPINGS).read_text())
            self.assertEqual(result["removed"], ["data/raw/handbook/ugc_uni_codes_2025_2026.md"])
            saved = Path(result["saved_current"])                              # the live edition was kept first
            self.assertEqual((saved / "data/raw/handbook/ugc_uni_codes_2025_2026.md").read_text(), "new table")
            self.assertEqual([e["name"] for e in publish.editions(archive)], sorted([saved.name, backup.name], reverse=True))
            again = publish.rollback(saved, root=root, archive=archive)          # and switching back works
            self.assertEqual((handbook / "ugc_uni_codes_2025_2026.md").read_text(), "new table")
            self.assertFalse((handbook / "ugc_uni_codes_2024_2025.md").exists())
            self.assertEqual(len(publish.editions(archive)), 3)
            self.assertTrue(Path(again["saved_current"]).is_dir())


class OldBackupTests(unittest.TestCase):
    def test_name_mappings_from_an_older_backup_go_to_the_new_place(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, backup = Path(tmp) / "project", Path(tmp) / "archive" / "2024_2025__20260101-000000"
            old = "src/campusyamu/knowledge_graph/name_mappings.json"
            (backup / old).parent.mkdir(parents=True)
            (backup / old).write_text('{"course_aliases": {"A (New)": "A"}}')
            (backup / "manifest.json").write_text(json.dumps({"academic_year": "2024/2025", "files": [old]}))
            (root / publish.MAPPINGS).parent.mkdir(parents=True)
            (root / publish.MAPPINGS).write_text('{"course_aliases": {}}')
            publish.rollback(backup, root=root)
            self.assertIn("A (New)", (root / publish.MAPPINGS).read_text())
            self.assertFalse((root / old).exists())


@unittest.skipUnless(os.environ.get("HANDBOOK_TESTS") == "1"
                     and (paths.STAGING_DIR / "2024_2025/report.json").is_file(),
                     "set HANDBOOK_TESTS=1 (make handbook-test) after converting the 2024/25 book")
class RehearsalTests(unittest.TestCase):
    """The free pipeline on the converted 2024/25 book, in a temporary copy: every stage passes and the
    parser output equals the live edition's (nothing live changes)."""

    def test_rehearsal_of_the_live_year(self) -> None:
        live_files = sorted(p.name for p in (paths.PROJECT_ROOT / publish.HANDBOOK_DIR).iterdir())
        result = publish.prepare("2024_2025", dry_run=True, force=True)
        self.assertEqual(result["graph_counts"], edition.checks()["graph_counts"])
        self.assertEqual(result["edition"]["checks"]["intake_totals"], edition.checks()["intake_totals"])
        self.assertEqual(result["rule_sections"], 128)
        self.assertEqual(result["dropped_aliases"], [])
        self.assertEqual(sorted(p.name for p in (paths.PROJECT_ROOT / publish.HANDBOOK_DIR).iterdir()), live_files)


if __name__ == "__main__":
    unittest.main()
