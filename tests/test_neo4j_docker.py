"""The Docker Neo4j setup: the read-only search store and the compose wiring. No Neo4j is needed."""

from __future__ import annotations

import unittest
from pathlib import Path

import yaml

from campusyamu.handbook_search.store import HandbookStore

ROOT = Path(__file__).resolve().parents[1]


class FakeDriver:
    def __init__(self) -> None:
        self.calls = []

    def execute_query(self, cypher, params, **kwargs):
        self.calls.append(kwargs)
        return [], None, None


class ReadOnlyStoreTests(unittest.TestCase):
    def test_read_only_queries_run_in_read_transactions(self) -> None:
        from neo4j import RoutingControl

        driver = FakeDriver()
        HandbookStore(driver, provider="gemini", read_only=True)._run("MATCH (n) RETURN n")
        self.assertEqual(driver.calls[0].get("routing_"), RoutingControl.READ)

    def test_the_default_store_can_still_write(self) -> None:
        driver = FakeDriver()
        HandbookStore(driver, provider="gemini")._run("CREATE (n)")
        self.assertNotIn("routing_", driver.calls[0])

    def test_a_read_only_store_refuses_to_load(self) -> None:
        with self.assertRaises(RuntimeError):
            HandbookStore(FakeDriver(), provider="gemini", read_only=True).load({}, {}, {})


class ComposeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text())

    def test_neo4j_service_is_pinned_limited_and_local_only(self) -> None:
        neo4j = self.compose["services"]["neo4j"]
        self.assertRegex(neo4j["image"], r"^neo4j:\d+\.\d+-community$")          # pinned, never "latest"
        self.assertIn("mem_limit", neo4j)
        self.assertTrue(all(str(p).startswith("127.0.0.1:") for p in neo4j["ports"]))
        self.assertIn("neo4j_data", self.compose["volumes"])

    def test_the_app_containers_use_it_by_default(self) -> None:
        text = (ROOT / "docker-compose.yml").read_text()
        self.assertIn("${NEO4J_URI_DOCKER:-bolt://neo4j:7687}", text)
        self.assertNotIn("${NEO4J_URI_DOCKER:-bolt://host.docker.internal", text)
        for name in ("api", "admin-api", "seed"):
            self.assertIn("neo4j", self.compose["services"][name]["depends_on"], name)


if __name__ == "__main__":
    unittest.main()
