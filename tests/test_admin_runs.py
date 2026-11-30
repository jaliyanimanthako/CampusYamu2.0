"""Admin API runs: start / continue / go live, streaming, persistence, and the lock shared with the command line.
A stand-in command replaces `python -m campusyamu.admin_panel` (nothing real runs, nothing is spent)."""

from __future__ import annotations

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from campusyamu.admin_api import audit
from campusyamu.admin_api.app import PREFIX, create_app
from campusyamu.admin_api.auth import AdminAuth
from campusyamu.admin_api.runs import Runs
from campusyamu.admin_panel import __main__ as cli
from campusyamu.admin_panel import lock
from campusyamu.admin_panel import workflow as wf
from campusyamu.api.auth import SupabaseAuth

TOKEN = "admin-token-0123456789-0123456789-abcdef"
STAND_IN = [sys.executable, "-c",
            "import sys, time\nprint('started', *sys.argv[1:], flush=True)\ntime.sleep(float(__import__('os').environ.get('STAND_IN_SLEEP', '0.3')))\n"
            "print('  ✓ done', flush=True)\nsys.exit(int(__import__('os').environ.get('STAND_IN_CODE', '0')))"]


class RunBase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        folder = root / "staging" / "2026_2027"
        folder.mkdir(parents=True)
        (folder / "workflow.json").write_text(json.dumps({"year": "2026/2027", "stage": "review", "waiting": "x", "log": []}))
        self.book = root / "book.pdf"
        self.book.write_bytes(b"%PDF-1.4")
        self.log = root / "audit.log"
        self.patches = [mock.patch.object(wf.paths, "STAGING_DIR", root / "staging"), mock.patch.object(audit, "LOG", self.log)]
        for p in self.patches:
            p.start()
        self.runs = Runs(command_prefix=STAND_IN)
        self.client = TestClient(create_app(auth=AdminAuth(supabase=SupabaseAuth(url=""), token=TOKEN), runs=self.runs),
                                 client=("203.0.113.9", 1))
        self.auth = {"Authorization": f"Bearer {TOKEN}"}

    def tearDown(self) -> None:
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def start(self, **body):
        return self.client.post(f"{PREFIX}/runs", json=body, headers=self.auth)

    def wait(self, run_id: str) -> dict:
        for _ in range(100):
            run = self.client.get(f"{PREFIX}/runs/{run_id}", params={"since": 0}, headers=self.auth).json()
            if run["state"] != "running":
                return run
            time.sleep(0.05)
        self.fail("the run did not finish")


class RunTests(RunBase):
    def test_continue_streams_and_finishes(self) -> None:
        r = self.start(action="continue", year="2026_2027", yes=True)
        self.assertEqual(r.status_code, 202, r.text)
        run = r.json()
        self.assertEqual((run["state"], run["args"]), ("running", ["update", "--year", "2026_2027", "--yes"]))
        self.assertEqual(run["started_by"], "admin-token")
        with self.client.stream("GET", f"{PREFIX}/runs/{run['id']}/events", headers=self.auth) as stream:
            body = "".join(stream.iter_text())
        self.assertIn('"text": "started update --year 2026_2027 --yes"', body)
        self.assertIn("event: done", body)
        self.assertIn('"state": "finished"', body)
        done = self.wait(run["id"])
        self.assertEqual((done["state"], done["code"], done["lines"][-1]), ("finished", 0, "  ✓ done"))
        self.assertEqual(self.client.get(f"{PREFIX}/runs/current", headers=self.auth).json()["id"], run["id"])
        self.assertEqual(audit.recent(log=self.log)[0]["action"], "run.continue")
        # an API restart: the run is read back from data/staging/runs
        again = TestClient(create_app(auth=AdminAuth(supabase=SupabaseAuth(url=""), token=TOKEN), runs=Runs(STAND_IN)),
                           client=("203.0.113.9", 1))
        back = again.get(f"{PREFIX}/runs/current", params={}, headers=self.auth).json()
        self.assertEqual((back["id"], back["state"], back["total_lines"]), (run["id"], "finished", 2))
        resumed = again.get(f"{PREFIX}/runs/{run['id']}/events", params={"since": 1}, headers=self.auth).text
        self.assertNotIn("started update", resumed)
        self.assertIn("✓ done", resumed)

    def test_start_go_live_and_failures(self) -> None:
        run = self.start(action="start", book=str(self.book), no_neo4j=True).json()
        self.assertEqual(run["args"], ["update", "--book", str(self.book), "--no-neo4j"])
        self.wait(run["id"])
        with mock.patch.dict("os.environ", {"STAND_IN_CODE": "2"}):
            failed = self.start(action="go_live", year="2026_2027").json()
        self.assertEqual(failed["args"], ["update", "--year", "2026_2027", "--go-live"])
        self.assertEqual((self.wait(failed["id"])["state"], self.wait(failed["id"])["code"]), ("failed", 2))

    def test_a_run_never_waits_for_a_keyboard(self) -> None:
        runs = Runs(command_prefix=[sys.executable, "-c", "import sys; print('tty' if sys.stdin.isatty() else 'no keyboard')"])
        run = runs.start("update", [], "test")
        for _ in range(100):
            if run.state != "running":
                break
            time.sleep(0.05)
        self.assertEqual(run.lines, ["no keyboard"])

    def test_bad_requests(self) -> None:
        self.assertEqual(self.start(action="start").status_code, 400)
        self.assertEqual(self.start(action="start", book="/nowhere/book.pdf").status_code, 400)
        self.assertEqual(self.start(action="continue").status_code, 400)
        self.assertEqual(self.start(action="continue", year="1999_2000").status_code, 404)
        self.assertEqual(self.start(action="dance", year="2026_2027").status_code, 422)
        self.assertEqual(self.client.get(f"{PREFIX}/runs/nope", headers=self.auth).status_code, 404)
        self.assertEqual(self.client.post(f"{PREFIX}/runs", json={"action": "continue", "year": "2026_2027"}).status_code, 401)
        self.assertEqual(audit.recent(log=self.log), [])

    def test_one_at_a_time(self) -> None:
        with mock.patch.dict("os.environ", {"STAND_IN_SLEEP": "1.5"}):
            first = self.start(action="continue", year="2026_2027").json()
            second = self.start(action="continue", year="2026_2027")
        self.assertEqual(second.status_code, 409)
        self.assertIn("already going", second.json()["errors"][0])
        decision = self.client.post(f"{PREFIX}/review/rules/x", params={"year": "2026_2027"}, json={"decision": "approved"},
                                    headers=self.auth)
        self.assertEqual(decision.status_code, 409)                       # no decisions while the build changes
        self.wait(first["id"])

    def test_a_command_line_job_blocks_the_api(self) -> None:
        with lock.held("update --year 2026_2027"):
            r = self.start(action="continue", year="2026_2027")
            self.assertEqual(r.status_code, 409)
            self.assertIn("update --year 2026_2027", r.json()["errors"][0])


class EditionsAndUsageTests(RunBase):
    """Saved editions, the switch (a run of `rollback`), usage & costs, and the audit list."""

    def setUp(self) -> None:
        super().setUp()
        from campusyamu.admin_panel import publish

        self.archive = Path(self.tmp.name) / "archive"
        saved = self.archive / "2024_2025__20261129-232218"
        saved.mkdir(parents=True)
        (saved / "manifest.json").write_text(json.dumps({"academic_year": "2024/2025", "created": "2026-11-29 23:22:18",
                                                         "reason": "before the 2025/2026 update", "files": ["a", "b"]}))
        self.archive_patch = mock.patch.object(publish, "ARCHIVE_DIR", self.archive)
        self.archive_patch.start()

    def tearDown(self) -> None:
        self.archive_patch.stop()
        super().tearDown()

    def test_editions_and_switch(self) -> None:
        listed = self.client.get(f"{PREFIX}/editions", headers=self.auth).json()
        self.assertEqual([(e["name"], e["academic_year"], e["files"]) for e in listed["editions"]],
                         [("2024_2025__20261129-232218", "2024/2025", 2)])
        name = "2024_2025__20261129-232218"
        run = self.client.post(f"{PREFIX}/editions/{name}/switch", json={"reload_neo4j": False}, headers=self.auth)
        self.assertEqual(run.status_code, 202, run.text)
        self.assertEqual((run.json()["kind"], run.json()["args"]), ("switch", ["rollback", "--backup", str(self.archive / name)]))
        self.wait(run.json()["id"])
        with_reload = self.client.post(f"{PREFIX}/editions/{name}/switch", headers=self.auth).json()   # default: reload
        self.assertEqual(with_reload["args"][-1], "--reload")
        self.wait(with_reload["id"])
        self.assertEqual(self.client.post(f"{PREFIX}/editions/2024_2025__20990101-000000/switch", headers=self.auth).status_code, 404)
        self.assertEqual(self.client.post(f"{PREFIX}/editions/..%2F..%2Fetc/switch", headers=self.auth).status_code, 404)
        actions = self.client.get(f"{PREFIX}/audit", headers=self.auth).json()
        self.assertEqual([a["action"] for a in actions], ["edition.switch", "edition.switch"])
        self.assertEqual(actions[1]["detail"]["reload_neo4j"], False)

    def test_switch_waits_for_a_running_job(self) -> None:
        with lock.held("update --year 2026_2027"):
            r = self.client.post(f"{PREFIX}/editions/2024_2025__20261129-232218/switch", headers=self.auth)
        self.assertEqual(r.status_code, 409)

    def test_usage(self) -> None:
        from campusyamu.admin_panel import usage

        fake = {"days": 7, "totals": {"cost_today": 0.5, "students_today": 2}, "daily": [], "features": [],
                "models": [], "students": [], "health": {"calls": 0, "errors": 0, "warnings": 0, "problems": []}}
        with mock.patch.object(usage, "dashboard", return_value=fake):
            body = self.client.get(f"{PREFIX}/usage", params={"days": 7}, headers=self.auth).json()
        self.assertEqual((body["days"], body["totals"]["students_today"]), (7, 2))
        with mock.patch.object(usage, "dashboard", side_effect=usage.Unavailable("Langfuse is not reachable")):
            off = self.client.get(f"{PREFIX}/usage", headers=self.auth)
        self.assertEqual((off.status_code, off.json()["unavailable"]), (200, "Langfuse is not reachable"))
        self.assertNotIn("totals", off.json())
        self.assertEqual(self.client.get(f"{PREFIX}/usage", params={"days": 0}, headers=self.auth).status_code, 422)
        self.assertEqual(self.client.get(f"{PREFIX}/usage").status_code, 401)


class BookTests(RunBase):
    """Uploading the handbook PDF, listing uploads, and starting an update with an uploaded book's name."""

    def setUp(self) -> None:
        super().setUp()
        import pymupdf

        doc = pymupdf.open()
        doc.new_page().insert_text((72, 72), "UGC Student Handbook")
        self.pdf = doc.tobytes()
        doc.close()
        incoming = Path(self.tmp.name) / "incoming"                     # never the real data/incoming
        self.incoming = mock.patch("campusyamu.admin_api.books.incoming_dir", return_value=incoming)
        self.incoming.start()

    def tearDown(self) -> None:
        self.incoming.stop()
        super().tearDown()

    def upload(self, name: str, body: bytes):
        return self.client.post(f"{PREFIX}/books", params={"name": name}, content=body,
                                headers={**self.auth, "Content-Type": "application/pdf"})

    def test_upload_list_and_start(self) -> None:
        r = self.upload("Student Handbook 2026.pdf", self.pdf)
        self.assertEqual(r.status_code, 201, r.text)
        book = r.json()
        self.assertEqual((book["name"], book["size"]), ("Student_Handbook_2026.pdf", len(self.pdf)))
        self.assertIn("year", book)                                       # null here: not a real handbook
        again = self.upload("Student Handbook 2026.pdf", self.pdf).json()
        self.assertEqual(again["name"], "Student_Handbook_2026-2.pdf")     # never overwrites
        listed = self.client.get(f"{PREFIX}/books", headers=self.auth).json()
        self.assertEqual(sorted(b["name"] for b in listed), ["Student_Handbook_2026-2.pdf", "Student_Handbook_2026.pdf"])
        run = self.start(action="start", book="Student_Handbook_2026.pdf").json()
        self.assertEqual(run["args"][:2], ["update", "--book"])
        self.assertTrue(run["args"][2].endswith("data/incoming/Student_Handbook_2026.pdf") or
                        run["args"][2].endswith("incoming/Student_Handbook_2026.pdf"))
        self.wait(run["id"])
        self.assertEqual(self.start(action="start", book="not_uploaded.pdf").status_code, 400)
        self.assertEqual([e["action"] for e in audit.recent(log=self.log)][-2:], ["book.upload", "book.upload"])

    def test_refuses_what_is_not_a_pdf(self) -> None:
        self.assertEqual(self.upload("book.pdf", b"").status_code, 400)
        fake = self.upload("book.pdf", b"<html>not a pdf</html>")
        self.assertEqual((fake.status_code, fake.json()["errors"]), (400, ["this is not a PDF file"]))
        with mock.patch("campusyamu.admin_api.books.max_bytes", return_value=10):
            self.assertEqual(self.upload("big.pdf", self.pdf).status_code, 413)
        self.assertEqual(self.client.get(f"{PREFIX}/books", headers=self.auth).json(), [])
        self.assertEqual(self.client.post(f"{PREFIX}/books", params={"name": "x.pdf"}, content=self.pdf).status_code, 401)

    def test_names_stay_inside_the_folder(self) -> None:
        from campusyamu.admin_api import books

        self.assertEqual(books.safe_name("../../etc/passwd"), "passwd.pdf")
        self.assertEqual(books.safe_name("my book (final).PDF"), "my_book_final.pdf")
        self.assertEqual(books.safe_name(""), "handbook.pdf")
        r = self.upload("../../evil.pdf", self.pdf).json()
        self.assertEqual(r["name"], "evil.pdf")
        self.assertTrue((books.incoming_dir() / "evil.pdf").is_file())


class LockTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.patch = mock.patch.object(wf.paths, "STAGING_DIR", Path(self.tmp.name))
        self.patch.start()

    def tearDown(self) -> None:
        self.patch.stop()
        self.tmp.cleanup()

    def test_one_holder(self) -> None:
        self.assertIsNone(lock.holder())
        with lock.held("update --year 2026_2027"):
            self.assertEqual(lock.holder()["job"], "update --year 2026_2027")
            with self.assertRaises(lock.Busy):
                with lock.held("rollback"):
                    pass
        self.assertIsNone(lock.holder())                                    # let go afterwards
        with lock.held("rollback"):
            pass

    def test_the_command_line_waits_for_a_running_job(self) -> None:
        with lock.held("admin API run"), mock.patch.object(cli, "_update") as update, mock.patch("sys.stderr"):
            self.assertEqual(cli.main(["update", "--year", "2026_2027"]), 3)
        update.assert_not_called()


if __name__ == "__main__":
    unittest.main()
