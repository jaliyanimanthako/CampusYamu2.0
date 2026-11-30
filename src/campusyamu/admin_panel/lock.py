"""One handbook job at a time, however it was started: `make handbook-update`, `make handbook-rollback`,
`make handbook-publish`, or the admin API (which runs those same commands).

The lock is an OS file lock on data/staging/.handbook.lock, held by the process doing the work, so it is let go
when that process ends, even if it crashes; a stale lock file never blocks anything. The file says who holds it.

    with lock.held("update 2025_2026"):
        ...
    lock.holder()     # None, or {"pid": 123, "job": "update 2025_2026", "since": "2026-11-30 10:15:00"}
"""

from __future__ import annotations

import json
import os
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from campusyamu.core import paths

try:
    import fcntl
except ImportError:  # Windows: no shared lock (the admin API still runs one job at a time)
    fcntl = None  # type: ignore[assignment]


class Busy(RuntimeError):
    """Another handbook job is running."""


def lock_path() -> Path:
    return paths.STAGING_DIR / ".handbook.lock"


def _describe(info: dict[str, Any] | None) -> str:
    if not info:
        return "another handbook job is running"
    return f"another handbook job is running: {info.get('job', '?')} (pid {info.get('pid', '?')}, since {info.get('since', '?')})"


def _read(path: Path) -> dict[str, Any] | None:
    try:
        return json.loads(path.read_text(encoding="utf-8") or "null")
    except (OSError, ValueError):
        return None


@contextmanager
def held(job: str) -> Iterator[None]:
    """Hold the lock for `job`, or raise Busy at once (never waits)."""

    path = lock_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fh = path.open("a+", encoding="utf-8")
    try:
        if fcntl is not None:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise Busy(_describe(_read(path))) from exc
        fh.seek(0)
        fh.truncate()
        fh.write(json.dumps({"pid": os.getpid(), "job": job, "since": time.strftime("%Y-%m-%d %H:%M:%S")}))
        fh.flush()
        try:
            yield
        finally:
            fh.seek(0)
            fh.truncate()
            fh.flush()
            if fcntl is not None:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    finally:
        fh.close()


def holder() -> dict[str, Any] | None:
    """Who holds the lock now (None when free)."""

    path = lock_path()
    if fcntl is None or not path.is_file():
        return None
    with path.open("a+", encoding="utf-8") as fh:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return _read(path) or {"job": "unknown"}
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    return None


__all__ = ["Busy", "held", "holder", "lock_path"]
