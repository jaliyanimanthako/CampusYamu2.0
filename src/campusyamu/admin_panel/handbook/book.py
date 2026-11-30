"""Opening a UGC handbook PDF: its academic year, page text and table cells with their spaces kept.

PyMuPDF's table finder gets the grid right but loses spaces inside cells ("UNIVERSITYOFCOLOMBO"), so
`cell_text` rebuilds each cell from the page's words that fall inside the cell box.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Any, Sequence

import pymupdf

YEAR_RE = re.compile(r"ACADEMIC\s+YEAR\s+(\d{4})\s*/\s*(\d{4})", re.I)


class HandbookError(RuntimeError):
    """The PDF is not a handbook this converter understands."""


def year_key(year: str) -> str:
    """'2024/2025' -> '2024_2025' (the z_scores.db spelling)."""

    return year.replace("/", "_")


@dataclass
class Book:
    path: Path
    doc: Any = field(repr=False)

    @classmethod
    def open(cls, path: str | Path) -> "Book":
        path = Path(path).expanduser().resolve()
        if not path.is_file():
            raise HandbookError(f"Handbook PDF not found: {path}")
        return cls(path=path, doc=pymupdf.open(path))

    @property
    def page_count(self) -> int:
        return self.doc.page_count

    def page(self, number: int) -> Any:
        """1-based, like the handbook's PDF page markers."""

        return self.doc[number - 1]

    def text(self, number: int) -> str:
        return self.page(number).get_text()

    @cached_property
    def academic_year(self) -> str:
        """The year printed in the running footer of most pages ('2025/2026')."""

        counts: dict[str, int] = {}
        for number in range(1, min(self.page_count, 40) + 1):
            for start, end in YEAR_RE.findall(self.text(number)):
                if int(end) == int(start) + 1:
                    counts[f"{start}/{end}"] = counts.get(f"{start}/{end}", 0) + 1
        if not counts:
            raise HandbookError("Could not find the academic year in the first pages")
        return max(counts, key=counts.get)

    def find_pages(self, *needles: str) -> list[int]:
        """Pages whose text contains every needle (case-insensitive, spaces collapsed)."""

        wanted = [_squash(n) for n in needles]
        return [n for n in range(1, self.page_count + 1)
                if all(w in _squash(self.text(n)) for w in wanted)]

    def tables(self, number: int) -> list[list[list[str]]]:
        """Every table on a page as rows of cell text (spaces kept, line breaks joined)."""

        page = self.page(number)
        words = page.get_text("words")
        out = []
        for table in page.find_tables().tables:
            rows = []
            for row in table.rows:
                rows.append([cell_text(words, cell) for cell in row.cells])
            out.append(rows)
        return out


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text).casefold()


def cell_text(words: Sequence[tuple], bbox: Sequence[float] | None) -> str:
    """The words whose centre lies in `bbox`, in reading order, joined with single spaces."""

    if bbox is None:
        return ""
    x0, y0, x1, y1 = bbox
    inside = [w for w in words
              if x0 - 1 <= (w[0] + w[2]) / 2 <= x1 + 1 and y0 - 1 <= (w[1] + w[3]) / 2 <= y1 + 1]
    inside.sort(key=lambda w: (round((w[1] + w[3]) / 2 / 3), w[0]))   # line by line, left to right
    return " ".join(w[4] for w in inside).strip()


def clean_cell(text: str | None) -> str:
    """Bullets and stray symbols dropped, whitespace collapsed."""

    text = (text or "").replace("", "").replace("▪", "").replace("•", "")
    return re.sub(r"\s+", " ", text).strip()
