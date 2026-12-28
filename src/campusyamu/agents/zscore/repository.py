"""Read-only access to historical cutoff records.

A search compares the student with ~50 courses, so the whole table (about 1,300 rows) is read once, grouped by course
and kept in memory; it used to be read and its names cleaned again for every course, which was nearly all of a
search's CPU. The file is checked on each use: after a publish adds a year or an edition is switched, it is read again.
"""

from __future__ import annotations

import sqlite3
import threading
from contextlib import closing
from pathlib import Path
from typing import Any, NamedTuple

from .constants import DEFAULT_DATABASE_PATH, DISTRICTS
from .models import CutoffPoint, ZScoreRequest
from .text import (
    academic_year_start,
    canonical_district,
    canonical_institution,
    course_key,
    normalized_text,
    split_course_title,
    split_course_variant,
)


class CutoffRow(NamedTuple):
    """One printed line of one year's table: a course at an institution, with every district's cut-off."""

    academic_year: str
    title: str
    institution: str
    letter: str | None
    variant: str | None
    cutoffs: dict[str, Any]                       # district -> as printed


class CutoffTable(NamedTuple):
    version: tuple[int, ...]                      # which state of the file this was read from
    by_course: dict[str, list[CutoffRow]]         # course_key -> rows, by year and title
    academic_years: tuple[str, ...]


class SQLScoreStore:
    """Retrieve application-owned, parameterized queries from SQLite. Safe to use from several threads."""

    def __init__(self, database_path: str | Path = DEFAULT_DATABASE_PATH) -> None:
        self.database_path = Path(database_path).expanduser().resolve()
        if not self.database_path.is_file():
            raise FileNotFoundError(f"Z-score database not found: {self.database_path}")
        required_columns = {"academic_year", "Course of Study", *DISTRICTS}
        missing_columns = sorted(required_columns - self._read_columns())
        if missing_columns:
            raise ValueError(
                "The z_scores_all table is missing required columns: "
                + ", ".join(missing_columns)
            )
        self._table: CutoffTable | None = None
        self._table_lock = threading.Lock()

    @property
    def version(self) -> tuple[int, ...]:
        """Changes when the database file is replaced or written to."""

        stat = self.database_path.stat()
        return stat.st_ino, stat.st_mtime_ns, stat.st_size

    def table(self) -> CutoffTable:
        """The cut-off table in memory, read again when the file has changed. Shared: never change what it holds."""

        table = self._table
        if table is not None and table.version == self.version:
            return table
        with self._table_lock:                    # courses are analysed side by side: one of them reads, the rest wait
            version = self.version                # before reading: a write meanwhile is then seen as a change
            if self._table is None or self._table.version != version:
                self._table = self._read_table(version)
            return self._table

    def _read_table(self, version: tuple[int, ...]) -> CutoffTable:
        district_columns = ", ".join(f'"{district}"' for district in DISTRICTS)
        with closing(self._connect()) as connection:
            rows = connection.execute(
                f'SELECT academic_year, "Course of Study", {district_columns} '
                'FROM z_scores_all ORDER BY academic_year, "Course of Study"'
            ).fetchall()
        by_course: dict[str, list[CutoffRow]] = {}
        for row in rows:
            title = str(row["Course of Study"])
            course, institution = split_course_title(title)
            base, letter, variant = split_course_variant(course)
            by_course.setdefault(course_key(base), []).append(CutoffRow(
                str(row["academic_year"]), title, institution, letter, variant,
                {district: row[district] for district in DISTRICTS}))
        years = sorted({str(row["academic_year"]) for row in rows if row["academic_year"] is not None})
        return CutoffTable(version, by_course, tuple(years))

    def fetch_history(self, request: ZScoreRequest) -> dict[str, Any]:
        """Return every published year for a course and applicant district."""

        district = canonical_district(request.district)
        if district is None:
            return self._result(
                request,
                status="invalid_district",
                message=f"Unknown Sri Lankan district: {request.district}.",
            )

        # Names vary across years: courses are compared by course_key, institutions by canonical_institution.
        candidates = []
        for row in self.table().by_course.get(course_key(request.course), ()):
            cutoff = row.cutoffs[district]
            if cutoff is None or not str(cutoff).strip():
                continue
            candidates.append((row.academic_year, row.title, row.institution, row.letter, row.variant,
                               str(cutoff).strip()))

        variants = {(letter, variant) for *_, letter, variant, _ in candidates if letter}
        wanted_variant = self._variant_for(request.stream, variants)
        matches: list[dict[str, str]] = []
        seen: set[tuple[str, str, str]] = set()
        for academic_year, title, institution, letter, variant, cutoff in candidates:
            if letter and wanted_variant and (letter, variant) != wanted_variant:
                continue
            display = request.course + (f" — {letter} ({variant})" if letter and not wanted_variant else "")
            canonical = canonical_institution(institution)
            key = (academic_year, display, canonical)
            if key in seen:            # same year printed under two name variants
                continue
            seen.add(key)
            matches.append(
                {
                    "academic_year": academic_year,
                    "course": display,
                    "institution": canonical,
                    "district": district.title(),
                    "z_score": cutoff,
                    "source_table": "z_scores_all",
                    "source_title": title,
                }
            )

        if not matches:
            return self._result(
                request,
                status="not_found",
                message=(
                    f"No {request.course} cutoff history was found for "
                    f"{district.title()} district."
                ),
            )
        return self._result(
            request,
            status="success",
            message=(
                f"Found {len(matches)} historical {request.course} cutoff record(s) "
                f"for {district.title()} district."
            ),
            matches=matches,
        )

    @staticmethod
    def _variant_for(stream: str | None, variants: set[tuple[str, str]]) -> tuple[str, str] | None:
        """The stream-specific cut-off list for this student, when the course has several."""

        if not variants or not stream:
            return None
        text = normalized_text(stream)
        for letter, variant in sorted(variants):
            if variant != "any" and text.startswith(variant):
                return letter, variant
        return next(((l, v) for l, v in sorted(variants) if v == "any"), None)

    @property
    def academic_years(self) -> tuple[str, ...]:
        return self.table().academic_years

    def all_numeric_histories(self) -> tuple[tuple[CutoffPoint, ...], ...]:
        """Load usable histories for one global forecast calibration."""

        district_columns = ", ".join(f'"{district}"' for district in DISTRICTS)
        with closing(self._connect()) as connection:
            rows = connection.execute(
                f'SELECT academic_year, "Course of Study", {district_columns} '
                'FROM z_scores_all ORDER BY academic_year, "Course of Study"'
            ).fetchall()

        grouped: dict[tuple[str, str, str], dict[int, CutoffPoint]] = {}
        for row in rows:
            course, institution = split_course_title(str(row["Course of Study"]))
            base, letter, variant = split_course_variant(course)
            course = course_key(base) + (f" {letter}" if letter else "")
            institution = canonical_institution(institution)
            academic_year = str(row["academic_year"])
            year = academic_year_start(academic_year)
            for district in DISTRICTS:
                try:
                    cutoff = float(row[district])
                except (TypeError, ValueError):
                    continue
                series_key = (course, institution, district)
                # one point per year even when a year is printed under two name variants
                grouped.setdefault(series_key, {}).setdefault(
                    year, CutoffPoint(year, academic_year, cutoff)
                )
        return tuple(
            tuple(sorted(history.values()))
            for history in grouped.values()
            if len(history) >= 3
        )

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(
            self.database_path.as_uri() + "?mode=ro",
            uri=True,
            timeout=10,
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA query_only = ON")
        return connection

    def _read_columns(self) -> set[str]:
        with closing(self._connect()) as connection:
            table = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                ("z_scores_all",),
            ).fetchone()
            if table is None:
                raise ValueError("The database does not contain a z_scores_all table.")
            return {
                str(row[1])
                for row in connection.execute('PRAGMA table_info("z_scores_all")')
            }

    @staticmethod
    def _escape_like(value: str) -> str:
        return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")

    def _result(
        self,
        request: ZScoreRequest,
        *,
        status: str,
        message: str,
        matches: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        return {
            "status": status,
            "message": message,
            "input": request.to_dict(),
            "matches": matches or [],
            "source": {
                "database": str(self.database_path),
                "table": "z_scores_all",
                "read_only": True,
            },
        }
