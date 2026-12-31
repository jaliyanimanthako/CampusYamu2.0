"""Chat latency work: the rewrite's own thinking level, the recall running while the limits are checked, and the
turn saved after the answer is sent. Nothing real is called."""

from __future__ import annotations

import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from campusyamu.api.service import AdvisorService
from campusyamu.core import llm, settings
from campusyamu.memory import ChatMemory, MemoryStore
from campusyamu.memory.chat_memory import Recall
from campusyamu.web.career_outlook import CareerOutlookStore
from campusyamu.web.course_chat import CourseChat

COURSE = {"course_code": "023", "uni_code": "023G", "course_name": "Architecture",
          "university": "University of Moratuwa", "details_block": 0}


def with_settings(values: dict):
    real = settings.get
    return mock.patch.object(settings, "get", lambda key, default=None: values[key] if key in values
                             else real(key, default))


class RewriteThinkingTests(unittest.TestCase):
    def test_only_the_rewrite_uses_its_own_level(self) -> None:
        levels = {}

        def caller(payload):
            name = payload["text"]["format"]["name"]
            levels[name] = llm.gemini_thinking()
            return {"question": "Is there an aptitude test?"} if name == "standalone_question" else {"summary": "s"}

        memory = ChatMemory(MemoryStore(Path(tempfile.mkdtemp()) / "m.db"), model="m", caller=caller, background=False)
        recall = Recall(turns=[{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}])
        with with_settings({"llm.gemini.thinking": "low", "memory.rewrite_thinking": "minimal"}):
            memory.standalone_question("when is it?", recall, COURSE)
            memory._summarize({**COURSE, "summary": ""}, [{"role": "user", "content": "x"}])
            self.assertEqual(llm.gemini_thinking(), "low")          # nothing leaks out of the call
        self.assertEqual(levels, {"standalone_question": "minimal", "conversation_summary": "low"})
        memory.close()

    def test_empty_setting_keeps_the_general_level(self) -> None:
        seen = []
        memory = ChatMemory(MemoryStore(Path(tempfile.mkdtemp()) / "m.db"), model="m", background=False,
                            caller=lambda p: seen.append(llm.gemini_thinking()) or {"question": "q?"})
        with with_settings({"llm.gemini.thinking": "low", "memory.rewrite_thinking": ""}):
            memory.standalone_question("when is it?", Recall(summary="about aptitude"), COURSE)
        self.assertEqual(seen, ["low"])


class SaveInTheBackgroundTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = MemoryStore(Path(tmp.name) / "m.db")
        self.memory = ChatMemory(self.store, model="m", caller=lambda p: {}, background=True, facts_every=99,
                                 summarize_every=99)
        self.addCleanup(self.memory.close)

    def slow_writes(self, delay=0.4):
        real = self.store.add_messages

        def slow(*a, **k):
            time.sleep(delay)
            return real(*a, **k)

        patcher = mock.patch.object(self.store, "add_messages", slow)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_saving_does_not_block_and_the_next_recall_sees_it(self) -> None:
        self.slow_writes()
        start = time.perf_counter()
        self.memory.save_turn_soon("u", COURSE, "question one", "answer one", [])
        self.assertLess(time.perf_counter() - start, 0.2)           # back at once
        recall = self.memory.recall("u", "023G")                    # waits for the save, then reads it
        self.assertEqual([t["content"] for t in recall.turns], ["question one", "answer one"])

    def test_turns_of_one_student_stay_in_order(self) -> None:
        self.slow_writes(0.2)
        for i in range(3):
            self.memory.save_turn_soon("u", COURSE, f"q{i}", f"a{i}", [])
        recall = self.memory.recall("u", "023G")
        self.assertEqual([t["content"] for t in recall.turns], ["q0", "a0", "q1", "a1", "q2", "a2"][-6:])

    def test_a_failed_save_is_logged_and_recall_still_works(self) -> None:
        with mock.patch.object(self.store, "add_messages", side_effect=RuntimeError("db down")), \
                self.assertLogs("campusyamu.memory.chat_memory", "WARNING") as logs:
            self.memory.save_turn_soon("u", COURSE, "q", "a", [])
            recall = self.memory.recall("u", "023G")
        self.assertEqual(recall.turns, [])
        self.assertIn("saving a chat turn failed", logs.output[0])

    def test_without_background_threads_it_saves_at_once(self) -> None:
        memory = ChatMemory(self.store, model="m", caller=lambda p: {}, background=False)
        memory.save_turn_soon("v", COURSE, "q", "a", [])
        self.assertEqual(len(memory.recall("v", "023G").turns), 2)

    def test_the_chat_saves_through_it_and_returns_before_the_write_ends(self) -> None:
        self.slow_writes()
        tmp = tempfile.mkdtemp()
        chat = CourseChat(use_search=False, model="m", outlooks=CareerOutlookStore(Path(tmp)), memory=self.memory)
        chat._call = lambda payload: {"answer": "Yes [S1].", "sources_used": ["S1"], "status": "answered",
                                      "start_career_research": False}
        start = time.perf_counter()
        result = chat.ask("Is there an aptitude test?", COURSE, {}, [], user_id="u")
        self.assertLess(time.perf_counter() - start, 0.3)
        self.assertFalse([n for n in result["notes"] if "memory" in n])
        self.assertEqual(len(self.memory.recall("u", "023G").turns), 2)       # arrived by the next question


class RecallDuringLimitsTests(unittest.TestCase):
    def service(self, over=None):
        recall_started = threading.Event()
        calls = SimpleNamespace(order=[], future=None)

        def recall(user_id, uni_code):
            calls.order.append("recall")
            recall_started.set()
            return Recall()

        class Limits:
            def check(_, user_id, action):
                calls.order.append("limits")
                calls.overlapped = recall_started.wait(2)       # the recall must already be running
                return over

            def record(_, user_id, action):
                return {"used": 1, "limit": 2}

        class Chat:
            memory = SimpleNamespace()

            def ask(_, question, course, student, history, user_id=None, on_token=None, recall_future=None):
                calls.future = recall_future
                return {"answer": "ok", "status": "answered", "sources": [], "notes": [], "model": "m",
                        "career_research": False, "start_career_research": False}

        svc = object.__new__(AdvisorService)
        svc.options = {"llm_available": True}
        svc.course_names = set()
        svc.memory = SimpleNamespace(recall=recall)
        svc.chat, svc.limits = Chat(), Limits()
        svc.career_jobs = SimpleNamespace(for_chat=lambda course, uni_code: {"state": "not_started"})
        svc._io = ThreadPoolExecutor(2)
        self.addCleanup(svc._io.shutdown)
        svc.career = lambda name: None
        svc._paused = lambda feature: None
        return svc, calls

    def test_the_recall_runs_while_the_limits_are_checked(self) -> None:
        svc, calls = self.service()
        status, data = svc.ask({"question": "q", "course": COURSE}, "u")
        self.assertEqual(status, 200)
        self.assertTrue(calls.overlapped)
        self.assertEqual(calls.order[0], "recall")
        self.assertEqual(calls.future.result(1).turns, [])             # the chat gets the same recall

    def test_over_the_limit_still_refuses_and_never_asks(self) -> None:
        svc, calls = self.service(over="Daily limit reached")
        status, data = svc.ask({"question": "q", "course": COURSE}, "u")
        self.assertEqual(status, 429)
        self.assertIsNone(calls.future)

    def test_signed_out_has_no_recall(self) -> None:
        svc, calls = self.service()
        svc.ask({"question": "q", "course": COURSE}, None)
        self.assertNotIn("recall", calls.order)


class ChatUsesThePrefetchedRecallTests(unittest.TestCase):
    def test_ask_does_not_recall_again(self) -> None:
        from concurrent.futures import Future

        memory = mock.Mock()
        memory.recall.side_effect = AssertionError("recalled twice")
        memory.standalone_question.side_effect = lambda q, r, c: q
        chat = CourseChat(use_search=False, model="m", outlooks=CareerOutlookStore(Path(tempfile.mkdtemp())),
                          memory=memory)
        chat._call = lambda payload: {"answer": "Yes [S1].", "sources_used": ["S1"], "status": "answered",
                                      "start_career_research": False}
        future = Future()
        future.set_result(Recall(turns=[{"role": "user", "content": "earlier"}]))
        result = chat.ask("Is there an aptitude test?", COURSE, {}, [], user_id="u", recall_future=future)
        self.assertFalse([n for n in result["notes"] if "memory" in n])
        memory.recall.assert_not_called()
        self.assertEqual(memory.standalone_question.call_args[0][1].turns[0]["content"], "earlier")

    def test_a_failed_prefetch_answers_without_memory(self) -> None:
        from concurrent.futures import Future

        chat = CourseChat(use_search=False, model="m", outlooks=CareerOutlookStore(Path(tempfile.mkdtemp())),
                          memory=mock.Mock())
        chat._call = lambda payload: {"answer": "Yes.", "sources_used": [], "status": "answered",
                                      "start_career_research": False}
        future = Future()
        future.set_exception(RuntimeError("db down"))
        result = chat.ask("Is there an aptitude test?", COURSE, {}, [], user_id="u", recall_future=future)
        self.assertIn("chat memory unavailable", result["notes"][0])


if __name__ == "__main__":
    unittest.main()
