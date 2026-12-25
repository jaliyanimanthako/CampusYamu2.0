"""Load test of the student API with Locust: fake students doing what a real visit does.

    open the site -> options, saved results and list -> search (no AI) -> browse course pages -> sometimes save the list

No AI calls (chat, AI search, career research): they cost money and are capped per student by the rate limiter.
Sign-in, one of:
* LOADTEST_TOKENS_FILE: real sign-in tokens of test accounts (scripts/loadtest/accounts.py tokens), for the live
  site; fake students take them in turn, so 30 tokens cover 60 students (two per account, well under the limiter);
* LOADTEST_JWT_SECRET: tokens signed here, for a local test copy of the API started with SUPABASE_JWT_SECRET set to
  the same value (the live site refuses them: it checks real Supabase tokens).

    LOADTEST_JWT_SECRET=... uvx --with pyjwt --from locust locust -f scripts/loadtest/locustfile.py \
        --host http://127.0.0.1:8781
"""

from __future__ import annotations

import itertools
import json
import os
import random
import time
import uuid

import jwt
from locust import HttpUser, between, events, task

SECRET = os.environ.get("LOADTEST_JWT_SECRET", "")
TOKENS_FILE = os.environ.get("LOADTEST_TOKENS_FILE", "")
TOKENS: list[str] = json.loads(open(os.path.expanduser(TOKENS_FILE), encoding="utf-8").read()) if TOKENS_FILE else []
NEXT = itertools.count()
ISSUER = os.environ.get("LOADTEST_ISSUER", "https://loadtest.supabase.invalid/auth/v1")
GRADES = ["A", "A", "B", "B", "C", "C", "S"]
OPTIONS: dict = {}                          # GET /v1/options, read once by the first student


@events.test_start.add_listener
def _check(environment, **_):
    if not (SECRET or TOKENS):
        raise SystemExit("Set LOADTEST_TOKENS_FILE (live) or LOADTEST_JWT_SECRET (a local test copy)")


def token() -> str:
    if TOKENS:
        return TOKENS[next(NEXT) % len(TOKENS)]
    now = int(time.time())
    return jwt.encode({"sub": str(uuid.uuid4()), "aud": "authenticated", "role": "authenticated", "iss": ISSUER,
                       "iat": now, "exp": now + 4 * 3600, "email": "student@example.invalid", "is_anonymous": False,
                       "app_metadata": {}, "user_metadata": {}}, SECRET, algorithm="HS256")


class Student(HttpUser):
    wait_time = between(3, 10)              # a person reading the page between clicks

    def on_start(self) -> None:
        self.client.headers["Authorization"] = "Bearer " + token()
        self.courses: list[str] = []
        self.course_names: dict[str, str] = {}
        self.client.get("/v1/site")
        with self.client.get("/v1/me", catch_response=True) as r:      # 404 before a profile exists is normal
            if r.status_code == 404:
                r.success()
        with self.client.get("/v1/options", catch_response=True) as r:
            if r.ok and not OPTIONS:
                OPTIONS.update(r.json())
        with self.client.get("/v1/me/results", catch_response=True) as r:
            if r.status_code == 404:
                r.success()
        self.client.get("/v1/me/list")
        self.search()

    def form(self) -> dict:
        stream = random.choice(OPTIONS["streams"])
        hint = OPTIONS["stream_hints"].get(stream) or {}
        pool = list(dict.fromkeys((hint.get("defaults") or []) + (hint.get("allowed") or [])))
        subjects = random.sample(pool, 3) if len(pool) >= 3 else random.sample(OPTIONS["al_subjects"], 3)
        district = random.choice(OPTIONS["districts"])
        towns = OPTIONS["towns"].get(district) or [district]
        return {"stream": stream, "al": [{"subject": s, "grade": random.choice(GRADES)} for s in subjects],
                "cgt": random.randint(35, 90), "z_score": round(random.uniform(-0.5, 2.5), 4),
                "admission_district": district, "home_district": district, "home_town": random.choice(towns),
                "ol": [], "preferences": "", "use_llm": False, "suggestions": 20}

    @task(1)
    def search(self) -> None:
        with self.client.post("/v1/recommendations/stream", json=self.form(), name="POST search (stream)",
                              catch_response=True) as r:
            if not r.ok:
                r.failure(f"{r.status_code}")
                return
            if "event: result" not in r.text and '"report"' not in r.text:
                r.failure("no result in the stream")
                return
            # pick the courses the page would show, for the course-page visits
            for block in r.text.split("\n\n"):
                if '"report"' in block:
                    data = json.loads(block.split("data:", 1)[1])
                    bands = (data.get("report") or {}).get("bands") or {}
                    rows = [row for band in bands.values() for row in band]
                    self.courses = [row["uni_code"] for row in rows][:40]
                    self.course_names = {row["uni_code"]: row["course_name"] for row in rows}

    @task(5)
    def open_course(self) -> None:
        if not self.courses:
            return
        uni = random.choice(self.courses)
        self.client.get("/v1/career-outlook", params={"course": self.course_names.get(uni, "")},
                        name="GET career-outlook")
        with self.client.get(f"/v1/me/chats/{uni}", name="GET my chat", catch_response=True) as r:
            if r.status_code == 404:                                     # no chat yet for this course: normal
                r.success()

    @task(2)
    def reload_results(self) -> None:
        self.client.get("/v1/me/results")
        self.client.get("/v1/me/list")

    @task(1)
    def save_list(self) -> None:
        if not self.courses:
            return
        with self.client.get("/v1/me/list", catch_response=True) as r:
            version = r.json().get("version", 0) if r.ok else 0
        picked = random.sample(self.courses, min(len(self.courses), random.randint(1, 8)))
        with self.client.put("/v1/me/list", json={"uni_codes": picked, "base_version": version},
                             name="PUT my list", catch_response=True) as r:
            if r.status_code == 409:                                     # another tab saved first: normal
                r.success()
            elif r.status_code == 400 and "Not in your results" in r.text:
                r.success()      # two fake students share an account: the other one's newer search replaced these
