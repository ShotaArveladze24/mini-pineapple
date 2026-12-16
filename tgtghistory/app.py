"""TGTG History: the Too Good To Go notifications the tgtg scanner sent on Telegram, behind Pineapple Hub.

    python3 app.py <app folder> <port> [--dev]

Reads the scanner's SQLite database (TGTG_SENT_DB, default ~/tgtg-data/sent_notifications.db, written by the
tgtg project's sent_log.py) read-only, and never changes it. Listens on 127.0.0.1 only. Only requests that
carry the hub's secret (HUB_SECRET in <app folder>/.env, written by the hub when it registers the app) are
answered; without a secret it refuses everything, unless started with --dev (local testing).

Standard library only: runs with the system python3.
"""

from __future__ import annotations

import hmac
import json
import os
import re
import sqlite3
import sys
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
PAGE_FILE = HERE / "static" / "index.html"
DEFAULT_DB = Path.home() / "tgtg-data" / "sent_notifications.db"
MAX_LIMIT = 500
ITEM_LINK = "https://share.toogoodtogo.com/item/{}"
_LINK = re.compile(r"\[([^\]\n]*)\]\((https?://[^)\s]+)\)")
_PICKUP = re.compile(r"^\W*(?:pickup|ritiro|recogida)\s*:\s*(.+)$", re.IGNORECASE)


def read_secret(folder: Path) -> str:
    try:
        text = (folder / ".env").read_text(encoding="utf-8")
    except OSError:
        return ""
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip() == "HUB_SECRET":
            return value.strip().strip("'\"")
    return ""


def plain(message: str) -> str:
    """The stored message without Telegram's bold markers, links shown as their label."""
    text = _LINK.sub(r"\1", message or "")
    lines = []
    for line in text.splitlines():
        line = line.strip()
        if len(line) > 1 and line.startswith("*") and line.endswith("*"):
            line = line[1:-1]
        lines.append(line.replace("*", ""))
    return "\n".join(lines).strip()


def offer_link(item_id: str | None, message: str) -> str:
    """The Too Good To Go link of the offer: from the item id, else the first TGTG link in the message."""
    if item_id and re.fullmatch(r"\d{1,20}", str(item_id)):
        return ITEM_LINK.format(item_id)
    for _label, url in _LINK.findall(message or ""):
        host = urlparse(url).hostname or ""
        if host == "toogoodtogo.com" or host.endswith(".toogoodtogo.com"):
            return url
    return ""


def pickup(message: str) -> str:
    for line in plain(message).splitlines():
        m = _PICKUP.match(line)
        if m:
            return m.group(1).strip()
    return ""


def row_out(r: sqlite3.Row) -> dict:
    message = r["message"] or ""
    return {
        "id": r["id"],
        "sent_at": r["sent_at"],
        "kind": r["kind"],
        "name": r["display_name"] or (plain(message).splitlines() or [""])[0],
        "available": r["items_available"],
        "price": r["price"] or "",
        "pickup": pickup(message),
        "link": offer_link(r["item_id"], message),
        "text": plain(message),
    }


class Store:
    def __init__(self, path: Path):
        self.path = Path(path)

    def _conn(self) -> sqlite3.Connection | None:
        if not self.path.exists():
            return None
        conn = sqlite3.connect(f"{self.path.resolve().as_uri()}?mode=ro", uri=True, timeout=5)
        conn.row_factory = sqlite3.Row
        return conn

    @staticmethod
    def _where(q: str, shop: str, kind: str, days: int) -> tuple[str, list]:
        sql, args = [], []
        if q:
            sql.append("(display_name LIKE ? ESCAPE '\\' OR message LIKE ? ESCAPE '\\')")
            like = "%" + re.sub(r"([%_\\])", r"\\\1", q) + "%"
            args += [like, like]
        if shop:
            sql.append("display_name = ?")
            args.append(shop)
        if kind in ("item", "reservation"):
            sql.append("kind = ?")
            args.append(kind)
        if days > 0:
            since = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days - 1)
            sql.append("sent_at >= ?")
            args.append(since.isoformat(timespec="seconds"))
        return (" WHERE " + " AND ".join(sql)) if sql else "", args

    def notifications(self, q="", shop="", kind="", days=0, before=0, limit=100) -> dict:
        conn = self._conn()
        if conn is None:
            return {"rows": [], "matching": 0, "more": False, "ready": False}
        try:
            where, args = self._where(q, shop, kind, days)
            matching = conn.execute(f"SELECT COUNT(*) FROM sent_notifications{where}", args).fetchone()[0]
            page_where = where + (" AND " if where else " WHERE ") + "id < ?" if before else where
            page_args = args + [before] if before else args
            rows = conn.execute(
                "SELECT id, sent_at, kind, item_id, display_name, items_available, price, message "
                f"FROM sent_notifications{page_where} ORDER BY id DESC LIMIT ?", page_args + [limit + 1]).fetchall()
        except sqlite3.OperationalError:  # the scanner has not created the table yet
            return {"rows": [], "matching": 0, "more": False, "ready": False}
        finally:
            conn.close()
        return {"rows": [row_out(r) for r in rows[:limit]], "matching": matching, "more": len(rows) > limit,
                "ready": True}

    def summary(self) -> dict:
        conn = self._conn()
        if conn is None:
            return {"total": 0, "today": 0, "week": 0, "shops": [], "ready": False}
        today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        try:
            def count(since: datetime) -> int:
                return conn.execute("SELECT COUNT(*) FROM sent_notifications WHERE sent_at >= ?",
                                    (since.isoformat(timespec="seconds"),)).fetchone()[0]
            total = conn.execute("SELECT COUNT(*) FROM sent_notifications").fetchone()[0]
            shops = [{"name": n, "count": c, "last": last} for n, c, last in conn.execute(
                "SELECT display_name, COUNT(*), MAX(sent_at) FROM sent_notifications "
                "WHERE display_name IS NOT NULL AND display_name != '' "
                "GROUP BY display_name ORDER BY COUNT(*) DESC, MAX(sent_at) DESC LIMIT 200")]
            return {"total": total, "today": count(today), "week": count(today - timedelta(days=6)), "shops": shops,
                    "ready": True}
        except sqlite3.OperationalError:
            return {"total": 0, "today": 0, "week": 0, "shops": [], "ready": False}
        finally:
            conn.close()


def make_handler(folder: Path, store: Store, dev: bool):
    cache = {"mtime": None, "secret": ""}

    def secret() -> str:
        try:
            mtime = (folder / ".env").stat().st_mtime
        except OSError:
            mtime = None
        if mtime != cache["mtime"]:
            cache.update(mtime=mtime, secret=read_secret(folder))
        return cache["secret"]

    class Handler(BaseHTTPRequestHandler):
        server_version = "TGTGHistory"
        sys_version = ""

        def _send(self, status: int, body: bytes, ctype: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, data: dict, status: int = 200) -> None:
            self._send(status, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def _allowed(self) -> bool:
            expected = secret()
            if not expected:
                return dev
            return hmac.compare_digest(self.headers.get("X-Hub-Secret", "").encode(), expected.encode())

        def do_HEAD(self) -> None:
            self.do_GET()

        def do_GET(self) -> None:
            url = urlparse(self.path)
            if url.path == "/health":
                return self._send(200, b"ok", "text/plain")
            if not self._allowed():
                return self._send(403, b"Open this app from Pineapple Hub.", "text/plain; charset=utf-8")
            query = {k: v[0] for k, v in parse_qs(url.query).items()}
            try:
                if url.path in ("/", "/index.html"):
                    return self._send(200, PAGE_FILE.read_bytes(), "text/html; charset=utf-8")
                if url.path == "/api/notifications":
                    num = lambda key, default: int(query.get(key) or default)
                    return self._json(store.notifications(
                        q=query.get("q", "").strip()[:100], shop=query.get("shop", "")[:300],
                        kind=query.get("kind", ""), days=max(0, min(num("days", 0), 3660)),
                        before=max(0, num("before", 0)), limit=max(1, min(num("limit", 100), MAX_LIMIT))))
                if url.path == "/api/summary":
                    return self._json(store.summary())
            except ValueError:
                return self._json({"error": "bad_request"}, 400)
            except sqlite3.Error as err:
                return self._json({"error": "database", "detail": str(err)}, 500)
            return self._send(404, b"Not found", "text/plain")

        def log_message(self, *args) -> None:  # keep the journal quiet
            pass

    return Handler


def main(argv: list[str]) -> None:
    args = [a for a in argv if not a.startswith("--")]
    if len(args) != 2:
        sys.exit("usage: app.py <app folder> <port> [--dev]")
    folder, port = Path(args[0]).expanduser().resolve(), int(args[1])
    store = Store(Path(os.environ.get("TGTG_SENT_DB") or DEFAULT_DB).expanduser())
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(folder, store, "--dev" in argv))
    print(f"TGTG History on http://127.0.0.1:{port}, reading {store.path}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main(sys.argv[1:])
