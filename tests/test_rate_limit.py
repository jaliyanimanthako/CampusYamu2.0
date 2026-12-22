"""Requests per minute per student (api/rate_limit.py), with a fake clock."""

from __future__ import annotations

import unittest
from unittest import mock

from campusyamu.api.rate_limit import DEFAULTS, RateLimiter


class Clock:
    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


class RateLimiterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = Clock()
        self.limiter = RateLimiter({"busy": 3, "all": 0}, clock=self.clock)

    def test_up_to_the_limit_then_the_seconds_to_wait(self) -> None:
        self.assertEqual([self.limiter.hit("busy", "user:a") for _ in range(3)], [None, None, None])
        self.clock.now += 20
        self.assertEqual(self.limiter.hit("busy", "user:a"), 40)       # the first request frees up at 1060

    def test_the_window_slides(self) -> None:
        for step in (0, 10, 20):
            self.clock.now = 1000 + step
            self.assertIsNone(self.limiter.hit("busy", "user:a"))
        self.clock.now = 1060                                          # the request from 1000 has left the window
        self.assertIsNone(self.limiter.hit("busy", "user:a"))
        self.assertEqual(self.limiter.hit("busy", "user:a"), 10)       # the next to leave is from 1010

    def test_refused_requests_are_not_counted(self) -> None:
        for _ in range(3):
            self.limiter.hit("busy", "user:a")
        for _ in range(50):                                            # a script that keeps trying...
            self.assertIsNotNone(self.limiter.hit("busy", "user:a"))
        self.clock.now += 60                                           # ...is served again after one minute
        self.assertIsNone(self.limiter.hit("busy", "user:a"))

    def test_students_and_kinds_are_counted_apart(self) -> None:
        limiter = RateLimiter({"busy": 1, "all": 1}, clock=self.clock)
        self.assertIsNone(limiter.hit("busy", "user:a"))
        self.assertIsNotNone(limiter.hit("busy", "user:a"))
        self.assertIsNone(limiter.hit("busy", "user:b"))               # another student is not affected
        self.assertIsNone(limiter.hit("all", "user:a"))                # nor another kind for the same student

    def test_zero_or_unknown_kind_means_no_limit(self) -> None:
        self.assertTrue(all(self.limiter.hit("all", "user:a") is None for _ in range(1000)))
        self.assertIsNone(self.limiter.hit("unknown", "user:a"))

    def test_idle_students_are_forgotten(self) -> None:
        for name in ("a", "b", "c"):
            self.limiter.hit("busy", f"user:{name}")
        self.assertEqual(len(self.limiter._hits), 3)
        self.clock.now += 61
        self.limiter.hit("busy", "user:d")                             # a later request sweeps the idle ones
        self.assertEqual(list(self.limiter._hits), [("busy", "user:d")])

    def test_settings_and_defaults(self) -> None:
        self.assertEqual(RateLimiter().limits, DEFAULTS)
        values = {"api.rate_limit.busy_per_minute": 5, "api.rate_limit.all_per_minute": 0}
        with mock.patch("campusyamu.api.rate_limit.settings.get", side_effect=lambda key, default=None:
                        values.get(key, default)):
            self.assertEqual(RateLimiter.from_settings().limits, {"busy": 5, "all": 0})
        with mock.patch("campusyamu.api.rate_limit.settings.get", side_effect=lambda key, default=None: default):
            self.assertEqual(RateLimiter.from_settings().limits, {"busy": 20, "all": 120})


if __name__ == "__main__":
    unittest.main()
