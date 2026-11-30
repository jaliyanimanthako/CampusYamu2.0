"""What admins did, one JSON line per action, in data/admin_audit.log (not committed: it holds user ids).

    {"at": "2026-12-01T10:00:00+05:30", "admin": "<user id>", "via": "supabase", "email": "...",
     "action": "rule.decide", "detail": {"id": "...", "decision": "approved"}}

Every admin API call that changes something records itself here (reads are not recorded).
"""

from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from campusyamu.core import paths

from .auth import Admin

LOG = paths.DATA_DIR / "admin_audit.log"
_lock = threading.Lock()


def record(admin: Admin, action: str, detail: dict[str, Any] | None = None, log: Path | None = None) -> None:
    entry = {"at": datetime.now().astimezone().isoformat(timespec="seconds"), "admin": admin.id, "via": admin.via,
             "email": admin.email, "action": action, "detail": detail or {}}
    target = Path(log or LOG)
    target.parent.mkdir(parents=True, exist_ok=True)
    with _lock, target.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")


def recent(limit: int = 100, log: Path | None = None) -> list[dict[str, Any]]:
    target = Path(log or LOG)
    if not target.is_file():
        return []
    lines = target.read_text(encoding="utf-8").splitlines()[-limit:]
    return [json.loads(line) for line in reversed(lines) if line.strip()]


__all__ = ["LOG", "recent", "record"]
