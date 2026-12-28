"""Site operations for the admin API: switches, announcements, AI costs and the budget.

Switches (app_flags; the student API reads them, cached 30 seconds, so a change counts within half a minute):
maintenance on/off with a message, new sign-ups paused, Sinhala / Tamil interface on/off, and each paid feature
(chat, AI recommendations, research) paused with a message. Announcements: site-wide notices in English, Sinhala
and Tamil, with a start, an end and a level. Costs: the AI spend recorded by the student API (llm_spend), per day,
feature and model, against the budget; the budget's alert levels and the features it pauses at 100%.

Every change needs a reason and goes to the audit log; the budget's own alerts and pauses are there too
(cost.alert, cost.auto_pause), which is what the admin panel shows as a banner.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from campusyamu.api.site import FEATURES, WHAT
from campusyamu.core import settings, spend

from . import audit
from .auth import Admin
from .users import UserAdmin, UserAdminError, _utc

TZ = settings.get("limits.timezone", "Asia/Colombo")


def _now() -> datetime:
    return datetime.now(timezone.utc)


class SiteAdmin:
    def __init__(self, store: Any) -> None:
        self.store = store

    def _need_store(self) -> Any:
        if self.store is None:
            raise UserAdminError(503, "No database: start the admin API with `python -m campusyamu.admin_api`")
        return self.store

    @staticmethod
    def _reason(reason: str | None) -> str:
        return UserAdmin._reason(reason)

    def _set(self, admin: Admin, key: str, value: Any, reason: str, action: str) -> dict[str, Any]:
        store = self._need_store()
        before = store.flags().get(key)
        store.set_flag(key, value, admin.id)
        audit.record(admin, action, {"key": key, "from": before, "to": value}, reason=reason)
        return self.overview()

    # --- reads -------------------------------------------------------------------------------------------------
    def overview(self) -> dict[str, Any]:
        store = self._need_store()
        rows = {r["key"]: r for r in store.flag_rows()}

        def switch(key: str, default: Any) -> dict[str, Any]:
            row = rows.get(key) or {}
            return {"value": row.get("value", default), "updated_by": row.get("updated_by"),
                    "updated_at": row.get("updated_at")}

        features = (rows.get("features") or {}).get("value") or {}
        now = _now()
        live = []
        for name in FEATURES:
            f = features.get(name) or {}
            until = _utc(f.get("until"))
            on = bool(f.get("paused")) and (until is None or until > now)
            live.append({"feature": name, "label": WHAT[name], "paused": on, "by": f.get("by") if on else None,
                         "message": f.get("message") if on else None, "until": f.get("until") if on else None})
        return {
            "maintenance": switch("maintenance", {"on": False, "message": None}),
            "signups": switch("signups", {"paused": False, "since": None}),
            "languages": switch("languages", {"si": True, "ta": True}),
            "features": live,
            "announcements": store.announcements(),
            "costs": self.cost_status(),
            "notes": ["Changes reach the student app within 30 seconds."],
        }

    def cost_status(self) -> dict[str, Any]:
        try:
            return spend.status(self._need_store(), TZ)
        except Exception as exc:                          # e.g. the site migration not run yet
            return {"error": f"AI spend can't be read: {exc}", "level": "unknown"}

    def costs(self, days: int) -> dict[str, Any]:
        store = self._need_store()
        p = spend.periods(spend.ZoneInfo(TZ))
        first = (datetime.fromisoformat(p["today"]) - timedelta(days=days - 1)).date().isoformat()
        rows = store.spend(first, p["today"])
        by_day: dict[str, float] = {}
        by_feature: dict[str, dict[str, float]] = {}
        by_model: dict[str, dict[str, float]] = {}
        unpriced: dict[str, int] = {}
        for r in rows:
            by_day[r["day"]] = by_day.get(r["day"], 0) + float(r["cost_usd"])
            for table, key in ((by_feature, r["feature"]), (by_model, r["model"])):
                t = table.setdefault(key, {"cost_usd": 0.0, "calls": 0, "input_tokens": 0, "output_tokens": 0})
                t["cost_usd"] += float(r["cost_usd"])
                for k in ("calls", "input_tokens", "output_tokens"):
                    t[k] += int(r[k])
            if r["unpriced_calls"]:
                unpriced[r["model"]] = unpriced.get(r["model"], 0) + int(r["unpriced_calls"])

        def rounded(table: dict[str, dict[str, float]]) -> list[dict[str, Any]]:
            return sorted(({"name": k, **v, "cost_usd": round(v["cost_usd"], 4)} for k, v in table.items()),
                          key=lambda x: -x["cost_usd"])

        return {"days": days, "status": self.cost_status(),
                "total_usd": round(sum(by_day.values()), 4),
                "by_day": [{"day": d, "cost_usd": round(v, 4)} for d, v in sorted(by_day.items())],
                "by_feature": rounded(by_feature), "by_model": rounded(by_model),
                "unpriced_models": [{"model": m, "calls": n} for m, n in sorted(unpriced.items())],
                "alerts": audit.recent(20, action="cost.*"),
                "notes": ["Recorded by the student API on every AI call (handbook updates are not included: the "
                          "update shows its own costs). Models without a price in settings.yaml tracing.prices "
                          "count tokens only."]}

    # --- switches ----------------------------------------------------------------------------------------------
    def maintenance(self, admin: Admin, on: bool, message: str | None, reason: str) -> dict[str, Any]:
        reason = self._reason(reason)
        return self._set(admin, "maintenance", {"on": on, "message": (message or "").strip() or None}, reason,
                         "site.maintenance")

    def signups(self, admin: Admin, paused: bool, reason: str) -> dict[str, Any]:
        reason = self._reason(reason)
        value = {"paused": paused, "since": _now().isoformat() if paused else None}
        out = self._set(admin, "signups", value, reason, "site.signups")
        if paused:
            out["notes"].append("Supabase refuses new accounts too when the \"Before User Created\" hook is on "
                                "(Supabase dashboard: Authentication -> Hooks). Without it, accounts can still be "
                                "made but can't use the app until you resume.")
        return out

    def languages(self, admin: Admin, si: bool, ta: bool, reason: str) -> dict[str, Any]:
        reason = self._reason(reason)
        return self._set(admin, "languages", {"si": si, "ta": ta}, reason, "site.languages")

    def feature(self, admin: Admin, name: str, paused: bool, message: str | None, reason: str) -> dict[str, Any]:
        reason = self._reason(reason)
        if name not in FEATURES:
            raise UserAdminError(404, "Unknown feature: " + ", ".join(FEATURES))
        features = dict(self._need_store().flags().get("features") or {})
        features[name] = ({"paused": True, "by": "admin", "message": (message or "").strip() or None, "until": None}
                          if paused else {"paused": False})
        return self._set(admin, "features", features, reason, f"site.feature.{name}")

    def budget(self, admin: Admin, fields: dict[str, Any], reason: str) -> dict[str, Any]:
        reason = self._reason(reason)
        for key in ("daily_usd", "monthly_usd"):
            if fields.get(key) is not None and fields[key] <= 0:
                raise UserAdminError(400, f"{key} must be above 0 (or null: no budget)")
        alert_at = sorted({int(a) for a in (fields.get("alert_at") or spend.ALERT_AT)})
        if any(not 1 <= a <= 200 for a in alert_at):
            raise UserAdminError(400, "alert_at: percentages 1 to 200")
        unknown = sorted(set(fields.get("auto_pause") or []) - set(FEATURES))
        if unknown:
            raise UserAdminError(400, f"auto_pause: unknown feature(s) {', '.join(unknown)}")
        value = {"daily_usd": fields.get("daily_usd"), "monthly_usd": fields.get("monthly_usd"),
                 "alert_at": alert_at, "auto_pause": list(dict.fromkeys(fields.get("auto_pause") or []))}
        self._set(admin, "budget", value, reason, "cost.budget")
        return self.costs(30)

    # --- announcements -----------------------------------------------------------------------------------------
    @staticmethod
    def _when(value: Any, name: str) -> str | None:
        if value in (None, ""):
            return None
        at = _utc(value)
        if at is None:
            raise UserAdminError(400, f"{name}: an ISO date or time, e.g. 2026-12-20T08:00:00+05:30")
        return at.isoformat()

    def announce(self, admin: Admin, fields: dict[str, Any], reason: str) -> dict[str, Any]:
        reason = self._reason(reason)
        starts = self._when(fields.get("starts_at"), "starts_at") or _now().isoformat()
        ends = self._when(fields.get("ends_at"), "ends_at")
        if ends and ends <= starts:
            raise UserAdminError(400, "ends_at must be after starts_at")
        item = self._need_store().save_announcement({
            "text_en": fields["text_en"].strip(), "text_si": (fields.get("text_si") or "").strip() or None,
            "text_ta": (fields.get("text_ta") or "").strip() or None, "level": fields.get("level") or "info",
            "starts_at": starts, "ends_at": ends, "dismissible": fields.get("dismissible", True),
            "created_by": admin.id})
        audit.record(admin, "site.announcement", {"id": item["id"], "text_en": item["text_en"],
                                                  "starts_at": starts, "ends_at": ends}, reason=reason)
        return item

    def update_announcement(self, admin: Admin, item_id: str, fields: dict[str, Any], end_now: bool,
                            reason: str) -> dict[str, Any]:
        reason = self._reason(reason)
        store = self._need_store()
        current = next((a for a in store.announcements() if str(a["id"]) == item_id), None)
        if current is None:
            raise UserAdminError(404, "No such announcement")
        changes = {k: v for k, v in fields.items() if k in ("text_en", "text_si", "text_ta", "level", "dismissible")}
        for key in ("starts_at", "ends_at"):
            if key in fields:
                changes[key] = self._when(fields[key], key)
        if end_now:
            changes["ends_at"] = _now().isoformat()
        merged = {**current, **changes}
        if merged["ends_at"] and merged["ends_at"] <= merged["starts_at"] and not end_now:
            raise UserAdminError(400, "ends_at must be after starts_at")
        item = store.save_announcement(merged)
        audit.record(admin, "site.announcement_update", {"id": item_id, "changes": changes, "ended": end_now},
                     reason=reason)
        return item


__all__ = ["SiteAdmin"]
