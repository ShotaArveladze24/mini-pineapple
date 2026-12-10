#!/usr/bin/env python3
"""Serves the ready-made browser games of Game-Anything (https://github.com/HKUDS/Game-Anything, MIT licence)
for Pineapple Hub.

    python3 serve.py <Game-Anything checkout> [port]      (port 8005 by default; listens on 127.0.0.1 only)

    /                 a page listing the games
    /play/<game>      the game under a slim top bar (🍍 Hub, ← All games), so the way back is always on screen
    /<game>/...       the game's own files (games/<game>/game/), loaded inside that page
    /cover/<game>     the game's cover picture
    /LICENSE, /NOTICES  the licence texts

Nothing else in the checkout is served: no .git, no .env, no tools, no folder listings.
Standard library only, so it runs with the Pi's python3.
"""
import email.utils
import html
import json
import mimetypes
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

TYPES = {
    ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
    ".json": "application/json", ".svg": "image/svg+xml", ".webp": "image/webp", ".png": "image/png",
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".ico": "image/x-icon",
    ".woff2": "font/woff2", ".woff": "font/woff", ".ttf": "font/ttf", ".otf": "font/otf",
    ".glb": "model/gltf-binary", ".gltf": "model/gltf+json", ".wasm": "application/wasm",
    ".mp3": "audio/mpeg", ".ogg": "audio/ogg", ".wav": "audio/wav", ".m4a": "audio/mp4",
    ".mp4": "video/mp4", ".webm": "video/webm", ".txt": "text/plain; charset=utf-8", ".md": "text/plain; charset=utf-8",
}
COVERS = ("store/hub-cover.en.webp", "store/cover-3x4.en.webp", "store/keyart-3x4.png", "store/keyart-16x9.png")
GAME_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")


def load_games(root: Path) -> dict:
    """{id: {title, tagline, minutes, dir, cover}} for every games/<id> that has a game/index.html."""
    games = {}
    for gdir in sorted((root / "games").iterdir()):
        if not GAME_ID.match(gdir.name) or not (gdir / "game" / "index.html").is_file():
            continue
        try:
            meta = json.loads((gdir / "ga.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            meta = {}
        try:  # the English texts the game itself shows
            en = json.loads((gdir / "game" / "i18n" / "en.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            en = {}
        title = en.get("title") if isinstance(en.get("title"), str) else ""
        title = title or meta.get("title") or gdir.name
        tagline = meta.get("tagline") or (en.get("subtitle") if isinstance(en.get("subtitle"), str) else "")
        cover = next((gdir / c for c in COVERS if (gdir / c).is_file()), None)
        games[gdir.name] = {"title": title, "tagline": tagline or "", "minutes": meta.get("minutes"),
                            "dir": (gdir / "game").resolve(), "cover": cover}
    return games


BAR_CSS = """
.bar{position:sticky;top:0;z-index:10;display:flex;align-items:center;gap:8px;height:42px;padding:0 10px;
background:#0d1013;border-bottom:1px solid #2c343b;font:600 14px/1 system-ui,sans-serif;box-sizing:border-box}
.bar a{color:#eee;text-decoration:none;padding:6px 12px;border-radius:16px;background:#26303a;white-space:nowrap}
.bar a.hub{background:#d97706;color:#fff} .bar a:hover{filter:brightness(1.15)}
.bar .t{color:#aab;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;margin-left:4px}
"""
HUB_LINK = '<a class="hub" href="/hub" target="_top" title="Back to the apps page (Pineapple Hub)">🍍 Hub</a>'


def player(gid: str, game: dict, query: str) -> bytes:
    """The page a game opens in: the top bar, then the game in a frame filling the rest of the screen."""
    title = html.escape(game["title"])
    src = html.escape(f"/{gid}/?" + (query or "lang=en"))
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>{title} · Game-Anything</title>
<style>html,body{{margin:0;height:100%;background:#000;overflow:hidden}}{BAR_CSS}
iframe{{display:block;border:0;width:100%;height:calc(100% - 42px)}}</style></head><body>
<nav class="bar">{HUB_LINK}<a href="/" title="All the games">← Games</a><span class="t">{title}</span></nav>
<iframe src="{src}" title="{title}" allow="fullscreen; autoplay" allowfullscreen></iframe>
<script>document.querySelector("iframe").addEventListener("load",e=>e.target.contentWindow.focus())</script>
</body></html>""".encode("utf-8")


def lobby(games: dict) -> bytes:
    cards = []
    for gid, g in sorted(games.items(), key=lambda kv: kv[1]["title"].lower()):
        img = f'<img src="/cover/{gid}" alt="" loading="lazy">' if g["cover"] else '<div class="noimg">🎮</div>'
        mins = f'<span class="mins">~{int(g["minutes"])} min</span>' if isinstance(g["minutes"], int) else ""
        cards.append(f'<a class="card" href="/play/{gid}">{img}<div class="txt"><b>{html.escape(g["title"])}</b>'
                     f'<p>{html.escape(g["tagline"])}</p>{mins}</div></a>')
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Game-Anything</title>
<style>{BAR_CSS}
body{{margin:0;background:#14181c;color:#eee;font:15px/1.4 system-ui,sans-serif}}
header{{padding:18px 16px 4px;max-width:1100px;margin:auto}}
h1{{margin:0;font-size:1.5rem}} header p{{margin:.3rem 0 0;color:#aab}}
main{{display:grid;grid-template-columns:repeat(auto-fill,minmax(155px,1fr));gap:12px;padding:12px;max-width:1100px;margin:auto}}
.card{{display:flex;flex-direction:column;background:#1f252b;border-radius:12px;overflow:hidden;color:inherit;text-decoration:none;
border:1px solid #2c343b}} .card:hover{{border-color:#d97706}}
.card img,.noimg{{width:100%;aspect-ratio:3/4;object-fit:cover;background:#0d1013;display:block}}
.noimg{{display:flex;align-items:center;justify-content:center;font-size:3rem}}
.txt{{padding:10px 12px 12px}} .txt p{{margin:.3rem 0;color:#bbc;font-size:.88rem}} .mins{{color:#d9a04a;font-size:.8rem}}
footer{{text-align:center;color:#889;font-size:.8rem;padding:10px 16px 70px}} footer a{{color:#aab}}
</style></head><body>
<nav class="bar">{HUB_LINK}<span class="t">Game-Anything</span></nav>
<header><h1>🎮 Game-Anything</h1><p>Learn by playing: {len(games)} short games where the rules teach the topic.</p></header>
<main>{''.join(cards)}</main>
<footer>Games from <a href="https://github.com/HKUDS/Game-Anything" rel="noreferrer">HKUDS/Game-Anything</a>
(<a href="/LICENSE">MIT licence</a>, <a href="/NOTICES">third-party notices</a>). Progress is kept in this browser.</footer>
</body></html>"""
    return page.encode("utf-8")


class Handler(BaseHTTPRequestHandler):
    server_version = "game-anything"
    sys_version = ""

    def do_HEAD(self):
        self.do_GET(head=True)

    def do_GET(self, head=False):
        path = unquote(urlsplit(self.path).path)
        parts = path.split("/")[1:]
        if "\\" in path or "\0" in path or any(p.startswith(".") for p in parts):
            return self.send_error(404)
        games, root = self.server.games, self.server.root
        if path == "/":
            return self.reply(200, "text/html; charset=utf-8", self.server.lobby, head)
        if path == "/LICENSE":
            return self.file(root / "LICENSE", head, "text/plain; charset=utf-8")
        if path == "/NOTICES":
            return self.file(root / "THIRD_PARTY_NOTICES.md", head, "text/plain; charset=utf-8")
        if len(parts) == 2 and parts[0] == "play" and parts[1] in games:
            q = urlsplit(self.path).query
            return self.reply(200, "text/html; charset=utf-8", player(parts[1], games[parts[1]], q), head)
        if len(parts) == 2 and parts[0] == "cover" and parts[1] in games and games[parts[1]]["cover"]:
            return self.file(games[parts[1]]["cover"], head)
        if not parts or parts[0] not in games:
            return self.send_error(404)
        game = games[parts[0]]
        if self.headers.get("Sec-Fetch-Dest") == "document" and parts[1:] in ([], [""], ["index.html"]):
            # A game opened on its own (a bookmark, a link): show it under the bar with the way back
            q = urlsplit(self.path).query
            self.send_response(302)
            self.send_header("Location", f"/play/{parts[0]}" + (f"?{q}" if q else ""))
            self.send_header("Content-Length", "0")
            return self.end_headers()
        if len(parts) == 1:  # /sorter → /sorter/ so the game's relative links work
            self.send_response(301)
            q = urlsplit(self.path).query
            self.send_header("Location", f"/{parts[0]}/" + (f"?{q}" if q else ""))
            self.send_header("Content-Length", "0")
            return self.end_headers()
        target = game["dir"].joinpath(*[p for p in parts[1:] if p])
        if target.is_dir():
            target = target / "index.html"
        try:
            target = target.resolve(strict=True)
        except OSError:
            return self.send_error(404)
        if not target.is_relative_to(game["dir"]):
            return self.send_error(404)
        return self.file(target, head)

    def file(self, f: Path, head: bool, ctype: str = ""):
        try:
            st = f.stat()
        except OSError:
            return self.send_error(404)
        if not f.is_file():
            return self.send_error(404)
        etag = f'"{st.st_mtime_ns:x}-{st.st_size:x}"'
        if self.headers.get("If-None-Match") == etag:
            self.send_response(304)
            self.send_header("ETag", etag)
            return self.end_headers()
        ctype = ctype or TYPES.get(f.suffix.lower()) or mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(st.st_size))
        self.send_header("ETag", etag)
        self.send_header("Last-Modified", email.utils.formatdate(st.st_mtime, usegmt=True))
        self.common_headers()
        self.end_headers()
        if not head:
            with open(f, "rb") as fh:
                while chunk := fh.read(256 * 1024):
                    self.wfile.write(chunk)

    def reply(self, code: int, ctype: str, body: bytes, head: bool):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.common_headers()
        self.end_headers()
        if not head:
            self.wfile.write(body)

    def common_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-cache")  # always check for a newer copy; unchanged files get a 304

    def log_message(self, fmt, *args):  # errors only
        if len(args) > 1 and str(args[1])[:1] in "45":
            super().log_message(fmt, *args)


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    root = Path(sys.argv[1]).resolve()
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 8005
    if not (root / "games").is_dir():
        sys.exit(f"No games folder in {root}")
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    srv.daemon_threads = True
    srv.root = root
    srv.games = load_games(root)
    if not srv.games:
        sys.exit(f"No playable games in {root}/games")
    srv.lobby = lobby(srv.games)
    print(f"Game-Anything: {len(srv.games)} games on http://127.0.0.1:{port}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
