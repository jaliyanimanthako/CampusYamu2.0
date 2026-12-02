"""What the AI calls cost, recorded in our own database, and the budget guard.

Every language-model and embedding call ends in tracing.Generation.done with its model, tokens and cost (from
settings.yaml `tracing.prices`, or the provider's own figure). When a sink is configured (`configure(store)`, done by
the student API), that call is also added to the `llm_spend` table: per day (Sri Lanka time), feature and model.
Langfuse has the same numbers with full detail, but minutes later; budgets need them now.

The feature is the top-level trace the call ran in: chat, recommendations (-> ai_recommendations) or career research
(-> research); anything else is "other". A model with no price counts its tokens and is listed as unpriced.

Budget (the `budget` site flag, set in the admin panel): a daily and/or a monthly limit in USD, alert levels in
percent (default 50, 80, 100) and features to pause at 100%. At most once a minute after a call, the guard compares
the spend with the budget. Crossing a level writes one `cost.alert` to the audit log (the admin panel shows it as a
banner); at 100% the chosen features are paused (by "budget") until the day or month resets. A pause set by an admin
is never touched. If the tables are missing, nothing is recorded and calls go on (logged at most once a minute).
"""

from __future__ import annotations

import contextvars
import logging
import threading
import time
from datetime import datetime, time as day_time, timedelta, timezone
from typing import Any, Callable
from zoneinfo import ZoneInfo

FEATURES = {"chat": "chat", "recommendations": "ai_recommendations", "career research": "research"}
ALERT_AT = [50, 80, 100]
CHECK_SECONDS = 60
log = logging.getLogger(__name__)

_feature: contextvars.ContextVar[str | None] = contextvars.ContextVar("campusyamu_spend_feature", default=None)
_sink: "SpendSink | None" = None


def enter(trace_name: str) -> contextvars.Token | None:
    """At the start of a traced step: the outermost one names the feature its AI calls are charged to."""

    if _feature.get() is not None:
        return None
    return _feature.set(FEATURES.get(trace_name, "other"))


def leave(token: contextvars.Token | None) -> None:
    if token is not None:
        _feature.reset(token)


def configure(store: Callable[[], Any] | None, tz: str = "Asia/Colombo") -> None:
    """Record every AI call in store()'s llm_spend table (None: stop recording)."""

    global _sink
    _sink = SpendSink(store, tz) if store is not None else None


def record(model: str, counts: dict[str, int] | None, cost: dict[str, float] | None) -> None:
    """Called by tracing.Generation.done for every AI call; never raises."""

    if _sink is not None:
        _sink.record(model, counts or {}, (cost or {}).get("total"))


def periods(tz: ZoneInfo, now: datetime | None = None) -> dict[str, Any]:
    """Today, the month's first day, and when each period ends (UTC ISO), in the given time zone."""

    now = (now or datetime.now(timezone.utc)).astimezone(tz)
    today = now.date()
    month_start = today.replace(day=1)
    next_month = (month_start + timedelta(days=32)).replace(day=1)
    end = lambda d: datetime.combine(d, day_time(0), tz).astimezone(timezone.utc).isoformat()  # noqa: E731
    return {"today": today.isoformat(), "month_start": month_start.isoformat(), "month": month_start.isoformat()[:7],
            "day_ends": end(today + timedelta(days=1)), "month_ends": end(next_month)}


def status(store: Any, tz: str = "Asia/Colombo") -> dict[str, Any]:
    """Spend today and this month against the budget, for the admin panel (no side effects)."""

    zone = ZoneInfo(tz)
    p = periods(zone)
    budget = (store.flags().get("budget") or {})
    out: dict[str, Any] = {"today_usd": round(store.spend_total(p["today"], p["today"]), 4),
                           "month_usd": round(store.spend_total(p["month_start"], p["today"]), 4),
                           "budget": budget or None, "day_percent": None, "month_percent": None, "level": "ok"}
    worst = 0.0
    for period, key in (("day", "daily_usd"), ("month", "monthly_usd")):
        limit = budget.get(key)
        if limit:
            pct = round(out["today_usd" if period == "day" else "month_usd"] / float(limit) * 100, 1)
            out[f"{period}_percent"] = pct
            worst = max(worst, pct)
    alert_at = sorted(budget.get("alert_at") or ALERT_AT)
    out["level"] = "over" if worst >= 100 else "warning" if alert_at and worst >= alert_at[0] else "ok"
    return out


class SpendSink:
    def __init__(self, store: Callable[[], Any], tz: str = "Asia/Colombo", check_seconds: float = CHECK_SECONDS) -> None:
        self._store = store
        self.tz = ZoneInfo(tz)
        self.check_seconds = check_seconds
        self._next_check = 0.0
        self._next_warning = 0.0
        self._lock = threading.Lock()

    def _warn(self, message: str, exc: BaseException) -> None:
        now = time.monotonic()
        if now >= self._next_warning:
            self._next_warning = now + 60
            log.warning("%s: %s", message, exc)

    def record(self, model: str, counts: dict[str, int], usd: float | None) -> None:
        try:
            store = self._store()
            day = periods(self.tz)["today"]
            store.add_spend(day, _feature.get() or "other", model or "unknown", counts.get("input", 0),
                            counts.get("output", 0), usd)
        except Exception as exc:                       # e.g. the llm_spend migration not run yet
            self._warn("AI spend not recorded", exc)
            return
        now = time.monotonic()
        with self._lock:
            if now < self._next_check:
                return
            self._next_check = now + self.check_seconds
        try:
            self.check_budget(store)
        except Exception as exc:
            self._warn("budget not checked", exc)

    def check_budget(self, store: Any, now: datetime | None = None) -> list[str]:
        """Compare the spend with the budget; alert once per level and period; pause at 100%. Returns what it did."""

        flags = store.flags()
        budget = flags.get("budget") or {}
        if not budget.get("daily_usd") and not budget.get("monthly_usd"):
            return []
        p = periods(self.tz, now)
        alert_at = sorted(int(a) for a in (budget.get("alert_at") or ALERT_AT))
        state = dict(flags.get("cost_alerts") or {})
        done, pause_until = [], None
        for period, key, first, until in (("day", "daily_usd", p["today"], p["day_ends"]),
                                          ("month", "monthly_usd", p["month_start"], p["month_ends"])):
            limit = budget.get(key)
            if not limit:
                continue
            spent = store.spend_total(first, p["today"])
            pct = spent / float(limit) * 100
            level = max((a for a in alert_at if pct >= a), default=0)
            period_key = p["today"] if period == "day" else p["month"]
            before = state.get(f"{period}_level", 0) if state.get(period) == period_key else 0
            if level > before:
                state.update({period: period_key, f"{period}_level": level})
                store.add_audit({"admin_id": "budget", "via": "system", "action": "cost.alert",
                                 "reason": f"AI spend reached {level}% of the {'daily' if period == 'day' else 'monthly'}"
                                           f" budget (${spent:.2f} of ${float(limit):.2f})",
                                 "detail": {"period": period, "level": level, "spent_usd": round(spent, 4),
                                            "budget_usd": float(limit)}})
                done.append(f"{period} {level}%")
                if level >= 100:
                    pause_until = max(pause_until or until, until)
        if done:
            store.set_flag("cost_alerts", state, "budget")
        to_pause = [f for f in budget.get("auto_pause") or []]
        if pause_until and to_pause:
            features = dict(flags.get("features") or {})
            paused = []
            for name in to_pause:
                current = features.get(name) or {}
                if current.get("paused") and current.get("by") != "budget":
                    continue                            # an admin's pause stays as it is
                features[name] = {"paused": True, "by": "budget", "until": pause_until,
                                  "message": "Paused for a while to keep costs in check. Please try again later."}
                paused.append(name)
            if paused:
                store.set_flag("features", features, "budget")
                store.add_audit({"admin_id": "budget", "via": "system", "action": "cost.auto_pause",
                                 "reason": "The AI budget is used up", "detail": {"features": paused,
                                                                                    "until": pause_until}})
                done.append("paused " + ", ".join(paused))
        return done


__all__ = ["FEATURES", "configure", "enter", "leave", "periods", "record", "status"]
