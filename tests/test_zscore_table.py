"""The cut-off table is read once and kept in memory: the same answers as reading it for every course, one read however
many courses are analysed at once, and a changed file is noticed."""

from __future__ import annotations

import shutil
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest import mock

from campusyamu.agents.zscore import ZScoreAgent
from campusyamu.agents.zscore.constants import DISTRICTS
from campusyamu.agents.zscore.models import ZScoreRequest
from campusyamu.agents.zscore.repository import SQLScoreStore
from campusyamu.agents.zscore.text import (canonical_institution, course_key, split_course_title,
                                           split_course_variant)
from campusyamu.core.paths import ZSCORE_DB

STREAMS = (None, "Commerce", "Arts", "Physical Science")


def all_rows() -> list[sqlite3.Row]:
    with closing(sqlite3.connect(f"{ZSCORE_DB.as_uri()}?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        return db.execute('SELECT * FROM z_scores_all ORDER BY academic_year, "Course of Study"').fetchall()


def expected(rows: list[sqlite3.Row], course: str, district: str, stream: str | None) -> list[tuple]:
    """The plain way, straight from the course's rows: (year, course shown, institution, cut-off, printed title)."""

    found = []
    for row in rows:
        name, institution = split_course_title(row["Course of Study"])
        _, letter, variant = split_course_variant(name)
        value = str(row[district] if row[district] is not None else "").strip()
        if value:
            found.append((row["academic_year"], row["Course of Study"], institution, letter, variant, value))
    variants = {(f[3], f[4]) for f in found if f[3]}
    wanted = SQLScoreStore._variant_for(stream, variants)
    out, seen = [], set()
    for year, title, institution, letter, variant, value in found:
        if letter and wanted and (letter, variant) != wanted:
            continue
        shown = course + (f" — {letter} ({variant})" if letter and not wanted else "")
        key = (year, shown, canonical_institution(institution))
        if key not in seen:
            seen.add(key)
            out.append((*key, value, title))
    return out


class SameAnswersTests(unittest.TestCase):
    def test_every_course_in_every_district(self) -> None:
        rows, store = all_rows(), SQLScoreStore(ZSCORE_DB)
        names = {course_key(n): n for n in (split_course_variant(split_course_title(r["Course of Study"])[0])[0]
                                            for r in rows)}
        keys = [course_key(split_course_variant(split_course_title(r["Course of Study"])[0])[0]) for r in rows]
        self.assertGreater(len(names), 100)
        checked = 0
        for key, name in names.items():
            mine = [r for r, k in zip(rows, keys) if k == key]
            split = any(split_course_variant(split_course_title(r["Course of Study"])[0])[1] for r in mine)
            for district in DISTRICTS:
                for stream in STREAMS if split else STREAMS[:1]:
                    got = store.fetch_history(ZScoreRequest(district=district, course=name, z_score=1.0, stream=stream))
                    self.assertEqual([(m["academic_year"], m["course"], m["institution"], m["z_score"], m["source_title"])
                                      for m in got["matches"]], expected(mine, name, district, stream),
                                     (name, district, stream))
                    checked += bool(got["matches"])
        self.assertGreater(checked, 2000)
        self.assertEqual(store.academic_years, tuple(sorted({r["academic_year"] for r in rows})))


class ChangingFileTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "z.db"
        shutil.copy(ZSCORE_DB, self.path)
        self.agent = ZScoreAgent(self.path)

    def ask(self) -> dict:
        return self.agent.analyze(district="Gampaha", course="Medicine", z_score=2.1)

    def add_year(self, path: Path) -> None:
        """What a publish does: the newest year's rows again, as a year later."""

        with closing(sqlite3.connect(path)) as db, db:
            last = db.execute("SELECT max(academic_year) FROM z_scores_all").fetchone()[0]
            cols = ", ".join(f'"{c}"' for c in ("Course of Study", *DISTRICTS))
            have = {r[1] for r in db.execute("PRAGMA table_info(z_scores_all)")}
            extra = ("source_file, ", "'test', ") if "source_file" in have else ("", "")
            db.execute(f"INSERT INTO z_scores_all (academic_year, {extra[0]}{cols}) "
                       f"SELECT '2098_2099', {extra[1]}{cols} FROM z_scores_all WHERE academic_year = ?", (last,))

    def test_the_file_is_read_once(self) -> None:
        with mock.patch.object(self.agent.store, "_read_table", wraps=self.agent.store._read_table) as read, \
                mock.patch.object(self.agent.store, "all_numeric_histories",
                                  wraps=self.agent.store.all_numeric_histories) as fit, \
                ThreadPoolExecutor(12) as pool:
            answers = list(pool.map(lambda _: self.ask(), range(60)))
        self.assertEqual((read.call_count, fit.call_count), (1, 1))
        self.assertTrue(all(a == answers[0] for a in answers))
        self.assertEqual(answers[0], self.ask())                         # nobody changed the shared table

    def test_a_published_year_is_noticed(self) -> None:
        before, calibration = self.ask(), self.agent.analyzer.calibration
        self.add_year(self.path)
        after = self.ask()
        self.assertEqual(self.agent.store.academic_years[-1], "2098_2099")
        self.assertNotEqual(after["reports"], before["reports"])
        self.assertIsNot(self.agent.analyzer.calibration, calibration)
        self.assertEqual(after, ZScoreAgent(self.path).analyze(district="Gampaha", course="Medicine", z_score=2.1))

    def test_a_replaced_file_is_noticed(self) -> None:
        before = self.ask()
        other = self.path.with_name("other.db")
        shutil.copy(self.path, other)
        self.add_year(other)
        other.replace(self.path)                                         # an edition switched
        self.assertNotEqual(self.ask()["reports"], before["reports"])


if __name__ == "__main__":
    unittest.main()
