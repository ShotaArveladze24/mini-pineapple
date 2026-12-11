#!/usr/bin/env python3
"""Front door of DeutschPath (https://github.com/sjelodari/DeutschPath, AGPL-3.0) for Pineapple Hub.

    python3 serve.py <DeutschPath checkout> [port] [backend port] [frontend port]
                     (8007, 8107 and 8207 by default; everything listens on 127.0.0.1 only)

DeutschPath is two servers: a FastAPI backend (backend/) and a Next.js frontend (frontend/). This server puts them
behind one address, as the hub needs:

    /dpapi/...     the backend (the frontend is built with NEXT_PUBLIC_API_URL=/dpapi)
    everything     the frontend; a page opened in the browser comes in a frame under a slim top bar with 🍍 Hub,
    else           so the way back to the apps page is always on screen

and adapts the app, made for one person on their own computer, to a shared Pi:
- each hub person gets their own profile: the frontend is built with NEXT_PUBLIC_USER_ID=__HUBUSER__ and that
  word is replaced, in what the browser sends, with "hub-<Telegram ID>";
- /shutdown (which kills the servers, and which the app calls whenever a tab closes) is answered without
  forwarding it;
- only the Admin may change the settings (the Gemini key, database import and export).

When the checkout's .env has HUB_SECRET (the hub writes it), only requests carrying it in X-Hub-Secret are answered.
Standard library only.
"""
import hmac
import html
import http.client
import json
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 8007
BACKEND = ("127.0.0.1", int(sys.argv[3]) if len(sys.argv) > 3 else 8107)
FRONTEND = ("127.0.0.1", int(sys.argv[4]) if len(sys.argv) > 4 else 8207)
API = "/dpapi"
USER_TOKEN = b"__HUBUSER__"
FRAME_FLAG = "_dpf"  # query flag of the framed page, so a browser without Sec-Fetch-Dest is not framed twice
MAX_BODY = 200 * 1024 * 1024  # PDF books
HOP = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailer", "trailers",
       "transfer-encoding", "upgrade", "host", "content-length"}
TEXT_BODY = ("application/json", "application/x-www-form-urlencoded", "text/")

_secret_cache = {"mtime": None, "value": ""}


def hub_secret() -> str:
    env = ROOT / ".env"
    try:
        mtime = env.stat().st_mtime
    except OSError:
        return ""
    if mtime != _secret_cache["mtime"]:
        value = ""
        for line in env.read_text(encoding="utf-8", errors="replace").splitlines():
            key, sep, val = line.partition("=")
            if sep and key.strip() == "HUB_SECRET":
                value = val.strip().strip('"').strip("'")
        _secret_cache.update(mtime=mtime, value=value)
    return _secret_cache["value"]


BAR = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>DeutschPath</title><link rel="icon" href="/logo.png">
<style>
html,body{margin:0;height:100%;background:#0f172a;overflow:hidden}
.bar{display:flex;align-items:center;gap:8px;height:42px;padding:0 10px;background:#0d1013;
border-bottom:1px solid #2c343b;font:600 14px/1 system-ui,sans-serif;box-sizing:border-box}
.bar a{color:#eee;text-decoration:none;padding:6px 12px;border-radius:16px;background:#26303a;white-space:nowrap}
.bar a.hub{background:#d97706;color:#fff} .bar a:hover{filter:brightness(1.15)}
.bar .t{color:#aab;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;margin-left:4px}
iframe{display:block;border:0;width:100%;height:calc(100% - 42px)}
</style></head><body>
<nav class="bar"><a class="hub" href="/hub" target="_top" title="Back to the apps page (Pineapple Hub)">🍍 Hub</a>
<span class="t">🇩🇪 DeutschPath</span></nav>
<iframe id="app" src="__SRC__" title="DeutschPath" allow="microphone; autoplay; clipboard-write"></iframe>
<script>
// Keep the address bar and the tab title on the page shown in the frame, so a reload or a shared link opens it again
const f = document.getElementById('app');
function sync() {
  try {
    const l = f.contentWindow.location, q = new URLSearchParams(l.search); q.delete('__FLAG__');
    const url = l.pathname + (q.toString() ? '?' + q : '') + l.hash;
    if (l.pathname && url !== location.pathname + location.search + location.hash) history.replaceState(null, '', url);
    if (f.contentDocument && f.contentDocument.title) document.title = f.contentDocument.title;
  } catch (e) {}
}
f.addEventListener('load', sync); setInterval(sync, 700);
</script></body></html>"""


def framed_url(path: str, query: str) -> str:
    q = [(k, v) for k, v in parse_qsl(query, keep_blank_values=True) if k != FRAME_FLAG] + [(FRAME_FLAG, "1")]
    return path + "?" + urlencode(q)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "deutschpath-hub"

    def log_message(self, fmt, *args):
        pass

    # ------------------------------------------------------------ small answers

    def answer(self, code: int, body: bytes, ctype: str, extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def answer_json(self, code: int, data: dict):
        self.answer(code, json.dumps(data).encode(), "application/json")

    # ------------------------------------------------------------ request

    def read_body(self) -> bytes | None:
        if "chunked" in self.headers.get("Transfer-Encoding", "").lower():
            parts, size = [], 0
            while True:
                line = self.rfile.readline(65537)
                n = int(line.split(b";")[0].strip() or b"0", 16)
                if n == 0:
                    while self.rfile.readline(65537) not in (b"\r\n", b"\n", b""):
                        pass
                    break
                size += n
                if size > MAX_BODY:
                    return None
                parts.append(self.rfile.read(n))
                self.rfile.readline(3)
            return b"".join(parts)
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            return None
        return self.rfile.read(n) if n else b""

    def user_word(self) -> bytes:
        uid = self.headers.get("X-Hub-User", "")
        return f"hub-{uid}".encode() if re.fullmatch(r"-?\d{1,20}", uid) else b"local"

    def handle_any(self):
        body = self.read_body()  # first, so an early answer leaves the connection clean for the next request
        if body is None:
            self.close_connection = True
            return self.answer_json(413, {"detail": "The file is larger than 200 MB."})
        secret = hub_secret()
        if secret and not hmac.compare_digest(self.headers.get("X-Hub-Secret", ""), secret):
            return self.answer(403, b"Open this app from Pineapple Hub.", "text/plain; charset=utf-8",
                               {"X-Hub-Required": "1"})
        url = urlsplit(self.path)
        path = url.path or "/"
        is_admin = not secret or self.headers.get("X-Hub-Admin") == "1"

        if path == API or path.startswith(API + "/"):
            target, up_path = BACKEND, path[len(API):] or "/"
            if up_path.rstrip("/") == "/shutdown":
                return self.answer_json(200, {"ok": True})  # never stop the servers everybody shares
            if up_path.startswith("/settings") and not is_admin and not (
                    self.command in ("GET", "HEAD") and up_path.rstrip("/") == "/settings"):
                return self.answer_json(403, {"detail": "Only the Admin can change DeutschPath's settings "
                                                        "(the Gemini key, database import and export)."})
        else:
            target, up_path = FRONTEND, path
            dest = self.headers.get("Sec-Fetch-Dest")
            wants_page = (dest == "document") or (dest is None and "text/html" in self.headers.get("Accept", ""))
            if (self.command == "GET" and wants_page and not path.startswith("/_next/")
                    and FRAME_FLAG not in dict(parse_qsl(url.query))):
                page = BAR.replace("__SRC__", html.escape(framed_url(path, url.query))).replace("__FLAG__", FRAME_FLAG)
                return self.answer(200, page.encode(), "text/html; charset=utf-8")

        word = self.user_word()
        target_url = (up_path + ("?" + url.query if url.query else "")).encode("latin-1")
        target_url = target_url.replace(USER_TOKEN, word).decode("latin-1")
        ctype = self.headers.get("Content-Type", "")
        if body and USER_TOKEN in body and ctype.startswith(TEXT_BODY):
            body = body.replace(USER_TOKEN, word)

        headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP and not k.lower().startswith("x-hub-")}
        headers["Host"] = f"{target[0]}:{target[1]}"
        if body or self.command in ("POST", "PUT", "PATCH"):
            headers["Content-Length"] = str(len(body))
        conn = http.client.HTTPConnection(*target, timeout=600)
        try:
            conn.request(self.command, target_url, body=body or None, headers=headers)
            resp = conn.getresponse()
        except OSError:
            conn.close()
            which = "backend" if target is BACKEND else "frontend"
            return self.answer(502, f"DeutschPath's {which} is not answering yet: wait a minute and reload."
                               .encode(), "text/plain; charset=utf-8")
        try:
            self.relay(resp, target, word)
        finally:
            conn.close()

    # ------------------------------------------------------------ response

    def relay(self, resp, target, word: bytes):
        self.send_response(resp.status, resp.reason)
        length = resp.getheader("Content-Length")
        no_body = self.command == "HEAD" or resp.status in (204, 304) or 100 <= resp.status < 200
        origin = f"http://{target[0]}:{target[1]}"
        for k, v in resp.getheaders():
            lk = k.lower()
            if lk in HOP:
                continue
            if lk == "location" and v.startswith(origin):
                v = (API if target is BACKEND else "") + (v[len(origin):] or "/")
            elif lk == "location" and target is BACKEND and v.startswith("/"):
                v = API + v
            if lk == "location":  # the browser keeps sending the placeholder, never someone's real profile name
                v = v.replace(f"user_id={word.decode()}", f"user_id={USER_TOKEN.decode()}")
            self.send_header(k, v)
        chunked = not no_body and length is None
        if no_body:
            if resp.status != 304:
                self.send_header("Content-Length", length or "0")
        elif length is not None:
            self.send_header("Content-Length", length)
        else:
            self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        if no_body:
            return
        try:
            while True:
                data = resp.read1(65536) if hasattr(resp, "read1") else resp.read(65536)
                if not data:
                    break
                if chunked:
                    self.wfile.write(b"%x\r\n%s\r\n" % (len(data), data))
                else:
                    self.wfile.write(data)
                self.wfile.flush()
            if chunked:
                self.wfile.write(b"0\r\n\r\n")
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_HEAD = do_OPTIONS = handle_any


def main():
    if not (ROOT / "backend" / "main.py").is_file() or not (ROOT / "frontend" / "package.json").is_file():
        sys.exit(f"{ROOT} is not a DeutschPath checkout (backend/main.py or frontend/package.json is missing).")
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    server.daemon_threads = True
    print(f"DeutschPath on http://127.0.0.1:{PORT} (backend :{BACKEND[1]}, frontend :{FRONTEND[1]})", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
