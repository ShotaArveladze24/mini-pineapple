"""Serves Tabboz Simulator's web build (github.com/andreax79/tabboz) on 127.0.0.1 for Pineapple Hub.

    python3 serve.py <tabboz folder> [port]      (default port 8005)

Only the files the game needs are served (index.html, zarrosim.js, zarrosim.wasm and resources/): never the
folder's .git, .env (the hub writes its link key there) or the Windows build. No directory listings.
Standard library only.
"""

import http.server
import sys
from pathlib import Path

ALLOWED_FILES = {"/index.html", "/zarrosim.js", "/zarrosim.wasm", "/LICENSE"}
ALLOWED_DIRS = ("/resources/",)


class Handler(http.server.SimpleHTTPRequestHandler):
    def _allowed(self) -> bool:
        path = self.path.split("?", 1)[0].split("#", 1)[0]
        if path == "/":
            return True
        if ".." in path or "/." in path:
            return False
        return path in ALLOWED_FILES or (path.startswith(ALLOWED_DIRS) and not path.endswith("/"))

    def send_head(self):
        if not self._allowed():
            self.send_error(404, "Not found")
            return None
        return super().send_head()

    def list_directory(self, path):
        self.send_error(404, "Not found")
        return None

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-cache")  # revalidate, so an update shows at once
        super().end_headers()

    def log_message(self, fmt, *args):  # keep the journal quiet: errors only
        if args and str(args[1]).startswith(("4", "5")):
            super().log_message(fmt, *args)


def main() -> None:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 8005
    if not (root / "index.html").is_file():
        raise SystemExit(f"{root} does not look like the tabboz folder (no index.html)")
    Handler.extensions_map = {**Handler.extensions_map, ".wasm": "application/wasm", ".js": "text/javascript"}

    def handler(*args, **kwargs):
        return Handler(*args, directory=str(root), **kwargs)

    with http.server.ThreadingHTTPServer(("127.0.0.1", port), handler) as httpd:
        print(f"Tabboz Simulator on http://127.0.0.1:{port} from {root}", flush=True)
        httpd.serve_forever()


if __name__ == "__main__":
    main()
