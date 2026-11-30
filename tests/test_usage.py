"""Usage & costs from Langfuse: grouping by feature / student / model, and model prices (Langfuse faked)."""

from __future__ import annotations

import json
import os
import unittest
from datetime import datetime, timezone
from unittest import mock

from campusyamu.admin_panel import usage

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
TODAY, YESTERDAY = "2026-11-30", "2026-11-29"


def fake_get(path, params=None, timeout=15):
    if path == "/api/public/models":
        return {"data": [
            {"modelName": "gpt-5.5", "matchPattern": "(?i)^(openai/)?(gpt-5.5)$", "inputPrice": 5e-06, "outputPrice": 3e-05,
             "isLangfuseManaged": True, "prices": {}},
            {"modelName": "my-gpt", "matchPattern": "(?i)^(gpt-5.5)$", "inputPrice": 1e-06, "outputPrice": 2e-06,
             "isLangfuseManaged": False, "prices": {}},
            {"modelName": "text-embedding-3-small", "matchPattern": "(?i)^(text-embedding-3-small)$", "inputPrice": None,
             "outputPrice": None, "totalPrice": 2e-08, "isLangfuseManaged": True, "prices": {}}],
            "meta": {"totalPages": 1}}
    assert path == "/api/public/v2/metrics"
    query = json.loads(params["query"])
    dims = [d["field"] for d in query["dimensions"]]
    columns = {f["column"] for f in query["filters"]}
    roots, day = "isRootObservation" in columns, bool(query["timeDimension"])
    if "userId" in dims:                                                # Langfuse's rule for high-cardinality fields
        assert (not day and query.get("orderBy")) or ("userId" in columns and day), query
    if dims == ["traceName"] and day and roots:                         # runs per feature and day
        return {"data": [
            {"time_dimension": TODAY, "traceName": "chat", "count_count": 3, "p95_latency": 4200},
            {"time_dimension": TODAY, "traceName": "recommendations", "count_count": 1, "p95_latency": 9000},
            {"time_dimension": YESTERDAY, "traceName": "chat", "count_count": 2, "p95_latency": 3000},
            {"time_dimension": TODAY, "traceName": "HandbookVerify: handbook_body_check", "count_count": 5},
            {"time_dimension": "2026-11-28", "traceName": None, "count_count": 0}]}
    if dims == ["traceName"] and day:                                   # cost of every call, per feature and day
        return {"data": [
            {"time_dimension": TODAY, "traceName": "chat", "sum_totalCost": 0.03},
            {"time_dimension": TODAY, "traceName": "recommendations", "sum_totalCost": 0.01},
            {"time_dimension": YESTERDAY, "traceName": "chat", "sum_totalCost": 0.02},
            {"time_dimension": TODAY, "traceName": "HandbookVerify: handbook_body_check", "sum_totalCost": 0.4}]}
    if dims == [] and day:                                              # students per day
        return {"data": [{"time_dimension": TODAY, "uniq_uniqueUserIds": 2},
                         {"time_dimension": YESTERDAY, "uniq_uniqueUserIds": 1}]}
    if dims == []:                                                      # active students since ...
        return {"data": [{"uniq_uniqueUserIds": 2}]}
    if dims == ["userId", "traceName"] and roots:
        return {"data": [{"userId": "u1", "traceName": "chat", "count_count": 3},
                         {"userId": "u2", "traceName": "chat", "count_count": 2},
                         {"userId": "u2", "traceName": "recommendations", "count_count": 1}]}
    if dims == ["userId", "traceName"]:
        return {"data": [{"userId": "u1", "traceName": "chat", "sum_totalCost": 0.03},
                         {"userId": "u2", "traceName": "chat", "sum_totalCost": 0.02},
                         {"userId": "u2", "traceName": "recommendations", "sum_totalCost": 0.01}]}
    if dims == ["userId"]:                                              # last day of the top students
        return {"data": [{"time_dimension": TODAY, "userId": "u1", "count_count": 3},
                         {"time_dimension": YESTERDAY, "userId": "u2", "count_count": 2},
                         {"time_dimension": TODAY, "userId": "u2", "count_count": 0}]}
    if dims == ["providedModelName"]:
        return {"data": [{"providedModelName": "gpt-4o", "count_count": 9, "sum_totalCost": 0.44, "sum_inputTokens": 9000,
                          "sum_outputTokens": 900}, {"providedModelName": None, "count_count": 4}]}
    if dims == ["level", "traceName"]:
        return {"data": [{"level": "ERROR", "traceName": "chat", "count_count": 1},
                         {"level": "DEFAULT", "traceName": "chat", "count_count": 8}]}
    if dims == ["traceName", "providedModelName"]:
        return {"data": [{"traceName": "HandbookVerify: x", "providedModelName": "gpt-4o", "count_count": 5, "sum_totalCost": 0.4},
                         {"traceName": "chat", "providedModelName": "gpt-4o", "count_count": 4, "sum_totalCost": 0.05}]}
    raise AssertionError(dims)


class DashboardTests(unittest.TestCase):
    def setUp(self) -> None:
        usage._models.cache_clear()
        self.patch = mock.patch.object(usage, "get", side_effect=fake_get)
        self.patch.start()

    def tearDown(self) -> None:
        self.patch.stop()
        usage._models.cache_clear()

    def test_features_students_and_totals(self) -> None:
        d = usage.dashboard(days=7, now=NOW)
        features = {f["feature"]: f for f in d["features"]}
        self.assertEqual(features["Course chat"]["runs"], 5)
        self.assertAlmostEqual(features["Course chat"]["cost"], 0.05)
        self.assertAlmostEqual(features["Course chat"]["avg_cost"], 0.01)
        self.assertEqual(features["Handbook update"]["audience"], "admin")
        self.assertAlmostEqual(d["totals"]["cost_today"], 0.44)
        self.assertEqual((d["totals"]["students_today"], d["totals"]["students_7d"]), (2, 2))
        self.assertEqual(d["totals"]["chats_7d"], 5)
        students = {s["student"]: s for s in d["students"]}
        self.assertEqual((students["u2"]["chat"], students["u2"]["recommendations"]), (2, 1))
        self.assertEqual((students["u1"]["last_day"], students["u2"]["last_day"]), (TODAY, YESTERDAY))
        self.assertAlmostEqual(features["Recommendations"]["p95_latency_s"], 9.0)          # ms -> s
        self.assertEqual(d["daily"][-1]["students"], 2)
        self.assertEqual(len(d["daily"]), 8)
        self.assertEqual([m["model"] for m in d["models"]], ["gpt-4o"])       # calls without a model left out
        self.assertEqual((d["health"]["errors"], d["health"]["calls"]), (1, 9))

    def test_handbook_update_cost_counts_only_its_calls(self) -> None:
        cost = usage.handbook_update_cost(NOW, NOW)
        self.assertEqual((round(cost["cost"], 4), cost["calls"]), (0.4, 5))

    def test_feature_names(self) -> None:
        self.assertEqual(usage.feature_of("career research")[0], "Career research")
        self.assertEqual(usage.feature_of("HandbookExtractor: al_rule_proposal")[0], "Handbook update")
        self.assertEqual(usage.feature_of("embedding")[0], "Handbook update")
        self.assertEqual(usage.feature_of("something new"), ("Other", "admin"))

    def test_prices_your_own_models_first(self) -> None:
        self.assertEqual(usage.model_price("gpt-5.5"), (1.0, 2.0))          # your custom price wins
        self.assertEqual(usage.model_price("text-embedding-3-small"), (0.02, 0.0))
        self.assertIsNone(usage.model_price("unknown-model"))


class UnavailableTests(unittest.TestCase):
    def test_no_keys(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(usage.host())
            with self.assertRaises(usage.Unavailable):
                usage.get("/api/public/health")


if __name__ == "__main__":
    unittest.main()
