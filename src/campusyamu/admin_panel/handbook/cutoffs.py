"""Track C: Section 9 of the handbook — the previous academic year's cut-off Z-scores — as table rows.

The cut-off pages are printed sideways. On the page, each course of study is a band of text written
left-to-right-upside-down (its name, then "(University ...)"), each district a column label written
bottom-to-top, and each value sits where the two cross. Values are read by position, not by a table
finder, so a course with no qualified candidates ("NQC") or a negative Z-score is read like any other.

The year comes from the page itself ("UNIVERSITY ADMISSION - ACADEMIC YEAR 2024/2025"), never from the
book's own year, so a year cannot be mislabelled.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .book import YEAR_RE, Book, HandbookError

DISTRICTS = (
    "COLOMBO", "GAMPAHA", "KALUTARA", "MATALE", "KANDY", "NUWARA ELIYA", "GALLE", "MATARA",
    "HAMBANTOTA", "JAFFNA", "KILINOCHCHI", "MANNAR", "MULLAITIVU", "VAVUNIYA", "TRINCOMALEE",
    "BATTICALOA", "AMPARA", "PUTTALAM", "KURUNEGALA", "ANURADHAPURA", "POLONNARUWA", "BADULLA",
    "MONARAGALA", "KEGALLE", "RATNAPURA",
)
VALUE_RE = re.compile(r"^(-?\d\.\d{4}|NQC)$")
PAGE_MARKER = 'Minimum "Z" Scores'


@dataclass
class CutoffTable:
    year: str                                   # the year the cut-offs are for, e.g. "2024/2025"
    rows: list[dict[str, str]] = field(default_factory=list)   # {"Course of Study": ..., "COLOMBO": ...}
    pages: list[int] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    row_pages: dict[str, int] = field(default_factory=dict)   # course -> PDF page


def _lines(page: Any) -> list[tuple[str, tuple[float, float], tuple[float, float, float, float]]]:
    out = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            text = " ".join(" ".join(s["text"] for s in line["spans"]).split())
            if text:
                out.append((text, tuple(round(v) for v in line["dir"]), tuple(line["bbox"])))
    return out


def _cluster(values: list[float], gap: float) -> list[float]:
    """Centres of groups of nearby numbers."""

    groups: list[list[float]] = []
    for v in sorted(values):
        if groups and v - groups[-1][-1] <= gap:
            groups[-1].append(v)
        else:
            groups.append([v])
    return [sum(g) / len(g) for g in groups]


def read_page(page: Any, number: int) -> tuple[str | None, list[dict[str, str]], list[str]]:
    """(year, rows, problems) for one cut-off page."""

    lines = _lines(page)
    problems: list[str] = []
    year = None
    for text, _, _ in lines:
        match = re.search(r"UNIVERSITY\s+ADMISSION\s*-\s*ACADEMIC\s+YEAR\s+(\d{4}\s*/\s*\d{4})", text, re.I)
        if match:
            year = match.group(1).replace(" ", "")
    districts: dict[str, float] = {}
    values: list[tuple[str, float, float]] = []       # text, x-centre, y-centre
    labels: list[tuple[str, float, float]] = []       # text, y-centre, x-left (reading order key)
    for text, direction, (x0, y0, x1, y1) in lines:
        xc, yc = (x0 + x1) / 2, (y0 + y1) / 2
        if direction == (0, -1) and text in DISTRICTS and text not in districts:
            districts[text] = xc
        elif direction == (0, -1) and VALUE_RE.match(text):
            values.append((text, xc, yc))
        elif direction == (-1, 0):
            labels.append((text, yc, x1))
    if len(districts) != len(DISTRICTS):
        problems.append(f"page {number}: found {len(districts)} of 25 district columns")
        return year, [], problems

    row_centres = _cluster([yc for _, _, yc in values], gap=6)
    by_row: dict[int, list[tuple[str, float]]] = {}
    for text, yc, xr in labels:
        nearest = min(range(len(row_centres)), key=lambda i: abs(row_centres[i] - yc), default=None)
        if nearest is None or abs(row_centres[nearest] - yc) > 14:
            continue                                  # titles and notes, not a course label
        by_row.setdefault(nearest, []).append((text, yc))

    rows = []
    for index, centre in sorted(enumerate(row_centres), key=lambda item: -item[1]):   # top of print first
        parts = sorted(by_row.get(index, []), key=lambda item: -item[1])   # upside-down text: higher y first
        name = " ".join(text for text, _ in parts)
        if not name:
            problems.append(f"page {number}: a row of values at y={centre:.0f} has no course label")
            continue
        row = {"Course of Study": name}
        for text, xc, yc in values:
            if abs(yc - centre) > 6:
                continue
            district = min(districts, key=lambda d: abs(districts[d] - xc))
            if abs(districts[district] - xc) > 5:
                problems.append(f"page {number}: value {text} for {name} is not under a district")
                continue
            if district in row:
                problems.append(f"page {number}: two values for {name} / {district}")
            row[district] = text
        missing = [d for d in DISTRICTS if d not in row]
        if missing:
            problems.append(f"page {number}: {name} has no value for {', '.join(missing)}")
        rows.append(row)
    return year, rows, problems


def extract_cutoffs(book: Book) -> CutoffTable:
    pages = book.find_pages(PAGE_MARKER, "ACADEMIC YEAR")
    if not pages:
        raise HandbookError("No cut-off pages (Section 9) found")
    years: set[str] = set()
    table = CutoffTable(year="", pages=pages)
    for number in pages:
        year, rows, problems = read_page(book.page(number), number)
        if year:
            years.add(year)
        table.rows.extend(rows)
        table.problems.extend(problems)
        table.row_pages.update({r["Course of Study"]: number for r in rows})
    if len(years) != 1:
        raise HandbookError(f"Cut-off pages name {sorted(years) or 'no'} academic year(s); expected one")
    table.year = years.pop()
    names = [r["Course of Study"] for r in table.rows]
    for name in sorted({n for n in names if names.count(n) > 1}):
        table.problems.append(f"course listed twice: {name}")
    return table


def check_year(book: Book, table: CutoffTable) -> list[str]:
    """The handbook for N/N+1 prints the cut-offs of N-1/N."""

    start = int(book.academic_year.split("/")[0])
    expected = f"{start - 1}/{start}"
    return [] if table.year == expected else [
        f"book {book.academic_year} prints cut-offs for {table.year}; expected {expected}"]


__all__ = ["CutoffTable", "DISTRICTS", "check_year", "extract_cutoffs", "YEAR_RE"]
