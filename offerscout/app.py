#!/usr/bin/env python3
"""🏷️ Offer Scout for Pineapple Hub: AI agents look every morning for offers on the products you want, in online
shops that deliver to Switzerland and in shops in Geneva, until you switch a product off.

    venv/bin/python app.py <data folder> <port> [--dev]     (listens on 127.0.0.1 only)

The data folder holds offerscout.db (SQLite), venv/ (the `anthropic` SDK) and .env: HUB_SECRET (written by the hub),
TELEGRAM_BOT_TOKEN (Admin → Apps in the hub), ANTHROPIC_API_KEY / GEMINI_API_KEY (Settings in the app, Admin only),
HUB_URL (the hub's address, for links in Telegram). The agents are in agents.py.
"""
import hmac
import json
import os
import re
import sqlite3
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse
from zoneinfo import ZoneInfo

import agents

HERE = Path(__file__).resolve().parent
STATIC = HERE / "static"
TZ = ZoneInfo("Europe/Zurich")
MAX_BODY = 1024 * 1024  # an imported result file
KEYS = {"anthropic_key": "ANTHROPIC_API_KEY", "gemini_key": "GEMINI_API_KEY"}
DEFAULTS = {"provider": "none", "claude_model": "claude-opus-5-6", "gemini_model": "gemini-flash-latest",
            "effort": "medium", "run_time": "07:00", "lang": "it",
            "always_sites": "\n".join(agents.ALWAYS_SITES)}
FIRST_WATCH = {
    "product": "Lavatrice a carica dall'alto",
    "details": ("Lavatrice con carica dall'alto (top loader; Toplader-Waschmaschine; lave-linge à chargement par le "
                "haut), nuova, larghezza circa 40-45 cm. Consegna in Svizzera oppure in un negozio a Ginevra."),
    "max_price": 1000,
    "min_price": 350,
    "excluded_brands": ["Candy"],
}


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
        files = [f for f in state["files"].values() if f["app"] in ("offer-scout", "")]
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
        raise Problem("bad_key")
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


def mask(value: str) -> str:
    return f"…{value[-4:]}" if value else ""


# ------------------------------------------------------------------ data

class Store:
    def __init__(self, folder: Path):
        self.folder = folder
        self.db = folder / "offerscout.db"
        self.lock = threading.Lock()
        with self.conn() as c:
            c.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS watches (id INTEGER PRIMARY KEY AUTOINCREMENT, product TEXT NOT NULL,
                details TEXT NOT NULL DEFAULT '', max_price REAL NOT NULL, agents TEXT NOT NULL,
                notify TEXT NOT NULL DEFAULT 'news', enabled INTEGER NOT NULL DEFAULT 1,
                owner_id TEXT, owner_name TEXT, created_at TEXT, last_run_date TEXT);
            CREATE TABLE IF NOT EXISTS runs (id INTEGER PRIMARY KEY AUTOINCREMENT,
                watch_id INTEGER NOT NULL REFERENCES watches(id) ON DELETE CASCADE,
                started_at TEXT, finished_at TEXT, trigger TEXT, status TEXT, provider TEXT, model TEXT,
                cost_usd REAL, searches INTEGER DEFAULT 0, tokens_in INTEGER DEFAULT 0, tokens_out INTEGER DEFAULT 0,
                found INTEGER DEFAULT 0, new INTEGER DEFAULT 0, drops INTEGER DEFAULT 0,
                summary TEXT NOT NULL DEFAULT '', log TEXT NOT NULL DEFAULT '');
            CREATE INDEX IF NOT EXISTS runs_watch ON runs (watch_id, id);
            CREATE TABLE IF NOT EXISTS offers (id INTEGER PRIMARY KEY AUTOINCREMENT,
                watch_id INTEGER NOT NULL REFERENCES watches(id) ON DELETE CASCADE, key TEXT NOT NULL,
                title TEXT, brand TEXT, model TEXT, shop TEXT, url TEXT, channel TEXT, store_address TEXT,
                availability TEXT, delivery TEXT, notes TEXT, agent TEXT,
                price REAL, regular_price REAL, prev_price REAL, lowest_price REAL,
                first_seen TEXT, last_seen TEXT, last_run_id INTEGER, verified TEXT, hidden INTEGER NOT NULL DEFAULT 0,
                history TEXT NOT NULL DEFAULT '[]', UNIQUE (watch_id, key));
            """)
            cols = {r[1] for r in c.execute("PRAGMA table_info(watches)")}
            ocols = {r[1] for r in c.execute("PRAGMA table_info(offers)")}
            if "changed_run_id" not in ocols:  # added on 2026-12-24: the run in which the price last changed
                c.execute("ALTER TABLE offers ADD COLUMN changed_run_id INTEGER")
                c.execute("ALTER TABLE offers ADD COLUMN first_run_id INTEGER")
            rcols = {r[1] for r in c.execute("PRAGMA table_info(runs)")}
            if "rises" not in rcols:
                c.execute("ALTER TABLE runs ADD COLUMN rises INTEGER DEFAULT 0")
                c.execute("ALTER TABLE runs ADD COLUMN unchanged INTEGER DEFAULT 0")
            if "min_price" not in cols:  # added on 2026-12-24; the first product gets its limits from then
                c.execute("ALTER TABLE watches ADD COLUMN min_price REAL NOT NULL DEFAULT 0")
                c.execute("ALTER TABLE watches ADD COLUMN excluded_brands TEXT NOT NULL DEFAULT '[]'")
                c.execute("UPDATE watches SET min_price = ?, excluded_brands = ? WHERE product = ?",
                          (FIRST_WATCH["min_price"], json.dumps(FIRST_WATCH["excluded_brands"]), FIRST_WATCH["product"]))
            if not c.execute("SELECT 1 FROM settings WHERE key = 'seeded'").fetchone():
                c.execute("INSERT INTO watches (product, details, max_price, min_price, excluded_brands, agents, "
                          "created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                          (FIRST_WATCH["product"], FIRST_WATCH["details"], FIRST_WATCH["max_price"],
                           FIRST_WATCH["min_price"], json.dumps(FIRST_WATCH["excluded_brands"]),
                           json.dumps(list(agents.AGENTS)), now_utc()))
                c.execute("INSERT INTO settings VALUES ('seeded', '1')")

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

    def save_settings(self, body: dict) -> None:
        clean = {}
        if "provider" in body:
            if body["provider"] not in (*agents.PROVIDERS, "none"):
                raise Problem("bad_provider")
            clean["provider"] = body["provider"]
        for k in ("claude_model", "gemini_model"):
            if k in body:
                v = str(body[k]).strip()
                if not re.fullmatch(r"[a-z0-9][a-z0-9.\-]{2,60}", v):
                    raise Problem("bad_model")
                clean[k] = v
        if "effort" in body:
            if body["effort"] not in ("low", "medium", "high"):
                raise Problem("bad_request")
            clean["effort"] = body["effort"]
        if "run_time" in body:
            if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(body["run_time"])):
                raise Problem("bad_time")
            clean["run_time"] = body["run_time"]
        if "always_sites" in body:
            try:
                clean["always_sites"] = "\n".join(agents.clean_sites(body["always_sites"]))
            except ValueError:
                raise Problem("bad_site") from None
        if "lang" in body:
            if body["lang"] not in agents.LANGS:
                raise Problem("bad_request")
            clean["lang"] = body["lang"]
        with self.lock, self.conn() as c:
            c.executemany("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = "
                          "excluded.value", list(clean.items()))

    # ---------- watches
    def claim(self, user_id: str, name: str) -> None:
        """The watch made at install has no owner: the first Admin who opens the app gets its Telegram messages."""
        if user_id and user_id != "0":
            with self.lock, self.conn() as c:
                c.execute("UPDATE watches SET owner_id = ?, owner_name = ? WHERE owner_id IS NULL", (user_id, name))

    def _watch_body(self, body: dict) -> dict:
        product = re.sub(r"\s+", " ", str(body.get("product") or "")).strip()[:120]
        if not product:
            raise Problem("product_required")
        try:
            max_price = float(body.get("max_price"))
        except (TypeError, ValueError):
            raise Problem("price_required") from None
        if not 1 <= max_price <= 1_000_000:
            raise Problem("price_required")
        try:
            min_price = float(body.get("min_price") or 0)
        except (TypeError, ValueError):
            raise Problem("bad_min_price") from None
        if not 0 <= min_price < max_price:
            raise Problem("bad_min_price")
        brands = body.get("excluded_brands") or []
        if isinstance(brands, str):
            brands = brands.split(",")
        brands = list(dict.fromkeys(b for b in (re.sub(r"\s+", " ", str(x)).strip()[:40] for x in brands[:30]) if b))
        chosen = [a for a in (body.get("agents") or []) if a in agents.AGENTS]
        if not chosen:
            raise Problem("agents_required")
        notify = body.get("notify") if body.get("notify") in ("news", "always", "never") else "news"
        return {"product": product, "details": str(body.get("details") or "").strip()[:2000],
                "max_price": round(max_price, 2), "agents": json.dumps(chosen), "notify": notify,
                "enabled": 1 if body.get("enabled", True) else 0, "min_price": round(min_price, 2),
                "excluded_brands": json.dumps(brands, ensure_ascii=False)}

    def add_watch(self, body: dict, user_id: str, name: str, admin: bool = True) -> int:
        if not admin:  # the price limits are the Admin's: only the Admin adds products
            raise Problem("admin_only", 403)
        w = self._watch_body(body)
        with self.lock, self.conn() as c:
            return c.execute("INSERT INTO watches (product, details, max_price, agents, notify, enabled, min_price, "
                             "excluded_brands, owner_id, owner_name, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                             (*w.values(), user_id or None, name, now_utc())).lastrowid

    def update_watch(self, wid: int, body: dict, admin: bool = True) -> None:
        old = self.watch(wid)
        if "excluded_brands" not in body:
            body = {**body, "excluded_brands": old["excluded_brands"]}
        if not admin:  # others may change the rest; the minimum and maximum price stay as the Admin set them
            body = {**body, "min_price": old["min_price"], "max_price": old["max_price"]}
        w = self._watch_body(body)
        with self.lock, self.conn() as c:
            if not c.execute("UPDATE watches SET product = ?, details = ?, max_price = ?, agents = ?, notify = ?, "
                             "enabled = ?, min_price = ?, excluded_brands = ? WHERE id = ?", (*w.values(), wid)).rowcount:
                raise Problem("not_found", 404)
            # offers now above the new maximum are hidden from the list (kept in the database)

    def set_enabled(self, wid: int, enabled: bool) -> None:
        with self.lock, self.conn() as c:
            if not c.execute("UPDATE watches SET enabled = ? WHERE id = ?", (1 if enabled else 0, wid)).rowcount:
                raise Problem("not_found", 404)

    def delete_watch(self, wid: int) -> None:
        with self.lock, self.conn() as c:
            if not c.execute("DELETE FROM watches WHERE id = ?", (wid,)).rowcount:
                raise Problem("not_found", 404)

    def watch(self, wid: int) -> dict:
        with self.conn() as c:
            r = c.execute("SELECT * FROM watches WHERE id = ?", (wid,)).fetchone()
        if not r:
            raise Problem("not_found", 404)
        w = dict(r)
        w["agents"] = json.loads(w["agents"])
        w["excluded_brands"] = json.loads(w["excluded_brands"])
        return w

    def watches(self) -> list[dict]:
        with self.conn() as c:
            rows = [dict(r) for r in c.execute("SELECT * FROM watches ORDER BY enabled DESC, id")]
            for w in rows:
                w["agents"] = json.loads(w["agents"])
                w["excluded_brands"] = json.loads(w["excluded_brands"])
                last = c.execute("SELECT * FROM runs WHERE watch_id = ? ORDER BY id DESC LIMIT 1", (w["id"],)).fetchone()
                w["last_run"] = dict(last) if last else None
                cur = [dict(o) for o in c.execute(
                    "SELECT price, brand, title FROM offers WHERE watch_id = ? AND hidden = 0 AND price <= ? AND "
                    "price >= ? AND last_run_id = ?", (w["id"], w["max_price"], w["min_price"],
                                                       last["id"] if last else -1))
                       if not agents.excluded_brand(o, w["excluded_brands"])]
                w["offers"], w["best_price"] = len(cur), min((o["price"] for o in cur), default=None)
                w["month_cost"] = c.execute("SELECT SUM(cost_usd) FROM runs WHERE watch_id = ? AND started_at >= ?",
                                            (w["id"], datetime.now(UTC).strftime("%Y-%m-01"))).fetchone()[0]
        return rows

    def offers(self, wid: int) -> list[dict]:
        w = self.watch(wid)
        with self.conn() as c:
            rows = [dict(r) for r in c.execute("SELECT * FROM offers WHERE watch_id = ? AND price <= ? AND price >= ? "
                                               "ORDER BY price", (wid, w["max_price"], w["min_price"]))
                    if not agents.excluded_brand(r, w["excluded_brands"])]
        for o in rows:
            o["history"] = json.loads(o["history"])
        return rows

    def runs(self, wid: int, limit: int = 30) -> list[dict]:
        with self.conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM runs WHERE watch_id = ? ORDER BY id DESC LIMIT ?",
                                               (wid, limit))]

    def hide_offer(self, oid: int, hidden: bool) -> None:
        with self.lock, self.conn() as c:
            if not c.execute("UPDATE offers SET hidden = ? WHERE id = ?", (1 if hidden else 0, oid)).rowcount:
                raise Problem("not_found", 404)

    # ---------- runs
    def start_run(self, wid: int, trigger: str, provider: str, model: str) -> int:
        with self.lock, self.conn() as c:
            c.execute("UPDATE watches SET last_run_date = ? WHERE id = ?", (today(), wid))
            return c.execute("INSERT INTO runs (watch_id, started_at, trigger, status, provider, model) "
                             "VALUES (?, ?, ?, 'running', ?, ?)", (wid, now_utc(), trigger, provider, model)).lastrowid

    def finish_run(self, rid: int, **fields) -> None:
        fields["finished_at"] = now_utc()
        with self.lock, self.conn() as c:
            c.execute(f"UPDATE runs SET {', '.join(f'{k} = ?' for k in fields)} WHERE id = ?", (*fields.values(), rid))

    def merge_offers(self, wid: int, rid: int, found: list[dict], rises: list | None = None,
                     same: list | None = None) -> tuple[list[dict], list[dict]]:
        """Store what this run found, comparing each offer with its previous price. Returns (new offers, offers
        whose price went down); offers whose price went up, or stayed the same, are added to rises and same."""
        day = today()
        new, drops = [], []
        rises = [] if rises is None else rises
        same = [] if same is None else same
        with self.lock, self.conn() as c:
            for o in found:
                old = c.execute("SELECT * FROM offers WHERE watch_id = ? AND key = ?", (wid, o["key"])).fetchone()
                cols = ("title", "brand", "model", "shop", "url", "channel", "store_address", "availability",
                        "delivery", "notes", "agent", "price", "regular_price", "verified")
                if not old:
                    c.execute(f"INSERT INTO offers (watch_id, key, {', '.join(cols)}, lowest_price, first_seen, "
                              f"last_seen, last_run_id, first_run_id, history) VALUES (?, ?, {', '.join('?' * len(cols))}, "
                              f"?, ?, ?, ?, ?, ?)", (wid, o["key"], *(o[k] for k in cols), o["price"], day, day, rid,
                                                     rid, json.dumps([[day, o["price"]]])))
                    new.append(o)
                    continue
                history = json.loads(old["history"])
                if not history or history[-1][1] != o["price"]:
                    history.append([day, o["price"]])
                changed = o["price"] != old["price"]
                prev = old["price"] if changed else old["prev_price"]
                if o["price"] < old["price"]:
                    drops.append({**o, "prev_price": old["price"]})
                elif o["price"] > old["price"]:
                    rises.append({**o, "prev_price": old["price"]})
                else:
                    same.append(o)
                c.execute(f"UPDATE offers SET {', '.join(f'{k} = ?' for k in cols)}, prev_price = ?, lowest_price = ?, "
                          "last_seen = ?, last_run_id = ?, history = ?, changed_run_id = ? WHERE id = ?",
                          (*(o[k] for k in cols), prev, min(o["price"], old["lowest_price"] or o["price"]), day, rid,
                           json.dumps(history[-60:]), rid if changed else old["changed_run_id"], old["id"]))
        return new, drops


# ------------------------------------------------------------------ the morning run

class Runner:
    def __init__(self, folder: Path, store: Store):
        self.folder, self.store = folder, store
        self.busy = threading.Lock()  # one run at a time: costs and rate limits stay predictable
        self.current = None

    def start(self, wid: int, trigger: str = "manual", imported: dict | None = None) -> bool:
        if not self.busy.acquire(blocking=False):
            return False
        threading.Thread(target=self._run_locked, args=(wid, trigger, imported), daemon=True).start()
        return True

    def _run_locked(self, wid: int, trigger: str, imported: dict | None = None) -> None:
        try:
            if imported is not None:
                self.run_import(wid, imported)
            else:
                self.run(wid, trigger)
        finally:
            self.current = None
            self.busy.release()

    def run_import(self, wid: int, imported: dict) -> int:
        """A result made elsewhere (another AI session) and imported: the same checks as a search of our own."""
        watch = self.store.watch(wid)
        rid = self.store.start_run(wid, "import", "import", imported["generated_by"] or "file")
        self.current = {"watch_id": wid, "run_id": rid, "agent": "verify"}
        log = [f"imported: {imported['count']} offers in the file, {len(imported['offers'])} kept"
               + (f", searched {imported['searched_at']}" if imported["searched_at"] else "")] + imported["notes"]
        self._finish(watch, rid, imported["offers"], [imported["summary"]] if imported["summary"] else [], log,
                     status="ok", notify=False, provider="import", model=imported["generated_by"] or "file")
        return rid

    def _finish(self, watch, rid, offers, summaries, log, status, notify=True, **fields) -> None:
        """Open each link from the Pi, store the offers (new ones, price drops), close the run, tell the owner."""
        self.current["agent"] = "verify"
        with ThreadPoolExecutor(4) as pool:
            for o, v in zip(offers, pool.map(lambda o: agents.verify(o["url"], o["price"]), offers)):
                o["verified"] = v
        rises, same = [], []
        new, drops = self.store.merge_offers(watch["id"], rid, offers, rises, same)
        if drops or rises or same:
            log.append(f"compared with the previous prices: {len(drops)} down, {len(rises)} up, {len(same)} the same, "
                       f"{len(new)} new")
            log += [f"  {'↘' if o in drops else '↗'} {o['shop']} {o.get('model') or o['title'][:40]}: "
                    f"{o['prev_price']:g} → {o['price']:g} CHF" for o in drops + rises]
        self.store.finish_run(rid, status=status, found=len(offers), new=len(new), drops=len(drops), rises=len(rises),
                              unchanged=len(same), summary="\n\n".join(summaries), log="\n".join(log), **fields)
        if notify:
            self.notify(watch, offers, new, drops, status, log)

    def run(self, wid: int, trigger: str) -> int:
        s = self.store.settings()
        env = read_env(self.folder)
        provider = s["provider"]
        model = s["claude_model"] if provider == "claude" else s["gemini_model"]
        key = env.get("ANTHROPIC_API_KEY" if provider == "claude" else "GEMINI_API_KEY", "")
        watch = self.store.watch(wid)
        rid = self.store.start_run(wid, trigger, provider, model)
        self.current = {"watch_id": wid, "run_id": rid, "agent": None}
        if provider == "none":
            self.store.finish_run(rid, status="no_key", log="Automatic search is off (Settings): import results instead.")
            return rid
        if not key:
            self.store.finish_run(rid, status="no_key", log=f"No {provider} API key: the Admin sets it in Settings.")
            return rid
        log, summaries, found = [], [], {}
        usage = {"tokens_in": 0, "tokens_out": 0, "searches": 0, "cost_usd": 0.0}
        cost_known = True
        failed = 0
        for name in watch["agents"]:
            self.current["agent"] = name
            started = time.monotonic()
            try:
                result = agents.PROVIDERS[provider](key, model, s["effort"], name,
                                                    agents.prompt_for(name, watch, today(), s["lang"],
                                                                      s["always_sites"].split()))
            except agents.AgentError as e:
                failed += 1
                log.append(f"{name}: {e}")
                continue
            except Exception as e:  # noqa: BLE001 - one agent must not stop the others
                failed += 1
                log.append(f"{name}: unexpected error {type(e).__name__}: {e}")
                traceback.print_exc()
                continue
            u = result["usage"]
            if u.get("model") and u["model"] != model:  # Gemini: the set model was gone, another took its place
                log.append(f"{name}: model {model} not found, now using {u['model']}")
                model = u["model"]
                self.store.save_settings({"gemini_model": model})
            for k in ("tokens_in", "tokens_out", "searches"):
                usage[k] += u.get(k) or 0
            if u.get("cost_usd") is None:
                cost_known = False
            else:
                usage["cost_usd"] += u["cost_usd"]
            kept = 0
            for raw in result["offers"][:20]:
                o = agents.clean_offer(raw, watch, name)
                if o and (o["key"] not in found or o["price"] < found[o["key"]]["price"]):
                    found[o["key"]] = o
                    kept += 1
            if result["summary"]:
                summaries.append(f"{agents.AGENTS[name]['icon']} {result['summary'].strip()[:800]}")
            log.append(f"{name}: {len(result['offers'])} offers, {kept} kept, {u.get('searches', 0)} searches, "
                       f"{time.monotonic() - started:.0f}s")
        status = "error" if failed == len(watch["agents"]) else "partial" if failed else "ok"
        self._finish(watch, rid, list(found.values()), summaries, log, status, provider=provider, model=model,
                     cost_usd=round(usage["cost_usd"], 4) if cost_known else None, searches=usage["searches"],
                     tokens_in=usage["tokens_in"], tokens_out=usage["tokens_out"])
        return rid

    def notify(self, watch, offers, new, drops, status, log) -> None:
        env = read_env(self.folder)
        if watch["notify"] == "never" or not watch.get("owner_id"):
            return
        if watch["notify"] == "news" and not new and not drops and status != "error":
            return
        lang = self.store.settings()["lang"]
        say = lambda it, en, es: {"it": it, "es": es}.get(lang, en)
        esc = lambda s: (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        lines = [f"🏷️ <b>{esc(watch['product'])}</b> {watch['min_price']:g}–{watch['max_price']:g} CHF"]
        if status == "error":
            lines.append(say("⚠️ Ricerca non riuscita: ", "⚠️ Search failed: ", "⚠️ Búsqueda fallida: ") + esc("; ".join(log))[:300])
        marks = {o["key"]: "🆕" for o in new} | {o["key"]: f"↘️ {o['prev_price']:g}→" for o in drops}
        best = sorted(offers, key=lambda o: (o["key"] not in marks, o["price"]))[:6]
        for o in best:
            where = o["shop"] + (f" ({o['store_address']})" if o["channel"] == "store" and o.get("store_address") else "")
            link = f' <a href="{esc(o["url"])}">↗</a>' if o["url"] else ""
            lines.append(f"{marks.get(o['key'], '•')} <b>{o['price']:g} CHF</b> {esc(o['title'][:70])} — "
                         f"{esc(where[:80])}{link}")
        if not offers and status != "error":
            lines.append(say("Nessuna offerta sotto il prezzo massimo oggi.", "No offers under the maximum today.",
                             "Hoy no hay ofertas por debajo del precio máximo."))
        if env.get("HUB_URL"):
            lines.append(f'\n<a href="{esc(env["HUB_URL"].rstrip("/"))}/hub">{say("Apri", "Open", "Abrir")} Offer Scout</a>')
        agents.telegram_send(env.get("TELEGRAM_BOT_TOKEN", ""), watch["owner_id"], "\n".join(lines))


def scheduler(store: Store, runner: Runner, stop: threading.Event) -> None:
    """Every morning at the set time (Geneva time), each switched-on product runs once. If the Pi was off then, the
    run happens when it is back the same day. Without an API key it waits: once the Admin saves one, today's search
    starts within a minute."""
    while not stop.wait(30):
        try:
            now = datetime.now(TZ)
            s = store.settings()
            if s["provider"] == "none" or now.strftime("%H:%M") < s["run_time"]:
                continue
            if not read_env(runner.folder).get("ANTHROPIC_API_KEY" if s["provider"] == "claude" else "GEMINI_API_KEY"):
                continue
            for w in store.watches():
                if w["enabled"] and w["last_run_date"] != now.date().isoformat():
                    if runner.busy.acquire(blocking=False):
                        runner._run_locked(w["id"], "schedule")
                    break  # one at a time; the next one on the next tick
        except Exception:  # noqa: BLE001 - the scheduler must keep going
            traceback.print_exc()


# ------------------------------------------------------------------ web

ROUTE = re.compile(r"^/api/(watches|offers|settings|telegram-test|key-test)(?:/(\d+))?(?:/(run|enabled|hide|import|prompt))?$")


def make_handler(folder: Path, store: Store, runner: Runner, dev: bool = False):
    cache = {"mtime": None, "secret": ""}

    def secret() -> str:
        try:
            mtime = (folder / ".env").stat().st_mtime
        except OSError:
            mtime = None
        if mtime != cache["mtime"]:
            cache.update(mtime=mtime, secret=read_env(folder).get("HUB_SECRET", ""))
        return cache["secret"]

    class Handler(BaseHTTPRequestHandler):
        server_version = "OfferScout"
        sys_version = ""

        def _send(self, status: int, body: bytes, ctype: str, cache_control: str = "no-store") -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache_control)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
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
            return (uid if uid.lstrip("-").isdigit() else ""), name, admin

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
            if admin:
                store.claim(uid, name)
            s = store.settings()
            env = read_env(folder)
            settings = dict(s)
            if admin:
                settings.update({k: mask(env.get(v, "")) for k, v in KEYS.items()})
            return {"watcher": watcher_status(folder),
                    "me": {"id": uid, "name": name, "admin": admin}, "settings": settings,
                    "has_key": s["provider"] == "none" or bool(env.get("ANTHROPIC_API_KEY" if s["provider"] == "claude"
                                                                       else "GEMINI_API_KEY")),
                    "template_url": agents.TEMPLATE_URL,
                    "telegram": bool(env.get("TELEGRAM_BOT_TOKEN")),
                    "agents": {k: {"icon": v["icon"], "it": v["it"], "en": v["en"], "es": v["es"]} for k, v in agents.AGENTS.items()},
                    "watches": store.watches(), "running": runner.current}

        def do_HEAD(self) -> None:
            self.do_GET()

        def do_GET(self) -> None:
            url = urlparse(self.path)
            if url.path == "/health":
                return self._send(200, b"ok", "text/plain")
            if not self._allowed():
                return self._send(403, b"Open this app from Pineapple Hub.", "text/plain; charset=utf-8")
            try:
                if url.path in ("/", "/index.html"):
                    return self._send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8", "no-cache")
                if url.path == "/favicon.ico":
                    icon = ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'>"
                            "<text y='.9em' font-size='90'>🏷️</text></svg>")
                    return self._send(200, icon.encode(), "image/svg+xml", "max-age=86400")
                if url.path == "/api/state":
                    return self._json(self._state())
                m = ROUTE.match(url.path)
                if m and m.group(1) == "watches" and m.group(2) and m.group(3) == "prompt":
                    w = store.watch(int(m.group(2)))
                    return self._json({"prompt": agents.external_prompt(
                        w, today(), store.settings()["lang"], store.settings()["always_sites"].split()),
                                       "template_url": agents.TEMPLATE_URL})
                if m and m.group(1) == "watches" and m.group(2) and not m.group(3):
                    wid = int(m.group(2))
                    return self._json({"watch": store.watch(wid), "offers": store.offers(wid), "runs": store.runs(wid),
                                       "running": runner.current})
                return self._json({"error": "not_found"}, 404)
            except Problem as e:
                return self._json({"error": e.code}, e.status)

        def _write(self, method: str) -> None:
            if not self._allowed():
                return self._send(403, b"Open this app from Pineapple Hub.", "text/plain; charset=utf-8")
            m = ROUTE.match(urlparse(self.path).path)
            if not m:
                return self._json({"error": "not_found"}, 404)
            what, ident, sub = m.group(1), int(m.group(2) or 0), m.group(3)
            uid, name, admin = self._user()
            try:
                body = self._body()
                if what == "watches" and method == "POST" and not ident:
                    return self._json({"id": store.add_watch(body, uid, name, admin)}, 201)
                if what == "watches" and method == "PUT" and ident and not sub:
                    store.update_watch(ident, body, admin)
                    return self._json({"ok": True})
                if what == "watches" and method == "DELETE" and ident and not sub:
                    store.delete_watch(ident)
                    return self._json({"ok": True})
                if what == "watches" and method == "POST" and sub == "enabled":
                    store.set_enabled(ident, bool(body.get("enabled")))
                    return self._json({"ok": True})
                if what == "watches" and method == "POST" and sub == "run":
                    store.watch(ident)
                    if not runner.start(ident, "manual"):
                        raise Problem("busy", 409)
                    return self._json({"ok": True}, 202)
                if what == "watches" and method == "POST" and sub == "import":
                    watch = store.watch(ident)
                    try:
                        imported = agents.parse_import(body.get("data", body.get("text")), watch)
                    except agents.ImportError_ as e:
                        raise Problem(str(e)) from None
                    if not runner.start(ident, "import", imported):
                        raise Problem("busy", 409)
                    return self._json({"ok": True, "offers": len(imported["offers"]), "count": imported["count"],
                                       "notes": imported["notes"]}, 202)
                if what == "offers" and method == "POST" and sub == "hide":
                    store.hide_offer(ident, bool(body.get("hidden", True)))
                    return self._json({"ok": True})
                if what == "settings" and method == "PUT":
                    if not admin:
                        raise Problem("admin_only", 403)
                    store.save_settings(body)
                    for field, env_key in KEYS.items():
                        value = str(body.get(field) or "").strip()
                        if body.get(f"clear_{field}"):
                            write_env(folder, env_key, "")
                        elif value:
                            write_env(folder, env_key, value)
                    return self._json({"ok": True})
                if what == "key-test" and method == "POST":
                    if not admin:
                        raise Problem("admin_only", 403)
                    key = str(body.get("key") or "").strip() or read_env(folder).get("GEMINI_API_KEY", "")
                    if not key:
                        raise Problem("no_key", 409)
                    wanted = store.settings()["gemini_model"]
                    try:
                        models = agents.gemini_models(key)
                    except agents.AgentError as e:
                        return self._json({"ok": False, "error": str(e)})
                    return self._json({"ok": True, "model": wanted, "model_ok": wanted in models,
                                       "suggested": agents.best_flash(models), "count": len(models)})
                if what == "telegram-test" and method == "POST":
                    env = read_env(folder)
                    if not env.get("TELEGRAM_BOT_TOKEN"):
                        raise Problem("no_telegram", 409)
                    ok = agents.telegram_send(env["TELEGRAM_BOT_TOKEN"], uid, "🏷️ Offer Scout: test ✓")
                    return self._json({"ok": ok}, 200 if ok else 502)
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
    runner = Runner(folder, store)
    stop = threading.Event()
    threading.Thread(target=scheduler, args=(store, runner, stop), daemon=True).start()
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(folder, store, runner, "--dev" in argv))
    server.daemon_threads = True
    print(f"Offer Scout on http://127.0.0.1:{port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main(sys.argv[1:])
