"""User management for the admin API: the directory, one user's details, and the actions on an account.

Reads come from the shared database: Supabase's own user table (auth.users, through SUPABASE_DB_URL; Postgres
only) joined with ours (account_status, daily_usage, chats, saved searches, quota_grants). Changes to the account
itself (role, ban) go through Supabase's admin endpoints (supabase_admin.SupabaseAdmin, SUPABASE_SECRET_KEY), so
Supabase's own rules run. Every change needs a reason and is written to the audit log with the user it was about.

Guards: no admin can remove their own admin role, suspend themselves, or remove the last admin; an admin must be
demoted before being suspended; a suspended account must be reactivated before it can be made an admin.

When things take effect:
* a role change: the user's sign-in token carries the role, so a new admin gets in at their next sign-in; a removed
  admin is refused by the admin API within a minute (AdminRecheck reads auth.users), whatever token they hold;
* a suspension: the student API refuses the account within a minute (account_status), and Supabase stops the
  session refreshing (ban) and signs them out everywhere (sessions deleted).
"""

from __future__ import annotations

import logging
import math
import re
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from campusyamu.api.limits import WHAT, DailyLimits

from . import audit, notices
from .auth import Admin, is_admin
from .supabase_admin import FOREVER, SupabaseAdmin, SupabaseAdminError

log = logging.getLogger(__name__)
MAX_GRANT_DAYS = 90
MAX_GRANT_EXTRA = 1000
MAX_SUSPEND_DAYS = 3650
RECHECK_SECONDS = 60
UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


class UserAdminError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def _utc(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        at = value
    else:
        try:
            at = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: Any) -> str | None:
    at = _utc(value)
    return at.isoformat() if at else None


def summary(row: dict[str, Any], last_active: str | None = None) -> dict[str, Any]:
    """One directory row from auth.users joined with account_status."""

    meta = row.get("user_meta") or {}
    app_meta = row.get("app_meta") or {}
    until = _utc(row.get("suspended_until"))
    suspended = row.get("status") == "suspended" and (until is None or until > _now())
    providers = app_meta.get("providers") or ([app_meta["provider"]] if app_meta.get("provider") else [])
    return {
        "id": str(row["id"]),
        "email": row.get("email"),
        "name": meta.get("full_name") or meta.get("name"),
        "avatar_url": meta.get("avatar_url") or meta.get("picture"),
        "avatar": meta.get("avatar"),
        "providers": providers,
        "role": "admin" if is_admin({"app_metadata": app_meta}) else "student",
        "status": "suspended" if suspended else "active",
        "suspended_until": until.isoformat() if suspended and until else None,
        "status_reason": row.get("status_reason") if suspended else None,
        "created_at": _iso(row.get("created_at")),
        "last_sign_in_at": _iso(row.get("last_sign_in_at")),
        "last_active": last_active,
    }


class UserAdmin:
    def __init__(self, store: Any, supabase: SupabaseAdmin, limits: DailyLimits | None = None) -> None:
        self.store = store
        self.supabase = supabase
        self.limits = limits or DailyLimits(lambda: store)

    # --- reads -----------------------------------------------------------------------------------------------
    def _need_store(self) -> Any:
        if self.store is None:
            raise UserAdminError(503, "No database: start the admin API with `python -m campusyamu.admin_api`")
        return self.store

    def _user(self, user_id: str) -> dict[str, Any]:
        if not UUID.match(user_id or ""):
            raise UserAdminError(404, "No such user")
        try:
            row = self._need_store().auth_user(user_id)
        except NotImplementedError as exc:
            raise UserAdminError(503, str(exc)) from exc
        if row is None:
            raise UserAdminError(404, "No such user")
        return row

    def summary_of(self, user_id: str) -> dict[str, Any]:
        return summary(self._user(user_id))

    def _plans_of(self, user_ids: list[str]) -> tuple[dict[str, str], str | None]:
        """({user_id: plan id} for those with a subscription that counts, the default plan id)."""

        from campusyamu.api import plans as catalog

        try:
            default = catalog.default_plan(self.store)["id"]
            now, grace = catalog.windows()
            return self.store.current_plans(user_ids, now, grace), default
        except Exception as exc:                  # e.g. the plans migration not run yet
            log.warning("plans not read for the directory: %s", exc)
            return {}, None

    def list(self, q: str | None = None, role: str | None = None, status: str | None = None,
             page: int = 1, per_page: int = 50, plan: str | None = None) -> dict[str, Any]:
        from campusyamu.api import plans as catalog

        store = self._need_store()
        extra: dict[str, Any] = {}
        if plan:
            try:
                now, grace = catalog.windows()
                extra = {"plan": plan, "default_plan": catalog.default_plan(store)["id"], "now": now,
                         "grace_start": grace}
            except NotImplementedError as exc:
                raise UserAdminError(503, str(exc)) from exc
            except Exception as exc:
                raise UserAdminError(503, f"Plans can't be read (run the plans migration?): {exc}") from exc
        try:
            rows, total = store.auth_users(q=(q or "").strip() or None, role=role, status=status,
                                           limit=per_page, offset=(page - 1) * per_page, **extra)
        except NotImplementedError as exc:
            raise UserAdminError(503, str(exc)) from exc
        ids = [str(r["id"]) for r in rows]
        active = store.last_active(ids)
        plans, default = self._plans_of(ids)
        return {"users": [{**summary(r, active.get(str(r["id"]))), "plan": plans.get(str(r["id"]), default)}
                          for r in rows], "total": total, "page": page, "per_page": per_page}

    def detail(self, user_id: str) -> dict[str, Any]:
        row = self._user(user_id)
        store = self.store
        today = self.limits.today()
        first = (datetime.fromisoformat(today) - timedelta(days=29)).date().isoformat()
        history = store.usage_since(user_id, first)
        week = (datetime.fromisoformat(today) - timedelta(days=6)).date().isoformat()

        def total(since: str) -> dict[str, int]:
            out: dict[str, int] = {}
            for h in history:
                if h["day"] >= since:
                    out[h["action"]] = out.get(h["action"], 0) + int(h["used"])
            return out

        saved = store.results(user_id)
        form = (saved or {}).get("form") or {}
        chats = store.conversations(user_id)
        return {
            **summary(row, store.last_active([user_id]).get(user_id)),
            "supabase_banned_until": _iso(row.get("banned_until")),
            "usage": {"today": self.limits.status(user_id), "last_7_days": total(week), "last_30_days": total(first),
                      "by_day": history},
            "quota_grants": store.quota_grants(user_id),
            "saved_search": None if not saved else {
                "saved_at": _iso(saved.get("saved_at")), "stream": form.get("stream"),
                "z_score": form.get("z_score"), "admission_district": form.get("admission_district"),
                "used_llm": saved.get("used_llm")},
            "chats": {"count": len(chats), "last_at": _iso(chats[0]["updated_at"]) if chats else None},
            "audit": audit.recent(50, target_user=user_id),
            "plan": self.limits.summary(user_id),
            "subscriptions": self._subscriptions(user_id),
        }

    def sharing(self, min_profiles: int = 3, days: int = 90, limit: int = 50) -> dict[str, Any]:
        """Accounts that searched with several students' results (api/account_sharing.py), for a person to look at:
        measure only, nothing here blocks anyone."""

        store = self._need_store()
        since = (_now() - timedelta(days=days)).isoformat()
        try:
            rows = store.shared_accounts(since, min_profiles, limit)
        except Exception as exc:                  # e.g. the search_prints migration not run yet
            raise UserAdminError(503, f"Fingerprints can't be read (run the search_prints migration?): {exc}") from exc
        accounts = []
        for row in rows:
            try:
                user = self.summary_of(str(row["user_id"]))
            except UserAdminError:                # no such account any more, or no auth.users (SQLite): ids only
                user = {"id": str(row["user_id"])}
            accounts.append({"user": user, "profiles": int(row["profiles"]), "cores": int(row["cores"]),
                             "searches": int(row["searches"] or 0), "first_seen": _iso(row["first_seen"]),
                             "last_seen": _iso(row["last_seen"])})
        return {"accounts": accounts, "min_profiles": min_profiles, "days": days}

    def _subscriptions(self, user_id: str) -> list[dict[str, Any]]:
        try:
            return self.store.subscriptions(user_id)
        except Exception as exc:                  # e.g. the plans migration not run yet
            log.warning("subscriptions not read: %s", exc)
            return []

    # --- changes ---------------------------------------------------------------------------------------------
    @staticmethod
    def _reason(reason: str | None) -> str:
        text = " ".join(str(reason or "").split())
        if len(text) < 3:
            raise UserAdminError(400, "Give a reason (it goes in the audit log)")
        return text[:500]

    def _supabase(self, call, *args) -> Any:
        try:
            return call(*args)
        except SupabaseAdminError as exc:
            raise UserAdminError(502 if exc.status >= 500 or exc.status in (401, 403) else exc.status,
                                 str(exc)) from exc

    def set_role(self, admin: Admin, user_id: str, role: str, reason: str) -> dict[str, Any]:
        reason = self._reason(reason)
        row = self._user(user_id)
        before = summary(row)
        if role not in ("admin", "student"):
            raise UserAdminError(400, "role must be admin or student")
        if before["role"] == role:
            return {"done": False, "user": before, "notes": [f"Already {'an admin' if role == 'admin' else 'a student'}"]}
        if role == "student":
            if user_id == admin.id:
                raise UserAdminError(409, "You can't remove your own admin role: ask another admin")
            if self.store.count_admins() <= 1:
                raise UserAdminError(409, "This is the last admin: make someone else an admin first")
        elif before["status"] == "suspended":
            raise UserAdminError(409, "This account is suspended: reactivate it first")
        roles = [r for r in ((row.get("app_meta") or {}).get("roles") or []) if r != "admin"]
        changes = {"role": "admin"} if role == "admin" else {"role": None, "roles": roles or None}
        self._supabase(self.supabase.set_app_metadata, user_id, changes)
        audit.record(admin, "user.role", {"from": before["role"], "to": role, "email": before["email"]},
                     target_user=user_id, reason=reason)
        notes = (["They get admin access at their next sign-in (sign out and in again)."] if role == "admin" else
                 ["Their admin access stops within a minute, even with a sign-in that is still open."])
        return {"done": True, "user": summary(self._user(user_id)), "notes": notes}

    def suspend(self, admin: Admin, user_id: str, reason: str, days: int | None = None) -> dict[str, Any]:
        reason = self._reason(reason)
        row = self._user(user_id)
        before = summary(row)
        if user_id == admin.id:
            raise UserAdminError(409, "You can't suspend your own account")
        if before["role"] == "admin":
            raise UserAdminError(409, "This account is an admin: remove the admin role first")
        if days is not None and not 1 <= days <= MAX_SUSPEND_DAYS:
            raise UserAdminError(400, f"days must be 1 to {MAX_SUSPEND_DAYS} (or none: until reactivated)")
        until = _now() + timedelta(days=days) if days else None
        self.store.set_account_status(user_id, "suspended", admin.id, reason=reason,
                                      until=until.isoformat() if until else None)
        notes = ["The student app refuses this account within a minute."]
        try:
            self.supabase.ban(user_id, f"{math.ceil(days * 24)}h" if days else FOREVER)
            notes.append("Supabase stops their sign-in refreshing.")
        except SupabaseAdminError as exc:
            notes.append(f"Supabase ban not set ({exc}); the student app still refuses the account.")
        notes.append(self._sign_out_note(user_id))
        audit.record(admin, "user.suspend", {"days": days, "until": until.isoformat() if until else None,
                                             "email": before["email"]}, target_user=user_id, reason=reason)
        return {"done": True, "user": summary(self._user(user_id)), "notes": notes}

    def reactivate(self, admin: Admin, user_id: str, reason: str) -> dict[str, Any]:
        reason = self._reason(reason)
        before = summary(self._user(user_id))
        if before["status"] != "suspended":
            return {"done": False, "user": before, "notes": ["This account is not suspended"]}
        self.store.set_account_status(user_id, "active", admin.id, reason=reason)
        notes = ["The student app lets this account in again within a minute."]
        try:
            self.supabase.unban(user_id)
        except SupabaseAdminError as exc:
            notes.append(f"Supabase ban not lifted ({exc}): lift it in the Supabase dashboard (Authentication -> Users).")
        audit.record(admin, "user.reactivate", {"email": before["email"]}, target_user=user_id, reason=reason)
        return {"done": True, "user": summary(self._user(user_id)), "notes": notes}

    def _sign_out_note(self, user_id: str) -> str:
        try:
            n = self.store.delete_sessions(user_id)
            return f"Signed out of {n} session{'s' if n != 1 else ''}."
        except Exception as exc:
            log.warning("sessions not deleted for %s: %s", user_id, exc)
            return f"Not signed out of their sessions ({exc})."

    def sign_out(self, admin: Admin, user_id: str, reason: str) -> dict[str, Any]:
        reason = self._reason(reason)
        before = summary(self._user(user_id))
        try:
            n = self.store.delete_sessions(user_id)
        except NotImplementedError as exc:
            raise UserAdminError(503, str(exc)) from exc
        except Exception as exc:                  # e.g. the database user may not delete from auth.sessions
            log.warning("sign-out failed for %s: %s", user_id, exc)
            raise UserAdminError(502, f"Could not sign them out: {exc}. Suspend the account instead, or sign them "
                                      "out in the Supabase dashboard (Authentication -> Users).") from exc
        audit.record(admin, "user.sign_out", {"sessions": n, "email": before["email"]}, target_user=user_id,
                     reason=reason)
        return {"done": n > 0, "user": before,
                "notes": [f"Signed out of {n} session{'s' if n != 1 else ''}. Their current sign-in works until it "
                          "runs out (at most an hour); suspend the account to stop it at once."]}

    def _action(self, action: str) -> int:
        if action not in self.limits.limits:
            raise UserAdminError(400, "action must be one of: " + ", ".join(self.limits.limits))
        return self.limits.limits[action]

    def reset_usage(self, admin: Admin, user_id: str, action: str, reason: str) -> dict[str, Any]:
        reason = self._reason(reason)
        self._action(action)
        before = summary(self._user(user_id))
        was = self.store.reset_usage(user_id, action, self.limits.today())
        audit.record(admin, "user.usage_reset", {"action": action, "was": was, "day": self.limits.today(),
                                                 "email": before["email"]}, target_user=user_id, reason=reason)
        return {"done": was > 0, "user": before,
                "notes": [f"Today's {WHAT.get(action, action)}: {was} -> 0."]}

    def grant(self, admin: Admin, user_id: str, action: str, extra: int, days: int, reason: str) -> dict[str, Any]:
        reason = self._reason(reason)
        if self._action(action) <= 0:
            raise UserAdminError(400, f"{action} has no daily limit, so there is nothing to add")
        if not 1 <= extra <= MAX_GRANT_EXTRA:
            raise UserAdminError(400, f"extra must be 1 to {MAX_GRANT_EXTRA}")
        if not 1 <= days <= MAX_GRANT_DAYS:
            raise UserAdminError(400, f"days must be 1 to {MAX_GRANT_DAYS}")
        before = summary(self._user(user_id))
        expires = (_now() + timedelta(days=days)).isoformat()
        grant = self.store.add_quota_grant(user_id, action, extra, expires, reason, admin.id)
        audit.record(admin, "user.quota_grant", {"grant": grant["id"], "action": action, "extra": extra,
                                                 "expires_at": expires, "email": before["email"]},
                     target_user=user_id, reason=reason)
        what = WHAT.get(action, action)
        told = notices.automatic(self.store, user_id, "quota_grant", f"You have extra {what}",
                                 f"You get {extra} more {what} a day until {notices.local_day(expires)}.",
                                 {"action": action, "extra": extra, "until": expires}, admin.id)
        return {"done": True, "user": before, "grant": grant,
                "notes": [f"+{extra} {what} a day until {expires[:10]}.", told]}

    def revoke_grant(self, admin: Admin, user_id: str, grant_id: str, reason: str) -> dict[str, Any]:
        reason = self._reason(reason)
        before = summary(self._user(user_id))
        if not self.store.revoke_quota_grant(user_id, grant_id):
            raise UserAdminError(404, "No such running grant for this user")
        audit.record(admin, "user.quota_revoke", {"grant": grant_id, "email": before["email"]}, target_user=user_id,
                     reason=reason)
        return {"done": True, "user": before, "notes": ["The grant no longer counts."]}

    def notify(self, admin: Admin, user_id: str, fields: dict[str, Any], reason: str) -> dict[str, Any]:
        """Send a notification to this one student (to everyone: an announcement)."""

        reason = self._reason(reason)
        texts = {k: (fields.get(k) or "").strip() or None
                 for k in ("title_en", "body_en", "title_si", "body_si", "title_ta", "body_ta")}
        if not texts["title_en"] or not texts["body_en"]:
            raise UserAdminError(400, "The English title and text can't be empty")
        for lang, name in (("si", "Sinhala"), ("ta", "Tamil")):
            if bool(texts[f"title_{lang}"]) != bool(texts[f"body_{lang}"]):
                raise UserAdminError(400, f"Give both the {name} title and text, or neither")
        user = summary(self._user(user_id))
        level = fields.get("level") or "info"
        try:
            sent = self.store.add_notification({**texts, "user_id": user_id, "kind": "message", "level": level,
                                                "created_by": admin.id})
        except Exception as exc:
            if not notices.table_missing(exc):
                raise
            raise UserAdminError(503, f"Not sent: run {notices.MIGRATION} in Supabase first") from exc
        audit.record(admin, "user.notify", {"notification": sent["id"], "level": level, "title": texts["title_en"],
                                            "email": user["email"]}, target_user=user_id, reason=reason)
        return {"done": True, "user": user, "notification": sent,
                "notes": ["Sent: they see it the next time the app checks their notifications."]}


class AdminRecheck:
    """Is this Supabase admin still an admin (and not suspended)? Read from auth.users, cached for a minute, so a
    removed admin is refused even while their sign-in token (which still says admin) is valid. Without Postgres,
    or if the database can't be read, the token's role is trusted (logged)."""

    def __init__(self, store: Any, ttl: float = RECHECK_SECONDS) -> None:
        self.store = store
        self.ttl = ttl
        self._cache: dict[str, tuple[float, str | None]] = {}
        self._lock = threading.Lock()

    def forget(self, user_id: str) -> None:
        with self._lock:
            self._cache.pop(user_id, None)

    def refused(self, user_id: str) -> str | None:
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
        if self.store is None:
            return None
        try:
            row = self.store.auth_user(user_id)
        except NotImplementedError:
            return None
        except Exception as exc:
            log.warning("admin role not re-checked: %s", exc)
            return None
        if row is None:
            return "This account no longer exists"
        info = summary(row)
        if info["role"] != "admin":
            return "Your admin role was removed"
        if info["status"] == "suspended":
            return "This account is suspended"
        return None


__all__ = ["AdminRecheck", "UserAdmin", "UserAdminError", "summary"]
