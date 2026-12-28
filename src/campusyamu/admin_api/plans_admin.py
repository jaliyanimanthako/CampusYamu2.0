"""Plans and manual subscriptions for the admin API, and the billing summary of the manual stage.

* The catalog: create and edit plans (name, description, prices, per-day / per-month limits per paid call, active,
  default). Exactly one plan is the default (students without a subscription); it can't be archived, and it stops
  being the default only by making another plan the default. An archived plan (active false) takes no new
  subscriptions; the ones it has keep it.
* Subscriptions, given by an admin (scholarships, beta testers, support): grant a plan for N days (it replaces the
  student's current subscription), extend one, or cancel one (access ends at once). Nothing renews by itself yet:
  a manual subscription simply ends, and the student is back on the default plan.
* Billing summary: who is on which plan, what ends in the next 7 days, what ended in the last 30. Revenue (MRR,
  failed payments, invoices) comes with a payment gateway.

Every change needs a reason and goes to the audit log.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

from campusyamu.api import plans as catalog

from . import audit, notices
from .auth import Admin
from .users import UserAdminError, UserAdmin, _utc

SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{1,29}$")
MAX_DAYS = 3650
PLAN_FIELDS = ("name", "description", "price_lkr", "price_usd", "billing_interval", "limits", "active", "is_default",
               "sort")


def _now() -> datetime:
    return datetime.now(timezone.utc)


class PlanAdmin:
    def __init__(self, store: Any, users: UserAdmin) -> None:
        self.store = store
        self.users = users

    def _need_store(self) -> Any:
        if self.store is None:
            raise UserAdminError(503, "No database: start the admin API with `python -m campusyamu.admin_api`")
        return self.store

    @property
    def actions(self) -> list[str]:
        return list(self.users.limits.limits)

    @staticmethod
    def _reason(reason: str | None) -> str:
        return UserAdmin._reason(reason)

    # --- the catalog ----------------------------------------------------------------------------------------------
    def list(self) -> list[dict[str, Any]]:
        store = self._need_store()
        catalog.default_plan(store)                               # makes "free" the first time
        now, grace = catalog.windows()
        counts: dict[str, int] = {}
        for sub in store.live_subscriptions(now, grace):
            counts[sub["plan_id"]] = counts.get(sub["plan_id"], 0) + 1
        return [{**p, "subscribers": counts.get(p["id"], 0)} for p in store.plans()]

    def _clean(self, fields: dict[str, Any]) -> dict[str, Any]:
        out = {k: v for k, v in fields.items() if k in PLAN_FIELDS}
        if "name" in out and not str(out["name"] or "").strip():
            raise UserAdminError(400, "A plan needs a name")
        if "limits" in out:
            try:
                out["limits"] = catalog.validate_limits(out["limits"], self.actions)
            except ValueError as exc:
                raise UserAdminError(400, str(exc)) from exc
        for price in ("price_lkr", "price_usd"):
            if out.get(price) is not None and out[price] < 0:
                raise UserAdminError(400, f"{price} can't be negative")
        if out.get("billing_interval") not in (None, "month", "year"):
            raise UserAdminError(400, "billing_interval must be month or year")
        return out

    def create(self, admin: Admin, plan_id: str, fields: dict[str, Any], reason: str) -> dict[str, Any]:
        reason = self._reason(reason)
        store = self._need_store()
        catalog.default_plan(store)
        if not SLUG.match(plan_id or ""):
            raise UserAdminError(400, "id: 2-30 lowercase letters, digits or dashes, e.g. plus")
        if store.plan(plan_id) is not None:
            raise UserAdminError(409, f"A plan called {plan_id} exists already")
        clean = self._clean(fields)
        if "limits" not in clean:
            raise UserAdminError(400, "A plan needs limits for every action: " + ", ".join(self.actions))
        plan = store.save_plan({"id": plan_id, "description": None, "price_lkr": None, "price_usd": None,
                                "billing_interval": None, "active": True, "is_default": False, "sort": 0, **clean})
        audit.record(admin, "plan.create", {"plan": plan_id, **clean}, reason=reason)
        return plan

    def update(self, admin: Admin, plan_id: str, fields: dict[str, Any], reason: str) -> dict[str, Any]:
        reason = self._reason(reason)
        store = self._need_store()
        catalog.default_plan(store)
        before = store.plan(plan_id)
        if before is None:
            raise UserAdminError(404, "No such plan")
        clean = self._clean(fields)
        if before["is_default"] and clean.get("is_default") is False:
            raise UserAdminError(409, "This is the default plan: make another plan the default instead")
        if clean.get("is_default"):
            clean["active"] = True
        if (before["is_default"] or clean.get("is_default")) and clean.get("active") is False:
            raise UserAdminError(409, "The default plan can't be archived")
        changed = {k: v for k, v in clean.items() if before.get(k) != v}
        if not changed:
            return before
        plan = store.save_plan({**before, **changed})
        audit.record(admin, "plan.update", {"plan": plan_id, "from": {k: before.get(k) for k in changed},
                                            "to": changed}, reason=reason)
        return plan

    # --- subscriptions --------------------------------------------------------------------------------------------
    def _live(self, user_id: str) -> list[dict[str, Any]]:
        now = _now()
        grace = now - timedelta(days=catalog.grace_days())
        live = []
        for sub in self.store.subscriptions(user_id):
            end = _utc(sub["current_period_end"])
            if end and ((sub["status"] in ("active", "trialing") and end > now)
                        or (sub["status"] == "past_due" and end > grace)):
                live.append(sub)
        return live

    def grant(self, admin: Admin, user_id: str, plan_id: str, days: int, trial: bool, reason: str) -> dict[str, Any]:
        reason = self._reason(reason)
        store = self._need_store()
        user = self.users.summary_of(user_id)
        plan = store.plan(plan_id)
        if plan is None:
            raise UserAdminError(404, "No such plan")
        if plan["is_default"]:
            raise UserAdminError(400, "Everyone without a subscription is on the default plan already")
        if not plan["active"]:
            raise UserAdminError(409, "This plan is archived: it takes no new subscriptions")
        if not 1 <= days <= MAX_DAYS:
            raise UserAdminError(400, f"days must be 1 to {MAX_DAYS}")
        now = _now()
        replaced = []
        for old in self._live(user_id):
            store.update_subscription(old["id"], {"status": "canceled", "canceled_at": now.isoformat(),
                                                  "current_period_end": now.isoformat(),
                                                  "note": f"replaced: {reason}"})
            replaced.append(old["id"])
        sub = store.add_subscription({"user_id": user_id, "plan_id": plan_id,
                                      "status": "trialing" if trial else "active",
                                      "current_period_end": (now + timedelta(days=days)).isoformat(),
                                      "gateway": "manual", "note": reason, "created_by": admin.id})
        audit.record(admin, "user.subscription_grant", {"subscription": sub["id"], "plan": plan_id, "days": days,
                                                        "trial": trial, "replaced": replaced,
                                                        "email": user["email"]}, target_user=user_id, reason=reason)
        notes = [f"{plan['name']} until {sub['current_period_end'][:10]}; the new limits count at once."]
        if replaced:
            notes.append("Their previous subscription ended now.")
        notes.append(self._tell(admin, user_id, "given", plan, trial, sub["current_period_end"]))
        return {"done": True, "user": user, "subscription": sub, "notes": notes}

    def _tell(self, admin: Admin, user_id: str, change: str, plan: dict[str, Any], trial: bool,
              until: str | None) -> str:
        """Notify the student about their plan (never the admin's reason); the sentence for the admin's notes."""

        name, day = plan["name"], notices.local_day(until) if until else None
        title, body = {
            "given": (f"You are now on the {name} plan",
                      f"Your {name} {'trial' if trial else 'plan'} runs until {day}. Its limits count from now."),
            "extended": (f"Your {name} plan was extended", f"It now runs until {day}."),
            "ended": (f"Your {name} plan has ended", "You are back on the standard limits."),
        }[change]
        return notices.automatic(self.store, user_id, "plan", title, body,
                                 {"change": change, "plan": plan["id"], "plan_name": name, "trial": trial,
                                  "until": until}, admin.id)

    def _own(self, user_id: str, sub_id: str) -> dict[str, Any]:
        sub = self._need_store().subscription(sub_id)
        if sub is None or str(sub["user_id"]) != user_id:
            raise UserAdminError(404, "No such subscription for this user")
        return sub

    def _plan_of(self, sub: dict[str, Any]) -> dict[str, Any]:
        return self.store.plan(sub["plan_id"]) or {"id": sub["plan_id"], "name": sub["plan_id"]}

    def extend(self, admin: Admin, user_id: str, sub_id: str, days: int, reason: str) -> dict[str, Any]:
        reason = self._reason(reason)
        user = self.users.summary_of(user_id)
        sub = self._own(user_id, sub_id)
        if sub["status"] == "canceled":
            raise UserAdminError(409, "This subscription was canceled: grant a new one instead")
        if not 1 <= days <= MAX_DAYS:
            raise UserAdminError(400, f"days must be 1 to {MAX_DAYS}")
        now = _now()
        start = max(_utc(sub["current_period_end"]) or now, now)       # an ended one extends from today
        end = (start + timedelta(days=days)).isoformat()
        status = sub["status"] if sub["status"] in ("active", "trialing") else "active"
        updated = self.store.update_subscription(sub_id, {"current_period_end": end, "status": status})
        audit.record(admin, "user.subscription_extend", {"subscription": sub_id, "plan": sub["plan_id"], "days": days,
                                                         "from": sub["current_period_end"], "to": end,
                                                         "email": user["email"]}, target_user=user_id, reason=reason)
        told = self._tell(admin, user_id, "extended", self._plan_of(sub), status == "trialing", end)
        return {"done": True, "user": user, "subscription": updated, "notes": [f"Now until {end[:10]}.", told]}

    def cancel(self, admin: Admin, user_id: str, sub_id: str, reason: str) -> dict[str, Any]:
        reason = self._reason(reason)
        user = self.users.summary_of(user_id)
        sub = self._own(user_id, sub_id)
        if sub["status"] == "canceled":
            return {"done": False, "user": user, "subscription": sub, "notes": ["Already canceled"]}
        counted = any(str(s["id"]) == str(sub["id"]) for s in self._live(user_id))
        now = _now().isoformat()
        updated = self.store.update_subscription(sub_id, {"status": "canceled", "canceled_at": now,
                                                          "current_period_end": now})
        audit.record(admin, "user.subscription_cancel", {"subscription": sub_id, "plan": sub["plan_id"],
                                                         "was_until": sub["current_period_end"],
                                                         "email": user["email"]}, target_user=user_id, reason=reason)
        notes = ["Ended now: they are back on the default plan."]
        if counted:                                   # one that had run out already changes nothing for the student
            notes.append(self._tell(admin, user_id, "ended", self._plan_of(sub), sub["status"] == "trialing", None))
        return {"done": True, "user": user, "subscription": updated, "notes": notes}

    # --- billing summary (manual stage) -----------------------------------------------------------------------------
    def summary(self) -> dict[str, Any]:
        store = self._need_store()
        default = catalog.default_plan(store)
        names = {p["id"]: p["name"] for p in store.plans()}
        now = _now()
        current, grace = catalog.windows(now)
        live = store.live_subscriptions(current, grace)
        by_plan: dict[str, dict[str, int]] = {}
        for sub in live:
            row = by_plan.setdefault(sub["plan_id"], {})
            row[sub["status"]] = row.get(sub["status"], 0) + 1
        soon = (now + timedelta(days=7)).isoformat()
        ending = [s for s in live if s["current_period_end"] <= soon]
        ended = store.ended_subscriptions((now - timedelta(days=30)).isoformat(), current)
        emails = {}
        try:
            for sub in ending:
                row = store.auth_user(str(sub["user_id"]))
                emails[str(sub["user_id"])] = row.get("email") if row else None
        except NotImplementedError:
            pass

        def brief(sub: dict[str, Any]) -> dict[str, Any]:
            return {"subscription": sub["id"], "user_id": str(sub["user_id"]), "email": emails.get(str(sub["user_id"])),
                    "plan": sub["plan_id"], "plan_name": names.get(sub["plan_id"]), "status": sub["status"],
                    "ends_at": sub["current_period_end"], "gateway": sub["gateway"]}

        return {
            "default_plan": {"id": default["id"], "name": default["name"]},
            "subscribers": [{"plan": pid, "plan_name": names.get(pid), "by_status": counts,
                             "total": sum(counts.values())} for pid, counts in sorted(by_plan.items())],
            "total_subscribers": len(live),
            "manual": sum(1 for s in live if s["gateway"] == "manual"),
            "ending_in_7_days": [brief(s) for s in ending],
            "ended_last_30_days": len(ended),
            "revenue": None,
            "notes": ["Revenue, MRR, failed payments and invoices come with a payment gateway (plan phase 5). "
                      "Manual subscriptions are free grants."],
        }


__all__ = ["PlanAdmin"]
