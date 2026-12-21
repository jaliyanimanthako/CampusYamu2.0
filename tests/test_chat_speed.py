"""Chat speed work: the chat answer's own Gemini thinking level (chat.thinking) and the first-word time
recorded on the streamed answer. No model or Langfuse server is called."""

from __future__ import annotations

import contextlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from campusyamu.core import chat_stream, llm, settings, tracing
from campusyamu.web.career_outlook import CareerOutlookStore
from campusyamu.web.course_chat import CourseChat

COURSE = {"course_code": "023", "uni_code": "023G", "course_name": "Architecture",
          "university": "University of Moratuwa", "details_block": 0}
PAYLOAD = {"model": "gemini-3.5-flash-lite", "max_output_tokens": 100, "input": [{"role": "user", "content": "hi"}]}


def with_settings(values: dict):
    real = settings.get
    return mock.patch.object(settings, "get", lambda key, default=None: values[key] if key in values
                             else real(key, default))


class ThinkingTests(unittest.TestCase):
    def test_the_override_applies_only_inside(self) -> None:
        with with_settings({"llm.gemini.thinking": "low"}):
            self.assertEqual(llm.gemini_request(PAYLOAD)["generationConfig"]["thinkingConfig"],
                             {"thinkingLevel": "low"})
            with llm.thinking("minimal"):
                self.assertEqual(llm.gemini_request(PAYLOAD)["generationConfig"]["thinkingConfig"],
                                 {"thinkingLevel": "minimal"})
            with llm.thinking(None):                                     # unset: the general setting
                self.assertEqual(llm.gemini_thinking(), "low")
            with llm.thinking(128):
                self.assertEqual(llm.gemini_request(PAYLOAD)["generationConfig"]["thinkingConfig"],
                                 {"thinkingBudget": 128})
            self.assertEqual(llm.gemini_thinking(), "low")               # back to normal afterwards

    def test_the_streamed_model_gets_it_too(self) -> None:
        seen = {}

        class Fake:
            def __init__(self, **kw):
                seen.update(kw)

        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "k"}), \
                mock.patch("langchain_google_genai.ChatGoogleGenerativeAI", Fake), \
                with_settings({"llm.gemini.thinking": "low"}), llm.thinking("minimal"):
            chat_stream.chat_model("chat", name="gemini")
        self.assertEqual(seen["thinking_config"], {"thinking_level": "minimal"})

    def test_only_the_chat_answer_uses_chat_thinking(self) -> None:
        """Both answer paths run with chat.thinking; the memory rewrite before them keeps llm.gemini.thinking."""

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        chat = CourseChat(use_search=False, model="m", outlooks=CareerOutlookStore(Path(tmp.name)))
        levels = []

        def answer(payload, *a, **k):
            levels.append(llm.gemini_thinking())
            return {"answer": "Yes [S1].", "status": "answered", "sources_used": ["S1"],
                    "start_career_research": False}

        with with_settings({"llm.gemini.thinking": "low", "chat.thinking": "minimal"}), \
                mock.patch.object(llm, "call_structured", answer), mock.patch.object(llm, "require_key", lambda *a: "k"):
            chat.ask("Is there an aptitude test?", COURSE, {}, [])
            self.assertEqual(llm.gemini_thinking(), "low")              # nothing leaks out of the answer call
        self.assertEqual(levels, ["minimal"])

        class Spy(GenericFakeChatModel):
            def stream(self, *a, **k):
                levels.append(llm.gemini_thinking())
                return super().stream(*a, **k)

        chat.stream_model = Spy(messages=iter([AIMessage(content='Yes [S1].\n<<meta {"status": "answered"}>>')]))
        with with_settings({"llm.gemini.thinking": "low", "chat.thinking": "minimal"}):
            chat.ask("Is there an aptitude test?", COURSE, {}, [], on_token=lambda piece: None)
        self.assertEqual(levels, ["minimal", "minimal"])
        chat.close()


class FirstWordTests(unittest.TestCase):
    def test_the_first_word_is_marked_once(self) -> None:
        events = []

        class Gen:
            def first_token(self):
                events.append("first")

            def done(self, *a, **k):
                events.append("done")

        @contextlib.contextmanager
        def generation(*a, **k):
            yield Gen()

        model = GenericFakeChatModel(messages=iter([AIMessage(content="one two three")]))
        pieces = []
        with mock.patch.object(tracing, "generation", generation):
            chat_stream.stream_text([{"role": "user", "content": "q"}],
                                    lambda p: (events.append("piece") if not pieces else None, pieces.append(p)),
                                    model=model)
        self.assertEqual(events[:2], ["first", "piece"])                # marked before the student gets it
        self.assertEqual(events.count("first"), 1)
        self.assertEqual(events[-1], "done")

    def test_first_token_sets_completion_start_time(self) -> None:
        updates = []

        class Obs:
            def update(self, **fields):
                updates.append(fields)

        tracing.Generation(Obs(), "m").first_token()
        self.assertIn("completion_start_time", updates[0])
        self.assertIsNotNone(updates[0]["completion_start_time"].tzinfo)


if __name__ == "__main__":
    unittest.main()
