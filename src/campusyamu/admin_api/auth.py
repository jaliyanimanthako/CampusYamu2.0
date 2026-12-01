"""Who may use the admin API.

Three ways, checked in this order:

* ADMIN_TOKEN (in .env, at least 32 characters): `Authorization: Bearer <ADMIN_TOKEN>`. For this machine, scripts,
  or the mockup server, which adds it on the server side so it never reaches a browser.
* Supabase (when SUPABASE_URL is set): the same sign-in token a student has, checked the same way
  (campusyamu.api.auth.SupabaseAuth: signature, expiry, audience, issuer), but the account must be an admin:
  `app_metadata.role = "admin"` (or "admin" in `app_metadata.roles`). Make someone an admin in the Supabase
  dashboard's SQL editor:

      update auth.users set raw_app_meta_data = raw_app_meta_data || '{"role": "admin"}' where email = '<email>';

  then they sign out and in again (the role is read from the sign-in token). To remove it:
  `raw_app_meta_data - 'role'`. Only app_metadata counts: users can edit their own user_metadata, never app_metadata.
* Neither set up ("local-only"): no sign-in, but the API answers only requests from this machine, and
  `python -m campusyamu.admin_api` refuses to listen anywhere else.

A valid student token without the admin role gets 403; a missing or wrong token gets 401.
A sign-in page gets what it needs from GET /admin/v1/auth/config (`page_config`): the Supabase URL and the
publishable key (SUPABASE_PUBLISHABLE_KEY, public by design). It signs in with email and password and sends the
account's access token.
"""

from __future__ import annotations

import hmac
import os
from dataclasses import dataclass
from typing import Any

from campusyamu.api.auth import AuthError, SupabaseAuth

LOOPBACK_CLIENTS = {"127.0.0.1", "::1", "::ffff:127.0.0.1"}
MIN_TOKEN_LENGTH = 32


@dataclass(frozen=True)
class Admin:
    id: str                       # Supabase user id, "admin-token" or "local"
    via: str                      # "supabase" | "token" | "local"
    email: str | None = None


class AdminAuthError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def is_admin(claims: dict[str, Any]) -> bool:
    meta = claims.get("app_metadata") or {}
    roles = meta.get("roles") or []
    return meta.get("role") == "admin" or (isinstance(roles, list) and "admin" in roles)


class AdminAuth:
    def __init__(self, supabase: SupabaseAuth | None = None, token: str | None = None,
                 publishable_key: str | None = None) -> None:
        self.supabase = supabase if supabase is not None else SupabaseAuth()
        self.token = (os.getenv("ADMIN_TOKEN", "") if token is None else token).strip()
        # public (made for browsers): lets a sign-in page talk to Supabase Auth. Never ADMIN_TOKEN or other secrets.
        if publishable_key is None:
            publishable_key = os.getenv("SUPABASE_PUBLISHABLE_KEY") or os.getenv("SUPABASE_ANON_KEY") or ""
        self.publishable_key = publishable_key.strip()

    @property
    def mode(self) -> str:
        modes = [m for m, on in (("supabase", self.supabase.enabled), ("token", bool(self.token))) if on]
        return "+".join(modes) or "local-only"

    @property
    def configured(self) -> bool:
        return self.mode != "local-only"

    def page_config(self) -> dict[str, Any]:
        """What a sign-in page needs (GET /admin/v1/auth/config): public values only."""

        can_sign_in = self.supabase.enabled and bool(self.publishable_key)
        return {"sign_in": self.mode, "methods": ["password"] if can_sign_in else [],
                "supabase_url": self.supabase.url if can_sign_in else None,
                "supabase_key": self.publishable_key if can_sign_in else None}

    def problems(self) -> list[str]:
        """Set-up mistakes that must be fixed before the API listens beyond this machine."""

        if self.token and len(self.token) < MIN_TOKEN_LENGTH:
            return [f"ADMIN_TOKEN is too short ({len(self.token)} characters; use at least {MIN_TOKEN_LENGTH}: "
                    "python -c \"import secrets; print(secrets.token_urlsafe(32))\")"]
        return []

    def check(self, bearer: str | None, client_host: str | None) -> Admin:
        """The admin making this request, or AdminAuthError (401 not signed in, 403 not allowed)."""

        if not self.configured:
            if client_host in LOOPBACK_CLIENTS:
                return Admin(id="local", via="local")
            raise AdminAuthError(403, "Admin sign-in is not set up, so the admin API answers only on its own machine")
        if not bearer:
            raise AdminAuthError(401, "Sign in as an admin: Authorization: Bearer <token>")
        if self.token and not self.problems() and hmac.compare_digest(bearer.encode(), self.token.encode()):
            return Admin(id="admin-token", via="token")
        if not self.supabase.enabled:
            raise AdminAuthError(401, "Invalid admin token")
        try:
            claims = self.supabase.claims(bearer)
        except AuthError as exc:
            message = "Invalid admin token" if str(exc) == "Invalid sign-in token" else str(exc)
            raise AdminAuthError(401, message) from exc
        if not is_admin(claims):
            raise AdminAuthError(403, 'This account is not an admin (Supabase app_metadata.role must be "admin")')
        return Admin(id=str(claims["sub"]), via="supabase", email=claims.get("email"))


__all__ = ["Admin", "AdminAuth", "AdminAuthError", "is_admin"]
