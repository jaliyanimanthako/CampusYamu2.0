"""deploy/deploy.sh, the nightly server deploy, run against throwaway git repos.

Each test builds a bare "GitHub" repo with a uat/all branch, a "server" clone that the script deploys, and a "dev"
clone that pushes new commits. make, docker and sudo are fakes: make writes the health answer the script reads
through a file:// URL, so no Docker, network or root is needed and nothing real is touched.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "deploy" / "deploy.sh"

# The fake make. docker-up "starts" the app: it writes the health answer, bad when the checked-out code has an
# UNHEALTHY file, and fails when the code has a BROKEN file (or always, when the test sets FAKE_MAKE_ALWAYS_FAILS).
FAKE_MAKE = """#!/usr/bin/env bash
echo "$1 $(git rev-parse --short HEAD)" >> "$FAKE_LOG"
if [[ "$1" == docker-up ]]; then
    if [[ -e BROKEN || -e "$FAKE_MAKE_ALWAYS_FAILS" ]]; then echo "build failed" >&2; exit 2; fi
    if [[ -e UNHEALTHY ]]; then echo '{"ok":false}' > "$FAKE_HEALTH"; else echo '{"ok":true}' > "$FAKE_HEALTH"; fi
fi
"""
FAKE_DOCKER = '#!/usr/bin/env bash\necho "docker $*" >> "$FAKE_LOG"\n'
FAKE_FLOCK = "#!/usr/bin/env bash\nexit 0\n"   # only where flock is missing (macOS); Linux uses the real one


@unittest.skipUnless(shutil.which("bash") and shutil.which("git") and shutil.which("curl"), "needs bash, git, curl")
class DeployScriptTests(unittest.TestCase):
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
            "DEPLOY_DIR": str(self.server), "DEPLOY_MAKE": "make", "DEPLOY_SUDO": "",
            "DEPLOY_APP_UID": str(os.getuid()),
            "DEPLOY_HEALTH_URL": self.health.as_uri(), "DEPLOY_WEB_URL": self.web.as_uri(),
            "DEPLOY_HEALTH_TRIES": "1",
        }

        self.git(self.tmp, "init", "--quiet", "--bare", "--initial-branch=uat/all", str(self.origin))
        self.git(self.tmp, "clone", "--quiet", str(self.origin), str(self.dev))
        self.commit({".gitignore": "outputs/\n", "app.py": "v1\n", "data/cache/outlook.json": "{}\n",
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
        status = json.loads((self.server / "outputs/deploy/status.json").read_text())
        return run.returncode, run.stdout + run.stderr, status

    def head(self) -> str:
        return self.git(self.server, "rev-parse", "HEAD")

    def make_calls(self) -> list[str]:
        return [line.split()[0] for line in self.log.read_text().splitlines()] if self.log.exists() else []

    # -- the cases --------------------------------------------------------------------------------------------------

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
        history = (self.server / "outputs/deploy/history.log").read_text().splitlines()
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


if __name__ == "__main__":
    unittest.main()
