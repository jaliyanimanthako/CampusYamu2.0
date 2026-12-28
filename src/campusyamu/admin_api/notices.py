"""Notifications to one student, written by the admin API (the student reads them at GET /v1/me/notifications).

Automatic ones (extra calls given, plan changed) must never break the action they are about: `automatic` logs a
failure and says so in the admin's notes. The admin's `reason` is for the audit log and is never put in them."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from campusyamu.core import settings

log = logging.getLogger(__name__)
MIGRATION = "20261228000000_notifications.sql"


def table_missing(exc: BaseException) -> bool:
    """Postgres "undefined table": the migration has not been run yet."""

    return getattr(exc, "sqlstate", None) == "42P01"


def local_day(iso: str) -> str:
    """The date a student sees: YYYY-MM-DD in Sri Lanka time."""

    tz = ZoneInfo(settings.get("limits.timezone", "Asia/Colombo"))
    return datetime.fromisoformat(iso).astimezone(tz).date().isoformat()


def automatic(store: Any, user_id: str, kind: str, title: str, body: str, detail: dict[str, Any],
              created_by: str) -> str:
    """Tell the student; returns the sentence for the admin's notes. Never raises."""

    try:
        store.add_notification({"user_id": user_id, "kind": kind, "title_en": title, "body_en": body,
                                "detail": detail, "created_by": created_by})
        return "The student gets a notification."
    except Exception as exc:
        log.warning("%s notification not saved for %s: %s", kind, user_id, exc)
        why = f"run {MIGRATION} in Supabase" if table_missing(exc) else "see the admin API log"
        return f"The student was not notified ({why})."


__all__ = ["MIGRATION", "automatic", "local_day", "table_missing"]
