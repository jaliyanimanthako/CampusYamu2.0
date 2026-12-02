"""Supabase Auth's admin endpoints, for the admin API only: change a user's role, ban or unban them.

Needs the project's **secret** key (Supabase dashboard -> Project Settings -> API Keys -> Secret keys, `sb_secret_...`;
the legacy `service_role` key works too) in SUPABASE_SECRET_KEY. That key can do anything to every account, so:

* it lives in `.env.admin`, which only the admin API loads (`python -m campusyamu.admin_api` and the admin-api
  Docker service); never in `.env`, the student API, the web server or any browser;
* the student API refuses to start in production when it can see it (campusyamu.api.app).

Reads (listing and searching users) use the database (`auth.users` through SUPABASE_DB_URL); writes go through
these endpoints so Supabase's own rules run (e.g. a ban also stops the user refreshing their session).
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

KEY_NAMES = ("SUPABASE_SECRET_KEY", "SUPABASE_SERVICE_ROLE_KEY")
FOREVER = "876000h"                       # Supabase's ban_duration has no "forever": 100 years


class SupabaseAdminError(RuntimeError):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def secret_key() -> str:
    return next((os.getenv(k, "").strip() for k in KEY_NAMES if os.getenv(k, "").strip()), "")


class SupabaseAdmin:
    def __init__(self, url: str | None = None, key: str | None = None, timeout: int = 15) -> None:
        self.url = (os.getenv("SUPABASE_URL", "") if url is None else url).strip().rstrip("/")
        self.key = secret_key() if key is None else key.strip()
        self.timeout = timeout

    @property
    def enabled(self) -> bool:
        return bool(self.url and self.key)

    def _request(self, method: str, path: str, body: dict[str, Any] | None = None,
                 query: dict[str, Any] | None = None) -> Any:
        if not self.enabled:
            raise SupabaseAdminError(503, "User admin is not set up: SUPABASE_URL and SUPABASE_SECRET_KEY "
                                          "(in .env.admin) are needed")
        url = f"{self.url}/auth/v1{path}" + (f"?{urllib.parse.urlencode(query)}" if query else "")
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={
            "apikey": self.key, "Authorization": f"Bearer {self.key}", "Content-Type": "application/json",
            "User-Agent": "CampusYamu-Admin/0.1"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            try:
                parsed = json.loads(detail)
                detail = parsed.get("msg") or parsed.get("message") or parsed.get("error_description") or detail
            except ValueError:
                pass
            raise SupabaseAdminError(exc.code, f"Supabase: {detail}") from exc
        except urllib.error.URLError as exc:
            raise SupabaseAdminError(502, f"Supabase could not be reached: {exc.reason}") from exc
        return json.loads(raw) if raw else None

    # --- what the admin API uses ------------------------------------------------------------------------------
    def check(self) -> str:
        """'ok' when the key works (one tiny read), else why not."""

        try:
            self._request("GET", "/admin/users", query={"page": 1, "per_page": 1})
            return "ok"
        except SupabaseAdminError as exc:
            return str(exc)

    def get_user(self, user_id: str) -> dict[str, Any]:
        return self._request("GET", f"/admin/users/{urllib.parse.quote(user_id)}")

    def update_user(self, user_id: str, fields: dict[str, Any]) -> dict[str, Any]:
        return self._request("PUT", f"/admin/users/{urllib.parse.quote(user_id)}", body=fields)

    def set_app_metadata(self, user_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        """Change some app_metadata keys (None removes one), keeping the rest (e.g. the sign-in provider)."""

        current = dict((self.get_user(user_id) or {}).get("app_metadata") or {})
        current.update(changes)
        return self.update_user(user_id, {"app_metadata": current})

    def ban(self, user_id: str, duration: str = FOREVER) -> dict[str, Any]:
        """Stop the user signing in or refreshing their session (duration like '24h'; default: indefinitely)."""

        return self.update_user(user_id, {"ban_duration": duration})

    def unban(self, user_id: str) -> dict[str, Any]:
        return self.update_user(user_id, {"ban_duration": "none"})
