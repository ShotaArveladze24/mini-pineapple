#!/usr/bin/env python3
"""💰 Funding Scout for Pineapple Hub: calls for funding (grants, funds, challenges) that UN agencies can apply to,
found by another AI session with web search and imported here as JSON files (format funding-scout/1).

    python3 app.py <data folder> <port> [--dev]     (listens on 127.0.0.1 only; standard library only)

The data folder holds fundscout.db (SQLite) and .env: HUB_SECRET (written by the hub) and SMTP_PASSWORD (the mail
account's password, set by the Admin in Settings, for sending favourites by e-mail). The request and the file format
are in funding.py (calls) and trends.py (trending topics, format funding-trends/1), and published under fundscout/import/ in the repository.
"""
import base64
import hmac
import json
import os
import re
import smtplib
import sqlite3
import ssl
import sys
import threading
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import funding  # noqa: E402
import trends  # noqa: E402

STATIC = HERE / "static"
TZ = ZoneInfo("Europe/Zurich")
MAX_BODY = 3 * 1024 * 1024  # an imported file
DEFAULTS = {"topics": "\n".join(funding.DEFAULT_TOPICS), "keywords": "", "excluded": "",
            "min_usd": str(funding.DEFAULT_MIN_USD), "max_usd": str(funding.DEFAULT_MAX_USD), "lang": "en",
            "trend_areas": "\n".join(trends.DEFAULT_AREAS),
            "smtp_host": "", "smtp_port": "587", "smtp_security": "starttls", "smtp_user": "", "smtp_from": ""}
EMAIL = re.compile(r"^[^@\s<>\"',;]{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,24}$")
CALL_FIELDS = ("title", "funder", "funder_type", "funder_city", "funder_country", "apply_url", "info_url", "deadline",
               "deadline_text", "amount_min_usd", "amount_max_usd", "amount_text", "topics", "un_eligibility",
               "eligibility", "regions", "description", "notes")


class Problem(Exception):
    def __init__(self, code: str, status: int = 400):
        super().__init__(code)
        self.code, self.status = code, status


def now_utc() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def today() -> str:
    return datetime.now(TZ).date().isoformat()


# ------------------------------------------------------------------ .env

def watcher_status(folder: Path) -> dict | None:
    """What the File Watcher (docs/FILEWATCHER.md) did last with the files for this app; None when it is not installed."""
    try:
        state = json.loads((folder.parent / "file-watcher" / "state.json").read_text(encoding="utf-8"))
        files = [f for f in state["files"].values() if f["app"] in ("funding-scout", "")]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return {"checked_at": state.get("checked_at"), "problem": bool(state.get("problem")),
            "files": sorted(files, key=lambda f: f["at"], reverse=True)[:3]}


def read_env(folder: Path) -> dict:
    out = {}
    try:
        for line in (folder / ".env").read_text(encoding="utf-8").splitlines():
            key, sep, value = line.partition("=")
            if sep and key.strip() and not key.strip().startswith("#"):
                out[key.strip()] = value.strip().strip("'\"")
    except OSError:
        pass
    return out


def write_env(folder: Path, key: str, value: str) -> None:
    """Set (or, with "", remove) one line of .env, keeping the others; the file stays private."""
    if not re.fullmatch(r"[A-Z_][A-Z0-9_]*", key) or re.search(r"[\s'\"\\]", value):
        raise Problem("bad_request")
    path = folder / ".env"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    lines = [ln for ln in lines if ln.partition("=")[0].strip() != key]
    if value:
        lines.append(f"{key}={value}")
    tmp = path.with_suffix(".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def smtp_password(folder: Path) -> str:
    v = read_env(folder).get("SMTP_PASSWORD", "")
    try:
        return base64.b64decode(v.removeprefix("b64:")).decode() if v.startswith("b64:") else v
    except (ValueError, UnicodeDecodeError):
        return ""


def lines_of(value, limit=40, size=80) -> list[str]:
    items = value.replace(";", "\n").splitlines() if isinstance(value, str) else list(value or [])
    out = []
    for x in items[:limit]:
        x = re.sub(r"\s+", " ", str(x)).strip()[:size]
        if x and x.lower() not in (o.lower() for o in out):
            out.append(x)
    return out


# ------------------------------------------------------------------ data

class Store:
    def __init__(self, folder: Path):
        self.db = folder / "fundscout.db"
        self.lock = threading.Lock()
        with self.conn() as c:
            c.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS imports (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, user_id TEXT,
                user_name TEXT, filename TEXT, generated_by TEXT, searched_at TEXT, count INTEGER, kept INTEGER,
                new INTEGER, updated INTEGER, notes TEXT NOT NULL DEFAULT '', summary TEXT NOT NULL DEFAULT '');
            CREATE TABLE IF NOT EXISTS calls (id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT NOT NULL UNIQUE,
                title TEXT, funder TEXT, funder_type TEXT, funder_city TEXT, funder_country TEXT, apply_url TEXT,
                info_url TEXT, deadline TEXT, deadline_text TEXT, amount_min_usd REAL, amount_max_usd REAL,
                amount_text TEXT, topics TEXT NOT NULL DEFAULT '[]', un_eligibility TEXT, eligibility TEXT,
                regions TEXT, description TEXT, notes TEXT, first_import_id INTEGER, last_import_id INTEGER,
                changed_import_id INTEGER, prev_deadline TEXT, first_seen TEXT, last_seen TEXT,
                hidden INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS favorites (user_id TEXT NOT NULL,
                call_id INTEGER NOT NULL REFERENCES calls(id) ON DELETE CASCADE, note TEXT NOT NULL DEFAULT '',
                added_at TEXT, PRIMARY KEY (user_id, call_id));
            CREATE TABLE IF NOT EXISTS trend_imports (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, user_id TEXT,
                user_name TEXT, filename TEXT, generated_by TEXT, searched_at TEXT, count INTEGER, kept INTEGER,
                opportunities INTEGER, notes TEXT NOT NULL DEFAULT '', summary TEXT NOT NULL DEFAULT '');
            CREATE TABLE IF NOT EXISTS trends (id INTEGER PRIMARY KEY AUTOINCREMENT,
                import_id INTEGER NOT NULL REFERENCES trend_imports(id) ON DELETE CASCADE, key TEXT NOT NULL,
                data TEXT NOT NULL, UNIQUE (import_id, key));
            CREATE TABLE IF NOT EXISTS trends_hidden (key TEXT PRIMARY KEY, name TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS users (user_id TEXT PRIMARY KEY, email TEXT NOT NULL DEFAULT '');
            """)

    def conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.db, timeout=15)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys = ON")
        return c

    # ---------- settings
    def settings(self) -> dict:
        with self.conn() as c:
            rows = dict(c.execute("SELECT key, value FROM settings").fetchall())
        return {k: rows.get(k, v) for k, v in DEFAULTS.items()}

    def criteria(self) -> dict:
        s = self.settings()
        return {"topics": lines_of(s["topics"]), "keywords": lines_of(s["keywords"]),
                "excluded": lines_of(s["excluded"]), "min_usd": float(s["min_usd"]), "max_usd": float(s["max_usd"]),
                "lang": s["lang"]}

    def save_settings(self, body: dict) -> None:
        clean = {}
        for k in ("topics", "keywords", "excluded"):
            if k in body:
                clean[k] = "\n".join(lines_of(body[k]))
        if "trend_areas" in body:  # emptied: back to the areas of ITU-D
            clean["trend_areas"] = "\n".join(lines_of(body["trend_areas"])) or DEFAULTS["trend_areas"]
        if "topics" in clean and not clean["topics"]:
            raise Problem("topics_required")
        s = self.settings()
        try:
            lo = float(body.get("min_usd", s["min_usd"]))
            hi = float(body.get("max_usd", s["max_usd"]))
        except (TypeError, ValueError):
            raise Problem("bad_budget") from None
        if not 0 <= lo < hi <= 1e10:
            raise Problem("bad_budget")
        clean.update(min_usd=f"{lo:g}", max_usd=f"{hi:g}")
        if "lang" in body:
            if body["lang"] not in funding.LANGS:
                raise Problem("bad_request")
            clean["lang"] = body["lang"]
        if "smtp_host" in body:
            host = str(body["smtp_host"] or "").strip().lower()
            if host and not re.fullmatch(r"[a-z0-9.-]{3,190}", host):
                raise Problem("bad_smtp")
            clean["smtp_host"] = host
        if "smtp_port" in body:
            try:
                port = int(body["smtp_port"] or 587)
            except (TypeError, ValueError):
                raise Problem("bad_smtp") from None
            if not 1 <= port <= 65535:
                raise Problem("bad_smtp")
            clean["smtp_port"] = str(port)
        if "smtp_security" in body:
            if body["smtp_security"] not in ("starttls", "ssl"):
                raise Problem("bad_smtp")
            clean["smtp_security"] = body["smtp_security"]
        for k in ("smtp_user", "smtp_from"):
            if k in body:
                v = str(body[k] or "").strip()[:190]
                if v and k == "smtp_from" and not EMAIL.match(v):
                    raise Problem("bad_email")
                clean[k] = v
        with self.lock, self.conn() as c:
            c.executemany("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = "
                          "excluded.value", list(clean.items()))

    # ---------- imports
    def add_import(self, parsed: dict, user_id: str, user_name: str, filename: str) -> dict:
        """Store the calls of one imported file: new ones, and known ones updated (deadline or amount changes)."""
        day = today()
        new, updated, changes = 0, 0, []
        with self.lock, self.conn() as c:
            iid = c.execute("INSERT INTO imports (at, user_id, user_name, filename, generated_by, searched_at, count, "
                            "kept, summary) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (now_utc(), user_id, user_name, filename[:120], parsed["generated_by"],
                             parsed["searched_at"], parsed["count"], len(parsed["calls"]), parsed["summary"])).lastrowid
            for call in parsed["calls"]:
                values = [json.dumps(call[k], ensure_ascii=False) if k == "topics" else call[k] for k in CALL_FIELDS]
                old = c.execute("SELECT * FROM calls WHERE key = ?", (call["key"],)).fetchone()
                if not old:
                    c.execute(f"INSERT INTO calls (key, {', '.join(CALL_FIELDS)}, first_import_id, last_import_id, "
                              f"first_seen, last_seen) VALUES (?, {', '.join('?' * len(CALL_FIELDS))}, ?, ?, ?, ?)",
                              (call["key"], *values, iid, iid, day, day))
                    new += 1
                    continue
                updated += 1
                label = f"{call['funder']} · {call['title'][:50]}"
                new_deadline = bool(call["deadline"]) and call["deadline"] != old["deadline"]
                new_amount = bool(call["amount_min_usd"] or call["amount_max_usd"]) and (
                    call["amount_min_usd"], call["amount_max_usd"]) != (old["amount_min_usd"], old["amount_max_usd"])
                if new_deadline:
                    changes.append(f"{label}: deadline {old['deadline'] or '—'} → {call['deadline']}")
                if new_amount:
                    changes.append(f"{label}: amount {old['amount_text'] or money(dict(old))} → "
                                   f"{call['amount_text'] or money(call)}")
                c.execute(f"UPDATE calls SET {', '.join(f'{k} = ?' for k in CALL_FIELDS)}, last_import_id = ?, "
                          "last_seen = ?, changed_import_id = CASE WHEN ? THEN ? ELSE changed_import_id END, "
                          "prev_deadline = CASE WHEN ? THEN ? ELSE prev_deadline END WHERE id = ?",
                          (*values, iid, day, new_deadline or new_amount, iid, new_deadline, old["deadline"],
                           old["id"]))
            notes = parsed["notes"] + changes
            c.execute("UPDATE imports SET new = ?, updated = ?, notes = ? WHERE id = ?",
                      (new, updated, "\n".join(notes), iid))
        return {"id": iid, "count": parsed["count"], "kept": len(parsed["calls"]), "new": new, "updated": updated,
                "notes": notes}

    def imports(self, limit: int = 50) -> list[dict]:
        with self.conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM imports ORDER BY id DESC LIMIT ?", (limit,))]

    def delete_import_calls(self, iid: int) -> int:
        """Undo an import: the calls it brought for the first time go (favourites of them too)."""
        with self.lock, self.conn() as c:
            if not c.execute("SELECT 1 FROM imports WHERE id = ?", (iid,)).fetchone():
                raise Problem("not_found", 404)
            n = c.execute("DELETE FROM calls WHERE first_import_id = ? AND (last_import_id = ? OR last_import_id IS NULL)",
                          (iid, iid)).rowcount
            c.execute("DELETE FROM imports WHERE id = ?", (iid,))
        return n

    # ---------- trends: every imported report is kept whole, and a topic is followed over them by its name
    def trends_prompt(self) -> str:
        with self.conn() as c:
            hidden = [r[0] for r in c.execute("SELECT name FROM trends_hidden ORDER BY name LIMIT 60")]
        crit = self.criteria()
        return trends.build_prompt(crit, lines_of(self.settings()["trend_areas"]), crit["topics"], hidden)

    def add_trends(self, parsed: dict, user_id: str, user_name: str, filename: str) -> dict:
        with self.lock, self.conn() as c:
            known = {r[0] for r in c.execute("SELECT DISTINCT key FROM trends")}
            iid = c.execute("INSERT INTO trend_imports (at, user_id, user_name, filename, generated_by, searched_at, "
                            "count, kept, opportunities, notes, summary) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (now_utc(), user_id, user_name, filename[:120], parsed["generated_by"],
                             parsed["searched_at"], parsed["count"], len(parsed["trends"]), parsed["opportunities"],
                             "\n".join(parsed["notes"]), parsed["summary"])).lastrowid
            c.executemany("INSERT INTO trends (import_id, key, data) VALUES (?, ?, ?)",
                          [(iid, t["key"], json.dumps(t, ensure_ascii=False)) for t in parsed["trends"]])
        return {"kind": "trends", "id": iid, "count": parsed["count"], "kept": len(parsed["trends"]),
                "new": sum(t["key"] not in known for t in parsed["trends"]),
                "opportunities": parsed["opportunities"], "notes": parsed["notes"]}

    def trends(self) -> dict:
        """Each topic as in the last report that has it, with its score and momentum in every report."""
        with self.conn() as c:
            reports = [dict(r) for r in c.execute("SELECT * FROM trend_imports ORDER BY id DESC LIMIT 50")]
            hidden = {r[0] for r in c.execute("SELECT key FROM trends_hidden")}
            rows = c.execute("SELECT t.id, t.import_id, t.key, t.data, i.at FROM trends t JOIN trend_imports i ON "
                             "i.id = t.import_id ORDER BY t.import_id").fetchall()
            in_calls = {r[0] for r in c.execute("SELECT key FROM calls")}
        followed = {trends.trend_key(t[:60]) for t in self.criteria()["topics"]}
        found: dict[str, dict] = {}
        for r in rows:
            data = json.loads(r["data"])
            history = found[r["key"]]["history"] if r["key"] in found else []
            history.append({"at": r["at"], "score": data["score"], "momentum": data["momentum"]})
            found[r["key"]] = data | {"id": r["id"], "import_id": r["import_id"], "history": history}
        for t in found.values():
            t["followed"], t["hidden"] = t["key"] in followed, t["key"] in hidden
            for o in t["opportunities"]:
                o["in_calls"] = o["key"] in in_calls
        return {"trends": list(found.values()), "reports": reports}

    def _trend(self, c: sqlite3.Connection, tid: int) -> dict:
        r = c.execute("SELECT data FROM trends WHERE id = ?", (tid,)).fetchone()
        if not r:
            raise Problem("not_found", 404)
        return json.loads(r["data"])

    def hide_trend(self, tid: int, hidden: bool) -> None:
        with self.lock, self.conn() as c:
            t = self._trend(c, tid)
            c.execute("DELETE FROM trends_hidden WHERE key = ?", (t["key"],))
            if hidden:
                c.execute("INSERT INTO trends_hidden VALUES (?, ?)", (t["key"], t["name"]))

    def follow_trend(self, tid: int, on: bool) -> None:
        """Add the topic to the ones the request for calls searches (or take it out again)."""
        with self.conn() as c:
            t = self._trend(c, tid)
        topics = [x for x in self.criteria()["topics"] if trends.trend_key(x[:60]) != t["key"]]
        if on:
            if len(topics) >= 40:
                raise Problem("too_many_topics", 409)
            topics.append(t["name"])
        self.save_settings({"topics": topics})

    def add_trend_call(self, tid: int, key: str) -> bool:
        """Copy an opportunity of a trend into the calls. False when it is there already."""
        day = today()
        with self.lock, self.conn() as c:
            o = next((o for o in self._trend(c, tid)["opportunities"] if o["key"] == key), None)
            if not o or o["kind"] == "signal":
                raise Problem("not_found", 404)
            values = [json.dumps(o[k], ensure_ascii=False) if k == "topics" else o[k] for k in CALL_FIELDS]
            return bool(c.execute(f"INSERT OR IGNORE INTO calls (key, {', '.join(CALL_FIELDS)}, first_seen, last_seen) "
                                  f"VALUES (?, {', '.join('?' * len(CALL_FIELDS))}, ?, ?)",
                                  (o["key"], *values, day, day)).rowcount)

    def delete_report(self, iid: int) -> None:
        with self.lock, self.conn() as c:
            if not c.execute("DELETE FROM trend_imports WHERE id = ?", (iid,)).rowcount:
                raise Problem("not_found", 404)

    # ---------- calls
    def calls(self, user_id: str) -> list[dict]:
        with self.conn() as c:
            rows = [dict(r) for r in c.execute(
                "SELECT calls.*, f.note AS fav_note, f.added_at AS fav_at FROM calls LEFT JOIN favorites f "
                "ON f.call_id = calls.id AND f.user_id = ? ORDER BY COALESCE(deadline, '9999'), id", (user_id,))]
        for r in rows:
            r["topics"] = json.loads(r["topics"] or "[]")
            r["favorite"] = r.pop("fav_at") is not None
        return rows

    def favorites(self, user_id: str) -> list[dict]:
        rows = [c for c in self.calls(user_id) if c["favorite"]]
        for r in rows:
            r["note"] = r["fav_note"] or ""
        return rows

    def set_hidden(self, cid: int, hidden: bool) -> None:
        with self.lock, self.conn() as c:
            if not c.execute("UPDATE calls SET hidden = ? WHERE id = ?", (1 if hidden else 0, cid)).rowcount:
                raise Problem("not_found", 404)

    def set_favorite(self, user_id: str, cid: int, on: bool, note: str | None) -> None:
        if not user_id:
            raise Problem("no_user", 403)
        with self.lock, self.conn() as c:
            if not c.execute("SELECT 1 FROM calls WHERE id = ?", (cid,)).fetchone():
                raise Problem("not_found", 404)
            if not on:
                c.execute("DELETE FROM favorites WHERE user_id = ? AND call_id = ?", (user_id, cid))
                return
            c.execute("INSERT INTO favorites (user_id, call_id, note, added_at) VALUES (?, ?, ?, ?) ON CONFLICT "
                      "(user_id, call_id) DO UPDATE SET note = COALESCE(?, note)",
                      (user_id, cid, (note or "")[:1000], now_utc(), None if note is None else note[:1000]))

    def user_email(self, user_id: str) -> str:
        with self.conn() as c:
            r = c.execute("SELECT email FROM users WHERE user_id = ?", (user_id,)).fetchone()
        return r["email"] if r else ""

    def set_user_email(self, user_id: str, email: str) -> None:
        with self.lock, self.conn() as c:
            c.execute("INSERT INTO users VALUES (?, ?) ON CONFLICT(user_id) DO UPDATE SET email = excluded.email",
                      (user_id, email[:400]))


# ------------------------------------------------------------------ e-mail

def money(c: dict) -> str:
    lo, hi = c.get("amount_min_usd"), c.get("amount_max_usd")
    fmt = lambda n: f"{n / 1e6:g}M" if n >= 1e6 else f"{n / 1e3:g}k"
    if lo and hi:
        return f"{fmt(lo)}–{fmt(hi)} USD"
    if hi:
        return f"up to {fmt(hi)} USD"
    if lo:
        return f"from {fmt(lo)} USD"
    return c.get("amount_text") or "amount not stated"


def mail_text(calls: list[dict], sender: str) -> tuple[str, str]:
    """The favourites as plain text and as HTML."""
    plain, rows = [f"Funding Scout: {len(calls)} favourite calls, sent by {sender} on {today()}.", ""], []
    for i, c in enumerate(calls, 1):
        based = ", ".join(x for x in (c["funder_city"], c["funder_country"]) if x) or "?"
        plain += [f"{i}. {c['title']}", f"   Funder: {c['funder']} ({based})", f"   Amount: {money(c)}",
                  f"   Deadline: {c['deadline_text'] or c['deadline'] or 'not stated'}",
                  f"   UN eligibility: {c['un_eligibility']}", f"   Apply: {c['apply_url'] or c['info_url'] or '—'}"]
        if c.get("note"):
            plain.append(f"   Note: {c['note']}")
        plain.append("")
        link = c["apply_url"] or c["info_url"]
        title = f'<a href="{escape(link)}">{escape(c["title"])}</a>' if link else escape(c["title"])
        rows.append(
            f"<tr><td style='padding:6px;border-top:1px solid #ddd'><b>{title}</b>"
            f"{'<br><i>' + escape(c['note']) + '</i>' if c.get('note') else ''}</td>"
            f"<td style='padding:6px;border-top:1px solid #ddd'>{escape(c['funder'])}<br><small>{escape(based)}</small></td>"
            f"<td style='padding:6px;border-top:1px solid #ddd;white-space:nowrap'>{escape(money(c))}</td>"
            f"<td style='padding:6px;border-top:1px solid #ddd;white-space:nowrap'>"
            f"{escape(c['deadline'] or c['deadline_text'] or '—')}</td>"
            f"<td style='padding:6px;border-top:1px solid #ddd'>{escape(c['un_eligibility'])}</td></tr>")
    html = (f"<p>Funding Scout: <b>{len(calls)}</b> favourite calls, sent by {escape(sender)} on {today()}. "
            "The full details are in the attached CSV file.</p><table style='border-collapse:collapse;font:14px "
            "sans-serif'><tr style='text-align:left'><th>Call</th><th>Funder (based in)</th><th>Amount</th>"
            f"<th>Deadline</th><th>UN eligibility</th></tr>{''.join(rows)}</table>")
    return "\n".join(plain), html


def send_mail(folder: Path, s: dict, to: list[str], subject: str, plain: str, html: str | None = None,
              attachment: tuple[str, str] | None = None) -> None:
    if not s["smtp_host"] or not s["smtp_from"]:
        raise Problem("no_smtp", 409)
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, formataddr(("Funding Scout", s["smtp_from"])), ", ".join(to)
    msg["Message-ID"] = make_msgid(domain=s["smtp_from"].split("@")[-1])
    msg.set_content(plain)
    if html:
        msg.add_alternative(f"<!DOCTYPE html><html><body>{html}</body></html>", subtype="html")
    if attachment:
        msg.add_attachment(attachment[1].encode("utf-8"), maintype="text", subtype="csv", filename=attachment[0])
    ctx = ssl.create_default_context()
    try:
        if s["smtp_security"] == "ssl":
            server = smtplib.SMTP_SSL(s["smtp_host"], int(s["smtp_port"]), timeout=30, context=ctx)
        else:
            server = smtplib.SMTP(s["smtp_host"], int(s["smtp_port"]), timeout=30)
            server.starttls(context=ctx)
        with server:
            if s["smtp_user"]:
                server.login(s["smtp_user"], smtp_password(folder))
            server.send_message(msg)
    except smtplib.SMTPAuthenticationError:
        raise Problem("smtp_auth", 502) from None
    except (smtplib.SMTPException, OSError) as e:
        print(f"mail: {type(e).__name__}: {e}", flush=True)
        raise Problem("smtp_failed", 502) from None


def recipients(value) -> list[str]:
    to = [x.strip() for x in re.split(r"[,;\s]+", str(value or "")) if x.strip()]
    if not to or len(to) > 5 or not all(EMAIL.match(x) for x in to):
        raise Problem("bad_email")
    return to


# ------------------------------------------------------------------ web

ROUTE = re.compile(r"^/api/(calls|imports|trends|reports)/(\d+)(?:/(hide|favorite|follow|call))?$")


def make_handler(folder: Path, store: Store, dev: bool = False):
    cache = {"mtime": None, "secret": ""}
    mail_lock = threading.Lock()

    def secret() -> str:
        try:
            mtime = (folder / ".env").stat().st_mtime
        except OSError:
            mtime = None
        if mtime != cache["mtime"]:
            cache.update(mtime=mtime, secret=read_env(folder).get("HUB_SECRET", ""))
        return cache["secret"]

    class Handler(BaseHTTPRequestHandler):
        server_version = "FundingScout"
        sys_version = ""

        def _send(self, status: int, body: bytes, ctype: str, cache_control: str = "no-store",
                  filename: str | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache_control)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            if filename:
                self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, data, status: int = 200) -> None:
            self._send(status, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def _allowed(self) -> bool:
            expected = secret()
            if not expected:
                return dev
            return hmac.compare_digest(self.headers.get("X-Hub-Secret", "").encode(), expected.encode())

        def _user(self) -> tuple[str, str, bool]:
            uid = (self.headers.get("X-Hub-User") or "").strip()[:20]
            name = unquote(self.headers.get("X-Hub-Name") or "").strip()[:60]
            admin = self.headers.get("X-Hub-Admin") == "1" or (dev and not secret())
            uid = uid if uid.lstrip("-").isdigit() else ("dev" if dev and not secret() else "")
            return uid, name, admin

        def _body(self) -> dict:
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                raise Problem("too_big", 413)
            try:
                data = json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                raise Problem("bad_request") from None
            if not isinstance(data, dict):
                raise Problem("bad_request")
            return data

        def _state(self) -> dict:
            uid, name, admin = self._user()
            s = store.settings()
            settings = {k: s[k] for k in ("topics", "keywords", "excluded", "min_usd", "max_usd", "lang",
                                            "trend_areas")}
            if admin:
                settings.update({k: s[k] for k in s if k.startswith("smtp_")})
                pw = smtp_password(folder)
                settings["smtp_password"] = f"…{pw[-2:]}" if pw else ""
            return {"watcher": watcher_status(folder),
                    "me": {"id": uid, "name": name, "admin": admin, "email": store.user_email(uid)},
                    "settings": settings, "criteria": store.criteria(), "today": today(),
                    "mail_ready": bool(s["smtp_host"] and s["smtp_from"]),
                    "urls": {"template": funding.TEMPLATE_URL, "schema": funding.SCHEMA_URL,
                             "prompt": funding.PROMPT_URL, "t_template": trends.TEMPLATE_URL,
                             "t_schema": trends.SCHEMA_URL, "t_prompt": trends.PROMPT_URL},
                    "imports": store.imports(30)}

        def do_HEAD(self) -> None:
            self.do_GET()

        def do_GET(self) -> None:
            url = urlparse(self.path)
            if url.path == "/health":
                return self._send(200, b"ok", "text/plain")
            if not self._allowed():
                return self._send(403, b"Open this app from Pineapple Hub.", "text/plain; charset=utf-8")
            uid = self._user()[0]
            try:
                if url.path in ("/", "/index.html"):
                    return self._send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8", "no-cache")
                if url.path == "/favicon.ico":
                    icon = ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'>"
                            "<text y='.9em' font-size='90'>💰</text></svg>")
                    return self._send(200, icon.encode(), "image/svg+xml", "max-age=86400")
                if url.path == "/api/state":
                    return self._json(self._state())
                if url.path == "/api/calls":
                    return self._json({"calls": store.calls(uid), "today": today()})
                if url.path == "/api/prompt":
                    return self._json({"prompt": funding.build_prompt(store.criteria()), "trends": store.trends_prompt()})
                if url.path == "/api/trends":
                    return self._json(store.trends() | {"today": today()})
                if url.path in ("/api/favorites.csv", "/api/favorites.json"):
                    favs = store.favorites(uid)
                    name = f"funding-scout-favourites-{today()}"
                    if url.path.endswith(".csv"):
                        return self._send(200, funding.to_csv(favs).encode("utf-8"), "text/csv; charset=utf-8",
                                          filename=name + ".csv")
                    keep = [{**{k: c[k] for k in CALL_FIELDS}, "note": c["note"]} for c in favs]
                    body = json.dumps({"format": funding.FORMAT, "exported_at": now_utc(), "opportunities": keep},
                                      ensure_ascii=False, indent=2)
                    return self._send(200, body.encode(), "application/json; charset=utf-8", filename=name + ".json")
                if url.path == "/api/favorites.txt":  # for a mail written in the user's own mail app
                    return self._json({"text": mail_text(store.favorites(uid), self._user()[1] or "Funding Scout")[0]})
                return self._json({"error": "not_found"}, 404)
            except Problem as e:
                return self._json({"error": e.code}, e.status)

        def _write(self, method: str) -> None:
            url = urlparse(self.path)
            if not self._allowed():
                return self._send(403, b"Open this app from Pineapple Hub.", "text/plain; charset=utf-8")
            uid, name, admin = self._user()
            try:
                body = self._body()
                if url.path == "/api/import" and method == "POST":
                    try:
                        data = funding.parse_json(body.get("data", body.get("text")))
                        is_trends = trends.is_trends(data)
                        parsed = (trends if is_trends else funding).parse_import(data, store.criteria(), today())
                    except funding.ImportProblem as e:
                        raise Problem(str(e)) from None
                    add = store.add_trends if is_trends else store.add_import
                    return self._json(add(parsed, uid, name, str(body.get("filename") or "")), 201)
                if url.path == "/api/settings" and method == "PUT":
                    if not admin:
                        raise Problem("admin_only", 403)
                    store.save_settings(body)
                    if body.get("clear_smtp_password"):
                        write_env(folder, "SMTP_PASSWORD", "")
                    elif body.get("smtp_password"):
                        pw = str(body["smtp_password"])[:300]
                        write_env(folder, "SMTP_PASSWORD", "b64:" + base64.b64encode(pw.encode()).decode())
                    return self._json({"ok": True})
                if url.path in ("/api/favorites/mail", "/api/mail-test") and method == "POST":
                    if url.path == "/api/mail-test" and not admin:
                        raise Problem("admin_only", 403)
                    to = recipients(body.get("to"))
                    s = store.settings()
                    if not mail_lock.acquire(timeout=1):
                        raise Problem("busy", 409)
                    try:
                        if url.path == "/api/mail-test":
                            send_mail(folder, s, to, "Funding Scout: test", "Funding Scout can send e-mail. ✓")
                            return self._json({"ok": True})
                        favs = store.favorites(uid)
                        if not favs:
                            raise Problem("no_favorites", 409)
                        plain, html = mail_text(favs, name or "Funding Scout")
                        send_mail(folder, s, to, f"Funding Scout: {len(favs)} favourite calls ({today()})", plain,
                                  html, (f"funding-scout-favourites-{today()}.csv", funding.to_csv(favs)))
                    finally:
                        mail_lock.release()
                    if uid:
                        store.set_user_email(uid, ", ".join(to))
                    return self._json({"ok": True, "sent": len(favs), "to": to})
                m = ROUTE.match(url.path)
                if m and m.group(1) == "calls" and m.group(3) == "favorite" and method == "POST":
                    note = body.get("note")
                    store.set_favorite(uid, int(m.group(2)), bool(body.get("on", True)),
                                       None if note is None else str(note))
                    return self._json({"ok": True})
                if m and m.group(1) == "calls" and m.group(3) == "hide" and method == "POST":
                    store.set_hidden(int(m.group(2)), bool(body.get("hidden", True)))
                    return self._json({"ok": True})
                if m and m.group(1) == "trends" and method == "POST" and m.group(3) in ("hide", "follow", "call"):
                    tid = int(m.group(2))
                    if m.group(3) == "call":
                        return self._json({"ok": True, "added": store.add_trend_call(tid, str(body.get("key") or ""))})
                    if not admin:  # both change what the next request asks for, for everybody
                        raise Problem("admin_only", 403)
                    if m.group(3) == "hide":
                        store.hide_trend(tid, bool(body.get("hidden", True)))
                    else:
                        store.follow_trend(tid, bool(body.get("on", True)))
                    return self._json({"ok": True})
                if m and m.group(1) == "reports" and not m.group(3) and method == "DELETE":
                    if not admin:
                        raise Problem("admin_only", 403)
                    store.delete_report(int(m.group(2)))
                    return self._json({"ok": True})
                if m and m.group(1) == "imports" and not m.group(3) and method == "DELETE":
                    if not admin:
                        raise Problem("admin_only", 403)
                    return self._json({"ok": True, "removed": store.delete_import_calls(int(m.group(2)))})
                return self._json({"error": "not_found"}, 404)
            except Problem as e:
                return self._json({"error": e.code}, e.status)
            except (ValueError, TypeError):
                return self._json({"error": "bad_request"}, 400)

        def do_POST(self) -> None:
            self._write("POST")

        def do_PUT(self) -> None:
            self._write("PUT")

        def do_DELETE(self) -> None:
            self._write("DELETE")

        def log_message(self, fmt, *args):  # errors only
            if len(args) > 1 and str(args[1])[:1] == "5":
                super().log_message(fmt, *args)

    return Handler


def main(argv: list[str]) -> None:
    args = [a for a in argv if not a.startswith("--")]
    if len(args) != 2:
        sys.exit("usage: app.py <data folder> <port> [--dev]")
    folder, port = Path(args[0]).expanduser().resolve(), int(args[1])
    folder.mkdir(parents=True, exist_ok=True)
    store = Store(folder)
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(folder, store, "--dev" in argv))
    server.daemon_threads = True
    print(f"Funding Scout on http://127.0.0.1:{port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main(sys.argv[1:])
