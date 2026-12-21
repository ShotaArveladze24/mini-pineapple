#!/usr/bin/env python3
"""Serves 🎲 GamesLobby (https://github.com/zDarius21/GamesLobby, MIT) for Pineapple Hub: the web build of the app,
made by deploy/gameslobby/install.sh into <folder>/site.

    python3 serve.py <gameslobby folder> [port]      (port 8016 by default; listens on 127.0.0.1 only)

- answers only the hub (X-Hub-Secret = HUB_SECRET in <folder>/.env);
- serves only files inside site/; any other path without a file extension gets index.html (the app's own pages,
  e.g. /play/briscola, are made in the browser);
- adds a small 🍍 button to the lobby screen only, back to the hub's apps page (inside the games it would cover
  the cards).
Standard library only, so it runs with the Pi's python3.
"""
import email.utils
import hmac
import mimetypes
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

HUB_BUTTON = b"""<script>
(function(){
  var a=document.createElement('a');a.href='/hub';a.textContent='\\ud83c\\udf4d';a.title='Pineapple Hub';
  a.setAttribute('aria-label','Pineapple Hub');
  a.style.cssText='position:fixed;top:42px;right:72px;z-index:2147483000;width:40px;height:40px;border-radius:20px;'+
    'display:none;align-items:center;justify-content:center;background:#16262b;font-size:20px;text-decoration:none;'+
    'box-shadow:0 2px 8px rgba(0,0,0,.35)';
  function show(){a.style.display=(location.pathname==='/'||location.pathname==='/index.html')?'flex':'none';}
  document.addEventListener('DOMContentLoaded',function(){document.body.appendChild(a);show();setInterval(show,500);});
})();
</script>"""
TYPES = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".json": "application/json",
         ".html": "text/html; charset=utf-8", ".webp": "image/webp", ".ttf": "font/ttf", ".otf": "font/otf",
         ".woff2": "font/woff2", ".png": "image/png", ".jpg": "image/jpeg", ".svg": "image/svg+xml",
         ".ico": "image/x-icon", ".mp3": "audio/mpeg", ".wav": "audio/wav"}


def read_secret(folder: Path) -> str:
    try:
        for line in (folder / ".env").read_text(encoding="utf-8").splitlines():
            if line.startswith("HUB_SECRET="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return ""


class Handler(BaseHTTPRequestHandler):
    server_version = "gameslobby"
    sys_version = ""

    def do_HEAD(self):
        self.do_GET(head=True)

    def do_GET(self, head=False):
        secret = read_secret(self.server.folder)
        given = self.headers.get("X-Hub-Secret", "")
        if not secret or not hmac.compare_digest(given.encode(), secret.encode()):
            return self.reply(403, b"Open GamesLobby from Pineapple Hub.\n", "text/plain; charset=utf-8", head)
        site = self.server.folder / "site"
        path = unquote(urlsplit(self.path).path)
        f = (site / path.lstrip("/")).resolve() if path not in ("", "/") else site / "index.html"
        if site.resolve() not in f.parents and f != site.resolve() / "index.html":
            return self.reply(404, b"Not found\n", "text/plain; charset=utf-8", head)
        if not f.is_file():
            if "." in Path(path).name:
                return self.reply(404, b"Not found\n", "text/plain; charset=utf-8", head)
            f = site / "index.html"  # a page of the app: the browser makes it
        if f.name == "index.html" and f.parent.resolve() == site.resolve():
            try:
                body = f.read_bytes().replace(b"</head>", HUB_BUTTON + b"</head>", 1)
            except OSError:
                return self.reply(503, b"GamesLobby is not built yet: bash deploy/gameslobby/install.sh\n",
                                  "text/plain; charset=utf-8", head)
            return self.reply(200, body, "text/html; charset=utf-8", head, cache="no-cache")
        ctype = TYPES.get(f.suffix.lower()) or mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        # file names under _expo/static and assets carry a hash of their content: they never change
        rel = f.relative_to(site.resolve()).as_posix()
        hashed = rel.startswith("_expo/static/") or rel.startswith("assets/")
        st = f.stat()
        etag = f'"{st.st_mtime_ns:x}-{st.st_size:x}"'
        if self.headers.get("If-None-Match") == etag:
            self.send_response(304)
            self.send_header("ETag", etag)
            return self.end_headers()
        self.reply(200, f.read_bytes(), ctype, head, cache="public, max-age=31536000, immutable" if hashed else "no-cache",
                   etag=etag, modified=st.st_mtime)

    def reply(self, code, body, ctype, head, cache="no-store", etag=None, modified=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        if etag:
            self.send_header("ETag", etag)
        if modified:
            self.send_header("Last-Modified", email.utils.formatdate(modified, usegmt=True))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        if not head:
            self.wfile.write(body)

    def log_message(self, fmt, *args):  # errors only
        if len(args) > 1 and str(args[1])[:1] == "5":
            super().log_message(fmt, *args)


def make_server(folder: Path, port: int) -> ThreadingHTTPServer:
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    srv.daemon_threads = True
    srv.folder = folder
    return srv


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    folder = Path(sys.argv[1]).resolve()
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 8016
    srv = make_server(folder, port)
    print(f"GamesLobby on http://127.0.0.1:{port}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
