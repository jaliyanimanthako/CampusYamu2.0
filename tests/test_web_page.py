from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from campusyamu.web import server as web_server
from campusyamu.web.server import PageHandler


def _start(handler: type[BaseHTTPRequestHandler]) -> tuple[ThreadingHTTPServer, str]:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}"


def _stop(httpd: ThreadingHTTPServer) -> None:
    httpd.shutdown()
    httpd.server_close()


class WebPageServerTests(unittest.TestCase):
    """The web server only serves the page; all data comes from the API (/v1).

    The built-in page (--page builtin) is pinned here, so these tests do not depend on whether
    frontend/dist happens to be built; ReactBuildTests covers the React build."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.server, cls.base = _start(PageHandler)

    @classmethod
    def tearDownClass(cls) -> None:
        _stop(cls.server)

    def setUp(self) -> None:
        patcher = mock.patch.object(web_server, "PAGE", "builtin")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_serves_the_page_that_calls_the_api(self) -> None:
        with urllib.request.urlopen(self.base + "/") as res:
            html = res.read().decode("utf-8")
        self.assertIn("API_BASE_URL", html)
        for path in ("/v1/options", "/v1/recommendations", "/v1/chat", "/v1/career-outlook"):
            self.assertIn(path, html)
        self.assertNotIn('"/api/', html)

    def test_config_js_has_only_the_public_values(self) -> None:
        import json
        import os
        from unittest import mock

        env = {"SUPABASE_URL": "https://proj.supabase.co", "SUPABASE_PUBLISHABLE_KEY": "sb_publishable_x",
               "SUPABASE_SECRET_KEY": "sb_secret_never", "SUPABASE_DB_URL": "postgresql://never",
               "OPENAI_API_KEY": "sk-never"}
        with mock.patch.dict(os.environ, env), urllib.request.urlopen(self.base + "/config.js") as res:
            body = res.read().decode("utf-8")
        self.assertTrue(body.startswith("window.CAMPUSYAMU_CONFIG = "))
        config = json.loads(body.split("=", 1)[1].strip().rstrip(";"))
        self.assertEqual(config, {"supabaseUrl": "https://proj.supabase.co", "supabaseKey": "sb_publishable_x",
                                  "apiBaseUrl": None})
        self.assertNotIn("never", body)

    def test_page_signs_in_and_sends_the_token(self) -> None:
        with urllib.request.urlopen(self.base + "/") as res:
            html = res.read().decode("utf-8")
        self.assertIn('<script src="/config.js"></script>', html)
        self.assertIn("signInWithPassword", html)
        self.assertIn("Authorization = `Bearer ${data.session.access_token}`", html)
        self.assertNotIn("X-API-Key", html)

    def test_old_api_routes_are_gone(self) -> None:
        for path in ("/api/options", "/api/career?course=Law"):
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(self.base + path)
            self.assertEqual(ctx.exception.code, 404)
        request = urllib.request.Request(self.base + "/api/run", data=b"{}", method="POST")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(request)
        self.assertEqual(ctx.exception.code, 404)       # POST is only for the admin proxy (/admin/v1/)


class AdminProxyTests(unittest.TestCase):
    """POST /admin/v1/... is passed to the admin API and its answer comes back unchanged."""

    def setUp(self) -> None:
        seen: list[dict] = []

        class FakeAdminApi(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                seen.append({"path": self.path, "body": body, "auth": self.headers.get("Authorization")})
                reply = json.dumps({"ok": True}).encode()
                self.send_response(201)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(reply)))
                self.end_headers()
                self.wfile.write(reply)

            def log_message(self, *args) -> None:
                pass

        self.seen = seen
        self.admin, admin_base = _start(FakeAdminApi)
        self.page, self.base = _start(PageHandler)
        self.addCleanup(_stop, self.admin)
        self.addCleanup(_stop, self.page)
        env = mock.patch.dict(os.environ, {"CAMPUSYAMU_ADMIN_API": admin_base})
        env.start()
        self.addCleanup(env.stop)

    def test_post_reaches_the_admin_api(self) -> None:
        request = urllib.request.Request(self.base + "/admin/v1/editions/publish", data=b'{"year": 2025}',
                                         headers={"Content-Type": "application/json",
                                                  "Authorization": "Bearer student-session"}, method="POST")
        with urllib.request.urlopen(request) as res:
            self.assertEqual(res.status, 201)
            self.assertEqual(json.loads(res.read()), {"ok": True})
        self.assertEqual(self.seen, [{"path": "/admin/v1/editions/publish", "body": b'{"year": 2025}',
                                      "auth": "Bearer student-session"}])

    def test_admin_api_down_is_a_502(self) -> None:
        _stop(self.admin)
        request = urllib.request.Request(self.base + "/admin/v1/editions/publish", data=b"{}", method="POST")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(request)
        self.assertEqual(ctx.exception.code, 502)


class ReactBuildTests(unittest.TestCase):
    """With frontend/dist built (as in the Docker image), / and the app's routes serve the React app."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.server, cls.base = _start(PageHandler)

    @classmethod
    def tearDownClass(cls) -> None:
        _stop(cls.server)

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        dist = Path(tmp.name) / "dist"
        (dist / "assets").mkdir(parents=True)
        (dist / "index.html").write_text('<div id="root"></div><script src="/config.js"></script>', "utf-8")
        (dist / "assets" / "index-abc.js").write_text("console.log(1)", "utf-8")
        for patcher in (mock.patch.object(web_server, "FRONTEND_DIST", dist),
                        mock.patch.object(web_server, "PAGE", "auto")):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _get(self, path: str):
        return urllib.request.urlopen(self.base + path)

    def test_root_and_app_routes_serve_the_react_app(self) -> None:
        for path in ("/", "/ctrl", "/saved/list"):
            with self._get(path) as res:
                self.assertEqual(res.status, 200, path)
                self.assertIn('<div id="root"></div>', res.read().decode("utf-8"), path)

    def test_assets_are_cached_and_api_paths_are_not_the_app(self) -> None:
        with self._get("/assets/index-abc.js") as res:
            self.assertEqual(res.headers["Cache-Control"], "public, max-age=31536000, immutable")
        for path in ("/v1/options", "/api/options", "/missing.png"):
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                self._get(path)
            self.assertEqual(ctx.exception.code, 404, path)

    def test_builtin_page_still_wins_when_asked(self) -> None:
        with mock.patch.object(web_server, "PAGE", "builtin"), self._get("/") as res:
            self.assertIn("signInWithPassword", res.read().decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
