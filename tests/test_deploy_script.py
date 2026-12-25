"""deploy/ (deploy.sh, check.py and request.py: the nightly deploy and the admin panel's button), run against
throwaway git repos.

Each test builds a bare "GitHub" repo with a uat/all branch, a "server" clone that the script deploys, and a "dev"
clone that pushes new commits. make, docker and sudo are fakes: make writes the health answer the script reads
through a file:// URL, so no Docker, network or root is needed and nothing real is touched.
"""

from __future__ import annotations

import fcntl
import json
import os
import shutil
import subprocess
import sys
import signal
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[1] / "deploy"
SCRIPT = DEPLOY / "deploy.sh"

# The fake make. docker-up "starts" the app: it writes the health answer, bad when the checked-out code has an
# UNHEALTHY file, and fails when the code has a BROKEN file (or always, when the test sets FAKE_MAKE_ALWAYS_FAILS).
FAKE_MAKE = """#!/usr/bin/env bash
echo "$1 $(git rev-parse --short HEAD)" >> "$FAKE_LOG"
cat deploy/state/running.json >> "$FAKE_LOG.steps"
if [[ "$1" == docker-up ]]; then
    if [[ -e "$FAKE_MAKE_HANGS" ]]; then touch "$FAKE_MAKE_HANGS.now"; sleep 30; fi
    if [[ -e BROKEN || -e "$FAKE_MAKE_ALWAYS_FAILS" ]]; then echo "build failed" >&2; exit 2; fi
    if [[ -e UNHEALTHY ]]; then echo '{"ok":false}' > "$FAKE_HEALTH"; else echo '{"ok":true}' > "$FAKE_HEALTH"; fi
fi
"""
FAKE_DOCKER = '#!/usr/bin/env bash\necho "docker $*" >> "$FAKE_LOG"\n'
FAKE_FLOCK = "#!/usr/bin/env bash\nexit 0\n"   # only where flock is missing (macOS); Linux uses the real one


@unittest.skipUnless(shutil.which("bash") and shutil.which("git") and shutil.which("curl"), "needs bash, git, curl")
class ServerRepos(unittest.TestCase):
    """The fake GitHub, server and dev repos, and the fake tools."""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="deploy-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.origin, self.server, self.dev = self.tmp / "origin.git", self.tmp / "server", self.tmp / "dev"
        self.log, self.health = self.tmp / "make.log", self.tmp / "health.json"
        self.web = self.tmp / "config.js"
        self.web.write_text("window.CAMPUSYAMU = {};\n")

        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        for name, body in (("make", FAKE_MAKE), ("docker", FAKE_DOCKER)) + (
                (("flock", FAKE_FLOCK),) if shutil.which("flock") is None else ()):
            (bin_dir / name).write_text(body)
            (bin_dir / name).chmod(0o755)

        self.env = {
            **{k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "DEPLOY_"))},
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
            "FAKE_LOG": str(self.log), "FAKE_HEALTH": str(self.health),
            "FAKE_MAKE_ALWAYS_FAILS": str(self.tmp / "make-always-fails"),
            "FAKE_MAKE_HANGS": str(self.tmp / "make-hangs"),
            "DEPLOY_DIR": str(self.server), "DEPLOY_MAKE": "make", "DEPLOY_SUDO": "",
            "DEPLOY_APP_UID": str(os.getuid()),
            "DEPLOY_HEALTH_URL": self.health.as_uri(), "DEPLOY_WEB_URL": self.web.as_uri(),
            "DEPLOY_HEALTH_TRIES": "1",
        }

        self.git(self.tmp, "init", "--quiet", "--bare", "--initial-branch=uat/all", str(self.origin))
        self.git(self.tmp, "clone", "--quiet", str(self.origin), str(self.dev))
        self.commit({".gitignore": "outputs/\ndeploy/state/\n", "app.py": "v1\n", "data/cache/outlook.json": "{}\n",
                     "data/processed/courses.csv": "a\n"}, "first")
        self.git(self.tmp, "clone", "--quiet", "--branch", "uat/all", str(self.origin), str(self.server))
        self.health.write_text('{"ok":true}\n')            # the first version is "running"

    # -- helpers ----------------------------------------------------------------------------------------------------

    def git(self, cwd: Path, *args: str) -> str:
        return subprocess.run(["git", *args], cwd=cwd, env=self.env, check=True, capture_output=True,
                              text=True).stdout.strip()

    def commit(self, files: dict[str, str | None], message: str) -> str:
        """Commit on dev (None deletes a file) and push it to the fake GitHub; returns the commit id."""
        for name, text in files.items():
            path = self.dev / name
            if text is None:
                self.git(self.dev, "rm", "--quiet", name)
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
            self.git(self.dev, "add", name)
        self.git(self.dev, "commit", "--quiet", "-m", message)
        self.git(self.dev, "push", "--quiet", "origin", "HEAD:uat/all")
        return self.git(self.dev, "rev-parse", "HEAD")

    def deploy(self) -> tuple[int, str, dict]:
        run = subprocess.run(["bash", str(SCRIPT)], env=self.env, capture_output=True, text=True, timeout=60)
        status = json.loads((self.server / "deploy/state/status.json").read_text())
        return run.returncode, run.stdout + run.stderr, status

    def head(self) -> str:
        return self.git(self.server, "rev-parse", "HEAD")

    def make_calls(self) -> list[str]:
        return [line.split()[0] for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def state(self, name: str) -> dict:
        return json.loads((self.server / "deploy/state" / name).read_text())


class DeployScriptTests(ServerRepos):

    def test_nothing_new_does_nothing(self) -> None:
        before = self.head()
        code, out, status = self.deploy()
        self.assertEqual(code, 0, out)
        self.assertEqual(status["status"], "up_to_date")
        self.assertEqual(self.head(), before)
        self.assertEqual(self.make_calls(), [])                # no rebuild, no restart

    def test_a_new_commit_is_deployed(self) -> None:
        before = self.head()
        new = self.commit({"app.py": "v2\n"}, "second")
        code, out, status = self.deploy()
        self.assertEqual(code, 0, out)
        self.assertEqual(status["status"], "deployed")
        self.assertEqual((status["from"], status["to"], status["branch"]), (before, new, "uat/all"))
        self.assertEqual(self.head(), new)
        self.assertEqual(self.make_calls(), ["docker-up", "docker"])   # no seed: the course data did not change
        history = (self.server / "deploy/state/history.log").read_text().splitlines()
        self.assertEqual(history[-1].split("\t")[1:4], ["deployed", before[:9], new[:9]])

    def test_course_data_change_refills_neo4j_after_the_rebuild(self) -> None:
        new = self.commit({"data/processed/courses.csv": "a\nb\n"}, "new cut-offs")
        code, out, status = self.deploy()
        self.assertEqual(code, 0, out)
        self.assertEqual(status["status"], "deployed")
        self.assertEqual(self.head(), new)
        self.assertEqual(self.make_calls()[:2], ["docker-up", "docker-seed"])

    def test_unhealthy_version_is_rolled_back(self) -> None:
        before = self.head()
        self.commit({"UNHEALTHY": "x\n"}, "bad")
        code, out, status = self.deploy()
        self.assertEqual(code, 1, out)
        self.assertEqual(status["status"], "rolled_back")
        self.assertEqual(self.head(), before)
        self.assertFalse((self.server / "UNHEALTHY").exists())
        self.assertEqual(self.make_calls(), ["docker-up", "docker-up"])    # new, then the old one again
        self.assertEqual(json.loads(self.health.read_text()), {"ok": True})  # the old version answers

    def test_failed_build_is_rolled_back_and_retried_the_next_night(self) -> None:
        before = self.head()
        new = self.commit({"BROKEN": "x\n"}, "does not build")
        self.assertEqual(self.deploy()[2]["status"], "rolled_back")
        self.assertEqual(self.head(), before)
        self.commit({"BROKEN": None}, "fixed")                  # the fix lands; the next run deploys it
        code, out, status = self.deploy()
        self.assertEqual(code, 0, out)
        self.assertEqual(status["status"], "deployed")
        self.assertNotEqual(self.head(), new)

    def test_failed_when_the_old_version_does_not_start_either(self) -> None:
        self.commit({"app.py": "v2\n"}, "second")
        (self.tmp / "make-always-fails").touch()
        code, out, status = self.deploy()
        self.assertEqual(code, 1, out)
        self.assertEqual(status["status"], "failed")

    def test_server_change_to_a_file_the_update_touches_blocks_it(self) -> None:
        before = self.head()
        (self.server / "data/cache/outlook.json").write_text('{"written": "by the app"}\n')
        self.commit({"data/cache/outlook.json": '{"new": 1}\n'}, "new outlook")
        code, out, status = self.deploy()
        self.assertEqual(code, 1, out)
        self.assertEqual(status["status"], "blocked")
        self.assertIn("data/cache/outlook.json", status["message"])
        self.assertEqual(self.head(), before)
        self.assertIn("by the app", (self.server / "data/cache/outlook.json").read_text())   # left as it was
        self.assertEqual(self.make_calls(), [])

    def test_untracked_server_file_in_the_way_blocks_it(self) -> None:
        (self.server / "notes.txt").write_text("mine\n")
        self.commit({"notes.txt": "theirs\n"}, "adds notes")
        code, out, status = self.deploy()
        self.assertEqual(status["status"], "blocked")
        self.assertIn("notes.txt", status["message"])
        self.assertEqual((self.server / "notes.txt").read_text(), "mine\n")

    def test_server_change_elsewhere_does_not_block(self) -> None:
        (self.server / "data/cache/outlook.json").write_text('{"written": "by the app"}\n')
        new = self.commit({"app.py": "v2\n"}, "second")
        code, out, status = self.deploy()
        self.assertEqual(code, 0, out)
        self.assertEqual(status["status"], "deployed")
        self.assertEqual(self.head(), new)
        self.assertIn("by the app", (self.server / "data/cache/outlook.json").read_text())   # kept

    def test_wrong_branch_on_the_server_blocks_it(self) -> None:
        self.git(self.server, "checkout", "--quiet", "-b", "experiment")
        self.commit({"app.py": "v2\n"}, "second")
        code, out, status = self.deploy()
        self.assertEqual(code, 1, out)
        self.assertEqual(status["status"], "blocked")
        self.assertIn("experiment", status["message"])
        self.assertEqual(self.make_calls(), [])

    def test_rewritten_history_blocks_it(self) -> None:
        before = self.head()
        self.git(self.dev, "checkout", "--quiet", "--orphan", "rewritten")
        self.git(self.dev, "commit", "--quiet", "-m", "unrelated")
        self.git(self.dev, "push", "--quiet", "--force", "origin", "HEAD:uat/all")
        code, out, status = self.deploy()
        self.assertEqual(code, 1, out)
        self.assertEqual(status["status"], "blocked")
        self.assertEqual(self.head(), before)

    def test_each_step_is_reported_while_it_runs_and_cleared_after(self) -> None:
        new = self.commit({"data/processed/courses.csv": "a\nb\n", "UNHEALTHY": "x\n"}, "bad data")
        self.deploy()
        steps = json.loads("[" + (self.tmp / "make.log.steps").read_text().replace("}{", "},{") + "]")
        self.assertEqual([s["step"] for s in steps], ["building", "refilling"] + ["rolling_back"] * 2)
        self.assertEqual({s["to"] for s in steps}, {new})
        self.assertEqual(len({s["started_at"] for s in steps}), 1)
        self.assertFalse((self.server / "deploy/state/running.json").exists())

    def cut_off(self, how: signal.Signals) -> None:
        """Start a deploy and end it, with everything it started, while it builds (as systemd or a power cut does)."""
        hang = self.tmp / "make-hangs"
        hang.touch()
        run = subprocess.Popen(["bash", str(SCRIPT)], env=self.env, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, start_new_session=True)
        deadline = time.monotonic() + 20
        while not Path(f"{hang}.now").exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        os.killpg(run.pid, how)
        run.wait(20)
        hang.unlink()

    def test_a_stopped_deploy_says_so_and_the_next_one_finishes_it(self) -> None:
        before, new = self.head(), self.commit({"app.py": "v2\n"}, "second")
        self.cut_off(signal.SIGTERM)
        status = self.state("status.json")
        self.assertEqual((status["status"], status["from"], status["to"]), ("failed", before, new))
        self.assertFalse((self.server / "deploy/state/running.json").exists())
        self.log.unlink()
        _, out, status = self.deploy()
        self.assertEqual((status["status"], self.head()), ("deployed", new), out)
        self.assertEqual(self.make_calls()[0], "docker-up")                    # built, not "nothing new"

    def test_after_a_power_cut_the_next_deploy_finishes_it(self) -> None:
        new = self.commit({"app.py": "v2\n"}, "second")
        self.cut_off(signal.SIGKILL)
        self.assertTrue((self.server / "deploy/state/running.json").exists())
        self.log.unlink()
        subprocess.run([sys.executable, str(DEPLOY / "check.py")], env=self.env, check=True, capture_output=True)
        self.assertEqual(self.state("pending.json")["commit_count"], 1)        # the new code is here but not running
        _, out, status = self.deploy()
        self.assertEqual((status["status"], self.head()), ("deployed", new), out)
        self.assertEqual(self.make_calls()[0], "docker-up")
        self.assertEqual(sorted(p.name for p in (self.server / "deploy/state").iterdir()),
                         [".lock", "history.log", "pending.json", "status.json"])   # nothing left over

    def test_what_is_new_is_refreshed_after_a_deploy(self) -> None:
        new = self.commit({"app.py": "v2\n"}, "second")
        self.deploy()
        pending = self.state("pending.json")
        self.assertTrue(pending["up_to_date"])
        self.assertEqual(pending["server"]["commit"], new)


class CheckTests(ServerRepos):
    def check(self) -> tuple[int, dict]:
        run = subprocess.run([sys.executable, str(DEPLOY / "check.py")], env=self.env, capture_output=True, text=True,
                             timeout=60)
        self.out = run.stdout + run.stderr
        return run.returncode, self.state("pending.json")

    def test_nothing_new(self) -> None:
        code, found = self.check()
        self.assertEqual((code, found["up_to_date"], found["commits"], found["error"]), (0, True, [], None), self.out)

    def test_lists_the_new_commits_newest_first_and_changes_nothing(self) -> None:
        before = self.head()
        self.commit({"app.py": "v2\n"}, "second")
        new = self.commit({"app.py": "v3\n"}, 'third: "quotes" and සිංහල')
        code, found = self.check()
        self.assertEqual(code, 0, self.out)
        self.assertEqual([c["title"] for c in found["commits"]], ['third: "quotes" and සිංහල', "second"])
        self.assertEqual((found["server"]["commit"], found["newest"]["commit"]), (before, new))
        self.assertEqual((found["commit_count"], found["files_changed"], found["up_to_date"]), (2, 1, False))
        self.assertEqual(found["by_hand"], {"migrations": [], "settings": [], "systemd": []})
        self.assertFalse(found["refills_neo4j"] or found["longer_build"])
        self.assertEqual(self.head(), before)
        self.assertEqual(self.make_calls(), [])

    def test_says_what_must_be_done_by_hand_and_what_takes_longer(self) -> None:
        self.commit({"supabase/migrations/2026_lists.sql": "x\n", "supabase/README.md": "x\n",
                     "config/settings.example.yaml": "x\n", "deploy/systemd/a.timer": "x\n", "uv.lock": "x\n",
                     "data/processed/courses.csv": "b\n"}, "much")
        _, found = self.check()
        self.assertEqual(found["by_hand"], {"migrations": ["supabase/migrations/2026_lists.sql"],
                                            "settings": ["config/settings.example.yaml"],
                                            "systemd": ["deploy/systemd/a.timer"]})
        self.assertTrue(found["refills_neo4j"] and found["longer_build"])

    def test_github_out_of_reach_is_reported(self) -> None:
        self.origin.rename(self.tmp / "gone.git")
        code, found = self.check()
        self.assertEqual(code, 1)
        self.assertIn("GitHub", found["error"])

    def test_leaves_a_running_deploy_alone(self) -> None:
        self.check()
        with open(self.server / "deploy/state/.lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.commit({"app.py": "v2\n"}, "second")
            code, found = self.check()
        self.assertEqual((code, found["up_to_date"]), (0, True))          # not refreshed
        self.assertIn("a deploy is running", self.out)


class RequestTests(ServerRepos):
    """What the admin API may ask for through outputs/deploy/request.json."""

    def setUp(self) -> None:
        super().setUp()
        self.file = self.server / "outputs/deploy/request.json"
        self.file.parent.mkdir(parents=True)

    def ask(self, **request) -> int:
        self.file.write_text(json.dumps({"at": datetime.now(timezone.utc).isoformat(), **request}))
        return self.run_request()

    def run_request(self) -> int:
        run = subprocess.run([sys.executable, str(DEPLOY / "request.py")], env=self.env, capture_output=True, text=True,
                             timeout=60)
        self.out = run.stdout + run.stderr
        self.assertFalse(os.path.lexists(self.file), "the request must be gone, or the watcher starts it again")
        return run.returncode

    def test_deploys_the_commit_the_admin_saw(self) -> None:
        new = self.commit({"app.py": "v2\n"}, "second")
        self.assertEqual(self.ask(action="deploy", commit=new, by="admin@example.invalid"), 0, self.out)
        self.assertEqual(self.head(), new)
        self.assertEqual((self.state("status.json")["status"], self.state("status.json")["by"]),
                         ("deployed", "admin@example.invalid"))
        history = (self.server / "deploy/state/history.log").read_text().splitlines()
        self.assertEqual(history[-1].split("\t")[-1], "admin@example.invalid")

    def test_a_newer_commit_than_the_one_seen_is_not_deployed(self) -> None:
        before, seen = self.head(), self.commit({"app.py": "v2\n"}, "second")
        self.commit({"app.py": "v3\n"}, "merged a moment later")
        self.assertEqual(self.ask(action="deploy", commit=seen), 1, self.out)
        self.assertEqual(self.state("status.json")["status"], "blocked")
        self.assertIn("check for changes again", self.state("status.json")["message"])
        self.assertEqual((self.head(), self.make_calls()), (before, []))
        self.assertEqual(self.state("pending.json")["commit_count"], 2)   # the card now shows both

    def test_check(self) -> None:
        self.commit({"app.py": "v2\n"}, "second")
        self.assertEqual(self.ask(action="check"), 0, self.out)
        self.assertEqual(self.state("pending.json")["commit_count"], 1)
        self.assertEqual(self.make_calls(), [])

    def test_an_old_deploy_request_only_checks(self) -> None:
        new = self.commit({"app.py": "v2\n"}, "second")
        for at in ((datetime.now(timezone.utc) - timedelta(hours=2)).isoformat(), "2026-12-25T10:00:00", None):
            self.assertEqual(self.ask(action="deploy", commit=new, at=at), 0, self.out)
            self.assertEqual(self.make_calls(), [], at)
        self.assertEqual(self.state("pending.json")["commit_count"], 1)

    def test_anything_else_is_dropped(self) -> None:
        before = self.head()
        self.commit({"app.py": "v2\n"}, "second")
        for request in ({"action": "deploy"}, {"action": "deploy", "commit": "uat/all"}, {"action": "deploy", "commit": "HEAD"},
                        {"action": "deploy", "commit": "$(touch pwned)"}, {"action": "rm"}, {}):
            self.assertEqual(self.ask(**request), 1, request)
        for text in ("", "not json", "[]", '"deploy"'):
            self.file.write_text(text)
            self.assertEqual(self.run_request(), 1, text)
        self.assertEqual((self.head(), self.make_calls()), (before, []))

    def test_a_link_is_not_followed(self) -> None:
        new = self.commit({"app.py": "v2\n"}, "second")
        real = self.tmp / "elsewhere.json"
        real.write_text(json.dumps({"action": "deploy", "commit": new, "at": datetime.now(timezone.utc).isoformat()}))
        self.file.symlink_to(real)
        self.assertEqual(self.run_request(), 1, self.out)
        self.assertTrue(real.exists())
        self.assertEqual(self.make_calls(), [])

    def test_a_folder_in_its_place_is_removed(self) -> None:
        (self.file / "x").mkdir(parents=True)
        self.assertEqual(self.run_request(), 1)


if __name__ == "__main__":
    unittest.main()
