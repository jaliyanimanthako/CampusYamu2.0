"""Which plan a student is on, and so their limits on the paid calls.

The plan catalog lives in the `plans` table; exactly one plan is the default (what every student without a
subscription gets). The first time it is needed and the table is empty, the default "free" plan is made from
settings.yaml `limits` (per day, no monthly limit), so nothing changes for students until an admin edits plans.

A student's plan comes from their subscription that counts now (store.current_subscription): active or trialing
until its period end, or past due within the grace days (settings `plans.grace_days`, default 3). Otherwise the
default plan. Nothing is deleted when a subscription ends: the student simply falls back to the default plan.

Limits per action: {"day": n, "month": m}; 0 or null = no limit of that kind. An admin's quota grants add to the
day limit (api.limits).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from campusyamu.core import settings

DEFAULT_ID = "free"
ACTIONS_DEFAULT = {"chat": 60, "ai_recommendations": 10, "research": 3}


def grace_days() -> int:
    return int(settings.get("plans.grace_days", 3))


def settings_limits() -> dict[str, dict[str, int | None]]:
    """The day limits in settings.yaml `limits`, as plan limits (no monthly limit)."""

    configured = settings.get("limits", {}) or {}
    return {a: {"day": int(configured.get(a, d)), "month": None} for a, d in ACTIONS_DEFAULT.items()}


def free_plan() -> dict[str, Any]:
    return {"id": DEFAULT_ID, "name": "Free", "description": "Every student, without a subscription",
            "price_lkr": None, "price_usd": None, "billing_interval": None, "limits": settings_limits(),
            "active": True, "is_default": True, "sort": 0}


def default_plan(store: Any) -> dict[str, Any]:
    """The default plan; creates "free" from settings when there is none yet."""

    plans = store.plans()
    chosen = next((p for p in plans if p["is_default"]), None)
    if chosen is None:
        existing = next((p for p in plans if p["id"] == DEFAULT_ID), None)
        chosen = store.save_plan({**(existing or free_plan()), "is_default": True, "active": True})
    return chosen


def windows(now: datetime | None = None) -> tuple[str, str]:
    """(now, grace start) as UTC ISO times, for the subscription queries."""

    now = now or datetime.now(timezone.utc)
    return now.isoformat(), (now - timedelta(days=grace_days())).isoformat()


def effective(store: Any, user_id: str, now: datetime | None = None) -> dict[str, Any]:
    """{plan: the plan row, subscription: the subscription that counts (or None), source: subscription | default}."""

    current, grace_start = windows(now)
    sub = store.current_subscription(user_id, current, grace_start)
    if sub is not None:
        plan = store.plan(sub["plan_id"])
        if plan is not None:
            return {"plan": plan, "subscription": sub, "source": "subscription"}
    return {"plan": default_plan(store), "subscription": None, "source": "default"}


def validate_limits(limits: Any, actions: list[str]) -> dict[str, dict[str, int | None]]:
    """Clean plan limits, or ValueError: every action listed, day/month whole numbers (0 or null = no limit),
    a month limit not below the day limit."""

    if not isinstance(limits, dict):
        raise ValueError("limits must be an object: {action: {day, month}}")
    unknown = sorted(set(limits) - set(actions))
    if unknown:
        raise ValueError(f"unknown action(s): {', '.join(unknown)}; known: {', '.join(actions)}")
    missing = [a for a in actions if a not in limits]
    if missing:
        raise ValueError(f"limits for every action, missing: {', '.join(missing)}")
    out = {}
    for action in actions:
        entry = limits[action] if isinstance(limits[action], dict) else {"day": limits[action]}
        clean = {}
        for kind in ("day", "month"):
            value = entry.get(kind)
            if value in (None, ""):
                clean[kind] = None
                continue
            if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 100_000:
                raise ValueError(f"{action}.{kind} must be a whole number 0 to 100000 (or null)")
            clean[kind] = value or None
        if clean["day"] and clean["month"] and clean["month"] < clean["day"]:
            raise ValueError(f"{action}: the month limit can't be below the day limit")
        out[action] = clean
    return out


__all__ = ["DEFAULT_ID", "default_plan", "effective", "free_plan", "grace_days", "settings_limits",
           "validate_limits", "windows"]
