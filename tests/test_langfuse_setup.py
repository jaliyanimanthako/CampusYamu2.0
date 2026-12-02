"""The bundled Langfuse: `make langfuse-secrets` (core/langfuse_setup.py), the safety of docker/langfuse.yml, and the
connection check in the admin set-up (core/tracing.connection). Temporary folders only; nothing is started."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import stat
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import yaml

from campusyamu.core import langfuse_setup, tracing
from campusyamu.core.paths import PROJECT_ROOT


class SecretsTests(unittest.TestCase):
    def test_generated_values(self) -> None:
        v = langfuse_setup.generate("me@example.lk")
        self.assertRegex(v["LANGFUSE_INIT_PROJECT_PUBLIC_KEY"], r"^pk-lf-[0-9a-f-]{36}$")
        self.assertRegex(v["LANGFUSE_INIT_PROJECT_SECRET_KEY"], r"^sk-lf-[0-9a-f-]{36}$")
        self.assertRegex(v["ENCRYPTION_KEY"], r"^[0-9a-f]{64}$")
        self.assertIn(f":{v['POSTGRES_PASSWORD']}@langfuse-postgres:5432/", v["DATABASE_URL"])
        self.assertEqual(v["MINIO_ROOT_PASSWORD"], v["LANGFUSE_S3_EVENT_UPLOAD_SECRET_ACCESS_KEY"])
        self.assertEqual(v["MINIO_ROOT_PASSWORD"], v["LANGFUSE_S3_MEDIA_UPLOAD_SECRET_ACCESS_KEY"])
        self.assertEqual((v["LANGFUSE_INIT_ORG_ID"], v["LANGFUSE_INIT_PROJECT_ID"]), ("campusyamu", "campusyamu"))
        self.assertNotEqual(langfuse_setup.generate("x@y.lk")["SALT"], v["SALT"])          # fresh every time
        self.assertNotIn('"', langfuse_setup.render(v))                                    # unquoted, as documented

    def test_setup_writes_both_files_and_refuses_to_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".env").write_text("OPENAI_API_KEY=keep-me\nLANGFUSE_PUBLIC_KEY=pk-old\n# LANGFUSE_HOST=commented\n"
                                       "LANGFUSE_HOST_DOCKER=http://host.docker.internal:3000\n")
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(langfuse_setup.main(["--email", "me@example.lk"], root=root), 0)
            secrets_file = root / ".env.langfuse"
            self.assertEqual(stat.S_IMODE(secrets_file.stat().st_mode), 0o600)
            values = dict(line.split("=", 1) for line in secrets_file.read_text().splitlines()
                          if line and not line.startswith("#"))
            env = (root / ".env").read_text()
            self.assertIn("OPENAI_API_KEY=keep-me", env)                                   # the rest is kept
            self.assertIn(f"LANGFUSE_PUBLIC_KEY={values['LANGFUSE_INIT_PROJECT_PUBLIC_KEY']}", env)
            self.assertIn(f"LANGFUSE_SECRET_KEY={values['LANGFUSE_INIT_PROJECT_SECRET_KEY']}", env)
            self.assertIn("LANGFUSE_HOST_DOCKER=http://langfuse-web:3000", env)
            self.assertIn("LANGFUSE_HOST=http://localhost:3000", env)
            self.assertIn("# LANGFUSE_HOST=commented", env)                                # comments untouched
            self.assertEqual(env.count("LANGFUSE_PUBLIC_KEY="), 1)
            backups = list(root.glob(".env.bak-langfuse-*"))
            self.assertEqual(len(backups), 1)
            self.assertIn("pk-old", backups[0].read_text())
            self.assertIn(values["LANGFUSE_INIT_USER_PASSWORD"], out.getvalue())          # shown once
            with contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(langfuse_setup.main([], root=root), 2)                     # kept: data is locked to it
            self.assertIn("exists already", err.getvalue())
            self.assertEqual(secrets_file.read_text().count(values["SALT"]), 1)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(langfuse_setup.main(["--force"], root=root), 0)
            self.assertNotIn(values["SALT"], secrets_file.read_text())


class ComposeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.text = (PROJECT_ROOT / "docker" / "langfuse.yml").read_text()
        self.spec = yaml.safe_load(self.text)

    def test_no_default_secrets(self) -> None:
        for weak in ("CHANGEME", "mysecret", "miniosecret", "myredissecret", "postgres:postgres", "mysalt",
                     "0000000000000000"):
            self.assertNotIn(weak, self.text)

    def test_everything_behind_the_profile_and_this_machine(self) -> None:
        services = self.spec["services"]
        self.assertEqual(set(services), {"langfuse-web", "langfuse-worker", "langfuse-clickhouse", "langfuse-minio",
                                         "langfuse-redis", "langfuse-postgres"})
        for name, svc in services.items():
            self.assertEqual(svc.get("profiles"), ["langfuse"], name)
            for port in svc.get("ports") or []:
                self.assertTrue(str(port).startswith("127.0.0.1:"), (name, port))
        self.assertEqual(sorted(n for n, s in services.items() if s.get("ports")), ["langfuse-minio", "langfuse-web"])
        self.assertEqual(services["langfuse-web"]["environment"]["AUTH_DISABLE_SIGNUP"], "true")
        self.assertEqual(services["langfuse-web"]["environment"]["TELEMETRY_ENABLED"], "false")
        # the health check calls 127.0.0.1, so the server must listen there too
        self.assertEqual(services["langfuse-web"]["environment"]["HOSTNAME"], "0.0.0.0")
        self.assertIn("127.0.0.1:3000", str(services["langfuse-web"]["healthcheck"]["test"]))

    def test_the_apis_reach_it_on_the_docker_network(self) -> None:
        main = (PROJECT_ROOT / "docker-compose.yml").read_text()
        self.assertIn("path: docker/langfuse.yml", main)
        self.assertIn("${LANGFUSE_HOST_DOCKER:-http://langfuse-web:3000}", main)
        self.assertIn(".env.langfuse", (PROJECT_ROOT / ".gitignore").read_text().replace(".env.*", ".env.langfuse"))


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class ConnectionTests(unittest.TestCase):
    def test_without_keys(self) -> None:
        with mock.patch.dict(os.environ, {"LANGFUSE_PUBLIC_KEY": "", "LANGFUSE_SECRET_KEY": "",
                                          "LANGFUSE_HOST": "http://localhost:3000"}):
            c = tracing.connection()
        self.assertEqual((c["keys_set"], c["keys_ok"]), (False, False))
        self.assertIn("make langfuse-secrets", c["problem"])

    def test_keys_accepted_or_refused(self) -> None:
        env = {"LANGFUSE_PUBLIC_KEY": "pk-lf-x", "LANGFUSE_SECRET_KEY": "sk-lf-y", "LANGFUSE_HOST": "http://lf:3000/"}

        def ok(req, timeout):
            url = req if isinstance(req, str) else req.full_url
            if url.endswith("/projects"):
                self.assertTrue(req.get_header("Authorization").startswith("Basic "))
                return FakeResponse(json.dumps({"data": [{"name": "CampusYamu"}]}).encode())
            return FakeResponse(b'{"status": "OK"}')

        with mock.patch.dict(os.environ, env), mock.patch("urllib.request.urlopen", ok):
            c = tracing.connection()
        self.assertEqual((c["host"], c["reachable"], c["keys_ok"], c["project"]),
                         ("http://lf:3000", True, True, "CampusYamu"))

        def refused(req, timeout):
            if isinstance(req, str):
                return FakeResponse(b"{}")
            raise urllib.error.HTTPError(req.full_url, 401, "no", {}, io.BytesIO(b""))

        with mock.patch.dict(os.environ, env), mock.patch("urllib.request.urlopen", refused):
            c = tracing.connection()
        self.assertEqual((c["reachable"], c["keys_ok"]), (True, False))
        self.assertIn("refused the keys", c["problem"])

        def down(req, timeout):
            raise urllib.error.URLError("connection refused")

        with mock.patch.dict(os.environ, env), mock.patch("urllib.request.urlopen", down):
            self.assertIn("can't be reached", tracing.connection()["problem"])


if __name__ == "__main__":
    unittest.main()
