"""Web research from the chat: its real state, runs stopped by a restart, and pages added by hand."""

from __future__ import annotations

import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

from campusyamu.agents.career_trends.models import WebDocument
from campusyamu.web.career_outlook import CareerOutlookStore, CareerResearchJobs, progress
from campusyamu.web.course_chat import CourseChat, asks_for_research, says_research_started
from campusyamu.web.course_research import CourseResearch
from campusyamu.web.university_pages import UniversityPages, UniversityPageStore, load_domains, load_links, domain_ok

NAME = "Electronic and Intelligent Systems Engineering"
COURSE = {"course_code": "143", "uni_code": "143B", "course_name": NAME, "university": "University of Peradeniya"}
RESULT = {"status": "success", "course_analyses": [{"course": NAME}], "collection": []}
LINK = "https://eng.pdn.ac.lk/deee/academics/EISE_New"
TEXT = "The programme covers embedded systems, robotics and machine learning across eight semesters. " * 3


def doc(url: str) -> WebDocument:
    return WebDocument(url=url, title="page", description="", markdown=TEXT, query="", query_category="",
                       result_type="web", domain=url.split("/")[2], source_tier="", trusted=True)


def finish(jobs: CareerResearchJobs) -> None:
    for _ in range(200):
        if jobs.status(NAME)["state"] != "running" and not jobs._marker(NAME).exists():
            return
        time.sleep(0.01)


class JobStateTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = CareerOutlookStore(Path(tmp.name))
        self.go, self.counted = threading.Event(), []

    def jobs(self, fail: bool = False) -> CareerResearchJobs:
        def runner(course, on_progress=None):
            self.go.wait(5)
            if fail:
                raise RuntimeError("quota")
            return RESULT
        return CareerResearchJobs(self.store, runner)

    def test_running_then_finished_and_counted_once(self) -> None:
        jobs = self.jobs()
        self.assertEqual(jobs.for_chat(NAME, "143B"), {"state": "not_started"})
        jobs.start(NAME, on_done=lambda: self.counted.append(1))
        self.assertEqual(jobs.for_chat(NAME, "143B")["state"], "running")
        self.assertEqual(jobs.for_chat("Law", "025A"), {"state": "busy"})
        self.assertEqual(self.counted, [])                                  # not while it runs
        self.go.set()
        finish(jobs)
        time.sleep(0.05)
        self.assertEqual((jobs.for_chat(NAME, "143B")["state"], self.counted), ("finished", [1]))

    def test_a_restart_is_reported_free_and_can_be_tried_again(self) -> None:
        self.jobs().start(NAME, on_done=lambda: self.counted.append(1))
        after = self.jobs()                                                 # a new server, same files
        status = after.status(NAME)
        self.assertEqual((status["state"], status["interrupted"]), ("failed", True))
        self.assertEqual(after.for_chat(NAME, "143B"), {"state": "stopped"})
        self.assertEqual(self.counted, [])
        self.assertEqual(after.start(NAME), (True, "started"))
        self.assertEqual(after.for_chat(NAME, "143B")["state"], "running")
        self.go.set()
        finish(after)

    def test_an_old_stopped_run_is_forgotten(self) -> None:
        jobs = self.jobs()
        jobs._mark({"course": NAME, "started": time.time() - 2 * 24 * 3600})
        self.assertIsNone(jobs.status(NAME))

    def test_a_failed_run_is_not_counted(self) -> None:
        self.go.set()
        jobs = self.jobs(fail=True)
        jobs.start(NAME, on_done=lambda: self.counted.append(1))
        finish(jobs)
        time.sleep(0.05)
        self.assertEqual((jobs.for_chat(NAME, "143B"), self.counted), ({"state": "failed"}, []))

    def test_the_same_course_at_another_university_is_not_this_ones_research(self) -> None:
        jobs = self.jobs()
        jobs.jobs[jobs._marker(NAME).stem] = {"course": NAME, "uni_code": "143X", "state": "running",
                                              "started": time.time()}
        self.assertEqual(jobs.for_chat(NAME, "143B"), {"state": "busy"})
        jobs.jobs[jobs._marker(NAME).stem]["state"] = "done"
        self.assertEqual(jobs.for_chat(NAME, "143B"), {"state": "not_started"})


class ProgressTests(unittest.TestCase):
    def test_the_circle_fills_and_never_says_done_early(self) -> None:
        now = time.time()
        at = lambda s, **x: progress({"state": "running", "started": now - s, **x})
        self.assertLess(at(0), 5)
        self.assertTrue(at(30) < at(90) < at(180) < at(3600) <= 95)
        self.assertEqual(at(0, ended=["website", "specialisations"]), 60)
        self.assertEqual(progress({"state": "done", "started": now}), 100)


class SaidStartedTests(unittest.TestCase):
    def test_what_counts_as_saying_it_started(self) -> None:
        for text in ("Research has started! I'll check for information regarding the department.",
                     "Research has started again! I'll look for the latest information.",
                     "The web research is now under way.", "Okay, I'm starting the research now.",
                     "I have started that research; you can keep asking."):
            self.assertTrue(says_research_started(text), text)
        for text in ("Would you like me to start that research?", "I can start the research again.",
                     "The research has not started yet.", "The research hasn't started.",
                     "I have not started the research.", "Once the research has started, you can keep asking.",
                     "The research did not finish.", "The course started in 2025.",
                     "This course has a research project. Lectures started in May."):
            self.assertFalse(says_research_started(text), text)


class AskingTests(unittest.TestCase):
    OFFER = "This has not been researched yet. I can research this course on the web. Would you like me to do that?"

    def test_a_clear_request_starts_it_without_a_question_back(self) -> None:
        for text in ("can you do the research about the course on web again", "research this course on the web",
                     "search the web for the modules", "please look up the department online", "Research it",
                     "can you search online for the curriculum?", "do a web research", "yes, research it",
                     "find the course structure on the internet", "please research the course"):
            self.assertTrue(asks_for_research(text), text)
        for text in ("start again", "try again", "please retry", "do it again"):
            self.assertTrue(asks_for_research(text, state="stopped"), text)
            self.assertTrue(asks_for_research(text, "The research did not finish."), text)
            self.assertFalse(asks_for_research(text, "The cut-off was 1.7."), text)
        for text in ("yes", "ok", "sure, go ahead", "yes please", "do it"):
            self.assertTrue(asks_for_research(text, self.OFFER), text)
            self.assertFalse(asks_for_research(text, "Do you want to compare the cut-offs?"), text)

    def test_ordinary_questions_do_not(self) -> None:
        for text in ("what are the modules?", "is there a research project in the final year?",
                     "can I do research after this degree?", "do students do research work here?",
                     "where can I check the cut-offs online?", "how do I apply online?", "can I find the notes online?",
                     "don't search the web", "is this course taught online?", "did you search the web?",
                     "what does the career research say?", "still no?"):
            self.assertFalse(asks_for_research(text, self.OFFER), text)


class AnswerAfterResearchTests(unittest.TestCase):
    """From "search the web" to the answer that appears by itself, with the real service, jobs and chat memory."""

    def setUp(self) -> None:
        from unittest import mock

        import campusyamu.api.service as service
        from campusyamu.api.limits import DailyLimits
        from campusyamu.memory import ChatMemory
        from campusyamu.memory.store import MemoryStore

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = MemoryStore(Path(tmp.name) / "m.db")
        self.go, self.seen, self.fail_answer = threading.Event(), [], False
        svc = object.__new__(service.AdvisorService)
        svc.options, svc.course_names = {"llm_available": True}, {NAME}
        svc.outlooks = CareerOutlookStore(Path(tmp.name))

        def runner(course, on_progress=None):
            self.go.wait(5)
            return {**RESULT, "course_analyses": [{"course": NAME, "overall_outlook": {"label": "positive"}}]}

        svc.career_jobs = CareerResearchJobs(svc.outlooks, runner)
        svc.memory = ChatMemory(self.store, model="m", caller=lambda p: {}, background=False, rewrite_questions=False)
        svc.chat = CourseChat(use_search=False, model="m", outlooks=svc.outlooks, memory=svc.memory,
                              websites=UniversityPages(UniversityPageStore(Path(tmp.name)), {}, enabled=False, links={}))

        def call(payload):
            self.seen.append(payload)
            if "has just finished" in payload["input"][-1]["content"]:
                if self.fail_answer:
                    raise RuntimeError("model down")
                return {"answer": "The research is ready. [C]", "status": "answered", "sources_used": ["C"],
                        "start_career_research": True}
            return {"answer": "It has started.", "status": "answered", "sources_used": [],
                    "start_career_research": False}

        svc.chat._call = call
        svc.limits = DailyLimits(lambda: self.store, {"chat": 9, "ai_recommendations": 1, "research": 2})
        svc._io = service.ThreadPoolExecutor(2)
        self.addCleanup(svc._io.shutdown)
        self.svc = svc
        patcher = mock.patch.object(service, "missing_keys", lambda: [])
        patcher.start()
        self.addCleanup(patcher.stop)

    def ask(self, question):
        status, data = self.svc.ask({"question": question, "course": COURSE}, "u")
        self.assertEqual(status, 200)
        return data

    def chat(self) -> list[tuple[str, str]]:
        return [(m["role"], m["content"]) for m in self.svc.chat_history("u", "143B")[1].get("messages", [])]

    def test_the_answer_appears_and_costs_no_question(self) -> None:
        self.ask("what are the modules?")
        self.assertEqual(self.svc.career_jobs.for_chat(NAME, "143B")["state"], "not_started")
        self.assertEqual(self.ask("search the web for them")["career"]["job"]["state"], "running")
        self.assertIn('"requested_now": true', self.seen[1]["input"][1]["content"])
        self.go.set()
        finish(self.svc.career_jobs)
        self.assertEqual(self.chat()[-2:], [("assistant", "It has started."), ("assistant", "The research is ready. [C]")])
        message = self.seen[-1]["input"][-1]["content"]
        self.assertLess(message.index("what are the modules?"), message.index("search the web for them"))
        usage = self.svc.limits.status("u")
        self.assertEqual((usage["chat"]["used"], usage["research"]["used"]), (2, 1))
        self.assertEqual(len(self.seen), 3)                                 # and it did not start another run

    def test_a_chat_deleted_meanwhile_stays_deleted(self) -> None:
        self.ask("research this course on the web")
        self.svc.delete_chat("u", "143B")
        self.go.set()
        finish(self.svc.career_jobs)
        self.assertEqual(self.svc.chat_history("u", "143B")[0], 404)

    def test_no_answer_still_finishes(self) -> None:
        self.fail_answer = True
        self.ask("research this course on the web")
        self.go.set()
        with self.assertLogs("campusyamu.api.service", "WARNING"):
            finish(self.svc.career_jobs)
        self.assertEqual(self.svc.career_jobs.status(NAME)["state"], "done")
        self.assertEqual(self.svc.limits.status("u")["research"]["used"], 1)


class ChatContextTests(unittest.TestCase):
    def ask(self, research, flag=False, answer="ok"):
        with tempfile.TemporaryDirectory() as tmp:
            chat = CourseChat(use_search=False, model="m", outlooks=CareerOutlookStore(Path(tmp)),
                              websites=UniversityPages(UniversityPageStore(Path(tmp)), {}, enabled=True, links={}))
            seen = []
            chat._call = lambda payload: seen.append(payload) or {
                "answer": answer, "status": "answered", "sources_used": [], "start_career_research": flag}
            result = chat.ask("still no?", COURSE, research=research)
        context = json.loads(seen[0]["input"][1]["content"].removeprefix("Context:\n"))
        return context["web_research"], result

    def test_the_chat_is_told_the_state_and_that_it_has_no_web_results(self) -> None:
        self.assertEqual(self.ask(None)[0], {"state": "not_started", "results_in_sources": "none"})
        self.assertEqual(self.ask({"state": "running", "minutes_so_far": 1.0})[0],
                         {"state": "running", "minutes_so_far": 1.0, "results_in_sources": "none"})

    def test_saying_it_started_starts_it(self) -> None:
        said = "Research has started again! Please wait a moment."
        with self.assertLogs("campusyamu.web.course_chat", "WARNING"):
            self.assertTrue(self.ask({"state": "stopped"}, answer=said)[1]["start_career_research"])
            self.assertFalse(self.ask({"state": "running"}, answer=said)[1]["start_career_research"])

    def test_no_second_run_while_one_is_running(self) -> None:
        self.assertFalse(self.ask({"state": "running"}, True)[1]["start_career_research"])
        self.assertTrue(self.ask({"state": "stopped"}, True)[1]["start_career_research"])


class Crawler:
    def __init__(self, read=True, search=True) -> None:
        self.read, self.search, self.asked = read, search, []

    def read_pages(self, urls):
        self.asked.append(urls)
        if not self.read:
            raise RuntimeError("can't read")
        return [doc(u) for u in urls]

    def search_documents(self, query, limit):
        if not self.search:
            raise RuntimeError("search down")
        return [doc(LINK + "/"), doc("https://www.pdn.ac.lk/other")]


class LinkTests(unittest.TestCase):
    def pages(self, crawler, links=None) -> UniversityPages:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return UniversityPages(UniversityPageStore(Path(tmp.name)), {COURSE["university"]: ["pdn.ac.lk"]},
                               lambda: crawler, enabled=True, links={"143B": [LINK]} if links is None else links)

    def test_the_page_added_by_hand_comes_first_and_once(self) -> None:
        record = self.pages(Crawler()).fetch(COURSE)
        self.assertEqual([p["url"] for p in record["pages"]], [LINK, "https://www.pdn.ac.lk/other"])
        self.assertTrue(record["pages"][0]["linked"])
        self.assertEqual(record["links"], [LINK])

    def test_other_sites_are_ignored(self) -> None:
        crawler = Crawler()
        self.pages(crawler, {"143B": ["https://pdn.ac.lk.evil.com/x"]}).fetch(COURSE)
        self.assertEqual(crawler.asked, [])

    def test_one_of_the_two_may_fail(self) -> None:
        self.assertEqual(len(self.pages(Crawler(search=False)).fetch(COURSE)["pages"]), 1)
        record = self.pages(Crawler(read=False)).fetch(COURSE)
        self.assertEqual((len(record["pages"]), record["links"]), (2, []))
        with self.assertRaises(RuntimeError):
            self.pages(Crawler(read=False, search=False)).fetch(COURSE)

    def test_a_link_added_later_is_read_at_the_next_research(self) -> None:
        from unittest import mock

        import campusyamu.web.course_research as research

        crawler = Crawler()
        pages = self.pages(crawler)
        old = {"uni_code": "143B", "pages": [], "profile": {"version": research.PROFILE_VERSION}}
        with mock.patch.object(research, "extract_profile"):
            run = CourseResearch(pages, CareerOutlookStore(pages.store.directory))
            out = run._website(COURSE, {**old, "specialisations": {"results": []}}, False)
            self.assertEqual((out["state"], out["record"]["specialisations"]), ("done", {"results": []}))
            self.assertEqual(run._website(COURSE, {**old, "links": [LINK]}, False)["state"], "cached")
        self.assertEqual(len(crawler.asked), 1)

    def test_the_links_file_is_on_official_domains(self) -> None:
        links, domains = load_links(), [d for ds in load_domains().values() for d in ds]
        self.assertIn(LINK, links["143B"])
        self.assertTrue(all(u.startswith("https://") and domain_ok(u, domains) for us in links.values() for u in us))


class ReadPagesTests(unittest.TestCase):
    def test_tavily_and_firecrawl(self) -> None:
        from campusyamu.agents.career_trends.firecrawl import FirecrawlClient
        from campusyamu.agents.career_trends.tavily import TavilyClient

        tavily, sent = TavilyClient("k"), []
        tavily._post_json = lambda path, payload: sent.append((path, payload)) or {
            "results": [{"url": LINK, "raw_content": TEXT}], "failed_results": []}
        self.assertEqual(tavily.read_pages([LINK])[0].markdown, TEXT.strip())
        fire = FirecrawlClient("k")
        fire._post_json = lambda path, payload: sent.append((path, payload)) or {
            "success": True, "data": {"markdown": TEXT, "metadata": {"title": "EISE", "sourceURL": LINK}}}
        [page] = fire.read_pages([LINK])
        self.assertEqual((page.url, page.title), (LINK, "EISE"))
        self.assertEqual([p for p, _ in sent], ["/extract", "/scrape"])


if __name__ == "__main__":
    unittest.main()
