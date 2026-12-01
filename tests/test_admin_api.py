"""Admin API (campusyamu.admin_api): its own app, same conventions as the student API, thin over admin_panel."""

from __future__ import annotations

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import quote

import jwt
from fastapi.testclient import TestClient

from campusyamu.admin_api import __main__ as runner
from campusyamu.admin_api import audit
from campusyamu.admin_api.app import PREFIX, create_app
from campusyamu.admin_api.auth import Admin, AdminAuth, is_admin
from campusyamu.admin_panel import workflow as wf
from campusyamu.api.auth import SupabaseAuth

URL = "https://example.supabase.co"
SECRET = "test-jwt-secret-0123456789-0123456789-0123"
TOKEN = "admin-token-0123456789-0123456789-abcdef"
HERE = ("127.0.0.1", 50000)                       # a request from this machine
ELSEWHERE = ("203.0.113.9", 50000)


def local_only() -> AdminAuth:
    return AdminAuth(supabase=SupabaseAuth(url=""), token="")


def supabase_token(role: str | None = "admin", **extra) -> str:
    claims = {"sub": "user-1", "aud": "authenticated", "iss": f"{URL}/auth/v1", "role": "authenticated",
              "exp": int(time.time()) + 600, "email": "admin@example.com",
              "app_metadata": {"role": role} if role else {}, **extra}
    return jwt.encode(claims, SECRET, algorithm="HS256")


class AdminApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.staging = mock.patch.object(wf.paths, "STAGING_DIR", Path(self.tmp.name))
        self.staging.start()
        self.client = TestClient(create_app(auth=local_only()), client=HERE)

    def tearDown(self) -> None:
        self.staging.stop()
        self.tmp.cleanup()

    def test_health(self) -> None:
        body = self.client.get(f"{PREFIX}/health").json()
        self.assertTrue(body["ok"])
        self.assertEqual(body["sign_in"], "local-only")
        self.assertRegex(body["live_year"], r"^\d{4}/\d{4}$")

    def test_status_without_an_update(self) -> None:
        body = self.client.get(f"{PREFIX}/status").json()
        self.assertIsNone(body["year"])
        self.assertEqual(body["years"], [])
        self.assertEqual(body["stages"], list(wf.STAGES))

    def test_status_of_an_update(self) -> None:
        folder = Path(self.tmp.name) / "2026_2027"
        folder.mkdir()
        (folder / "workflow.json").write_text(json.dumps({
            "year": "2026/2027", "stage": "review", "waiting": "your review: 2 rules to approve", "spent_usd": 0.5,
            "log": [{"at": "2026-12-01 10:00:00", "stage": "rules", "message": "done"}]}))
        body = self.client.get(f"{PREFIX}/status", params={"year": "2026_2027"}).json()
        self.assertEqual((body["year"], body["stage"], body["spent_usd"]), ("2026/2027", "review", 0.5))
        self.assertTrue(body["review_open"])
        self.assertEqual(body["years"][0]["key"], "2026_2027")
        self.assertEqual(self.client.get(f"{PREFIX}/status").json()["key"], "2026_2027")      # newest by default

    def test_errors_look_like_the_student_api(self) -> None:
        bad = self.client.get(f"{PREFIX}/status", params={"year": "../etc"})
        self.assertEqual(bad.status_code, 422)
        self.assertIn("errors", bad.json())
        missing = self.client.get(f"{PREFIX}/nothing")
        self.assertEqual((missing.status_code, missing.json()), (404, {"errors": ["Not Found"]}))

    def test_spec_lives_under_the_admin_prefix(self) -> None:
        spec = self.client.get(f"{PREFIX}/openapi.json").json()
        self.assertEqual(spec["info"]["title"], "CampusYamu admin API")
        self.assertIn(f"{PREFIX}/status", spec["paths"])
        self.assertTrue(all(path.startswith(PREFIX) for path in spec["paths"]))

    def test_no_browser_origins_by_default(self) -> None:
        with mock.patch.dict("os.environ", {}, clear=False):
            r = self.client.get(f"{PREFIX}/health", headers={"Origin": "https://evil.example"})
        self.assertNotIn("access-control-allow-origin", r.headers)


class SignInTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.staging = mock.patch.object(wf.paths, "STAGING_DIR", Path(self.tmp.name))
        self.staging.start()

    def tearDown(self) -> None:
        self.staging.stop()
        self.tmp.cleanup()

    def client(self, auth: AdminAuth, where=HERE) -> TestClient:
        return TestClient(create_app(auth=auth), client=where)

    def test_local_only_answers_this_machine_only(self) -> None:
        self.assertEqual(self.client(local_only()).get(f"{PREFIX}/me").json(), {"id": "local", "via": "local", "email": None})
        far = self.client(local_only(), ELSEWHERE).get(f"{PREFIX}/status")
        self.assertEqual(far.status_code, 403)
        self.assertIn("only on its own machine", far.json()["errors"][0])
        self.assertEqual(self.client(local_only(), ELSEWHERE).get(f"{PREFIX}/health").status_code, 200)   # no sign-in

    def test_admin_token(self) -> None:
        client = self.client(AdminAuth(supabase=SupabaseAuth(url=""), token=TOKEN), ELSEWHERE)
        none = client.get(f"{PREFIX}/status")
        self.assertEqual((none.status_code, none.headers.get("www-authenticate")), (401, "Bearer"))
        self.assertEqual(client.get(f"{PREFIX}/status", headers={"Authorization": "Bearer wrong"}).status_code, 401)
        me = client.get(f"{PREFIX}/me", headers={"Authorization": f"Bearer {TOKEN}"})
        self.assertEqual(me.json(), {"id": "admin-token", "via": "token", "email": None})
        self.assertEqual(client.get(f"{PREFIX}/health").json()["sign_in"], "token")

    def test_a_short_token_never_works(self) -> None:
        auth = AdminAuth(supabase=SupabaseAuth(url=""), token="short")
        self.assertTrue(auth.problems())
        r = self.client(auth).get(f"{PREFIX}/me", headers={"Authorization": "Bearer short"})
        self.assertEqual(r.status_code, 401)

    def test_supabase_admins_only(self) -> None:
        client = self.client(AdminAuth(supabase=SupabaseAuth(url=URL, jwt_secret=SECRET), token=""), ELSEWHERE)
        bearer = lambda t: {"Authorization": f"Bearer {t}"}
        me = client.get(f"{PREFIX}/me", headers=bearer(supabase_token("admin")))
        self.assertEqual(me.json(), {"id": "user-1", "via": "supabase", "email": "admin@example.com"})
        student = client.get(f"{PREFIX}/status", headers=bearer(supabase_token(None)))
        self.assertEqual(student.status_code, 403)
        self.assertIn("not an admin", student.json()["errors"][0])
        self_made = client.get(f"{PREFIX}/me", headers=bearer(supabase_token(None, user_metadata={"role": "admin"})))
        self.assertEqual(self_made.status_code, 403)                     # users can edit user_metadata: never trusted
        expired = client.get(f"{PREFIX}/me", headers=bearer(supabase_token("admin", exp=int(time.time()) - 3600)))
        self.assertEqual(expired.status_code, 401)
        forged = jwt.encode({"sub": "x", "aud": "authenticated", "iss": f"{URL}/auth/v1", "role": "authenticated",
                             "exp": int(time.time()) + 600, "app_metadata": {"role": "admin"}},
                            "not-the-secret-0123456789-0123456789-0123", algorithm="HS256")
        self.assertEqual(client.get(f"{PREFIX}/me", headers=bearer(forged)).status_code, 401)

    def test_both_ways_together(self) -> None:
        auth = AdminAuth(supabase=SupabaseAuth(url=URL, jwt_secret=SECRET), token=TOKEN)
        client = self.client(auth, ELSEWHERE)
        self.assertEqual(client.get(f"{PREFIX}/health").json()["sign_in"], "supabase+token")
        for t in (TOKEN, supabase_token("admin")):
            self.assertEqual(client.get(f"{PREFIX}/me", headers={"Authorization": f"Bearer {t}"}).status_code, 200)

    def test_sign_in_page_config(self) -> None:
        """Public, no sign-in needed; Supabase details only when a page can really sign in; never ADMIN_TOKEN."""

        both = AdminAuth(supabase=SupabaseAuth(url=URL, jwt_secret=SECRET), token=TOKEN, publishable_key="sb_publishable_x")
        r = self.client(both, ELSEWHERE).get(f"{PREFIX}/auth/config")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {"sign_in": "supabase+token", "methods": ["password"],
                                    "supabase_url": URL, "supabase_key": "sb_publishable_x"})
        self.assertNotIn(TOKEN, r.text)
        no_key = AdminAuth(supabase=SupabaseAuth(url=URL, jwt_secret=SECRET), token=TOKEN, publishable_key="")
        self.assertEqual(self.client(no_key).get(f"{PREFIX}/auth/config").json(),
                         {"sign_in": "supabase+token", "methods": [], "supabase_url": None, "supabase_key": None})
        token_only = AdminAuth(supabase=SupabaseAuth(url=""), token=TOKEN, publishable_key="sb_publishable_x")
        self.assertEqual(self.client(token_only).get(f"{PREFIX}/auth/config").json()["methods"], [])
        self.assertEqual(self.client(local_only()).get(f"{PREFIX}/auth/config").json()["sign_in"], "local-only")

    def test_admin_role_forms(self) -> None:
        self.assertTrue(is_admin({"app_metadata": {"role": "admin"}}))
        self.assertTrue(is_admin({"app_metadata": {"roles": ["editor", "admin"]}}))
        self.assertFalse(is_admin({"app_metadata": {"role": "student"}, "user_metadata": {"role": "admin"}}))
        self.assertFalse(is_admin({}))


class ReviewTests(unittest.TestCase):
    """The review endpoints over a temporary update (cards and drafts faked; decisions really recorded)."""

    def setUp(self) -> None:
        from campusyamu.admin_panel import rules_review

        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.year = "2026_2027"
        folder = root / "staging" / self.year
        (folder / "build").mkdir(parents=True)
        (folder / "workflow.json").write_text(json.dumps({"year": "2026/2027", "stage": "review", "waiting": "your review",
                                                           "log": []}))
        (folder / "verify.json").write_text(json.dumps({"results": [{"id": "page-0042", "page": 42, "title": "2.2.8.27 X",
            "findings": [{"kind": "intake", "item": "Proposed intake", "extracted": "50", "pdf": "60",
                          "explanation": "the intake differs"}]}]}))
        self.categories = root / "course_categories.json"
        self.categories.write_text(json.dumps({"courses": {}}))
        self.log = root / "admin_audit.log"
        good = rules_review.Card("al-extraction:2.2.8.27", "2.2.8.27 X", "Handbook text", [], ["C or better in English"])
        bad = rules_review.Card("al-extraction:2.2.8.30", "2.2.8.30 Y", "Text", [], ["impossible"],
                                issues=[rules_review.Issue("blocking", "nobody can qualify")])
        self.cards = [good, bad]

        def decide(rule_id, decision, note="", root=None, card=None):
            card = next((c for c in self.cards if c.request_id == rule_id), None)
            if card is None:
                raise rules_review.UnknownRule(f"{rule_id} is not a rule written by the AI in this edition")
            if decision == "approved" and card.blocked:
                raise ValueError("this rule fails an automatic check and cannot be approved: nobody can qualify")
            card.status = decision
            return card

        drafts = {"141": {"name": "Sports Science", "marks": {"sports_health": 10}, "copied_from": "082 Sports"}}
        self.patches = [mock.patch.object(wf.paths, "STAGING_DIR", root / "staging"),
                        mock.patch.object(wf.paths, "COURSE_CATEGORIES", self.categories),
                        mock.patch.object(rules_review, "cards", side_effect=lambda root: self.cards),
                        mock.patch.object(rules_review, "decide", side_effect=decide),
                        mock.patch.object(wf, "category_drafts",
                                          side_effect=lambda state: {c: d for c, d in drafts.items()
                                                                     if c not in json.loads(self.categories.read_text())["courses"]}),
                        mock.patch.object(audit, "LOG", self.log),
                        mock.patch("campusyamu.core.edition.new_courses", return_value=["141"])]
        for patch in self.patches:
            patch.start()
        self.client = TestClient(create_app(auth=AdminAuth(supabase=SupabaseAuth(url=""), token=TOKEN)), client=ELSEWHERE)
        self.auth = {"Authorization": f"Bearer {TOKEN}"}

    def tearDown(self) -> None:
        for patch in reversed(self.patches):
            patch.stop()
        self.tmp.cleanup()

    def get(self) -> dict:
        r = self.client.get(f"{PREFIX}/review", params={"year": self.year}, headers=self.auth)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def post(self, path: str, body: dict | None = None):
        return self.client.post(f"{PREFIX}/review/{path}", params={"year": self.year}, json=body or {}, headers=self.auth)

    def test_the_whole_review(self) -> None:
        review = self.get()
        self.assertTrue(review["available"])
        self.assertEqual(review["open"], {"findings": 1, "cards": 2, "categories": 1})
        self.assertEqual(review["findings"][0]["id"], "page-0042#0")
        self.assertTrue(review["cards"][1]["blocked"])

        self.assertEqual(self.post("findings/" + quote("page-0042#0", safe=""), {"verdict": "ok", "note": "PDF typo"}).json(), {"ok": True, "status": None})
        self.assertEqual(self.post(f"rules/{quote('al-extraction:2.2.8.27')}", {"decision": "approved"}).json()["status"], "approved")
        refused = self.post("rules/al-extraction:2.2.8.30", {"decision": "approved"})
        self.assertEqual(refused.status_code, 409)
        self.assertIn("cannot be approved", refused.json()["errors"][0])
        self.assertEqual(self.post("rules/al-extraction:2.2.8.30", {"decision": "rejected", "note": "back"}).json()["status"], "rejected")
        self.assertEqual(self.post("categories/141").status_code, 200)

        review = self.get()
        self.assertEqual(review["open"], {"findings": 0, "cards": 1, "categories": 0})       # rejected: back to the AI
        self.assertEqual(review["findings"][0]["ack"], {"verdict": "ok", "note": "PDF typo"})
        self.assertTrue(next(c for c in review["categories"] if c["code"] == "141")["accepted"])
        actions = [(e["action"], e["admin"]) for e in audit.recent(log=self.log)]
        self.assertEqual(actions, [("category.confirm", "admin-token"), ("rule.decide", "admin-token"),
                                   ("rule.decide", "admin-token"), ("finding.tick", "admin-token")])   # not the refused one

    def test_not_found_and_bad_input(self) -> None:
        self.assertEqual(self.post("findings/" + quote("page-9#0", safe=""), {"verdict": "ok"}).status_code, 404)
        self.assertEqual(self.post("rules/al-extraction:9.9", {"decision": "approved"}).status_code, 404)
        self.assertEqual(self.post("categories/999").status_code, 404)
        self.assertEqual(self.post("findings/" + quote("page-0042#0", safe=""), {"verdict": "maybe"}).status_code, 422)
        self.assertEqual(self.post("rules/al-extraction:2.2.8.27", {"decision": "yes"}).status_code, 422)
        other = self.client.get(f"{PREFIX}/review", params={"year": "1999_2000"}, headers=self.auth)
        self.assertEqual(other.status_code, 404)
        self.assertEqual(self.client.get(f"{PREFIX}/review", headers=self.auth).status_code, 422)      # year is required
        self.assertEqual(self.client.get(f"{PREFIX}/review", params={"year": self.year}).status_code, 401)
        self.assertEqual(audit.recent(log=self.log), [])


class AuditTests(unittest.TestCase):
    def test_records_newest_first(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "admin_audit.log"
            admin = Admin(id="user-1", via="supabase", email="a@example.com")
            audit.record(admin, "rule.decide", {"id": "r1", "decision": "approved"}, log=log)
            audit.record(admin, "edition.switch", {"edition": "2024_2025__20261129-232218"}, log=log)
            entries = audit.recent(log=log)
            self.assertEqual([e["action"] for e in entries], ["edition.switch", "rule.decide"])
            self.assertEqual((entries[1]["admin"], entries[1]["detail"]["decision"]), ("user-1", "approved"))


class RunnerTests(unittest.TestCase):
    def run_main(self, args: list[str], env: dict[str, str]) -> int:
        with mock.patch("campusyamu.knowledge_graph.handbook_prose._load_env"), \
                mock.patch.dict("os.environ", {"ADMIN_TOKEN": "", "SUPABASE_URL": "", **env}), \
                mock.patch("uvicorn.run") as serve, mock.patch("sys.stderr"), mock.patch("builtins.print"):
            code = runner.main(args)
            self.served = serve.called
            return code

    def test_refuses_to_listen_beyond_this_machine_without_sign_in(self) -> None:
        self.assertEqual(self.run_main(["--host", "0.0.0.0"], {}), 2)
        self.assertFalse(self.served)

    def test_listens_beyond_this_machine_with_sign_in(self) -> None:
        self.assertEqual(self.run_main(["--host", "0.0.0.0"], {"ADMIN_TOKEN": TOKEN}), 0)
        self.assertTrue(self.served)

    def test_refuses_a_short_token(self) -> None:
        self.assertEqual(self.run_main([], {"ADMIN_TOKEN": "short"}), 2)
        self.assertFalse(self.served)


if __name__ == "__main__":
    unittest.main()
