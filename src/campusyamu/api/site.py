"""The site switches the admin panel sets, as the student API sees them (read from app_flags, cached 30 seconds).

    maintenance   {"on": true, "message": "..."}: every /v1 call answers 503 with the message, except /v1/health,
                  /v1/site and /v1/plans (the app can still show the notice). The admin API is not affected.
    signups       {"paused": true, "since": "<ISO time>"}: accounts created after `since` are refused (403). The
                  real off switch is Supabase's "Allow new users to sign up" (Authentication -> Sign In / Providers);
                  this one stops new accounts from using the app even before that is turned off.
    languages     {"si": true, "ta": true}: which interface languages the app offers (English always)
    features      {"chat": {"paused": true, "by": "admin" | "budget", "message": "...", "until": "<ISO>" | null}}:
                  a paused paid feature answers 503 with the message (AI recommendations fall back to keyword
                  matching instead). A pause with `until` ends by itself then (the budget's pauses do).

Plus the announcements showing now. GET /v1/site gives all of it to the app, without sign-in. GET /v1/announcements
adds those that ended lately, for the app's announcements list.
If the tables can't be read, nothing is switched off (logged).
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

TTL_SECONDS = 30
RECENT_DAYS = 30                     # how long an ended announcement stays in GET /v1/announcements
PUBLIC_FIELDS = ("id", "text_en", "text_si", "text_ta", "level", "dismissible", "starts_at", "ends_at")
FEATURES = ("chat", "ai_recommendations", "research")
WHAT = {"chat": "The course chat", "ai_recommendations": "AI reading of your interests",
        "research": "Career and university research"}
log = logging.getLogger(__name__)


def _active_until(until: Any, now: datetime) -> bool:
    if not until:
        return True
    try:
        at = datetime.fromisoformat(str(until))
    except ValueError:
        return True
    return (at if at.tzinfo else at.replace(tzinfo=timezone.utc)) > now


class SiteState:
    def __init__(self, store: Callable[[], Any], ttl: float = TTL_SECONDS) -> None:
        self._store = store
        self.ttl = ttl
        self._cache: tuple[float, dict[str, Any], list[dict[str, Any]]] | None = None
        self._recent: tuple[float, list[dict[str, Any]]] | None = None
        self._lock = threading.Lock()
        self._next_warning = 0.0

    def forget(self) -> None:
        with self._lock:
            self._cache = None
            self._recent = None

    def _load(self) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        now = time.monotonic()
        with self._lock:
            if self._cache and self._cache[0] > now:
                return self._cache[1], self._cache[2]
        try:
            store = self._store()
            flags = store.flags() if store is not None else {}
            notes = store.announcements(live_at=datetime.now(timezone.utc).isoformat()) if store is not None else []
        except Exception as exc:                          # e.g. the site migration not run yet: nothing is switched off
            if now >= self._next_warning:
                self._next_warning = now + 60
                log.warning("site switches not read: %s", exc)
            flags, notes = {}, []
        with self._lock:
            self._cache = (now + self.ttl, flags, notes)
        return flags, notes

    def refresh(self) -> dict[str, Any] | None:
        """Read the database now and return public(); None when it can't be read (what was cached stays). Used by the
        open line to the browsers (api/live.py), so everything else finds a fresh cache."""

        try:
            store = self._store()
            if store is None:
                return None
            flags, notes = store.flags(), store.announcements(live_at=datetime.now(timezone.utc).isoformat())
        except Exception as exc:
            now = time.monotonic()
            if now >= self._next_warning:
                self._next_warning = now + 60
                log.warning("site switches not read: %s", exc)
            return None
        with self._lock:
            if self._cache is None or self._cache[2] != notes:
                self._recent = None                       # the bell's list must show the new one too
            self._cache = (time.monotonic() + self.ttl, flags, notes)
        return self.public()

    def flags(self) -> dict[str, Any]:
        return self._load()[0]

    def maintenance(self) -> str | None:
        m = self.flags().get("maintenance") or {}
        if not m.get("on"):
            return None
        return m.get("message") or "PodiGuide is being updated. Please try again in a little while."

    def paused(self, feature: str) -> str | None:
        """The message when a paid feature is paused now, else None."""

        f = (self.flags().get("features") or {}).get(feature) or {}
        if not f.get("paused") or not _active_until(f.get("until"), datetime.now(timezone.utc)):
            return None
        return f.get("message") or f"{WHAT.get(feature, feature)} is paused for a while. Please try again later."

    def signups_paused_since(self) -> str | None:
        s = self.flags().get("signups") or {}
        return s.get("since") if s.get("paused") else None

    def public(self) -> dict[str, Any]:
        """What GET /v1/site returns."""

        flags, notes = self._load()
        languages = flags.get("languages") or {}
        maintenance = self.maintenance()
        return {
            "maintenance": {"on": maintenance is not None, "message": maintenance},
            "signups_open": self.signups_paused_since() is None,
            "languages": {"en": True, "si": languages.get("si", True) is not False,
                          "ta": languages.get("ta", True) is not False},
            "paused": {f: msg for f in FEATURES if (msg := self.paused(f))},
            "announcements": [{k: n[k] for k in PUBLIC_FIELDS}
                              for n in sorted(notes, key=lambda n: n["level"] != "warning")],
        }

    def recent(self) -> list[dict[str, Any]]:
        """What GET /v1/announcements returns: showing now (`active`) or ended in the last RECENT_DAYS, newest first."""

        clock = time.monotonic()
        with self._lock:
            if self._recent and self._recent[0] > clock:
                return self._recent[1]
        now = datetime.now(timezone.utc)
        try:
            store = self._store()
            rows = store.recent_announcements(now.isoformat(), (now - timedelta(days=RECENT_DAYS)).isoformat()) \
                if store is not None else []
        except Exception as exc:
            log.warning("announcements not read: %s", exc)
            rows = []
        out = [{**{k: r[k] for k in PUBLIC_FIELDS}, "active": r["ends_at"] is None or _active_until(r["ends_at"], now)}
               for r in rows]
        with self._lock:
            self._recent = (clock + self.ttl, out)
        return out


__all__ = ["FEATURES", "SiteState"]
