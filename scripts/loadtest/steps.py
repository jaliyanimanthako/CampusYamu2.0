"""Step the number of students up, and stop by itself when the site struggles.
Use with: -f scripts/loadtest/locustfile.py,scripts/loadtest/steps.py

    LOADTEST_STEPS="10,20,40"     students at once, one step after another (default 10,25,50,100,150,200)
    LOADTEST_STEP_SECONDS=120     how long each step lasts (default 75)
    LOADTEST_SPAWN_RATE=1         new students a second when a step starts (default 10; 1 = arriving one by one)
    LOADTEST_MAX_FAIL=0.01        stop when more than this share of requests failed (after 50 requests)
    LOADTEST_MAX_P95_MS=5000      stop when the slowest 5% of the last ~10 seconds took longer than this
"""

import os

import gevent
from locust import LoadTestShape, events
from locust.runners import WorkerRunner

MAX_FAIL = float(os.environ.get("LOADTEST_MAX_FAIL", "0.01"))
MAX_P95_MS = float(os.environ.get("LOADTEST_MAX_P95_MS", "5000"))


class Steps(LoadTestShape):
    steps = [int(n) for n in os.environ.get("LOADTEST_STEPS", "10,25,50,100,150,200").split(",")]
    seconds = int(os.environ.get("LOADTEST_STEP_SECONDS", "75"))
    spawn_rate = float(os.environ.get("LOADTEST_SPAWN_RATE", "10"))

    def tick(self):
        step = int(self.get_run_time() // self.seconds)
        return (self.steps[step], self.spawn_rate) if step < len(self.steps) else None


def _guard(environment):
    while True:
        gevent.sleep(5)
        runner = environment.runner
        if runner is None or runner.state in ("stopped", "quitting"):
            return
        total = runner.stats.total
        why = None
        if total.num_requests >= 50 and total.fail_ratio > MAX_FAIL:
            why = f"{total.fail_ratio:.1%} of requests failed (limit {MAX_FAIL:.0%})"
        else:
            p95 = total.get_current_response_time_percentile(0.95) or 0
            if p95 > MAX_P95_MS:
                why = f"slowest 5% took {p95 / 1000:.1f}s (limit {MAX_P95_MS / 1000:.1f}s)"
        if why:
            print(f"\n*** STOPPED BY THE SAFETY RULE at {runner.user_count} students: {why} ***\n", flush=True)
            runner.quit()
            return


@events.init.add_listener
def _start_guard(environment, **_):
    if not isinstance(environment.runner, WorkerRunner):
        gevent.spawn(_guard, environment)
