"""Limits per signed-in student on the calls that cost money, from their plan (api/plans.py).

    chat                one course chat question (POST /v1/chat)
    ai_recommendations  one recommendations run with use_llm (POST /v1/recommendations)
    research            one web research run (POST /v1/career-outlook/research, or started from the chat)

Each plan sets a day and a month limit per action (0 or none = no limit of that kind); students without a
subscription are on the default plan, which starts as settings.yaml `limits` (per day). An admin can give a student
extra calls for a while (quota_grants): the running grants are added to the day's limit. If the plan tables can't be
read (e.g. the migration not run yet), settings.yaml `limits` apply, so students are never blocked by set-up.

A call is checked before it runs and counted only when it succeeds, so failed calls do not use up the day. Days and
months follow Sri Lanka time (limits.timezone). Counts live in the daily_usage table next to the chat memory.
Without sign-in (no user id) nothing is limited.

`DailyLimits(store, limits={...})` fixes the day limits instead of reading plans (tests, simple set-ups).
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable
from zoneinfo import ZoneInfo

from campusyamu.core import settings

from . import plans

DEFAULTS = dict(plans.ACTIONS_DEFAULT)
WHAT = {"chat": "chat questions", "ai_recommendations": "AI course searches", "research": "web research runs"}
log = logging.getLogger(__name__)


def _next_month(day: date) -> date:
    return (day.replace(day=28) + timedelta(days=4)).replace(day=1)


class DailyLimits:
    def __init__(self, store: Callable[[], Any], limits: dict[str, int] | None = None,
                 timezone: str | None = None) -> None:
        self._store = store                                     # called on use: the store opens lazily
        configured = settings.get("limits", {}) or {}
        self.fixed = limits is not None
        # the actions limited, and the day limits used when plans can't be read (or are fixed)
        self.limits = {a: int(configured.get(a, d)) for a, d in DEFAULTS.items()} if limits is None else limits
        self.tz = ZoneInfo(timezone or configured.get("timezone", "Asia/Colombo"))

    def today(self) -> str:
        return datetime.now(self.tz).date().isoformat()

    def month_start(self) -> str:
        return datetime.now(self.tz).date().replace(day=1).isoformat()

    # --- the student's plan --------------------------------------------------------------------------------------
    def _fallback(self) -> dict[str, Any]:
        return {"id": None, "name": None, "subscription": None, "source": "settings",
                "limits": {a: {"day": n or None, "month": None} for a, n in self.limits.items()}}

    def plan(self, user_id: str) -> dict[str, Any]:
        """{id, name, limits {action: {day, month}}, subscription, source: subscription | default | settings}."""

        if self.fixed:
            return self._fallback()
        try:
            found = plans.effective(self._store(), user_id)
        except Exception as exc:                                # e.g. the plans migration not run yet
            log.warning("plans not read, using settings.yaml limits: %s", exc)
            return self._fallback()
        plan = found["plan"]
        return {"id": plan["id"], "name": plan["name"], "limits": plan["limits"] or {},
                "subscription": found["subscription"], "source": found["source"]}

    def bonus(self, user_id: str) -> dict[str, int]:
        """{action: extra calls today} from an admin's running grants; {} when there are none or the table is missing."""

        try:
            return self._store().bonus(user_id, datetime.now(timezone.utc).isoformat())
        except Exception as exc:                                # e.g. the quota_grants migration not run yet
            log.warning("quota grants not read: %s", exc)
            return {}

    @staticmethod
    def _of(plan: dict[str, Any], action: str, kind: str) -> int:
        return int(((plan["limits"] or {}).get(action) or {}).get(kind) or 0)

    def limit_for(self, user_id: str, action: str, bonus: dict[str, int] | None = None,
                  plan: dict[str, Any] | None = None) -> int:
        """Today's limit for one action: the plan's day limit plus running grants (0 = no limit)."""

        base = self._of(plan or self.plan(user_id), action, "day")
        if base <= 0:
            return 0
        return base + (self.bonus(user_id) if bonus is None else bonus).get(action, 0)

    def status(self, user_id: str) -> dict[str, dict[str, int]]:
        """{action: {used, limit, bonus, month_used, month_limit}} now; `limit` (today's) already includes `bonus`;
        0 = no limit."""

        plan = self.plan(user_id)
        used = self._store().usage(user_id, self.today())
        bonus = self.bonus(user_id)
        month_needed = any(self._of(plan, a, "month") for a in self.limits)
        month = self._store().usage_between(user_id, self.month_start(), self.today()) if month_needed else {}
        out = {}
        for action in self.limits:
            day = self.limit_for(user_id, action, bonus, plan)
            out[action] = {"used": used.get(action, 0), "limit": day,
                           "bonus": bonus.get(action, 0) if day else 0,
                           "month_used": month.get(action, 0), "month_limit": self._of(plan, action, "month")}
        return out

    def summary(self, user_id: str) -> dict[str, Any]:
        """The plan for /v1/me: {id, name, source, status, ends_at}."""

        plan = self.plan(user_id)
        sub = plan["subscription"] or {}
        return {"id": plan["id"], "name": plan["name"], "source": plan["source"], "status": sub.get("status"),
                "ends_at": sub.get("current_period_end")}

    def check(self, user_id: str | None, action: str) -> str | None:
        """None when the call may run, else the message for the student."""

        if not user_id:
            return None
        plan = self.plan(user_id)
        on = f" on the {plan['name']} plan" if plan["name"] else ""
        what = WHAT.get(action, action)
        day = self.limit_for(user_id, action, plan=plan)
        if day and self._store().usage(user_id, self.today()).get(action, 0) >= day:
            return f"Daily limit reached: {day} {what} a day{on}. Try again tomorrow."
        month = self._of(plan, action, "month")
        if month and self._store().usage_between(user_id, self.month_start(), self.today()).get(action, 0) >= month:
            resets = _next_month(date.fromisoformat(self.today())).strftime("%-d %B")
            return f"Monthly limit reached: {month} {what} a month{on}. It resets on {resets}."
        return None

    def record(self, user_id: str | None, action: str) -> dict[str, int] | None:
        """Count one successful call; returns {used, limit}."""

        if not user_id:
            return None
        return {"used": self._store().add_usage(user_id, action, self.today()), "limit": self.limit_for(user_id, action)}
