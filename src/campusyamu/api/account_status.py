"""Is this student's account suspended by an admin? Checked on every signed-in request, cached for a minute.

An admin suspends an account in the admin panel (account_status table, plus a Supabase ban so the session can't be
refreshed). A sign-in token stays valid for up to an hour after that, so the student API checks the table itself:
a suspended account gets 403 within a minute (TTL_SECONDS), whatever token it still holds.

If the database can't be read, the request is let through (and logged): an outage must not lock every student
out, and the Supabase ban still stops the session at its next refresh.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable

TTL_SECONDS = 60
log = logging.getLogger(__name__)


def _until(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        at = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


class AccountStatusCheck:
    def __init__(self, store: Callable[[], Any], ttl: float = TTL_SECONDS) -> None:
        self._store = store                       # called on use: the store opens lazily
        self.ttl = ttl
        self._cache: dict[str, tuple[float, str | None]] = {}
        self._created: dict[str, str] = {}
        self._deleted: set[str] = set()           # accounts deleted since this server started
        self._lock = threading.Lock()

    def created_after(self, user_id: str, since: str) -> bool:
        """Was this account created after `since` (an ISO time)? Read from auth.users once per account (Postgres);
        False when it can't be told."""

        with self._lock:
            known = self._created.get(user_id)
        if known is None:
            try:
                store = self._store()
                row = store.auth_user(user_id) if store is not None else None
                known = str((row or {}).get("created_at") or "")
            except NotImplementedError:           # SQLite: no auth.users, so it can't be told
                known = ""
            except Exception as exc:              # the database is down: don't remember, ask again next time
                log.warning("account creation date not read: %s", exc)
                return False
            with self._lock:
                self._created[user_id] = known
        created, start = _until(known), _until(since)
        return bool(created and start and created > start)

    def forget(self, user_id: str) -> None:
        with self._lock:
            self._cache.pop(user_id, None)

    # A deleted account's sign-in token stays valid until it runs out (at most an hour): refuse it here. After a
    # restart such a token is let in again, but there is nothing to read and the database refuses to save for it.
    def mark_deleted(self, user_id: str, deleted: bool = True) -> None:
        with self._lock:
            (self._deleted.add if deleted else self._deleted.discard)(user_id)

    def deleted(self, user_id: str) -> bool:
        with self._lock:
            return user_id in self._deleted

    def blocked(self, user_id: str) -> str | None:
        """The message for a suspended account, else None."""

        now = time.monotonic()
        with self._lock:
            hit = self._cache.get(user_id)
            if hit and hit[0] > now:
                return hit[1]
        message = self._look_up(user_id)
        with self._lock:
            self._cache[user_id] = (now + self.ttl, message)
        return message

    def _look_up(self, user_id: str) -> str | None:
        try:
            store = self._store()
            row = store.account_status(user_id) if store is not None else None
        except Exception as exc:                  # fail open; see the module docstring
            log.warning("account status check skipped: %s", exc)
            return None
        if not row or row.get("status") != "suspended":
            return None
        until = _until(row.get("until"))
        if until is not None and until <= datetime.now(timezone.utc):
            return None                           # the suspension has run out
        return ("This account is suspended" + (f" until {until.date().isoformat()}" if until else "")
                + ". Contact PodiGuide support if you think this is a mistake.")
