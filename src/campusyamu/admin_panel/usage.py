"""Usage and costs from the local Langfuse (the admin page's "Usage & costs"), and Langfuse's model prices.

Langfuse records every AI call while it runs (LANGFUSE_* in .env): the student's recommendations, course chat
and career research, each tagged with their user id, and the admin's handbook update. Its public API
(http://localhost:3000/api/public/...) gives the numbers; this module turns them into the dashboard's tables.
The keys stay on this machine; the page only sees the numbers.

    from campusyamu.admin_panel import usage
    usage.dashboard(days=30)        # totals, daily chart, by feature / model / student, health
    usage.model_price("gpt-5.5")    # (input, output) USD per million tokens, from Langfuse's price list
"""

from __future__ import annotations

import base64
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Any

FEATURES = (                                   # trace name -> what it is, for whom
    ("chat", "Course chat", "students"),
    ("recommendations", "Recommendations", "students"),
    ("career research", "Career research", "students"),
    ("handbook", "Handbook update", "admin"),
    ("embedding", "Handbook update", "admin"),
    ("graphchat", "Graph chatbot", "admin"),
    ("llm-check", "Model checks", "admin"),
)


class Unavailable(RuntimeError):
    """Langfuse is not configured or not running."""


def feature_of(trace_name: str | None) -> tuple[str, str]:
    name = (trace_name or "").casefold()
    for prefix, label, audience in FEATURES:
        if name == prefix or name.startswith(prefix):
            return label, audience
    return "Other", "admin"


# --- the API ------------------------------------------------------------------------------------------------
def _config() -> tuple[str, str]:
    public, secret = os.getenv("LANGFUSE_PUBLIC_KEY"), os.getenv("LANGFUSE_SECRET_KEY")
    host = (os.getenv("LANGFUSE_HOST") or os.getenv("LANGFUSE_BASE_URL") or "https://cloud.langfuse.com").rstrip("/")
    if not public or not secret:
        raise Unavailable("LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY are not set in .env")
    token = base64.b64encode(f"{public}:{secret}".encode()).decode()
    return host, token


def host() -> str | None:
    try:
        return _config()[0]
    except Unavailable:
        return None


def get(path: str, params: dict[str, Any] | None = None, timeout: float = 15) -> dict[str, Any]:
    base, token = _config()
    query = f"?{urllib.parse.urlencode(params)}" if params else ""
    request = urllib.request.Request(f"{base}{path}{query}", headers={"Authorization": f"Basic {token}",
                                                                      "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="ignore")[:300]
        raise Unavailable(f"Langfuse answered {exc.code}: {detail}") from exc
    except (urllib.error.URLError, OSError, TimeoutError) as exc:
        raise Unavailable(f"Langfuse is not reachable at {base} (start it: docker compose up -d in the langfuse "
                          "folder)") from exc


ROOTS = [{"column": "isRootObservation", "operator": "=", "value": True, "type": "boolean"}]
STUDENT_TRACES = [prefix for prefix, _, audience in FEATURES if audience == "students"]
STUDENTS = [{"column": "traceName", "operator": "any of", "value": STUDENT_TRACES, "type": "stringOptions"}]
TOP_STUDENTS = 10          # Langfuse allows a per-day breakdown by user only for at most 10 named users


def metrics(dimensions: list[str], measures: list[tuple[str, str]], start: datetime, end: datetime,
            day: bool = False, filters: list[dict[str, Any]] | None = None, limit: int = 1000,
            order_by: str | None = None) -> list[dict[str, Any]]:
    """One query on Langfuse's observations (every AI call and the step around it), v2 metrics API; rows
    with keys like 'traceName', 'time_dimension', 'sum_totalCost'. Grouping by userId needs `order_by`
    (a measure key, largest first) and no `day`, unless a filter names at most 10 users."""

    query: dict[str, Any] = {
        "view": "observations", "dimensions": [{"field": d} for d in dimensions],
        "metrics": [{"measure": m, "aggregation": a} for m, a in measures],
        "filters": filters or [], "timeDimension": {"granularity": "day"} if day else None,
        "fromTimestamp": start.isoformat(), "toTimestamp": end.isoformat(), "config": {"row_limit": limit}}
    if order_by:
        query["orderBy"] = [{"field": order_by, "direction": "desc"}]
    return get("/api/public/v2/metrics", {"query": json.dumps(query)}).get("data", [])


def _num(row: dict[str, Any], *keys: str) -> float:
    for key in keys:
        if row.get(key) not in (None, ""):
            try:
                return float(row[key])
            except (TypeError, ValueError):
                return 0.0
    return 0.0


def _day(value: Any) -> str:
    return str(value or "")[:10]


def _active(start: datetime, end: datetime) -> int:
    rows = metrics([], [("uniqueUserIds", "uniq")], start, end, filters=STUDENTS)
    return int(_num(rows[0], "uniq_uniqueUserIds")) if rows else 0


# --- the dashboard --------------------------------------------------------------------------------------------
def dashboard(days: int = 30, now: datetime | None = None) -> dict[str, Any]:
    """Everything the Usage & costs page shows, for the last `days` days."""

    end = now or datetime.now(timezone.utc)
    start = end - timedelta(days=days)
    day_start = end.replace(hour=0, minute=0, second=0, microsecond=0)
    week_start = end - timedelta(days=7)
    today, week = day_start.date().isoformat(), week_start.date().isoformat()

    # per day and feature: a run = the top-level step of one request (a chat answer, ...); its cost = all its calls
    runs_rows = metrics(["traceName"], [("count", "count"), ("latency", "p95")], start, end, day=True, filters=ROOTS)
    cost_rows = metrics(["traceName"], [("totalCost", "sum")], start, end, day=True)
    student_days = {_day(r.get("time_dimension")): int(_num(r, "uniq_uniqueUserIds"))
                    for r in metrics([], [("uniqueUserIds", "uniq")], start, end, day=True, filters=STUDENTS)}
    by_feature: dict[str, dict[str, Any]] = {}
    by_day: dict[str, dict[str, Any]] = {}
    for row in runs_rows + cost_rows:
        if not row.get("traceName"):
            continue                                   # empty days come back as rows without a name
        label, audience = feature_of(row.get("traceName"))
        count, cost = _num(row, "count_count"), _num(row, "sum_totalCost")
        day = _day(row.get("time_dimension"))
        f = by_feature.setdefault(label, {"feature": label, "audience": audience, "runs": 0, "cost": 0.0, "p95_latency_s": 0.0})
        f["runs"] += count
        f["cost"] += cost
        f["p95_latency_s"] = max(f["p95_latency_s"], _num(row, "p95_latency") / 1000)       # Langfuse gives ms
        d = by_day.setdefault(day, {"cost": 0.0, "runs": 0, "by_feature": {}, "features": {}})
        d["cost"] += cost
        d["runs"] += count
        d["by_feature"][label] = d["by_feature"].get(label, 0.0) + cost
        d["features"][label] = d["features"].get(label, 0) + count
    for f in by_feature.values():
        f["avg_cost"] = f["cost"] / f["runs"] if f["runs"] else 0.0

    # per student, over the whole period (Langfuse allows this only as a top-N list, no per-day split)
    by_student: dict[str, dict[str, Any]] = {}
    keys = {"Course chat": "chat", "Recommendations": "recommendations", "Career research": "career"}
    student_runs = metrics(["userId", "traceName"], [("count", "count")], start, end, filters=ROOTS + STUDENTS,
                           order_by="count_count")
    student_cost = metrics(["userId", "traceName"], [("totalCost", "sum")], start, end, filters=STUDENTS,
                           order_by="sum_totalCost")
    for row in student_runs + student_cost:
        user, label = row.get("userId"), feature_of(row.get("traceName"))[0]
        if not user or label not in keys:
            continue
        s = by_student.setdefault(user, {"student": user, "chat": 0, "recommendations": 0, "career": 0, "cost": 0.0,
                                         "last_day": ""})
        s[keys[label]] += int(_num(row, "count_count"))
        s["cost"] += _num(row, "sum_totalCost")
    top = sorted(by_student.values(), key=lambda s: (-s["cost"], -(s["chat"] + s["recommendations"] + s["career"])))
    top = top[:TOP_STUDENTS]
    if top:                                            # the last day each top student used the app
        named = [{"column": "userId", "operator": "any of", "value": [s["student"] for s in top], "type": "stringOptions"}]
        for row in metrics(["userId"], [("count", "count")], start, end, day=True, filters=ROOTS + STUDENTS + named):
            s = by_student.get(row.get("userId"))
            if s and _num(row, "count_count"):
                s["last_day"] = max(s["last_day"], _day(row.get("time_dimension")))

    def total(since: str, key: str = "cost") -> float:
        return sum(d[key] for day, d in by_day.items() if day >= since)

    def runs(label: str, since: str) -> int:
        return int(sum(d["features"].get(label, 0) for day, d in by_day.items() if day >= since))

    models = [r for r in metrics(["providedModelName"], [("count", "count"), ("totalCost", "sum"), ("inputTokens", "sum"),
                                                         ("outputTokens", "sum")], start, end) if r.get("providedModelName")]
    levels = metrics(["level", "traceName"], [("count", "count")], start, end)
    problems = [{"level": r.get("level"), "feature": feature_of(r.get("traceName"))[0], "count": int(_num(r, "count_count"))}
                for r in levels if r.get("level") in ("ERROR", "WARNING")]
    calls = sum(_num(r, "count_count") for r in models)
    chart = []
    for i in range(days, -1, -1):
        day = (end - timedelta(days=i)).date().isoformat()
        d = by_day.get(day, {"cost": 0.0, "runs": 0, "by_feature": {}})
        chart.append({"date": day, "cost": round(d["cost"], 6), "runs": int(d["runs"]), "by_feature": d["by_feature"],
                      "students": student_days.get(day, 0)})
    return {
        "days": days, "from": start.isoformat(), "to": end.isoformat(),
        "totals": {"cost_today": total(today), "cost_7d": total(week), "cost_period": total("0000"),
                   "students_today": _active(day_start, end), "students_7d": _active(week_start, end),
                   "students_period": _active(start, end),
                   "chats_7d": runs("Course chat", week), "recommendations_7d": runs("Recommendations", week),
                   "career_7d": runs("Career research", week)},
        "daily": chart,
        "features": sorted(by_feature.values(), key=lambda f: -f["cost"]),
        "models": sorted([{"model": r.get("providedModelName") or "(none)", "calls": int(_num(r, "count_count")),
                           "input_tokens": int(_num(r, "sum_inputTokens")), "output_tokens": int(_num(r, "sum_outputTokens")),
                           "cost": _num(r, "sum_totalCost")} for r in models], key=lambda m: -m["cost"]),
        "students": top,
        "health": {"calls": int(calls), "problems": sorted(problems, key=lambda p: -p["count"]),
                   "errors": sum(p["count"] for p in problems if p["level"] == "ERROR"),
                   "warnings": sum(p["count"] for p in problems if p["level"] == "WARNING")},
    }


def handbook_update_cost(start: datetime, end: datetime) -> dict[str, Any]:
    """What Langfuse recorded for a handbook update's AI calls between two times."""

    rows = metrics(["traceName", "providedModelName"], [("count", "count"), ("totalCost", "sum")], start, end)
    mine = [r for r in rows if feature_of(r.get("traceName"))[0] == "Handbook update"]
    return {"cost": sum(_num(r, "sum_totalCost") for r in mine), "calls": int(sum(_num(r, "count_count") for r in mine)),
            "by_model": {r.get("providedModelName") or "(none)": _num(r, "sum_totalCost") for r in mine}}


# --- prices ---------------------------------------------------------------------------------------------------
@lru_cache(maxsize=1)
def _models() -> tuple[dict[str, Any], ...]:
    out, page = [], 1
    while page <= 10:
        data = get("/api/public/models", {"page": page, "limit": 100}, timeout=8)
        out += data.get("data", [])
        if page >= int((data.get("meta") or {}).get("totalPages") or 1):
            break
        page += 1
    return tuple(out)


def model_price(model: str) -> tuple[float, float] | None:
    """(input, output) USD per million tokens from Langfuse's price list (its own and your custom models);
    None when Langfuse is off or does not know the model."""

    try:
        models = _models()
    except Unavailable:
        return None
    for m in sorted(models, key=lambda m: bool(m.get("isLangfuseManaged"))):        # your own models first
        pattern = str(m.get("matchPattern") or "")
        flags = re.I if pattern.startswith("(?i)") else 0
        try:
            if not re.match(pattern.removeprefix("(?i)"), model, flags):
                continue
        except re.error:
            continue
        prices = m.get("prices") or {}
        inp = m.get("inputPrice") if m.get("inputPrice") is not None else (prices.get("input") or {}).get("price")
        out = m.get("outputPrice") if m.get("outputPrice") is not None else (prices.get("output") or {}).get("price")
        total = m.get("totalPrice") if m.get("totalPrice") is not None else (prices.get("total") or {}).get("price")
        if inp is None and total is not None:
            inp, out = total, 0.0
        if inp is None:
            return None
        return float(inp) * 1e6, float(out or 0) * 1e6
    return None


__all__ = ["FEATURES", "Unavailable", "dashboard", "feature_of", "get", "handbook_update_cost", "host", "metrics",
           "model_price"]
