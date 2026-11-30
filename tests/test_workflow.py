"""The yearly-update workflow: the spending gate, stop/resume, and the stage order (stages faked)."""

from __future__ import annotations

import json
import os
import socket
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from campusyamu.admin_panel import workflow as wf


class SpendTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = mock.patch.object(wf.paths, "STAGING_DIR", Path(self.tmp.name))
        self.patch.start()
        prices = {"cheap": [1.0, 2.0], "unknown": None}
        values = {"handbook_update.spend_limit_usd": 5, "handbook_update.prices_usd_per_million_tokens": prices}
        self.settings = mock.patch.object(wf.settings, "get", side_effect=lambda key, default=None: values.get(key, default))
        self.settings.start()
        self.langfuse = mock.patch("campusyamu.admin_panel.usage.model_price", return_value=None)   # settings prices only
        self.langfuse.start()

    def tearDown(self) -> None:
        self.langfuse.stop()
        self.settings.stop()
        self.patch.stop()
        self.tmp.cleanup()

    def test_cost_from_the_price_list(self) -> None:
        self.assertAlmostEqual(wf.cost("cheap", 1_000_000, 500_000), 2.0)
        self.assertIsNone(wf.cost("unknown", 1, 1))
        self.assertIsNone(wf.cost("not-listed", 1, 1))

    def test_under_the_limit_runs_without_asking(self) -> None:
        state = {"year": "2026/2027", "spent_usd": 1.0}
        wf.spend(state, "verify", 0.75, approve=lambda q: self.fail("should not ask"))
        self.assertEqual(state["spent_usd"], 1.75)

    def test_over_the_limit_or_unknown_asks(self) -> None:
        state = {"year": "2026/2027", "spent_usd": 4.5}
        with self.assertRaises(wf.Stop) as stop:
            wf.spend(state, "embeddings", 1.0, approve=lambda q: False)
        self.assertIn("over the $5.00 limit", str(stop.exception))
        self.assertEqual(state["spent_usd"], 4.5)
        with self.assertRaises(wf.Stop):
            wf.spend(state, "AI rules", None, approve=lambda q: False)
        wf.spend(state, "AI rules", None, approve=lambda q: True)        # you said yes
        self.assertEqual(state["spending"][-1]["step"], "AI rules")


class DriverTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = mock.patch.object(wf.paths, "STAGING_DIR", Path(self.tmp.name))
        self.patch.start()
        self.env = mock.patch.object(wf, "_env")       # never load the real .env (keys, Langfuse) into the tests
        self.env.start()
        self.calls: list[str] = []

    def tearDown(self) -> None:
        self.env.stop()
        self.patch.stop()
        self.tmp.cleanup()

    def funcs(self, waits: dict[str, int] | None = None, approvals: list[str] | None = None):
        waits = dict(waits or {})

        def make(stage):
            def run(state, opts):
                self.calls.append(stage)
                if waits.get(stage, 0) > 0:
                    waits[stage] -= 1
                    raise wf.Stop(f"{stage} waits")
                if stage == "go_live" and not opts["go_live"] and not opts["approve"]("go live?"):
                    raise wf.Stop("ready to go live")
                if approvals is not None and stage == "verify":
                    approvals.append(opts["approve"]("first?"))
                    approvals.append(opts["approve"]("second?"))
            return run
        return {stage: make(stage) for stage in wf.STAGES}

    def test_stops_and_resumes_where_it_waited(self) -> None:
        funcs = self.funcs({"review": 1})
        state = wf.run(year="2026_2027", funcs=funcs)
        self.assertEqual((state["stage"], state["waiting"]), ("review", "review waits"))
        self.assertEqual(self.calls, ["preflight", "convert", "verify", "rules", "ai_rules", "review"])
        self.calls.clear()
        state = wf.run(year="2026_2027", funcs=funcs)                     # continue: starts at the review again
        self.assertEqual(self.calls[0], "review")
        self.assertEqual(state["stage"], "go_live")                       # never goes live on its own
        self.calls.clear()
        state = wf.run(year="2026_2027", go_live=True, funcs=funcs)
        self.assertEqual(state["stage"], "done")
        self.assertEqual(self.calls, ["go_live", "swap", "load", "done"])
        saved = json.loads((Path(self.tmp.name) / "2026_2027/workflow.json").read_text())
        self.assertEqual(saved["stage"], "done")
        self.assertTrue(any(e["message"].startswith("waiting") for e in saved["log"]))

    def test_a_rejected_rule_goes_back_to_the_ai_in_the_same_run(self) -> None:
        funcs = self.funcs()
        rejected = {"left": 1}

        def review(state, opts):
            self.calls.append("review")
            if rejected["left"]:
                rejected["left"] -= 1
                raise wf.GoBack("ai_rules", "rejected")
        funcs["review"] = review
        state = wf.run(year="2026_2027", go_live=True, funcs=funcs)
        self.assertEqual(state["stage"], "done")
        self.assertEqual(self.calls[4:8], ["ai_rules", "review", "ai_rules", "review"])

    def test_review_opens_in_the_terminal_and_continues(self) -> None:
        answered = {"done": False}

        def status(state):
            return {"findings": [] if answered["done"] else [{"id": "x"}], "pending_cards": [], "cards": [],
                    "categories": {}}

        def session(state):
            answered["done"] = True
        with mock.patch.object(wf, "review_status", side_effect=status), \
                mock.patch.object(wf, "review_session", side_effect=session):
            wf.stage_review({"year": "2026/2027"}, {"interactive": True})          # no Stop: carries on
            answered["done"] = False
            with self.assertRaises(wf.Stop):
                wf.stage_review({"year": "2026/2027"}, {"interactive": False})     # no terminal: says how

    def test_yes_approves_only_the_first_question_of_a_run(self) -> None:
        answers: list[bool] = []
        with mock.patch.object(wf, "_ask", return_value=False):
            wf.run(year="2026_2027", yes=True, funcs=self.funcs(approvals=answers))
        self.assertEqual(answers, [True, False])

    def test_a_failure_is_recorded_and_raised(self) -> None:
        funcs = self.funcs()

        def broken(state, opts):
            raise wf.Failed("tables: expected 255 records")
        funcs["rules"] = broken
        with self.assertRaises(wf.Failed):
            wf.run(year="2026_2027", funcs=funcs)
        state = wf.load_state("2026_2027")
        self.assertEqual(state["stage"], "rules")
        self.assertIn("failed", state["waiting"])


class NeedsAiTests(unittest.TestCase):
    def test_a_rule_from_one_model_goes_to_review_not_back_to_the_ai(self) -> None:
        from campusyamu.admin_panel import rules_review

        units = [{"id": "a"}, {"id": "b"}, {"id": "c"}]
        def card(rid, status, blocked=False, decision="pending"):
            c = rules_review.Card(rid, rid, "", [{"x": 1}], [], review_status=status, status=decision)
            if blocked:
                c.issues.append(rules_review.Issue("blocking", "nobody qualifies"))
            return c
        cards = [card("a", "unverified"), card("b", "unverified", blocked=True), card("c", "unverified", decision="rejected")]
        with mock.patch.object(wf, "_open_units", return_value=units), \
                mock.patch.object(rules_review, "cards", return_value=cards):
            self.assertEqual([u["id"] for u in wf.needs_ai(Path("."))], ["b", "c"])


class Neo4jCheckTests(unittest.TestCase):
    def test_reachability(self) -> None:
        with socket.socket() as server:
            server.bind(("127.0.0.1", 0))
            server.listen(1)
            port = server.getsockname()[1]
            with mock.patch.dict(os.environ, {"NEO4J_URI": f"neo4j://127.0.0.1:{port}"}):
                self.assertTrue(wf.neo4j_reachable()[0])
        with mock.patch.dict(os.environ, {"NEO4J_URI": f"neo4j://127.0.0.1:{port}"}):
            ok, detail = wf.neo4j_reachable()
        self.assertFalse(ok)
        self.assertIn("start Neo4j", detail)
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertFalse(wf.neo4j_reachable()[0])


if __name__ == "__main__":
    unittest.main()
