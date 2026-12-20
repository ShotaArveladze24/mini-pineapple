#!/usr/bin/env python3
"""Serves ⛳ NeoTurf Scotland for Pineapple Hub: a page that patches your own Neo Turf Masters ROMs, in the browser,
with the patches of github.com/dericmiller/NeoTurfScotland (adds the Scotland course of the Neo Geo CD version).

    python3 serve.py <NeoTurfScotland checkout> [port]     (port 8016 by default; listens on 127.0.0.1 only)

Serves only the page (static/index.html, in this repository) and the 10 patch files of the checkout (MAME/*.ips and
AP/*.ips): no .git, no .env, no folder listings. The ROMs never reach the Pi: the page reads, patches and zips them
on the phone or PC. Standard library only, so it runs with the Pi's python3.
"""
import email.utils
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

PAGE = Path(__file__).resolve().parent / "static" / "index.html"
PATCHES = {
    "MAME": ("200-c1.ips", "200-c2.ips", "200-m1.ips", "200-p1.ips", "200-v2.ips", "200-v4.ips"),
    "AP": ("crom0.ips", "m1rom.ips", "prom.ips", "vroma0.ips"),
}
ICON = "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><text y='.9em' font-size='90'>⛳</text></svg>"


def resolve(root: Path, path: str):
    """URL path → (file, content type), or None. Only the page and the listed patch files."""
    if path in ("/", "/index.html"):
        return PAGE, "text/html; charset=utf-8"
    parts = path.strip("/").split("/")
    if len(parts) == 3 and parts[0] == "patches" and parts[2] in PATCHES.get(parts[1], ()):
        return root / parts[1] / parts[2], "application/octet-stream"
    return None


class Handler(BaseHTTPRequestHandler):
    server_version = "neoturf"
    sys_version = ""

    def do_HEAD(self):
        self.do_GET(head=True)

    def do_GET(self, head=False):
        path = urlsplit(self.path).path
        if path == "/favicon.ico":
            return self.reply(ICON.encode(), "image/svg+xml", head)
        found = resolve(self.server.root, path)
        if not found:
            return self.send_error(404)
        f, ctype = found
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
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-cache")  # always check for a newer copy; unchanged files get a 304

    def log_message(self, fmt, *args):  # errors only
        if len(args) > 1 and str(args[1])[:1] in "45":
            super().log_message(fmt, *args)


def make_server(root: Path, port: int) -> ThreadingHTTPServer:
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    srv.daemon_threads = True
    srv.root = root
    return srv


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    root = Path(sys.argv[1]).resolve()
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 8016
    missing = [f"{d}/{n}" for d, names in PATCHES.items() for n in names if not (root / d / n).is_file()]
    if missing or not PAGE.is_file():
        sys.exit(f"Missing: {', '.join(missing) or PAGE}")
    srv = make_server(root, port)
    print(f"NeoTurf Scotland on http://127.0.0.1:{port}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
