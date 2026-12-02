"""What admins did: who, what, to which user, why, and the details.

Kept in the `admin_audit` table of the shared store (Supabase Postgres in production, the SQLite file in
development) once the admin API is given one (`configure(store)`, done by `python -m campusyamu.admin_api`).
Without a store, or when the database can't be written, an entry goes to data/admin_audit.log instead, one
JSON line each (not committed: it holds user ids), so an action is never left unrecorded. Entries written to
that file before the table existed stay readable: `recent` shows both, newest first.

    {"at": "2026-12-01T10:00:00+05:30", "admin": "<user id>", "via": "supabase", "email": "...",
     "action": "rule.decide", "target_user": null, "reason": null, "detail": {"id": "...", "decision": "approved"}}

Every admin API call that changes something records itself (reads are not recorded).
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from campusyamu.core import paths

from .auth import Admin

LOG = paths.DATA_DIR / "admin_audit.log"
_lock = threading.Lock()
_store: Any = None


def configure(store: Any) -> None:
    """Write to (and read from) this store's admin_audit table; None goes back to the file only."""

    global _store
    _store = store


def _file_entry(entry: dict[str, Any], target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with _lock, target.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")


def record(admin: Admin, action: str, detail: dict[str, Any] | None = None, log: Path | None = None, *,
           target_user: str | None = None, reason: str | None = None) -> None:
    entry = {"at": datetime.now().astimezone().isoformat(timespec="seconds"), "admin": admin.id, "via": admin.via,
             "email": admin.email, "action": action, "target_user": target_user, "reason": reason,
             "detail": detail or {}}
    if _store is not None and log is None:
        try:
            _store.add_audit({**entry, "admin_id": admin.id})
            return
        except Exception as exc:                            # never lose an action: fall back to the file
            logging.getLogger(__name__).warning("audit: database write failed (%s); written to %s", exc, LOG)
    _file_entry(entry, Path(log or LOG))


def _from_file(target: Path, limit: int) -> list[dict[str, Any]]:
    if not target.is_file():
        return []
    lines = target.read_text(encoding="utf-8").splitlines()[-limit:]
    return [json.loads(line) for line in reversed(lines) if line.strip()]


def recent(limit: int = 100, log: Path | None = None, **filters: Any) -> list[dict[str, Any]]:
    """Newest first: the database's entries and the file's (older ones, or any written while it was down).
    Filters (database entries only): action (may end with '*'), admin_id, target_user, since."""

    entries = _from_file(Path(log or LOG), limit) if not any(filters.values()) else []
    if _store is not None and log is None:
        try:
            for row in _store.audit(limit=limit, **filters):
                entries.append({"at": row["at"], "admin": row["admin_id"], "via": row["via"], "email": row["email"],
                                "action": row["action"], "target_user": row["target_user"],
                                "reason": row["reason"], "detail": row["detail"] or {}, "id": row["id"]})
        except Exception as exc:
            logging.getLogger(__name__).warning("audit: database read failed (%s); showing the file only", exc)

    def when(entry: dict[str, Any]) -> datetime:
        try:
            at = datetime.fromisoformat(str(entry["at"]))
        except ValueError:
            return datetime.min.replace(tzinfo=timezone.utc)
        return at if at.tzinfo else at.replace(tzinfo=timezone.utc)

    return sorted(entries, key=when, reverse=True)[:limit]


__all__ = ["LOG", "configure", "recent", "record"]
