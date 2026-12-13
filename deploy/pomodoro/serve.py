#!/usr/bin/env python3
"""Serves Pomodoro Clock (https://github.com/topinii/pomodoro-clock) for Pineapple Hub.

    python3 serve.py <pomodoro-clock checkout> [port]      (port 8011 by default; listens on 127.0.0.1 only)

Only the app's own files are served (index.html, styles.css, script.js): no .git, no .env, no folder listings.
The page is unchanged; the hub adds its floating 🍍 Hub button. Standard library only, so it runs with the Pi's
python3.
"""
import email.utils
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/script.js": ("script.js", "text/javascript; charset=utf-8"),
}
ICON = ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><text y='.9em' font-size='90'>🍅</text></svg>")


class Handler(BaseHTTPRequestHandler):
    server_version = "pomodoro"
    sys_version = ""

    def do_HEAD(self):
        self.do_GET(head=True)

    def do_GET(self, head=False):
        path = urlsplit(self.path).path
        if path == "/favicon.ico":
            return self.reply(ICON.encode(), "image/svg+xml", head)
        if path not in FILES:
            return self.send_error(404)
        name, ctype = FILES[path]
        f = self.server.root / name
        try:
            st = f.stat()
        except OSError:
            return self.send_error(404)
        etag = f'"{st.st_mtime_ns:x}-{st.st_size:x}"'
        if self.headers.get("If-None-Match") == etag:
            self.send_response(304)
            self.send_header("ETag", etag)
            return self.end_headers()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(st.st_size))
        self.send_header("ETag", etag)
        self.send_header("Last-Modified", email.utils.formatdate(st.st_mtime, usegmt=True))
        self.common_headers()
        self.end_headers()
        if not head:
            self.wfile.write(f.read_bytes())

    def reply(self, body: bytes, ctype: str, head: bool):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.common_headers()
        self.end_headers()
        if not head:
            self.wfile.write(body)

    def common_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")  # the page loads fonts and a sound from other sites
        self.send_header("Cache-Control", "no-cache")  # always check for a newer copy; unchanged files get a 304

    def log_message(self, fmt, *args):  # errors only
        if len(args) > 1 and str(args[1])[:1] in "45":
            super().log_message(fmt, *args)


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    root = Path(sys.argv[1]).resolve()
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 8011
    missing = [n for n, _ in FILES.values() if not (root / n).is_file()]
    if missing:
        sys.exit(f"Missing in {root}: {', '.join(sorted(set(missing)))}")
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    srv.daemon_threads = True
    srv.root = root
    print(f"Pomodoro Clock on http://127.0.0.1:{port}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
