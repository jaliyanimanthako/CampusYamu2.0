"""GET /v1/site/live: the open line that tells browsers about a new announcement at once. Temporary SQLite; the last
test starts a real server process on this machine (no network, no AI)."""

from __future__ import annotations

import asyncio
import http.client
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from campusyamu.api.app import create_app
from campusyamu.api.live import LiveSite
from campusyamu.api.site import SiteState
from campusyamu.memory import MemoryStore
from tests.test_delete_account import SupabaseStandIn, service_on

ROOT = Path(__file__).resolve().parents[1]


def announcement(text: str) -> dict:
    return {"text_en": text, "level": "info", "created_by": "a",
            "starts_at": (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()}


class LineTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.status: object = {"announcements": []}
        self.reads = 0

        async def read():
            self.reads += 1
            if isinstance(self.status, Exception):
                raise self.status
            return self.status

        self.live = LiveSite(read, check=0.02, ping=0.15, max_lines=3)

    async def asyncTearDown(self) -> None:
        await self.live.stop()

    async def next_site(self, line) -> dict:
        while True:
            text = await asyncio.wait_for(anext(line), 2)
            if text.startswith("event: site"):
                return json.loads(text.split("data: ", 1)[1])

    async def test_everyone_gets_the_status_now_and_every_change(self) -> None:
        lines = [self.live.events() for _ in range(3)]
        for line in lines:
            self.assertRegex(await anext(line), r"^retry: \d+\n\n$")
            self.assertEqual(await self.next_site(line), {"announcements": []})
        self.assertTrue(self.live.full())
        self.status = {"announcements": ["නව"]}
        self.assertEqual([await self.next_site(line) for line in lines], [self.status] * 3)
        before = self.reads
        await asyncio.sleep(0.2)
        self.assertLessEqual(self.reads - before, 12)                       # one check for all, not one each
        self.assertEqual(await asyncio.wait_for(anext(lines[0]), 2), ": ping\n\n")   # nothing new: only pings

        await lines[0].aclose()
        self.assertEqual((self.live.lines, self.live.full()), (2, False))
        for line in lines[1:]:
            await line.aclose()
        await asyncio.sleep(0.1)
        before = self.reads
        await asyncio.sleep(0.1)
        self.assertEqual(self.reads, before)                                # nobody listens: no database reads
        again = self.live.events()
        await anext(again)
        self.assertEqual(await self.next_site(again), self.status)
        await again.aclose()

    async def test_a_failed_read_keeps_the_last_status(self) -> None:
        line = self.live.events()
        await anext(line)
        await self.next_site(line)
        for bad in (None, RuntimeError("database down")):
            self.status = bad
            with self.assertLogs("campusyamu.api.live", "WARNING") if bad else self.assertNoLogs("campusyamu.api.live"):
                self.assertEqual(await asyncio.wait_for(anext(line), 2), ": ping\n\n")
        self.status = {"announcements": ["back"]}
        self.assertEqual(await self.next_site(line), self.status)
        await line.aclose()

    async def test_closing_ends_the_lines(self) -> None:
        line = self.live.events()
        await anext(line)
        await self.next_site(line)
        self.live.close_from_signal()
        with self.assertRaises(StopAsyncIteration):
            await asyncio.wait_for(anext(line), 0.1)
        self.assertTrue(self.live.full())


class SiteRefreshTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = MemoryStore(Path(tmp.name) / "m.db")

    def test_refresh_reads_now_and_fills_the_cache(self) -> None:
        site = SiteState(lambda: self.store)
        self.assertEqual((site.public()["announcements"], site.recent()), ([], []))
        self.store.save_announcement(announcement("New"))
        self.assertEqual(site.public()["announcements"], [])                        # cached for 30 s
        self.assertEqual(site.refresh()["announcements"][0]["text_en"], "New")
        self.assertEqual((site.public()["announcements"][0]["text_en"], site.recent()[0]["text_en"]), ("New", "New"))

    def test_an_unreadable_database_keeps_what_was_showing(self) -> None:
        self.store.set_flag("maintenance", {"on": True, "message": "Back soon"}, "a")
        stores = [self.store]
        site = SiteState(lambda: stores[0])
        site.refresh()
        stores[0] = object()
        self.assertIsNone(site.refresh())
        self.assertEqual(site.maintenance(), "Back soon")

    def test_refused_when_full(self) -> None:
        client = TestClient(create_app(lambda: service_on(self.store), auth=SupabaseStandIn()))
        with client:
            client.app.state.live_site.max_lines = 0
            r = client.get("/v1/site/live")
        self.assertEqual((r.status_code, list(r.json())), (503, ["errors"]))


SERVER = """
import sys
from pathlib import Path
from campusyamu.api.__main__ import serve
from campusyamu.api.app import create_app
from campusyamu.api.site import SiteState
from campusyamu.memory import MemoryStore
from tests.test_delete_account import SupabaseStandIn, service_on
store = MemoryStore(Path(sys.argv[2]))
svc = service_on(store)
svc.site = SiteState(lambda: store)
svc.flush = lambda: print("FLUSHED", flush=True)
serve(create_app(lambda: svc, auth=SupabaseStandIn()), "127.0.0.1", int(sys.argv[1]))
"""


class RealServerTests(unittest.TestCase):
    def test_publish_arrives_and_a_stop_is_clean_with_a_line_open(self) -> None:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        db = Path(tmp.name) / "m.db"
        store = MemoryStore(db)
        env = {**os.environ, "PYTHONPATH": f"{ROOT / 'src'}{os.pathsep}{ROOT}", "CAMPUSYAMU_ENV": ""}
        proc = subprocess.Popen([sys.executable, "-c", SERVER, str(port), str(db)], cwd=ROOT, env=env, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.addCleanup(proc.stdout.close)
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        for _ in range(150):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            try:
                conn.request("GET", "/v1/site/live")
                break
            except ConnectionRefusedError:
                time.sleep(0.1)
        line = conn.getresponse()
        self.addCleanup(conn.close)
        self.addCleanup(line.close)
        self.assertEqual((line.status, line.getheader("content-type").split(";")[0]), (200, "text/event-stream"))

        def next_site() -> dict:
            while True:
                text = line.readline().decode()
                self.assertTrue(text, "the line closed")
                if text.startswith("data: "):
                    return json.loads(text[6:])

        self.assertEqual(next_site()["announcements"], [])
        store.save_announcement(announcement("Published"))
        start = time.monotonic()
        self.assertEqual(next_site()["announcements"][0]["text_en"], "Published")
        self.assertLess(time.monotonic() - start, 5)

        proc.send_signal(signal.SIGTERM)
        out, _ = proc.communicate(timeout=6)                       # Docker kills after 10 seconds
        self.assertIn("FLUSHED", out)                              # searches still being saved are finished
        self.assertNotIn("Traceback", out)


if __name__ == "__main__":
    unittest.main()
