"""Notifications to one student and the announcements list: the store, the student API (read and mark read only), the
admin API (send to one student; automatic ones for extra calls and plan changes). No network.

The Postgres tests run only when CAMPUSYAMU_TEST_PG_URL points at a throwaway database (see test_chat_memory.py)."""

from __future__ import annotations

import os
import tempfile
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from campusyamu.admin_api import audit, notices
from campusyamu.admin_api.app import create_app as create_admin_app
from campusyamu.admin_api.auth import AdminAuth
from campusyamu.api.app import create_app
from campusyamu.api.auth import SupabaseAuth
from campusyamu.api.site import SiteState
from campusyamu.memory import MemoryStore, PostgresMemoryStore
from tests.test_admin_users import ANNA, BOSS, GHOST, KAMAL, SECRET, TOKEN, URL, FakeSupabase, Store, admin_token
from tests.test_delete_account import SupabaseStandIn, service_on

ROOT = Path(__file__).resolve().parents[1]
WHY = "SECRET-REASON ticket 12"


class TableMissing(Exception):
    sqlstate = "42P01"


def at(**delta) -> str:
    return (datetime.now(timezone.utc) + timedelta(**delta)).isoformat()


def note(user: str, title: str = "Hello", **more) -> dict:
    return {"user_id": user, "kind": "message", "title_en": title, "body_en": "Text", "created_by": "admin-token", **more}


def announcement(text: str, starts: str, ends: str | None) -> dict:
    return {"text_en": text, "level": "info", "starts_at": starts, "ends_at": ends, "created_by": "a"}


class StoreContract:
    """The same checks on SQLite and on Postgres."""

    def test_list_unread_and_mark_read(self) -> None:
        ann, ben = self.user(), self.user()
        first = self.store.add_notification(note(ann, "One", title_si="එක", body_si="පෙළ", detail={"extra": 5}))
        for title in ("Two", "Three"):
            self.store.add_notification(note(ann, title))
        other = self.store.add_notification(note(ben))
        items, unread = self.store.notifications(ann, 2)
        self.assertEqual(([n["title_en"] for n in items], unread), (["Three", "Two"], 3))      # counts past the limit
        oldest = self.store.notifications(ann)[0][-1]
        self.assertEqual((oldest["title_si"], oldest["detail"], oldest["read_at"]), ("එක", {"extra": 5}, None))

        self.assertIsNone(self.store.read_notifications(ann, other["id"]))                     # another student's
        self.assertIsNone(self.store.read_notifications(ann, str(uuid.uuid4())))
        self.assertEqual(self.store.read_notifications(ann, first["id"]), 2)
        read_at = self.store.notifications(ann)[0][-1]["read_at"]
        self.assertIsNotNone(read_at)
        self.assertEqual(self.store.read_notifications(ann, first["id"]), 2)
        self.assertEqual(self.store.read_notifications(ann), 0)
        self.assertEqual(self.store.notifications(ann)[0][-1]["read_at"], read_at)             # keeps the first time
        self.assertEqual(self.store.notifications(ben)[1], 1)
        self.assertEqual(self.store.notifications(self.user()), ([], 0))

    def test_recent_announcements(self) -> None:
        for text, starts, ends in (("open", at(days=-40), None), ("showing", at(days=-2), at(days=1)),
                                   ("ended", at(days=-9), at(days=-3)), ("old", at(days=-90), at(days=-31)),
                                   ("future", at(days=1), None), ("stopped before start", at(days=-1), at(days=-2))):
            self.store.save_announcement(announcement(text, starts, ends))
        rows = self.store.recent_announcements(at(), at(days=-30))
        self.assertEqual([r["text_en"] for r in rows], ["showing", "ended", "open"])
        self.assertEqual({r["text_en"]: r["active"] for r in SiteState(lambda: self.store).recent()},
                         {"showing": True, "ended": False, "open": True})


class SqliteStoreTests(StoreContract, unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = MemoryStore(Path(tmp.name) / "m.db")

    def user(self) -> str:
        return str(uuid.uuid4())


@unittest.skipUnless(os.getenv("CAMPUSYAMU_TEST_PG_URL"), "set CAMPUSYAMU_TEST_PG_URL to a throwaway Postgres")
class PostgresStoreTests(StoreContract, unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        import psycopg

        cls.db = psycopg.connect(os.environ["CAMPUSYAMU_TEST_PG_URL"], autocommit=True)
        cls.db.execute("create schema if not exists auth")
        cls.db.execute("create table if not exists auth.users (id uuid primary key)")
        for migration in sorted((ROOT / "supabase/migrations").glob("*.sql")):
            cls.db.execute(migration.read_text())
        cls.store = PostgresMemoryStore(os.environ["CAMPUSYAMU_TEST_PG_URL"])

    @classmethod
    def tearDownClass(cls) -> None:
        cls.store.close()
        cls.db.close()

    def setUp(self) -> None:
        self.db.execute("delete from announcements")

    def user(self) -> str:
        user = str(uuid.uuid4())
        self.db.execute("insert into auth.users (id) values (%s)", (user,))
        return user

    def test_before_the_migration(self) -> None:
        user = self.user()
        self.db.execute("alter table notifications rename to notifications_away")
        try:
            with self.assertRaises(Exception) as caught:
                self.store.notifications(user)
            self.assertTrue(notices.table_missing(caught.exception))
            svc = service_on(self.store)
            self.assertEqual(svc.notifications(user), {"notifications": [], "unread_count": 0})
            self.assertEqual(svc.read_notifications(user, None), (200, {"unread_count": 0}))
            self.assertIn("run 20261228000000", notices.automatic(self.store, user, "plan", "t", "b", {}, "a"))
            self.assertEqual(self.store.missing_tables(["notifications"]), ["notifications"])
            self.store.delete_user(user)                                            # still deletes the rest
        finally:
            self.db.execute("alter table notifications_away rename to notifications")

    def test_browsers_have_no_way_in(self) -> None:
        secured, policies = self.db.execute(
            "select relrowsecurity, (select count(*) from pg_policies where tablename = 'notifications') "
            "from pg_class where oid = 'public.notifications'::regclass").fetchone()
        self.assertEqual((secured, policies), (True, 0))


class StudentApiTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = MemoryStore(Path(tmp.name) / "m.db")
        self.svc = service_on(self.store)
        self.svc.site = SiteState(lambda: self.store, ttl=0)
        self.client = TestClient(create_app(lambda: self.svc, auth=SupabaseStandIn()), raise_server_exceptions=False)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def call(self, method: str, path: str, user: str | None = "ann", **kwargs):
        headers = {"Authorization": f"Bearer {user}"} if user else {}
        return self.client.request(method, "/v1" + path, headers=headers, **kwargs)

    def test_read_and_mark_read(self) -> None:
        one = self.store.add_notification(note("ann", "One"))
        self.store.add_notification(note("ann", "Two", level="warning"))
        theirs = self.store.add_notification(note("ben", "Private"))
        r = self.call("GET", "/me/notifications").json()
        self.assertEqual((r["unread_count"], [n["title_en"] for n in r["notifications"]]), (2, ["Two", "One"]))
        self.assertFalse({"user_id", "created_by"} & set(r["notifications"][0]))
        self.assertEqual(len(self.call("GET", "/me/notifications?limit=1").json()["notifications"]), 1)
        read = "/me/notifications/read"
        self.assertEqual(self.call("POST", read, json={"id": one["id"]}).json(), {"unread_count": 1})
        self.assertEqual(self.call("POST", read, json={"id": theirs["id"]}).status_code, 404)
        self.assertEqual(self.call("POST", read, json={"all": True}).json(), {"unread_count": 0})
        self.assertEqual(self.call("GET", "/me/notifications", "ben").json()["unread_count"], 1)

    def test_refused(self) -> None:
        read = "/me/notifications/read"
        for body in ({}, {"all": False}, {"id": "x"}, {"id": str(uuid.uuid4()), "all": True}):
            self.assertEqual(self.call("POST", read, json=body).status_code, 422, body)
        self.assertEqual(self.call("GET", "/me/notifications?limit=101").status_code, 422)
        self.assertEqual(self.call("GET", "/me/notifications", None).status_code, 401)
        self.assertEqual(self.call("POST", read, None, json={"all": True}).status_code, 401)
        for path in ("/me/notifications", "/announcements"):                       # students can't create either
            self.assertEqual(self.call("POST", path, json=note("ben")).status_code, 405)

    def test_only_a_missing_table_reads_as_empty(self) -> None:
        for error, status in ((TableMissing(), 200), (RuntimeError("database down"), 500)):
            with mock.patch.object(self.store, "notifications", side_effect=error):
                self.assertEqual(self.call("GET", "/me/notifications").status_code, status)

    def test_announcements_need_no_sign_in(self) -> None:
        self.store.save_announcement(announcement("past", at(days=-3), at(days=-1)))
        self.store.save_announcement(announcement("now", at(days=-1), None))
        r = self.call("GET", "/announcements", None).json()
        self.assertEqual([(a["text_en"], a["active"]) for a in r], [("now", True), ("past", False)])
        self.assertNotIn("created_by", r[0])
        self.assertEqual([a["text_en"] for a in self.call("GET", "/site", None).json()["announcements"]], ["now"])


class AdminApiTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name) / "m.db")
        self.addCleanup(audit.configure, None)
        auth = AdminAuth(supabase=SupabaseAuth(url=URL, jwt_secret=SECRET), token=TOKEN)
        self.client = TestClient(create_admin_app(auth=auth, store=self.store, user_admin=FakeSupabase(self.store)),
                                 client=("10.0.0.5", 1))
        self.boss = admin_token(BOSS)
        self.post("/plans", {"id": "plus", "name": "Plus", "limits": {
            k: {"day": 50, "month": None} for k in ("chat", "ai_recommendations", "research")}})

    def post(self, path: str, body: dict, headers=None):
        return self.client.post(f"/admin/v1{path}", json={"reason": WHY, **body}, headers=headers or self.boss)

    def newest(self, user: str = ANNA) -> dict:
        items, _ = self.store.notifications(user)
        self.assertNotIn("SECRET-REASON", str(items))                              # the reason stays in the audit log
        return items[0]

    def test_send_to_one_student(self) -> None:
        body = {"title_en": " Your ticket ", "body_en": "We fixed it.", "title_ta": "தலைப்பு", "body_ta": "உரை"}
        r = self.post(f"/users/{ANNA}/notifications", body)
        self.assertEqual((r.status_code, r.json()["done"]), (201, True), r.text)
        got = self.newest()
        self.assertEqual((got["kind"], got["title_en"], got["title_si"], got["body_ta"]),
                         ("message", "Your ticket", None, "உரை"))
        self.assertEqual(self.store.notifications(KAMAL), ([], 0))
        entry = audit.recent(action="user.notify")[0]
        self.assertEqual((entry["target_user"], entry["reason"], entry["detail"]["title"]), (ANNA, WHY, "Your ticket"))

    def test_send_refused(self) -> None:
        ok = {"title_en": "Title", "body_en": "Body"}
        path = f"/users/{ANNA}/notifications"
        self.assertEqual(self.post(path, ok, admin_token(KAMAL, "student")).status_code, 403)
        self.assertEqual(self.client.post(f"/admin/v1{path}", json=ok, headers=self.boss).status_code, 422)   # no reason
        self.assertEqual(self.post(f"/users/{GHOST}/notifications", ok).status_code, 404)
        self.assertEqual(self.post(path, {**ok, "title_en": "    "}).status_code, 400)
        self.assertEqual(self.post(path, {**ok, "title_si": "මාතෘකාව"}).status_code, 400)
        with mock.patch.object(self.store, "add_notification", side_effect=TableMissing()):
            r = self.post(path, ok)
        self.assertEqual(r.status_code, 503)
        self.assertIn("20261228000000_notifications.sql", r.json()["errors"][0])
        self.assertEqual((self.store.notifications(ANNA)[1], audit.recent(action="user.notify")), (0, []))

    def test_extra_calls_and_plan_changes_tell_the_student(self) -> None:
        r = self.post(f"/users/{ANNA}/quota-grants", {"action": "chat", "extra": 5, "days": 3}).json()
        self.assertIn("The student gets a notification.", r["notes"])
        got = self.newest()
        self.assertEqual((got["kind"], got["title_en"], got["detail"]["extra"]),
                         ("quota_grant", "You have extra chat questions", 5))
        self.assertIn(notices.local_day(r["grant"]["expires_at"]), got["body_en"])

        sub = self.post(f"/users/{ANNA}/subscriptions", {"plan_id": "plus", "days": 30}).json()["subscription"]
        got = self.newest()
        self.assertEqual((got["title_en"], got["detail"]["change"]), ("You are now on the Plus plan", "given"))
        self.post(f"/users/{ANNA}/subscriptions/{sub['id']}/extend", {"days": 5})
        self.assertEqual(self.newest()["detail"]["change"], "extended")
        for _ in range(2):                                                         # the second cancel changes nothing
            self.post(f"/users/{ANNA}/subscriptions/{sub['id']}/cancel", {})
        self.assertEqual((self.newest()["title_en"], self.store.notifications(ANNA)[1]), ("Your Plus plan has ended", 4))

    def test_cancelling_one_that_ran_out_says_nothing(self) -> None:
        sub = self.store.add_subscription({"user_id": ANNA, "plan_id": "plus", "status": "active", "created_by": "a",
                                           "current_period_end": at(days=-60)})
        self.assertTrue(self.post(f"/users/{ANNA}/subscriptions/{sub['id']}/cancel", {}).json()["done"])
        self.assertEqual(self.store.notifications(ANNA)[1], 0)

    def test_a_failed_notification_never_stops_the_action(self) -> None:
        with mock.patch.object(self.store, "add_notification", side_effect=TableMissing()):
            grant = self.post(f"/users/{ANNA}/quota-grants", {"action": "chat", "extra": 5, "days": 3})
            plan = self.post(f"/users/{ANNA}/subscriptions", {"plan_id": "plus", "days": 30})
        for r in (grant, plan):
            self.assertEqual(r.status_code, 201, r.text)
            self.assertIn("not notified (run 20261228000000", r.json()["notes"][-1])
        self.assertEqual((len(self.store.quota_grants(ANNA)), len(self.store.subscriptions(ANNA))), (1, 1))

    def test_dates_are_sri_lankan(self) -> None:
        self.assertEqual(notices.local_day("2026-12-30T20:00:00+00:00"), "2026-12-31")


if __name__ == "__main__":
    unittest.main()
