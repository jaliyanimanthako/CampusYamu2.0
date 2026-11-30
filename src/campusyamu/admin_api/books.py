"""Handbook PDFs uploaded through the admin API, kept in data/incoming/ (not committed).

The admin UI uploads the new book (POST /admin/v1/books), sees the year read from it, then starts the update with
the book's name (POST /admin/v1/runs {"action": "start", "book": "<name>"}), so nobody needs a path on the server.
"""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any

from campusyamu.core import paths, settings

PDF_MAGIC = b"%PDF-"


class BadBook(ValueError):
    """Not an acceptable upload (the admin API answers 400 or 413)."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def incoming_dir() -> Path:
    return paths.DATA_DIR / "incoming"


def max_bytes() -> int:
    return int(float(settings.get("admin_api.max_upload_mb", 100) or 100) * 1024 * 1024)


def safe_name(name: str) -> str:
    """A plain file name: letters, digits, '.', '_' and '-', ending in .pdf."""

    stem = Path(name or "").name
    stem = re.sub(r"\.pdf$", "", stem, flags=re.I)
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._-")[:100] or "handbook"
    return f"{stem}.pdf"


def _free(name: str) -> Path:
    folder = incoming_dir()
    target, n = folder / name, 1
    while target.exists():                                   # never overwrite an earlier upload
        n += 1
        target = folder / f"{Path(name).stem}-{n}.pdf"
    return target


def year_of(path: Path) -> str | None:
    """The handbook year printed in the PDF ('2026/2027'), or None when it cannot be read."""

    try:
        from campusyamu.admin_panel.handbook.book import Book

        book = Book.open(path)
        try:
            return book.academic_year or None
        finally:
            book.doc.close()
    except Exception:
        return None


def describe(path: Path) -> dict[str, Any]:
    stat = path.stat()
    return {"name": path.name, "size": stat.st_size,
            "uploaded": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(stat.st_mtime)), "year": year_of(path)}


def save(name: str, chunks: list[bytes]) -> dict[str, Any]:
    """Check and store one upload (already read, at most max_bytes)."""

    data = b"".join(chunks)
    if not data:
        raise BadBook("the upload is empty: send the PDF as the request body")
    if not data.startswith(PDF_MAGIC):
        raise BadBook("this is not a PDF file")
    folder = incoming_dir()
    folder.mkdir(parents=True, exist_ok=True)
    target = _free(safe_name(name))
    partial = target.with_name(f".{target.name}.part")
    partial.write_bytes(data)
    partial.replace(target)
    return describe(target)


def listing() -> list[dict[str, Any]]:
    folder = incoming_dir()
    found = [p for p in folder.glob("*.pdf") if p.is_file()] if folder.is_dir() else []
    return [describe(p) for p in sorted(found, key=lambda p: p.stat().st_mtime, reverse=True)]


def resolve(book: str) -> Path:
    """The PDF to start an update with: an uploaded book's name, or (on the server itself) a full path."""

    if "/" not in book and "\\" not in book:
        return incoming_dir() / book
    return Path(book).expanduser()


__all__ = ["BadBook", "describe", "incoming_dir", "listing", "max_bytes", "resolve", "safe_name", "save", "year_of"]
