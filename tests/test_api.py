from __future__ import annotations

from campusyamu.core import edition
import json
import os
import threading
import unittest
from unittest import mock

from fastapi.testclient import TestClient

from campusyamu.api import create_app
from campusyamu.api.auth import SupabaseAuth
from campusyamu.api.rate_limit import RateLimiter

FORM = {"stream": "Physical Science",
        "al": [{"subject": "Combined Mathematics", "grade": "A"}, {"subject": "Physics", "grade": "B"},
               {"subject": "Chemistry", "grade": "C"}],
        "cgt": 40, "z_score": 1.56, "admission_district": "Kandy",
        "home_district": "Kandy", "home_town": "Katugastota",
        "ol": [{"subject": "Science", "grade": "B"}, {"subject": "English", "grade": "B"},
               {"subject": "Mathematics", "grade": ""}],
        "preferences": "engineering, design", "use_llm": False, "suggestions": 8}


def sse(text: str) -> list[tuple[str, dict]]:
    """Parse a text/event-stream body into (event, data) pairs."""

    events = []
    for block in text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        events.append((lines["event"], json.loads(lines["data"])))
    return events


class RealServiceTests(unittest.TestCase):
    """The API over the real AdvisorService (offline: no OpenAI calls)."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.env = mock.patch.dict(os.environ, {"SUPABASE_URL": ""})
        cls.env.start()
        cls.client = TestClient(create_app())
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.client.__exit__(None, None, None)
        cls.env.stop()

    def test_health_and_docs(self) -> None:
        r = self.client.get("/v1/health")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["ok"])
        spec = self.client.get("/openapi.json").json()
        for path in ("/v1/options", "/v1/recommendations", "/v1/chat", "/v1/career-outlook",
                     "/v1/career-outlook/research", "/v1/courses"):
            self.assertIn(path, spec["paths"])

    def test_options(self) -> None:
        o = self.client.get("/v1/options").json()
        self.assertEqual(len(o["districts"]), 25)
        self.assertIn("Katugastota", o["towns"]["Kandy"])
        self.assertIn("Physical Science", o["streams"])

    def test_courses(self) -> None:
        names = self.client.get("/v1/courses").json()
        self.assertIn("Quantity Surveying", names)
        self.assertEqual(names, sorted(names))

    def test_recommendations_stream_reports_each_step(self) -> None:
        r = self.client.post("/v1/recommendations/stream", json=FORM)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.headers["content-type"].startswith("text/event-stream"))
        events = sse(r.text)
        kinds = [k for k, _ in events]
        self.assertEqual(kinds[-1], "result")
        self.assertEqual(kinds.count("result"), 1)
        progress = [d for k, d in events if k == "progress"]
        eligibility = next(d for d in progress if d["step"] == "eligibility")
        self.assertEqual((eligibility["status"], eligibility["courses_checked"]), ("done", edition.records("course-intake")))
        self.assertGreater(eligibility["eligible"], 0)
        zscore = [d for d in progress if d["step"] == "zscore"]
        self.assertEqual(zscore[0]["done"], 0)
        self.assertEqual(zscore[-1]["status"], "done")
        self.assertEqual(zscore[-1]["done"], zscore[-1]["total"])
        self.assertEqual(len(zscore), zscore[-1]["total"] + 2)                  # start, one per course, done
        done = [d["step"] for d in progress if d["status"] == "done"]
        self.assertEqual(set(done), {"eligibility", "travel", "zscore", "interests", "ranking"})
        self.assertEqual(done[-1], "ranking")                                   # ranking finishes last
        result = events[-1][1]
        self.assertEqual(result["http_status"], 200)
        plain = self.client.post("/v1/recommendations", json=FORM).json()
        self.assertEqual(result["report"]["counts"], plain["report"]["counts"])  # same report as the plain call
        self.assertIn("/v1/recommendations/stream", self.client.get("/openapi.json").json()["paths"])

    def test_recommendations_stream_errors_arrive_as_the_result(self) -> None:
        same = [{"subject": "Physics", "grade": "A"}] * 3
        events = sse(self.client.post("/v1/recommendations/stream", json={**FORM, "al": same}).text)
        self.assertEqual(events, [("result", {"http_status": 400, "errors": ["Choose three different A/L subjects"]})])
        # a body that fails request validation is rejected before the stream starts: plain JSON, HTTP 422
        bad = self.client.post("/v1/recommendations/stream", json={**FORM, "cgt": "not a number"})
        self.assertEqual(bad.status_code, 422)
        self.assertTrue(bad.headers["content-type"].startswith("application/json"))

    def test_recommendations(self) -> None:
        r = self.client.post("/v1/recommendations", json=FORM)
        self.assertEqual(r.status_code, 200, r.text)
        data = r.json()
        self.assertFalse(data["used_llm"])
        self.assertTrue(any(data["report"]["bands"].values()))

    def test_service_errors_keep_their_status(self) -> None:
        form = {**FORM, "al": FORM["al"][:2]}
        r = self.client.post("/v1/recommendations", json=form)
        self.assertEqual(r.status_code, 400)
        self.assertIn("three A/L subjects", r.json()["errors"][0])

    def test_validation_errors_use_the_same_shape(self) -> None:
        r = self.client.post("/v1/recommendations", json={**FORM, "stream": ""})
        self.assertEqual(r.status_code, 422)
        self.assertTrue(r.json()["errors"][0].startswith("stream:"))
        r = self.client.post("/v1/recommendations", json={**FORM, "suggestions": 500})
        self.assertEqual(r.status_code, 422)

    def test_unknown_course_for_research(self) -> None:
        r = self.client.post("/v1/career-outlook/research", json={"course": "Not A Course"})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json(), {"errors": ["Unknown course"]})

    def test_not_found_shape(self) -> None:
        r = self.client.get("/v1/nope")
        self.assertEqual(r.status_code, 404)
        self.assertIn("errors", r.json())


class FakeWeb:
    def __init__(self) -> None:
        self.options = {"streams": [], "stream_hints": {}, "al_subjects": [], "al_grades": [], "ol_subjects": [],
                        "ol_grades": [], "districts": [], "towns": {}, "llm_available": True}
        self.course_names = {"Law"}
        self.threads: set[int] = set()
        self.lanes: dict[str, set[str]] = {}            # method -> names of the threads it ran on
        self.closed = False
        self.finder = self

    def close(self) -> None:
        self.closed = True

    def _ran(self, what: str) -> None:
        self.threads.add(threading.get_ident())
        self.lanes.setdefault(what, set()).add(threading.current_thread().name.rsplit("_", 1)[0])

    def career(self, course):
        self._ran("career")
        return {"course": course, "available": True, "missing_keys": [], "outlook": None,
                "job": {"course": course, "state": "running", "started": 1.0, "message": "starting…"}}

    def start_career(self, body, user=None):
        self._ran("start_career")
        return 202, {"message": "started", **self.career(body["course"])}

    def ask(self, body, user=None):
        self._ran("ask")
        self.last_ask, self.last_user = body, user
        return 200, {"answer": "Yes.", "status": "answered", "notes": [], "model": "m", "career_research": False,
                     "sources": [{"id": "h1", "kind": "handbook", "title": "p. 12"}], "career": self.career("Law")}

    def run(self, form, user=None, on_progress=None):
        if form.get("stream") == "boom":
            raise RuntimeError("pipeline exploded")
        self._ran("run")
        if on_progress:
            on_progress({"step": "eligibility", "status": "done", "courses_checked": 126, "eligible": 3})
        return 200, {"report": {}, "used_llm": False}

    def me(self, user):
        return {"user_id": user, "usage": {"chat": {"used": 1, "limit": 60}}}

    def chats(self, user):
        return [{"uni_code": "023G", "course_code": "023", "course_name": "Architecture", "university": "Moratuwa",
                 "messages": 2, "created_at": "2026-11-14T10:00:00+00:00", "updated_at": "2026-11-14T10:01:00+00:00"}]

    def chat_history(self, user, uni_code, before, limit):
        self.history_args = (user, uni_code, before, limit)
        if uni_code != "023G":
            return 404, {"errors": [f"No chat for {uni_code}"]}
        return 200, {"uni_code": "023G", "course_code": "023", "course_name": "Architecture", "university": "Moratuwa",
                     "messages": [{"seq": 1, "role": "user", "content": "q", "sources": [],
                                   "created_at": "2026-11-14T10:00:00+00:00"}], "has_more": False}

    def results(self, user):
        return 200, {"form": {"stream": "Arts"}, "report": {"bands": {}}, "used_llm": False,
                     "saved_at": "2026-11-14T10:00:00+00:00"}

    def delete_chat(self, user, uni_code):
        return 200, {"deleted": uni_code}


class LaneTests(unittest.TestCase):
    """A slow chat or search must not hold up the account pages (they used to share one thread)."""

    def setUp(self) -> None:
        self.web = FakeWeb()
        self.release = threading.Event()
        self.started = threading.Event()
        import time

        import jwt

        url, secret = "https://proj.supabase.co", "test-secret-that-is-long-enough-for-hs256"
        self.app = create_app(lambda: self.web, auth=SupabaseAuth(url=url, jwt_secret=secret))
        claims = {"sub": "user-1", "aud": "authenticated", "role": "authenticated", "iss": f"{url}/auth/v1",
                  "exp": int(time.time()) + 600}
        self.headers = {"Authorization": "Bearer " + jwt.encode(claims, secret, algorithm="HS256")}

    def slow(self, real):
        def held(*args, **kwargs):
            self.started.set()
            self.release.wait(5)                     # one shared thread would make every other call wait this out
            return real(*args, **kwargs)
        return held

    def hold_while(self, client: TestClient, path: str, body: dict) -> int:
        """Start a slow call to `path` on another thread; return the account page's status while it still runs."""

        result: list = []
        busy = threading.Thread(target=lambda: result.append(client.post(path, json=body,
                                                                         headers=self.headers).status_code))
        busy.start()
        try:
            self.assertTrue(self.started.wait(5), "the slow call did not start")
            status = client.get("/v1/me/results", headers=self.headers).status_code
            self.assertTrue(busy.is_alive(), "the account page waited for the slow call")
            return status
        finally:
            self.release.set()
            busy.join(10)
            self.assertEqual(result, [200])

    def test_a_slow_search_does_not_hold_up_account_pages(self) -> None:
        with TestClient(self.app) as client, mock.patch.object(self.web, "run", self.slow(self.web.run)):
            self.assertEqual(self.hold_while(client, "/v1/recommendations", FORM), 200)

    def test_a_slow_chat_does_not_hold_up_account_pages_or_searches(self) -> None:
        with TestClient(self.app) as client, mock.patch.object(self.web, "ask", self.slow(self.web.ask)):
            result: list = []
            busy = threading.Thread(target=lambda: result.append(
                client.post("/v1/chat", json={"question": "q", "course": {"course_code": "1"}},
                            headers=self.headers).status_code))
            busy.start()
            try:
                self.assertTrue(self.started.wait(5))
                self.assertEqual(client.post("/v1/recommendations", json=FORM, headers=self.headers).status_code, 200)
                self.assertEqual(client.get("/v1/me/results", headers=self.headers).status_code, 200)
                self.assertTrue(busy.is_alive(), "the search or the account page waited for the chat")
            finally:
                self.release.set()
                busy.join(10)
            self.assertEqual(result, [200])


class FakeServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.web = FakeWeb()
        self.app = create_app(lambda: self.web, auth=SupabaseAuth(url=""))      # sign-in off

    def test_stream_failures_end_the_stream_with_an_error_result(self) -> None:
        with TestClient(self.app) as client:
            ok = sse(client.post("/v1/recommendations/stream", json=FORM).text)
            self.assertEqual([k for k, _ in ok], ["progress", "result"])
            self.assertEqual(ok[1][1], {"http_status": 200, "report": {}, "used_llm": False})
            failed = sse(client.post("/v1/recommendations/stream", json={**FORM, "stream": "boom"}).text)
        # the client gets a plain message; the exception text ("pipeline exploded") stays in the server log
        self.assertEqual(failed, [("result", {"http_status": 500, "errors": ["Something went wrong. Please try again."]})])
        self.assertNotIn("exploded", json.dumps(failed))

    def test_busy_calls_are_limited_per_minute(self) -> None:
        """Over the busy limit: 429 with Retry-After, before the work starts; other calls still answer."""
        clock = [1000.0]
        self.app.state.rate_limiter = RateLimiter({"busy": 2, "all": 100}, clock=lambda: clock[0])
        chat = {"question": "Is there a hostel?", "course": {"course_code": "001A", "course_name": "Law",
                                                              "university": "Colombo"}}
        with TestClient(self.app) as client, mock.patch.object(self.web, "run", wraps=self.web.run) as run:
            self.assertEqual(client.post("/v1/recommendations", json=FORM).status_code, 200)
            self.assertEqual(client.post("/v1/chat", json=chat).status_code, 200)          # busy calls share one count
            for path, body in (("/v1/recommendations", FORM), ("/v1/recommendations/stream", FORM),
                               ("/v1/chat", chat), ("/v1/chat/stream", chat),
                               ("/v1/career-outlook/research", {"course": "Law"})):
                with self.subTest(path):
                    res = client.post(path, json=body)
                    self.assertEqual(res.status_code, 429)
                    self.assertEqual(res.headers["Retry-After"], "60")
                    self.assertEqual(res.json(), {"errors": ["Too many requests. Please wait 60 seconds and try again."]})
            self.assertEqual(run.call_count, 1)                                  # refused before the work started
            self.assertEqual(client.get("/v1/options").status_code, 200)          # light calls are not busy calls
            clock[0] += 61                                                         # a minute later: served again
            self.assertEqual(client.post("/v1/recommendations", json=FORM).status_code, 200)

    def test_every_call_counts_towards_the_overall_limit(self) -> None:
        self.app.state.rate_limiter = RateLimiter({"busy": 0, "all": 3}, clock=lambda: 50.0)
        with TestClient(self.app) as client:
            codes = [client.get(path).status_code for path in ("/v1/options", "/v1/courses", "/v1/me/chats",
                                                               "/v1/options")]
            self.assertEqual(client.get("/v1/health").status_code, 200)           # public: never limited
        self.assertEqual(codes[:3], [200, 200, 400])         # /me/chats: 400 = sign-in off here, but it was counted
        self.assertEqual(codes[3], 429)

    def test_chat_passes_the_whole_course_row(self) -> None:
        body = {"question": "Is there a hostel?", "course": {"course_code": "001A", "course_name": "Law",
                                                             "university": "Colombo"},
                "history": [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}]}
        with TestClient(self.app) as client:
            r = client.post("/v1/chat", json=body)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["career"]["job"]["state"], "running")
        self.assertEqual(self.web.last_ask["course"]["university"], "Colombo")
        self.assertEqual(self.web.last_ask["student"], {})
        self.assertIsNone(self.web.last_user)                       # sign-in off: no memory

    def test_research_is_202_and_each_call_runs_on_its_lane(self) -> None:
        with TestClient(self.app) as client:
            self.assertEqual(client.post("/v1/career-outlook/research", json={"course": "Law"}).status_code, 202)
            self.assertEqual(client.get("/v1/career-outlook", params={"course": "Law"}).status_code, 200)
            client.post("/v1/chat", json={"question": "q", "course": {"course_code": "1"}})
            client.post("/v1/recommendations", json=FORM)
        self.assertNotIn(threading.get_ident(), self.web.threads)            # never on the server's event loop
        self.assertEqual(self.web.lanes["run"], {"campusyamu-api"})          # the search lane: one thread
        self.assertEqual(self.web.lanes["ask"], {"campusyamu-chat-lane"})
        self.assertEqual(self.web.lanes["start_career"], {"campusyamu-chat-lane"})
        self.assertIn("campusyamu-account-lane", self.web.lanes["career"])   # the GET reads a file
        self.assertTrue(self.web.closed)

    def test_sign_in_is_required_except_for_health(self) -> None:
        import time

        import jwt

        url, secret = "https://proj.supabase.co", "test-secret-that-is-long-enough-for-hs256"
        app = create_app(lambda: self.web, auth=SupabaseAuth(url=url, jwt_secret=secret))

        def token(**over):
            claims = {"sub": "user-1", "aud": "authenticated", "role": "authenticated",
                      "iss": f"{url}/auth/v1", "exp": int(time.time()) + 600, **over}
            return {"Authorization": "Bearer " + jwt.encode(claims, secret, algorithm="HS256")}

        with TestClient(app) as client:
            self.assertEqual(client.get("/v1/health").status_code, 200)
            r = client.get("/v1/options")
            self.assertEqual(r.status_code, 401)
            self.assertIn("Sign in first", r.json()["errors"][0])
            self.assertEqual(client.get("/v1/options", headers={"Authorization": "Bearer junk"}).status_code, 401)
            expired = client.get("/v1/options", headers=token(exp=int(time.time()) - 600))
            self.assertEqual((expired.status_code, expired.json()), (401, {"errors": [
                "Sign-in expired: refresh the session and try again"]}))
            self.assertEqual(client.get("/v1/options", headers=token(role="anon")).status_code, 401)
            self.assertEqual(client.get("/v1/options", headers=token()).status_code, 200)
            r = client.post("/v1/chat", json={"question": "q", "course": {"course_code": "1"}}, headers=token())
            self.assertEqual(r.status_code, 200, r.text)
            self.assertEqual(self.web.last_user, "user-1")            # the chat gets the student's id
            self.assertEqual(client.get("/v1/me/chats").status_code, 401)
            self.assertEqual(client.get("/v1/me", headers=token()).json()["user_id"], "user-1")
            me = client.get("/v1/me", headers=token(user_metadata={"full_name": "Jaliya Nimantha"})).json()
            self.assertEqual((me["display_name"], me["first_name"]), ("Jaliya Nimantha", "Jaliya"))
            nameless = client.get("/v1/me", headers=token()).json()
            self.assertEqual((nameless["display_name"], nameless["first_name"]), (None, None))
            self.assertEqual(client.get("/v1/me/chats", headers=token()).json()[0]["uni_code"], "023G")
            r = client.get("/v1/me/chats/023G", params={"before": 5, "limit": 10}, headers=token())
            self.assertEqual((r.status_code, r.json()["messages"][0]["content"]), (200, "q"))
            self.assertEqual(self.web.history_args, ("user-1", "023G", 5, 10))
            self.assertEqual(client.get("/v1/me/chats/999X", headers=token()).status_code, 404)
            self.assertEqual(client.get("/v1/me/chats/023G", params={"limit": 500}, headers=token()).status_code, 422)
            self.assertEqual(client.delete("/v1/me/chats/023G", headers=token()).json(), {"deleted": "023G"})
            self.assertEqual(client.get("/v1/me/results", headers=token()).json()["form"], {"stream": "Arts"})
            r = client.post("/v1/chat", json={"question": "q", "uni_code": "023G"}, headers=token())
            self.assertEqual((r.status_code, self.web.last_ask["uni_code"], self.web.last_ask["course"]),
                             (200, "023G", None))                # the service looks the course up

    def test_account_endpoints_need_sign_in_on(self) -> None:
        with TestClient(self.app) as client:                          # sign-in off on this server
            r = client.get("/v1/me/chats")
        self.assertEqual(r.status_code, 400)
        self.assertIn("Sign-in is off", r.json()["errors"][0])

    def test_cors_preflight(self) -> None:
        with mock.patch.dict(os.environ, {"API_CORS_ORIGINS": "https://app.example"}):
            app = create_app(lambda: self.web)
        with TestClient(app) as client:
            r = client.options("/v1/chat", headers={"Origin": "https://app.example",
                                                    "Access-Control-Request-Method": "POST"})
        self.assertEqual(r.headers.get("access-control-allow-origin"), "https://app.example")


if __name__ == "__main__":
    unittest.main()
