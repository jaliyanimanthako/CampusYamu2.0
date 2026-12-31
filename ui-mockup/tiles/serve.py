"""Runs the mockup on this computer: python3 serve.py [port]. Wrong addresses show 404.html."""
import functools
import http.server
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent


class Handler(http.server.SimpleHTTPRequestHandler):
    def send_error(self, code, message=None, explain=None):
        if code != 404:
            return super().send_error(code, message, explain)
        # <base> keeps styles and links working for deep addresses such as /a/b/c
        page = (HERE / "404.html").read_text("utf-8").replace("<head>", '<head><base href="/">', 1).encode()
        self.send_response(404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(page)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(page)


class Server(http.server.ThreadingHTTPServer):
    # the default queue of 5 drops requests when a page asks for many pictures at once
    request_queue_size = 128


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 5181
    Server(("127.0.0.1", port), functools.partial(Handler, directory=str(HERE))).serve_forever()
