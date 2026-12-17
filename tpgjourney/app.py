"""TPG Journey: live TPG (Geneva) departures for your own journeys, and the best way through them, behind
Pineapple Hub.

    python3 app.py <app folder> <port> [--dev]

A journey is a list of stops: where you start, the stops where you change (0 to 3), and where you go. Each change
point may have up to 2 alternative stations ("change at Bel-Air or at Rive"). For every station but the last it
shows the next 4 departures of the lines you chose that go on to the next point of the journey, with platform,
delay and arrival there; then it works out the connections through every route (one station per point), compares
the routes and marks the best connection (earliest arrival, then the latest start).

Data: the live timetable of the Swiss public transport open data platform (TPG included), through
transport.opendata.ch (free, no key). TPG's own open-data portal has no live departures any more.

<app folder> (~/Webapp_PNC/tpg-journey on the Pi) holds .env (HUB_SECRET, written by the hub) and tpgjourney.db
(each person's saved journeys). Listens on 127.0.0.1 only and answers only requests with the hub's secret,
unless started with --dev. Standard library only.
"""

from __future__ import annotations

import hmac
import itertools
import json
import re
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

HERE = Path(__file__).resolve().parent
PAGE_FILE = HERE / "static" / "index.html"
API = "https://transport.opendata.ch/v1"
USER_AGENT = "PineappleHub-TPGJourney/1.0"
STATION_ID = re.compile(r"\d{5,12}")
MAX_STOPS = 5                 # start, up to 3 changes, end
MAX_ALTS = 2                  # alternative stations at a change point (3 in all)
SHOWN = 4                     # departures shown per stop
BOARD_TTL = 25                # seconds a stop's departures are reused (all users)
PAGE_SIZE = 100
MAX_PAGES = 3
HORIZON = timedelta(minutes=100)
MAX_BODY = 32 * 1024
BOARD_FIELDS = ["station/name", *("stationboard/" + f for f in (
    "number", "category", "to", "trip", "stop/departure", "stop/delay", "stop/platform", "stop/prognosis/departure",
    "stop/prognosis/platform", "passList/station/id", "passList/arrival", "passList/departure",
    "passList/prognosis/arrival", "passList/prognosis/departure"))]


class UpstreamError(Exception):
    pass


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


def parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%S%z")
    except ValueError:
        return None


def iso(t: datetime | None) -> str | None:
    return t.isoformat(timespec="seconds") if t else None


# ------------------------------------------------------------------ the timetable source

class Source:
    """transport.opendata.ch, with a short cache shared by everybody (each stop is asked at most every 25 s)."""

    def __init__(self, fetch=None):
        self.fetch = fetch or self._fetch
        self.cache: dict = {}
        self.lock = threading.Lock()
        self.locks: dict[str, threading.Lock] = {}

    @staticmethod
    def _fetch(path: str, params: list[tuple[str, str]]) -> dict:
        url = f"{API}/{path}?{urlencode(params)}"
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read(8 * 1024 * 1024))
        except (OSError, ValueError, urllib.error.URLError) as err:
            raise UpstreamError(str(err)) from None

    def _cached(self, key: str, ttl: float, make):
        with self.lock:
            hit = self.cache.get(key)
            if hit and time.monotonic() - hit[0] < ttl:
                return hit[1]
            lock = self.locks.setdefault(key, threading.Lock())
        with lock:  # one request per stop at a time, the others wait for it
            with self.lock:
                hit = self.cache.get(key)
                if hit and time.monotonic() - hit[0] < ttl:
                    return hit[1]
            value = make()
            with self.lock:
                self.cache[key] = (time.monotonic(), value)
                if len(self.cache) > 500:
                    for k in sorted(self.cache, key=lambda k: self.cache[k][0])[:250]:
                        self.cache.pop(k, None)
            return value

    def stops(self, query: str) -> list[dict]:
        def make():
            data = self.fetch("locations", [("query", query), ("type", "station")])
            out = []
            for s in data.get("stations") or []:
                sid = str(s.get("id") or "")
                if STATION_ID.fullmatch(sid) and s.get("name"):
                    out.append({"id": sid, "name": s["name"]})
            return out[:12]
        return self._cached("q:" + query.lower(), 24 * 3600, make)

    def board(self, sid: str, now: datetime) -> dict:
        """The departures of a stop for the next ~100 minutes (up to 3 pages of 100)."""
        def make():
            deps, seen, name = [], set(), ""
            when = None
            for _ in range(MAX_PAGES):
                params = [("id", sid), ("limit", str(PAGE_SIZE))] + [("fields[]", f) for f in BOARD_FIELDS]
                if when:
                    params.append(("datetime", when.strftime("%Y-%m-%d %H:%M")))
                data = self.fetch("stationboard", params)
                name = name or ((data.get("station") or {}).get("name") or "")
                page = [d for d in (normalize(j, sid) for j in data.get("stationboard") or []) if d]
                fresh = [d for d in page if d["key"] not in seen]
                for d in fresh:
                    seen.add(d["key"])
                deps += fresh
                if len(page) < PAGE_SIZE // 2 or not fresh:
                    break
                last = max(d["sched"] for d in page)
                if last - now > HORIZON:
                    break
                when = last
            deps.sort(key=lambda d: (d["exp"], d["line"]))
            return {"name": name, "deps": deps}
        return self._cached("b:" + sid, BOARD_TTL, make)


def normalize(j: dict, sid: str) -> dict | None:
    """One departure, with the expected time (live when known) at this stop and at every later stop."""
    stop = j.get("stop") or {}
    sched = parse_time(stop.get("departure"))
    if not sched:
        return None
    prog = stop.get("prognosis") or {}
    exp = parse_time(prog.get("departure"))
    if not exp:
        delay = stop.get("delay")
        exp = sched + timedelta(minutes=delay) if isinstance(delay, int) else sched
    later: dict[str, dict] = {}
    started = False
    for p in j.get("passList") or []:
        pid = str((p.get("station") or {}).get("id") or "")
        if pid == sid and not started:
            started = True
            continue
        if not started or not pid or pid in later:
            continue
        pp = p.get("prognosis") or {}
        s_arr = parse_time(p.get("arrival")) or parse_time(p.get("departure"))
        e_arr = parse_time(pp.get("arrival")) or parse_time(pp.get("departure"))
        if s_arr:
            if not e_arr:  # no live time there: carry the delay known at this stop
                e_arr = s_arr + (exp - sched)
            later[pid] = {"sched": s_arr, "exp": e_arr}
    trip = (j.get("trip") or {}).get("id") or ""
    line = str(j.get("number") or "").strip()
    return {"key": f"{trip}|{line}|{sched.isoformat()}", "trip": trip, "line": line,
            "category": str(j.get("category") or ""), "to": str(j.get("to") or ""), "sched": sched, "exp": exp,
            "platform": prog.get("platform") or stop.get("platform") or "",
            "platform_changed": bool(prog.get("platform") and prog.get("platform") != stop.get("platform")),
            "later": later}


# ------------------------------------------------------------------ planning

def points_of(stops: list[dict]) -> list[list[dict]]:
    """Each point of the journey as the stations you may use there: the start and the end are one station, a change
    point is its station and its alternatives."""
    last = len(stops) - 1
    return [[s] + (list(s.get("alts") or []) if 0 < i < last else []) for i, s in enumerate(stops)]


def leg_departures(board: dict, next_ids: list[str] | str, lines: list[str]) -> list[dict]:
    """Departures that reach one of the next stations, of the chosen lines (all lines if none chosen)."""
    nexts = [next_ids] if isinstance(next_ids, str) else list(next_ids)
    wanted = {x.upper() for x in lines}
    return [d for d in board["deps"] if any(n in d["later"] for n in nexts)
            and (not wanted or d["line"].upper() in wanted)]


def lines_towards(board: dict, next_ids: list[str] | str | None) -> list[dict]:
    """The lines leaving this stop (towards one of the next stations when given), for choosing them."""
    nexts = [next_ids] if isinstance(next_ids, str) else list(next_ids or [])
    found: dict[str, dict] = {}
    for d in board["deps"]:
        if nexts and not any(n in d["later"] for n in nexts):
            continue
        item = found.setdefault(d["line"], {"line": d["line"], "category": d["category"], "to": []})
        if d["to"] not in item["to"] and len(item["to"]) < 3:
            item["to"].append(d["to"])
    return sorted(found.values(), key=lambda x: (not x["line"].isdigit(), int(x["line"]) if x["line"].isdigit()
                                                 else 0, x["line"]))


def dep_out(d: dict, nexts: list[dict], now: datetime) -> dict:
    """One departure for the page, with its arrival at the first of the next stations it reaches."""
    reached = [(d["later"][n["id"]], n) for n in nexts if n["id"] in d["later"]]
    nxt, where = min(reached, key=lambda x: x[0]["exp"]) if reached else ({}, {})
    return {"line": d["line"], "category": d["category"], "to": d["to"], "platform": d["platform"],
            "platform_changed": d["platform_changed"], "sched": iso(d["sched"]), "exp": iso(d["exp"]),
            "delay": round((d["exp"] - d["sched"]).total_seconds() / 60),
            "in_min": max(0, int((d["exp"] - now).total_seconds() // 60)),
            "arr_next": iso(nxt.get("exp")), "arr_next_sched": iso(nxt.get("sched")), "next_name": where.get("name", "")}


def route_ways(path: list[dict], boards: dict, now: datetime, walk: timedelta, transfer: timedelta,
               cap: int) -> list[dict]:
    """The connections through one route (one station per point), each with its steps."""
    legs = [leg_departures(boards[path[i]["id"]], path[i + 1]["id"], path[i].get("lines") or [])
            for i in range(len(path) - 1)]
    via = [s["name"] for s in path[1:-1]]
    ways = []
    for first in [d for d in legs[0] if d["exp"] >= now + walk]:
        chain, t, ok = [first], first["later"][path[1]["id"]]["exp"], True
        for i in range(1, len(legs)):
            prev = chain[-1]
            same = next((d for d in legs[i] if prev["trip"] and d["trip"] == prev["trip"]), None)  # stays on board
            nxt = same or next((d for d in legs[i] if d["exp"] >= t + transfer), None)
            if nxt is None:
                ok = False
                break
            chain.append(nxt)
            t = nxt["later"][path[i + 1]["id"]]["exp"]
        if not ok:
            continue
        steps = []
        for i, d in enumerate(chain):
            arr = d["later"][path[i + 1]["id"]]
            wait = None
            if i:
                wait = round((d["exp"] - chain[i - 1]["later"][path[i]["id"]]["exp"]).total_seconds() / 60)
            steps.append({"line": d["line"], "category": d["category"], "to": d["to"], "platform": d["platform"],
                          "from": path[i]["name"], "to_stop": path[i + 1]["name"], "dep": iso(d["exp"]),
                          "dep_sched": iso(d["sched"]), "arr": iso(arr["exp"]),
                          "delay": round((d["exp"] - d["sched"]).total_seconds() / 60),
                          "wait": wait, "stay_on": bool(i and d["trip"] and d["trip"] == chain[i - 1]["trip"])})
        ways.append({"leave": iso(first["exp"] - walk), "dep": iso(first["exp"]), "arr": iso(t),
                     "minutes": round((t - first["exp"]).total_seconds() / 60),
                     "door_minutes": round((t - first["exp"] + walk).total_seconds() / 60), "via": via,
                     "steps": steps, "_arr": t, "_dep": first["exp"]})
        if len(ways) >= cap:
            break
    return ways


def _rank(w: dict):
    """Best first: the earliest arrival, then the latest start (less waiting)."""
    return (w["_arr"], -w["_dep"].timestamp())


def plan(stops: list[dict], boards: dict, now: datetime, walk_min: int = 0, transfer_min: int = 2,
         options: int | None = None) -> dict:
    """The next departures at each station, the connections through every route, and the best one.

    stops: [{id, name, lines, alts: [{id, name, lines}]}] (alternatives only at change points);
    boards: {station id: departures} for every station of every point but the last."""
    points = points_of(stops)
    walk = timedelta(minutes=walk_min)
    transfer = timedelta(minutes=transfer_min)

    shown = []
    for i, point in enumerate(points[:-1]):
        nexts = points[i + 1]
        row = []
        for s in point:
            deps = leg_departures(boards[s["id"]], [n["id"] for n in nexts], s.get("lines") or [])
            upcoming = [d for d in deps if d["exp"] >= now - timedelta(seconds=30)]
            row.append({"id": s["id"], "name": s["name"], "towards": [n["name"] for n in nexts],
                        "departures": [dep_out(d, nexts, now) | {"catchable": i > 0 or d["exp"] >= now + walk}
                                       for d in upcoming[:SHOWN]]})
        shown.append(row)

    paths = list(itertools.product(*points))
    if options is None:
        options = 4 if len(paths) == 1 else 6
    routes, ways = [], []
    for path in paths:
        found = route_ways(list(path), boards, now, walk, transfer, options * 3)
        best = min(found, key=_rank) if found else None
        routes.append({"via": [s["name"] for s in path[1:-1]], "count": len(found), "_best": best})
        ways += found

    # the same arrival reached by leaving later is better (less waiting): keep the latest start per arrival
    best_by_arr: dict = {}
    for w in ways:
        key = w["_arr"].replace(second=0)
        if key not in best_by_arr or _rank(w) < _rank(best_by_arr[key]):
            best_by_arr[key] = w
    shown_ways = sorted(best_by_arr.values(), key=lambda w: w["_dep"])[:options]
    best = min(ways, key=_rank) if ways else None
    if best is not None and not any(w is best for w in shown_ways):
        shown_ways = sorted(shown_ways[:-1] + [best], key=lambda w: w["_dep"])
    fastest = min(shown_ways, key=lambda w: (w["minutes"], w["_arr"])) if shown_ways else None

    out_routes = []
    for r in sorted(routes, key=lambda r: (r["_best"] is None, _rank(r["_best"]) if r["_best"] else 0)):
        b = r.pop("_best")
        if b:
            r |= {"leave": b["leave"], "dep": b["dep"], "arr": b["arr"], "minutes": b["minutes"],
                  "lines": [{"line": s["line"], "category": s["category"]} for s in b["steps"]],
                  "best": b is best}
        else:
            r |= {"leave": None, "dep": None, "arr": None, "minutes": None, "lines": [], "best": False}
        out_routes.append(r)
    if best is not None:  # how much later each route arrives than the best one
        for r in out_routes:
            if r["arr"]:
                r["later_by"] = round((datetime.fromisoformat(r["arr"]) - best["_arr"]).total_seconds() / 60)

    for w in shown_ways:
        w["best"] = w is best
        w["fastest"] = w is fastest and fastest is not best
    result = [{k: v for k, v in w.items() if not k.startswith("_")} for w in shown_ways]
    return {"now": iso(now),
            "stops": [{"id": s["id"], "name": s["name"], "lines": s.get("lines") or [],
                       "alts": [{"id": a["id"], "name": a["name"], "lines": a.get("lines") or []}
                                for a in pts[1:]]} for s, pts in zip(stops, points)],
            "departures": shown, "options": result, "routes": out_routes if len(paths) > 1 else []}


# ------------------------------------------------------------------ saved journeys

class Store:
    def __init__(self, folder: Path):
        self.db = folder / "tpgjourney.db"
        with self.conn() as c:
            c.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS journeys (id INTEGER PRIMARY KEY AUTOINCREMENT, user TEXT NOT NULL,
                name TEXT NOT NULL, data TEXT NOT NULL, position INTEGER DEFAULT 0, updated_at TEXT);
            CREATE INDEX IF NOT EXISTS journeys_user ON journeys (user);
            """)

    def conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.db, timeout=10)
        c.row_factory = sqlite3.Row
        return c

    def list(self, user: str) -> list[dict]:
        with self.conn() as c:
            rows = c.execute("SELECT * FROM journeys WHERE user = ? ORDER BY position, id", (user,)).fetchall()
        return [{"id": r["id"], "name": r["name"], **json.loads(r["data"])} for r in rows]

    def get(self, user: str, jid: int) -> dict | None:
        with self.conn() as c:
            r = c.execute("SELECT * FROM journeys WHERE user = ? AND id = ?", (user, jid)).fetchone()
        return {"id": r["id"], "name": r["name"], **json.loads(r["data"])} if r else None

    def save(self, user: str, j: dict, jid: int | None = None) -> int:
        data = json.dumps({k: j[k] for k in ("stops", "walk", "transfer")}, ensure_ascii=False)
        now = datetime.now().isoformat(timespec="seconds")
        with self.conn() as c:
            if jid:
                cur = c.execute("UPDATE journeys SET name = ?, data = ?, updated_at = ? WHERE id = ? AND user = ?",
                                (j["name"], data, now, jid, user))
                if cur.rowcount == 0:
                    raise LookupError("not_found")
                return jid
            if c.execute("SELECT COUNT(*) FROM journeys WHERE user = ?", (user,)).fetchone()[0] >= 30:
                raise ValueError("too_many")
            pos = c.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM journeys WHERE user = ?", (user,)).fetchone()[0]
            return c.execute("INSERT INTO journeys (user, name, data, position, updated_at) VALUES (?, ?, ?, ?, ?)",
                             (user, j["name"], data, pos, now)).lastrowid

    def delete(self, user: str, jid: int) -> None:
        with self.conn() as c:
            c.execute("DELETE FROM journeys WHERE id = ? AND user = ?", (jid, user))


def _clean_stop(s) -> dict:
    if not isinstance(s, dict) or not STATION_ID.fullmatch(str(s.get("id", ""))):
        raise ValueError("stops")
    lines = s.get("lines") or []
    if not isinstance(lines, list) or len(lines) > 30:
        raise ValueError("lines")
    lines = sorted({str(x).strip()[:8] for x in lines if re.fullmatch(r"[A-Za-z0-9+]{1,8}", str(x).strip())})
    return {"id": str(s["id"]), "name": str(s.get("name") or s["id"]).strip()[:100], "lines": lines}


def clean_journey(body: dict) -> dict:
    """A journey from the page, checked: 2 to 5 stops with real ids, short names, short line lists, and up to 2
    alternative stations at each change point."""
    raw = body.get("stops")
    if not isinstance(raw, list) or not 2 <= len(raw) <= MAX_STOPS:
        raise ValueError("stops")
    stops = []
    for i, s in enumerate(raw):
        stop = _clean_stop(s)
        alts = s.get("alts") or []
        if not isinstance(alts, list) or len(alts) > MAX_ALTS or (alts and i in (0, len(raw) - 1)):
            raise ValueError("alts")
        stop["alts"] = [_clean_stop(a) for a in alts]
        if len({stop["id"], *(a["id"] for a in stop["alts"])}) != 1 + len(stop["alts"]):
            raise ValueError("same_stop")
        stops.append(stop)
    points = points_of(stops)
    for i in range(len(points) - 1):
        if {s["id"] for s in points[i]} & {s["id"] for s in points[i + 1]}:
            raise ValueError("same_stop")
    name = str(body.get("name") or "").strip()[:80] or f"{stops[0]['name']} → {stops[-1]['name']}"
    walk = int(body.get("walk") or 0)
    transfer = int(body.get("transfer") if body.get("transfer") is not None else 2)
    if not (0 <= walk <= 60 and 0 <= transfer <= 30):
        raise ValueError("minutes")
    return {"name": name, "stops": stops, "walk": walk, "transfer": transfer}


# ------------------------------------------------------------------ web

def make_handler(folder: Path, store: Store, source: Source, dev: bool, clock=None):
    cache = {"mtime": None, "secret": ""}
    clock = clock or (lambda: datetime.now(UTC).astimezone())

    def secret() -> str:
        try:
            mtime = (folder / ".env").stat().st_mtime
        except OSError:
            mtime = None
        if mtime != cache["mtime"]:
            cache.update(mtime=mtime, secret=read_secret(folder))
        return cache["secret"]

    class Handler(BaseHTTPRequestHandler):
        server_version = "TPGJourney"
        sys_version = ""
        timeout = 60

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

        def _json(self, data, status: int = 200) -> None:
            self._send(status, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def _allowed(self) -> bool:
            expected = secret()
            if not expected:
                return dev
            return hmac.compare_digest(self.headers.get("X-Hub-Secret", "").encode(), expected.encode())

        def _user(self) -> str:
            user = (self.headers.get("X-Hub-User") or "").strip()[:64]
            return user or ("dev" if dev else "")

        def _body(self) -> dict:
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                raise ValueError("too_big")
            data = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(data, dict):
                raise ValueError("bad_request")  # noqa: TRY004 - answered as 400
            return data

        def _plan(self, j: dict) -> dict:
            now = clock()
            ids = list(dict.fromkeys(s["id"] for point in points_of(j["stops"])[:-1] for s in point))
            with ThreadPoolExecutor(max_workers=min(6, len(ids))) as pool:  # several stations at once
                boards = dict(zip(ids, pool.map(lambda sid: source.board(sid, now), ids)))
            return plan(j["stops"], boards, now, j.get("walk", 0), j.get("transfer", 2))

        def do_HEAD(self) -> None:
            self.do_GET()

        def do_GET(self) -> None:
            url = urlparse(self.path)
            if url.path == "/health":
                return self._send(200, b"ok", "text/plain")
            if not self._allowed():
                return self._send(403, b"Open this app from Pineapple Hub.", "text/plain; charset=utf-8")
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            user = self._user()
            try:
                if url.path in ("/", "/index.html"):
                    return self._send(200, PAGE_FILE.read_bytes(), "text/html; charset=utf-8")
                if url.path == "/api/journeys":
                    return self._json({"journeys": store.list(user)})
                if url.path == "/api/stops":
                    text = (q.get("q") or "").strip()[:60]
                    return self._json({"stops": source.stops(text) if len(text) >= 2 else []})
                if url.path == "/api/lines":
                    sid = q.get("stop", "")
                    nxt = [x for x in q.get("next", "").split(",") if x][:MAX_ALTS + 1]  # one or more stations
                    if not STATION_ID.fullmatch(sid) or not all(STATION_ID.fullmatch(x) for x in nxt):
                        raise ValueError("stops")
                    board = source.board(sid, clock())
                    return self._json({"lines": lines_towards(board, nxt or None)})
                m = re.fullmatch(r"/api/journeys/(\d+)/plan", url.path)
                if m:
                    j = store.get(user, int(m.group(1)))
                    if not j:
                        return self._json({"error": "not_found"}, 404)
                    return self._json(self._plan(j))
            except ValueError as err:
                return self._json({"error": str(err) if str(err).isidentifier() else "bad_request"}, 400)
            except UpstreamError as err:
                return self._json({"error": "upstream", "detail": str(err)[:300]}, 502)
            return self._send(404, b"Not found", "text/plain")

        def do_POST(self) -> None:
            url = urlparse(self.path)
            if not self._allowed():
                return self._send(403, b"Open this app from Pineapple Hub.", "text/plain; charset=utf-8")
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self._json({"error": "bad_request"}, 415)
            user = self._user()
            if not user:
                return self._json({"error": "no_user"}, 403)
            try:
                body = self._body()
                if url.path == "/api/journeys":
                    jid = store.save(user, clean_journey(body))
                    return self._json({"id": jid})
                if url.path == "/api/plan":  # a journey not saved yet (preview while editing)
                    return self._json(self._plan(clean_journey(body)))
                m = re.fullmatch(r"/api/journeys/(\d+)(/delete)?", url.path)
                if m:
                    if m.group(2):
                        store.delete(user, int(m.group(1)))
                        return self._json({"ok": True})
                    return self._json({"id": store.save(user, clean_journey(body), int(m.group(1)))})
            except LookupError:
                return self._json({"error": "not_found"}, 404)
            except (ValueError, TypeError) as err:
                return self._json({"error": str(err) if str(err).isidentifier() else "bad_request"}, 400)
            except UpstreamError as err:
                return self._json({"error": "upstream", "detail": str(err)[:300]}, 502)
            return self._send(404, b"Not found", "text/plain")

        def log_message(self, *args) -> None:
            pass

    return Handler


def main(argv: list[str]) -> None:
    args = [a for a in argv if not a.startswith("--")]
    if len(args) != 2:
        sys.exit("usage: app.py <app folder> <port> [--dev]")
    folder, port = Path(args[0]).expanduser().resolve(), int(args[1])
    folder.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(folder, Store(folder), Source(), "--dev" in argv))
    server.daemon_threads = True
    print(f"TPG Journey on http://127.0.0.1:{port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main(sys.argv[1:])
