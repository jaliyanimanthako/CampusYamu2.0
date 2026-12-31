"""Which UGC handbook edition is live: data/raw/handbook/edition.json.

One small file says which academic year the handbook files in data/raw/handbook are for, how many pages
the PDF has, and how many rows each table must have (the knowledge-graph parsers check those counts, so
a truncated file fails loudly). The admin panel's publish step writes it when a new book goes live; the
knowledge-graph code, the prompts and the tests read it instead of hard-coding one year.

    from campusyamu.core import edition
    edition.academic_year()          # "2024/2025"
    edition.file_key()               # "2024_2025" (the table files' suffix)
    edition.records("course-intake") # 126

Without the file the 2024/25 edition (the first one the project was built on) is assumed.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from .paths import PROJECT_ROOT

EDITION_FILE = Path("data/raw/handbook/edition.json")

# The 2024/25 book: the values the project was built and tested on.
DEFAULT: dict[str, Any] = {
    "academic_year": "2024/2025",
    "pdf_pages": 208,
    "datasets": {
        "handbook-narrative": {"pages": [1, 208]},
        "course-offerings": {"pages": [150, 156], "records": 261},
        "ol-requirements": {"pages": [157, 158], "records": 31},
        "aptitude-test-requirements": {"pages": [159, 159], "records": 24},
        "course-intake": {"pages": [198, 201], "records": 126},
        "offering-intake": {"pages": [202, 205], "records": 261},
        "additional-intake": {"pages": [205, 205], "records": 1},
    },
    # what the table parser must produce from these files (regression checks for the tests)
    "checks": {
        "graph_counts": {"academic_years": 1, "institutions": 20, "courses": 126, "course_offerings": 261,
                         "uni_codes": 261, "subjects": 5, "ol_requirements": 85, "aptitude_tests": 24,
                         "intake_records": 388},
        "intake_totals": {"course_total": 43237, "offering_total": 42337, "additional_total": 900},
        # the reference student (admin_panel.publish.REFERENCE_STUDENT), recorded when an edition goes live
        "reference_student": {"eligible": 55, "not_eligible": 71},
        "physical_science_courses": 55,       # courses a Physical Science student can apply for (graph edges)
    },
    "new_courses": [],                        # course codes first offered in this edition (no cut-off history)
}


@lru_cache(maxsize=8)
def _load(path: str, mtime: float) -> dict[str, Any]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not data.get("academic_year"):
        raise ValueError(f"{path}: not an edition file (no academic_year)")
    return data


def load(root: str | Path | None = None) -> dict[str, Any]:
    """The edition under a project root (default: this project)."""

    path = Path(root or PROJECT_ROOT) / EDITION_FILE
    if not path.is_file():
        return DEFAULT
    return _load(str(path), path.stat().st_mtime)


def academic_year(root: str | Path | None = None) -> str:
    return str(load(root)["academic_year"])


def file_key(root: str | Path | None = None) -> str:
    """'2024/2025' -> '2024_2025'."""

    return academic_year(root).replace("/", "_")


def pdf_pages(root: str | Path | None = None) -> int:
    return int(load(root)["pdf_pages"])


def dataset(name: str, root: str | Path | None = None) -> dict[str, Any]:
    return dict(load(root).get("datasets", {}).get(name, {}))


def records(name: str, root: str | Path | None = None) -> int | None:
    value = dataset(name, root).get("records")
    return int(value) if value is not None else None


def checks(root: str | Path | None = None) -> dict[str, Any]:
    """Expected results for this edition: parser output (graph_counts, intake_totals) and, once the edition
    is fully live, the reference student's results (recorded by the publish step)."""

    return dict(load(root).get("checks") or DEFAULT["checks"])


def new_courses(root: str | Path | None = None) -> list[str]:
    return [str(code) for code in load(root).get("new_courses", [])]


# What a course search reads. A new book (or a switch to a saved one) replaces these files.
BOOK_FILES = (EDITION_FILE, Path("data/raw/handbook/student_handbook_english_structured.md"),
              Path("data/raw/zscores/z_scores.db"), Path("data/processed/knowledge_graph/knowledge_graph.json"),
              Path("data/processed/knowledge_graph/handbook_chunks.json"),
              Path("data/processed/travel/travel_times.db"))


def fingerprint(root: str | Path | None = None) -> tuple:
    """Changes when any of the book's files is replaced: how a running server sees that a new book is in place."""

    out = []
    for name in BOOK_FILES:
        try:
            stat = (Path(root or PROJECT_ROOT) / name).stat()
            out.append((stat.st_ino, stat.st_mtime_ns, stat.st_size))
        except FileNotFoundError:                 # edition.json: the first edition has none
            out.append(None)
    return tuple(out)


def write(data: dict[str, Any], root: str | Path | None = None) -> Path:
    path = Path(root or PROJECT_ROOT) / EDITION_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


__all__ = ["BOOK_FILES", "DEFAULT", "EDITION_FILE", "academic_year", "checks", "dataset", "file_key", "fingerprint", "load",
           "new_courses", "pdf_pages", "records", "write"]
