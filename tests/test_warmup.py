"""Start-up warm-up, shared streaming model and connection keep-alives. Nothing real is opened or called."""

from __future__ import annotations

import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from fastapi.testclient import TestClient

from campusyamu.api.app import create_app
from campusyamu.api.service import AdvisorService
from campusyamu.core import chat_stream, llm, settings, tracing


def fake_service(*, ping=lambda: None, retriever=lambda: object(), llm_available=True, seconds=2.0):
    return SimpleNamespace(
        WARMUP_SECONDS=seconds, warm={}, options={"llm_available": llm_available},
        memory=SimpleNamespace(store=SimpleNamespace(ping=ping)),
        chat=SimpleNamespace(retriever=retriever, _search_error="neo4j down"))


class SharedModelTests(unittest.TestCase):
    def setUp(self) -> None:
        chat_stream.forget_models()
        self.addCleanup(chat_stream.forget_models)
        self.built = []
        env = mock.patch.dict("os.environ", {"GEMINI_API_KEY": "k"})
        env.start()
        self.addCleanup(env.stop)
        build = mock.patch.object(chat_stream, "chat_model",
                                  lambda *a, **k: self.built.append((a, k)) or object())
        build.start()
        self.addCleanup(build.stop)

    def test_one_model_is_reused(self) -> None:
        with mock.patch.object(llm, "provider", lambda: "gemini"):
            first = chat_stream.shared_model("chat")
            self.assertIs(chat_stream.shared_model("chat"), first)
        self.assertEqual(len(self.built), 1)

    def test_a_changed_setting_builds_another(self) -> None:
        real = settings.get
        with mock.patch.object(llm, "provider", lambda: "gemini"):
            first = chat_stream.shared_model("chat")
            with llm.thinking("minimal"):
                other = chat_stream.shared_model("chat")
            self.assertIsNot(other, first)
            self.assertIsNot(chat_stream.shared_model("chat", max_tokens=300), first)
            with mock.patch.object(settings, "get", lambda k, d=None: "gemini-other" if k == "models.gemini.chat"
                                   else real(k, d)):
                self.assertIsNot(chat_stream.shared_model("chat"), first)
            self.assertIs(chat_stream.shared_model("chat"), first)


class WarmUpTests(unittest.TestCase):
    def run_warm(self, service, warmed=None):
        warmed = [] if warmed is None else warmed
        with mock.patch.object(chat_stream, "shared_model", lambda *a, **k: None), \
                mock.patch.object(llm, "warm_connection", warmed.append), \
                mock.patch.object(tracing, "client", lambda: None):
            return AdvisorService.warm_up(service)

    def test_every_part_is_opened_and_timed(self) -> None:
        service = fake_service()
        result = self.run_warm(service)
        self.assertEqual(set(result), {"database", "search", "stream_model", "provider", "tracing"})
        self.assertTrue(all(isinstance(v, float) for v in result.values()), result)
        self.assertEqual(service.warm, result)

    def test_a_failing_part_does_not_stop_the_others(self) -> None:
        def down():
            raise RuntimeError("db down")

        result = self.run_warm(fake_service(ping=down, retriever=lambda: None))
        self.assertIsNone(result["database"])
        self.assertIsNone(result["search"])                   # no retriever: reported, not raised
        self.assertIsNotNone(result["stream_model"])
        self.assertIsNotNone(result["tracing"])

    def test_no_key_means_no_model_is_built(self) -> None:
        built, warmed = [], []
        with mock.patch.object(chat_stream, "shared_model", lambda *a, **k: built.append(1)), \
                mock.patch.object(llm, "warm_connection", warmed.append), \
                mock.patch.object(tracing, "client", lambda: None):
            AdvisorService.warm_up(fake_service(llm_available=False))
        self.assertEqual((built, warmed), ([], []))

    def test_the_stream_model_is_the_one_the_chat_uses(self) -> None:
        levels = []
        real = settings.get
        with mock.patch.object(settings, "get", lambda k, d=None: "minimal" if k == "chat.thinking" else real(k, d)), \
                mock.patch.object(chat_stream, "shared_model", lambda *a, **k: levels.append(llm._THINKING.get())), \
                mock.patch.object(llm, "warm_connection", lambda name: None), \
                mock.patch.object(tracing, "client", lambda: None):
            AdvisorService.warm_up(fake_service())
        self.assertEqual(levels, ["minimal"])                 # chat.thinking, as in CourseChat._stream

    def test_the_search_queries_run_once(self) -> None:
        runs = []
        retriever = SimpleNamespace(store=SimpleNamespace(warm_up=lambda: runs.append(1)))
        result = self.run_warm(fake_service(retriever=lambda: retriever))
        self.assertEqual(runs, [1])
        self.assertIsNotNone(result["search"])

    def test_the_provider_connections_are_opened(self) -> None:
        warmed = []
        with mock.patch.object(llm, "provider", lambda: "gemini"), \
                mock.patch.object(llm, "embedding_provider", lambda: "openai"), \
                mock.patch.object(llm, "available", lambda name=None: True):
            self.run_warm(fake_service(), warmed)
        self.assertEqual(warmed, ["gemini", "openai"])
        warmed.clear()
        with mock.patch.object(llm, "provider", lambda: "gemini"), \
                mock.patch.object(llm, "embedding_provider", lambda: "gemini"):
            self.run_warm(fake_service(), warmed)
        self.assertEqual(warmed, ["gemini"])                  # one host, one request

    def test_a_slow_part_is_not_waited_for_forever(self) -> None:
        release = threading.Event()
        self.addCleanup(release.set)
        start = time.perf_counter()
        result = self.run_warm(fake_service(retriever=lambda: release.wait(5) or object(), seconds=0.3))
        self.assertLess(time.perf_counter() - start, 2.0)
        self.assertIsNone(result["search"])
        self.assertIsNotNone(result["database"])

    def test_the_api_warms_up_before_taking_requests_and_reports_it(self) -> None:
        events = []
        web = SimpleNamespace(options={"llm_available": True}, warm={}, close=lambda: None)

        def warm():
            events.append("warm")
            web.warm = {"database": 0.2, "search": None}

        web.warm_up = warm
        with TestClient(create_app(lambda: web)) as client:
            self.assertEqual(events, ["warm"])
            body = client.get("/v1/health").json()
        self.assertEqual(body["warm"], {"database": 0.2, "search": None})

    def test_a_warm_up_that_crashes_does_not_stop_the_api(self) -> None:
        def boom():
            raise RuntimeError("x")

        web = SimpleNamespace(options={"llm_available": True}, close=lambda: None, warm_up=boom)
        with mock.patch("traceback.print_exc"), TestClient(create_app(lambda: web)) as client:
            body = client.get("/v1/health").json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["warm"], {})


class KeepAliveTests(unittest.TestCase):
    def test_the_postgres_pool_has_keepalives_and_a_lifetime(self) -> None:
        from campusyamu.memory.store import PostgresMemoryStore

        seen = {}

        class Pool:
            def __init__(self, url, **kw):
                seen.update(kw)

        with mock.patch("psycopg_pool.ConnectionPool", Pool):
            PostgresMemoryStore("postgresql://u:p@h/db")
        self.assertEqual(seen["max_lifetime"], 1800.0)
        self.assertEqual(seen["kwargs"]["keepalives"], 1)
        self.assertEqual(seen["kwargs"]["keepalives_idle"], 30)
        self.assertFalse(seen["kwargs"]["prepare_threshold"] is not None)    # unchanged: no prepared statements
        self.assertTrue(seen["kwargs"]["autocommit"])

    def test_the_neo4j_driver_has_keepalives_and_a_liveness_check(self) -> None:
        from campusyamu.handbook_search.store import connect

        seen = {}
        with mock.patch("neo4j.GraphDatabase.driver", lambda uri, **kw: seen.update(kw)):
            connect("neo4j://x:7687", "u", "p")
        self.assertTrue(seen["keep_alive"])
        self.assertEqual(seen["liveness_check_timeout"], 60)
        self.assertEqual(seen["max_connection_lifetime"], 1800)

    def test_ping_on_the_sqlite_store(self) -> None:
        import tempfile
        from pathlib import Path

        from campusyamu.memory.store import MemoryStore

        with tempfile.TemporaryDirectory() as tmp:
            store = MemoryStore(Path(tmp) / "m.db")
            store.ping()
            store.close()


class PostJsonTests(unittest.TestCase):
    """llm.post_json on one shared HTTP client: same retries and errors as before, connections reused."""

    def serve(self, replies):
        """A local server answering with `replies` in turn: (status, body, headers) or "hang"."""
        import http.server
        import json as _json

        seen = {"connections": set(), "requests": 0, "gets": []}

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self):
                seen["connections"].add(self.client_address[1])
                seen["gets"].append((self.path, self.headers.get("x-goog-api-key")))
                seen["requests"] += 1
                status, body, _ = replies[min(seen["requests"] - 1, len(replies) - 1)]
                data = _json.dumps(body).encode() if not isinstance(body, bytes) else body
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                seen["connections"].add(self.client_address[1])
                seen["requests"] += 1
                reply = replies[min(seen["requests"] - 1, len(replies) - 1)]
                if reply == "hang":
                    time.sleep(2)
                    reply = (200, {"late": True}, {})
                status, body, extra = reply
                data = _json.dumps(body).encode() if not isinstance(body, bytes) else body
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                for k, v in extra.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        import socketserver

        server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
        server.daemon_threads = True
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)
        return f"http://127.0.0.1:{server.server_address[1]}/x", seen

    def post(self, url, **kw):
        return llm.post_json(url, {"a": 1}, {"Authorization": "Bearer k"}, kw.pop("timeout", 5), "ua", "Test", **kw)

    def test_connections_are_reused(self) -> None:
        url, seen = self.serve([(200, {"ok": 1}, {})])
        for _ in range(4):
            self.assertEqual(self.post(url), {"ok": 1})
        self.assertEqual(seen["requests"], 4)
        self.assertEqual(len(seen["connections"]), 1)

    def test_overload_is_retried_then_answers(self) -> None:
        url, seen = self.serve([(503, {"e": 1}, {"Retry-After": "0"}), (429, {"e": 1}, {"Retry-After": "0"}),
                                (200, {"ok": 1}, {})])
        self.assertEqual(self.post(url), {"ok": 1})
        self.assertEqual(seen["requests"], 3)

    def test_an_error_reply_raises_with_its_status_and_body(self) -> None:
        url, seen = self.serve([(400, b'{"error": "bad schema"}', {})])
        with self.assertRaises(RuntimeError) as ctx:
            self.post(url)
        self.assertIn("Test HTTP 400", str(ctx.exception))
        self.assertIn("bad schema", str(ctx.exception))
        self.assertEqual(seen["requests"], 1)                     # not retried

    def test_retries_stop_after_the_attempts(self) -> None:
        url, seen = self.serve([(500, {"e": 1}, {"Retry-After": "0"})])
        with self.assertRaises(RuntimeError) as ctx:
            self.post(url, attempts=3)
        self.assertIn("HTTP 500", str(ctx.exception))
        self.assertEqual(seen["requests"], 3)

    def test_a_timeout_is_tried_twice_then_reported(self) -> None:
        url, seen = self.serve(["hang"])
        with self.assertRaises(RuntimeError) as ctx:
            self.post(url, timeout=0.3)
        self.assertIn("Test timed out: no answer within 0.3 s (2 tries)", str(ctx.exception))

    def test_an_unreachable_server_is_reported(self) -> None:
        with self.assertRaises(RuntimeError) as ctx:
            self.post("http://127.0.0.1:1/x")
        self.assertIn("Test request failed", str(ctx.exception))

    def test_warm_connection_is_a_free_get_that_stays_open(self) -> None:
        url, seen = self.serve([(200, {"models": []}, {}), (200, {"ok": 1}, {})])
        with mock.patch.dict(llm.MODEL_LIST_URLS, {"gemini": url}), \
                mock.patch.dict("os.environ", {"GEMINI_API_KEY": "k"}):
            llm.warm_connection("gemini")
            self.assertEqual(seen["gets"], [("/x", "k")])          # the key in the header, never in the URL
            self.post(url)
        self.assertEqual(len(seen["connections"]), 1)               # the real call reused the warm connection

    def test_warm_connection_reports_a_refused_key(self) -> None:
        url, seen = self.serve([(400, b'{"error": "API key not valid"}', {})])
        with mock.patch.dict(llm.MODEL_LIST_URLS, {"gemini": url}), \
                mock.patch.dict("os.environ", {"GEMINI_API_KEY": "bad"}), \
                self.assertRaises(RuntimeError) as ctx:
            llm.warm_connection("gemini")
        self.assertIn("Gemini HTTP 400", str(ctx.exception))


class StoreWarmUpTests(unittest.TestCase):
    def test_each_search_query_runs_with_a_stored_vector(self) -> None:
        from campusyamu.handbook_search.store import HandbookStore

        queries = []

        class Driver:
            def execute_query(self, cypher, params, **kw):
                queries.append((cypher, params, kw.get("routing_")))
                if "RETURN c.embedding_gemini AS v" in cypher:
                    rows = [{"v": [0.1, 0.2]}]
                elif "fulltext" in cypher or "VECTOR" in cypher:
                    rows = [{"id": "c1", "score": 1.0}]
                else:
                    rows = [{"chunk": {"id": "c1"}, "passage": {"id": "p1"}}]
                return rows, None, None

        store = HandbookStore(Driver(), provider="gemini", read_only=True)
        self.assertEqual(store.warm_up(), 1)
        cyphers = " | ".join(q[0] for q in queries)
        self.assertIn("fulltext.queryNodes", cyphers)
        self.assertIn("VECTOR INDEX handbook_chunk_embedding_gemini", cyphers)
        self.assertIn("CHUNK_OF", cyphers)
        vector = next(q[1] for q in queries if "VECTOR INDEX" in q[0])
        self.assertEqual(vector["vector"], [0.1, 0.2])            # a stored vector: no embedding call
        self.assertTrue(all(q[2] is not None for q in queries))    # read transactions only


if __name__ == "__main__":
    unittest.main()
