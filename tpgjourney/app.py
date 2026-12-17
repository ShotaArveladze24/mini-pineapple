"""TPG Journey: live TPG (Geneva) departures for your own journeys, and the best way through them, behind
Pineapple Hub.

    python3 app.py <app folder> <port> [--dev]

A journey is a list of stops: where you start, the stops where you change (0 to 3), and where you go. For every
stop but the last it shows the next 4 departures of the lines you chose that go on to the next stop of the
journey, with platform, delay and arrival at that next stop; then it works out the options through all the
stops and marks the best one (earliest arrival, then the latest start).

Change nodes: stops where a change may help. Each person keeps a list used by all their journeys, and a journey can
add its own. The planner tries every journey stop to stop straight and through the nodes (one, or two in a row on a
journey with no change stop of its own), and keeps a node only when a way through it is better: the best option is
compared with the best way without nodes. 🤖 Automatic: the Swiss route planner's connections between the
journey's stops are added to the options (off by default; on for a journey, or for one look).

Data: the live timetable of the Swiss public transport open data platform (TPG included), through
transport.opendata.ch (free, no key). TPG's own open-data portal has no live departures any more.

<app folder> (~/Webapp_PNC/tpg-journey on the Pi) holds .env (HUB_SECRET, written by the hub) and tpgjourney.db
(each person's saved journeys). Listens on 127.0.0.1 only and answers only requests with the hub's secret,
unless started with --dev. Standard library only.
"""

from __future__ import annotations

import bisect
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
SHOWN = 4                     # departures shown per stop
BOARD_TTL = 30                # seconds a stop's departures are reused (all users): live data changes every 30 s
COMMON_NODES = 8              # change nodes each person keeps for all their journeys
JOURNEY_NODES = 6             # change nodes of one journey
USED_NODES = 10               # nodes one plan looks at
MAX_ROUTES = 150              # sequences of stops and nodes one plan tries
PAGE_SIZE = 100
MAX_PAGES = 3
HORIZON = timedelta(minutes=100)
MAX_BODY = 32 * 1024
BOARD_FIELDS = ["station/name", *("stationboard/" + f for f in (
    "number", "category", "to", "trip", "stop/departure", "stop/delay", "stop/platform", "stop/prognosis/departure",
    "stop/prognosis/platform", "passList/station/id", "passList/arrival", "passList/departure",
    "passList/prognosis/arrival", "passList/prognosis/departure"))]
CONN_FIELDS = ["connections/from", "connections/to", "connections/sections/walk", "connections/sections/departure",
               "connections/sections/arrival",
               *("connections/sections/journey/" + f for f in ("number", "name", "category", "to"))]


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

    def connections(self, frm: str, to: str, vias: list[str], when: datetime, transfer: int) -> dict:
        """The Swiss route planner's next connections (the 🤖 automatic calculation)."""
        def make():
            params = [("from", frm), ("to", to), ("date", when.strftime("%Y-%m-%d")), ("time", when.strftime("%H:%M")),
                      ("limit", "5"), ("minTransferTime", str(transfer))] + [("via[]", v) for v in vias[:2]]
            return self.fetch("connections", params + [("fields[]", f) for f in CONN_FIELDS])
        key = f"c:{frm}>{to}|{','.join(vias[:2])}|{when:%Y%m%d%H%M}|{transfer}"
        return self._cached(key, BOARD_TTL, make)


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

def leg_departures(board: dict, next_id: str, lines: list[str]) -> list[dict]:
    """Departures that reach the next stop, of the lines taken at this stop (all lines if none chosen)."""
    wanted = {x.upper() for x in lines}
    return [d for d in board["deps"] if next_id in d["later"] and (not wanted or d["line"].upper() in wanted)]


def lines_towards(board: dict, next_ids) -> list[dict]:
    """The lines leaving this stop (towards any of next_ids when given), for choosing them."""
    if isinstance(next_ids, str):
        next_ids = {next_ids}
    found: dict[str, dict] = {}
    for d in board["deps"]:
        if next_ids and not next_ids & d["later"].keys():
            continue
        item = found.setdefault(d["line"], {"line": d["line"], "category": d["category"], "to": []})
        if d["to"] not in item["to"] and len(item["to"]) < 3:
            item["to"].append(d["to"])
    return sorted(found.values(), key=lambda x: (not x["line"].isdigit(), int(x["line"]) if x["line"].isdigit()
                                                 else 0, x["line"]))


def dep_out(d: dict, next_id: str, now: datetime) -> dict:
    nxt = d["later"].get(next_id) or {}
    return {"line": d["line"], "category": d["category"], "to": d["to"], "platform": d["platform"],
            "platform_changed": d["platform_changed"], "sched": iso(d["sched"]), "exp": iso(d["exp"]),
            "delay": round((d["exp"] - d["sched"]).total_seconds() / 60),
            "in_min": max(0, int((d["exp"] - now).total_seconds() // 60)),
            "arr_next": iso(nxt.get("exp")), "arr_next_sched": iso(nxt.get("sched"))}


def minutes(delta: timedelta) -> int:
    return round(delta.total_seconds() / 60)


class Legs:
    """The departures from one point to another (of the lines taken at the first), sorted by time, worked out once
    per plan: (departures, their times, departures by trip)."""

    def __init__(self, boards: dict, lines_at: dict):
        self.boards, self.lines_at, self.cache = boards, lines_at, {}

    def get(self, a: str, b: str) -> tuple:
        key = (a, b)
        if key not in self.cache:
            board = self.boards.get(a)
            deps = sorted(leg_departures(board, b, self.lines_at.get(a) or []), key=lambda d: d["exp"]) if board else []
            by_trip: dict = {}
            for d in deps:
                if d["trip"]:
                    by_trip.setdefault(d["trip"], d)
            self.cache[key] = (deps, [d["exp"] for d in deps], by_trip)
        return self.cache[key]

    def any(self, a: str, b: str) -> bool:
        return bool(self.get(a, b)[0])


def gap_paths(a: str, b: str, nodes: list[str], legs: Legs, pairs: bool) -> list[list[str]]:
    """The ways from one stop of the journey to the next: straight, or changing at one node (or two in a row). Only
    those with a bus or tram on every piece: a node that does not help here is left out."""
    paths = [[]] if legs.any(a, b) else []
    starts = [n for n in nodes if legs.any(a, n)]
    for n in starts:
        if legs.any(n, b):
            paths.append([n])
    if pairs:
        for n1 in starts:
            for n2 in nodes:
                if n2 != n1 and legs.any(n1, n2) and legs.any(n2, b):
                    paths.append([n1, n2])
    return paths


def journey_routes(stop_ids: list[str], node_ids: list[str], legs: Legs) -> list[list[str]]:
    """Every sequence of points to try: the journey's stops, with nodes slipped in between them (fewest first)."""
    per_gap = [gap_paths(stop_ids[i], stop_ids[i + 1], node_ids, legs, pairs=len(stop_ids) == 2)
               for i in range(len(stop_ids) - 1)]
    if any(not p for p in per_gap):
        return []
    combos = sorted(itertools.product(*per_gap), key=lambda c: sum(len(p) for p in c))[:MAX_ROUTES]
    routes = []
    for combo in combos:
        seq = [stop_ids[0]]
        for i, extra in enumerate(combo):
            seq += [*extra, stop_ids[i + 1]]
        routes.append(seq)
    return routes


def rides(seq: list[str], legs: Legs, now: datetime, walk: timedelta, transfer: timedelta, limit: int) -> list:
    """Chains of departures along seq, one per catchable first departure: at each point stay on the same bus when it
    goes on, otherwise the first departure after the change time."""
    out = []
    for first in legs.get(seq[0], seq[1])[0]:
        if first["exp"] < now + walk:
            continue
        chain, t = [first], first["later"][seq[1]]["exp"]
        for i in range(1, len(seq) - 1):
            deps, times, by_trip = legs.get(seq[i], seq[i + 1])
            prev = chain[-1]
            nxt = by_trip.get(prev["trip"]) if prev["trip"] else None
            if nxt is None:
                k = bisect.bisect_left(times, t + transfer)
                nxt = deps[k] if k < len(deps) else None
            if nxt is None:
                chain = None
                break
            chain.append(nxt)
            t = nxt["later"][seq[i + 1]]["exp"]
        if chain:
            out.append(chain)
            if len(out) >= limit:
                break
    return out


def way_of(chain: list, seq: list[str], names: dict, node_ids: set, walk: timedelta) -> dict:
    steps: list[dict] = []
    for i, d in enumerate(chain):
        arr = d["later"][seq[i + 1]]
        stay = bool(i and d["trip"] and d["trip"] == chain[i - 1]["trip"])
        if stay and seq[i] in node_ids:  # same bus through a node: one step, the node is not a change
            steps[-1].update(to_stop=names.get(seq[i + 1], ""), to_id=seq[i + 1], arr=iso(arr["exp"]))
            continue
        wait = minutes(d["exp"] - chain[i - 1]["later"][seq[i]]["exp"]) if i else None
        steps.append({"line": d["line"], "category": d["category"], "to": d["to"], "platform": d["platform"],
                      "from": names.get(seq[i], ""), "to_stop": names.get(seq[i + 1], ""), "from_id": seq[i],
                      "to_id": seq[i + 1], "dep": iso(d["exp"]), "dep_sched": iso(d["sched"]), "arr": iso(arr["exp"]),
                      "delay": minutes(d["exp"] - d["sched"]), "wait": wait, "stay_on": stay})
    first, end = chain[0]["exp"], chain[-1]["later"][seq[-1]]["exp"]
    return finish_way(steps, first, end, walk, [s["from"] for s in steps[1:] if s["from_id"] in node_ids], False)


def finish_way(steps: list[dict], dep: datetime, arr: datetime, walk: timedelta, via: list[str], auto: bool) -> dict:
    return {"leave": iso(dep - walk), "dep": iso(dep), "arr": iso(arr), "minutes": minutes(arr - dep),
            "door_minutes": minutes(arr - dep + walk), "steps": steps, "via": via, "auto": auto,
            "changes": max(0, sum(1 for s in steps if not s.get("walk") and not s.get("stay_on")) - 1),
            "_dep": dep, "_arr": arr}


def _point_time(p: dict, kind: str) -> tuple[datetime | None, datetime | None]:
    """(scheduled, expected) departure or arrival of a connection's stop."""
    sched = parse_time(p.get(kind))
    exp = parse_time((p.get("prognosis") or {}).get(kind))
    if sched and not exp:
        delay = p.get("delay")
        exp = sched + timedelta(minutes=delay) if isinstance(delay, int) else sched
    return sched, exp


def auto_ways(data: dict | None, now: datetime, walk: timedelta) -> list[dict]:
    """The connections of the Swiss route planner (the 🤖 automatic calculation), as ways."""
    out = []
    for c in (data or {}).get("connections") or []:
        steps, prev_arr, ok = [], None, True
        for s in c.get("sections") or []:
            dep, arr = s.get("departure") or {}, s.get("arrival") or {}
            d_sched, d_exp = _point_time(dep, "departure")
            _, a_exp = _point_time(arr, "arrival")
            frm, to = dep.get("station") or {}, arr.get("station") or {}
            if s.get("journey"):
                j = s["journey"]
                if not (d_exp and a_exp):
                    ok = False
                    break
                steps.append({"line": str(j.get("number") or j.get("name") or "?").strip()[:8],
                              "category": str(j.get("category") or ""), "to": str(j.get("to") or ""),
                              "platform": (dep.get("prognosis") or {}).get("platform") or dep.get("platform") or "",
                              "from": frm.get("name") or "", "to_stop": to.get("name") or "",
                              "from_id": str(frm.get("id") or ""), "to_id": str(to.get("id") or ""),
                              "dep": iso(d_exp), "dep_sched": iso(d_sched), "arr": iso(a_exp),
                              "delay": minutes(d_exp - d_sched) if d_sched else 0,
                              "wait": minutes(d_exp - prev_arr) if prev_arr else None, "stay_on": False})
                prev_arr = a_exp
            elif s.get("walk") is not None:
                w = (s.get("walk") or {}).get("duration")
                secs = w if isinstance(w, int) else 0
                if isinstance(w, str) and re.fullmatch(r"(\d+d)?\d\d:\d\d:\d\d", w):
                    h, m, sec = (int(x) for x in w.split("d")[-1].split(":"))
                    secs = h * 3600 + m * 60 + sec
                start = d_exp or prev_arr
                end = a_exp or (start + timedelta(seconds=secs) if start else None)
                steps.append({"walk": True, "line": "", "category": "walk", "to": "", "platform": "",
                              "from": frm.get("name") or "", "to_stop": to.get("name") or "",
                              "from_id": str(frm.get("id") or ""), "to_id": str(to.get("id") or ""),
                              "dep": iso(start), "arr": iso(end), "minutes": max(1, round(secs / 60)) if secs else
                              (minutes(end - start) if start and end else None), "wait": None, "stay_on": False})
                prev_arr = end or prev_arr
        rides_ = [s for s in steps if not s.get("walk")]
        if not ok or not rides_:
            continue
        first = datetime.fromisoformat(rides_[0]["dep"])
        if steps[0].get("walk"):  # it starts on foot: you leave when the walk starts
            w = steps[0]
            first = datetime.fromisoformat(w["dep"]) if w.get("dep") else first - timedelta(minutes=w.get("minutes") or 0)
            w["dep"] = iso(first)
        end = datetime.fromisoformat(steps[-1]["arr"]) if steps[-1].get("arr") else datetime.fromisoformat(rides_[-1]["arr"])
        if first < now + walk:  # gone, or gone before you reach the stop (as for the planned ways)
            continue
        out.append(finish_way(steps, first, end, walk, [], True))
    return out


def choose(ways: list[dict], options: int) -> list[dict]:
    """Keep the ways worth taking: one that leaves later and arrives no later beats another (fewer changes first on a
    tie), then the first few by departure."""
    order = sorted(ways, key=lambda w: (w["_arr"].replace(second=0), -w["_dep"].timestamp(), w["changes"], w["auto"],
                                        len(w["via"])))
    kept, latest = [], None
    for w in order:
        if latest is None or w["_dep"] > latest:
            kept.append(w)
            latest = w["_dep"]
    return sorted(kept, key=lambda w: w["_dep"])[:options]


def plan(stops: list[dict], boards, now: datetime, walk_min: int = 0, transfer_min: int = 2, options: int = 4,
         nodes: list[dict] | None = None, auto: dict | None = None) -> dict:
    """The next departures at each stop, and the ways through the journey.

    stops: [{id, name, lines}] (each one is passed); nodes: [{id, name, lines}] where a change may help (used only
    when it does); boards: {stop id: departures} for every stop but the last and every node (a list in the order of
    the stops works too); auto: the Swiss route planner's answer, when the automatic calculation is on."""
    if isinstance(boards, list):
        boards = {s["id"]: b for s, b in zip(stops, boards, strict=False)}
    stop_ids = [s["id"] for s in stops]
    nodes = [n for n in (nodes or []) if n["id"] not in stop_ids and n["id"] in boards]
    node_ids = [n["id"] for n in nodes]
    names = {x["id"]: x["name"] for x in [*nodes, *stops]}
    legs = Legs(boards, {x["id"]: x.get("lines") or [] for x in [*nodes, *stops]})
    walk, transfer = timedelta(minutes=walk_min), timedelta(minutes=transfer_min)

    shown = []
    for i in range(len(stops) - 1):
        deps = legs.get(stop_ids[i], stop_ids[i + 1])[0]
        upcoming = [d for d in deps if d["exp"] >= now - timedelta(seconds=30)]
        shown.append([dep_out(d, stop_ids[i + 1], now) | {"catchable": i > 0 or d["exp"] >= now + walk}
                      for d in upcoming[:SHOWN]])

    ways = []
    for seq in journey_routes(stop_ids, node_ids, legs):
        for chain in rides(seq, legs, now, walk, transfer, options * 3):
            ways.append(way_of(chain, seq, names, set(node_ids), walk))
    planned = list(ways)
    ways += auto_ways(auto, now, walk)
    chosen = choose(ways, options)
    best = min(chosen, key=lambda w: (w["_arr"], -w["_dep"].timestamp())) if chosen else None
    fastest = min(chosen, key=lambda w: (w["minutes"], w["_arr"])) if chosen else None
    # to compare with: a best way through nodes with the best one without nodes, a 🤖 one with the best planned one
    plain = None
    others = ([w for w in planned if not w["via"]] if best["via"] else planned if best["auto"] else []) if best else []
    if others:
        o = min(others, key=lambda w: (w["_arr"], -w["_dep"].timestamp()))
        plain = {"dep": iso(o["_dep"]), "arr": iso(o["_arr"]), "minutes": o["minutes"], "via": o["via"],
                 "later_by": minutes(o["_arr"] - best["_arr"])}

    node_deps, seen = [], set()  # the next departures at the nodes the options change at
    for w in chosen:
        for s in w["steps"]:
            pair = (s["from_id"], s["to_id"])
            if s["from_id"] in node_ids and pair not in seen and len(seen) < 3:
                seen.add(pair)
                deps = [d for d in legs.get(*pair)[0] if d["exp"] >= now - timedelta(seconds=30)]
                node_deps.append({"stop": {"id": pair[0], "name": names[pair[0]]},
                                  "next": {"id": pair[1], "name": names.get(pair[1], "")},
                                  "deps": [dep_out(d, pair[1], now) | {"catchable": True} for d in deps[:SHOWN]]})
    for w in chosen:
        w["best"] = w is best
        w["fastest"] = w is fastest and fastest is not best
    out = [{k: v for k, v in w.items() if not k.startswith("_")} for w in chosen]
    return {"now": iso(now), "stops": [{"id": s["id"], "name": s["name"], "lines": s.get("lines") or []}
                                       for s in stops],
            "nodes": [{"id": n["id"], "name": n["name"]} for n in nodes], "departures": shown,
            "node_departures": node_deps, "options": out, "without_nodes": plain, "auto": auto is not None}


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
            CREATE TABLE IF NOT EXISTS settings (user TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL,
                PRIMARY KEY (user, key));
            """)

    def conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.db, timeout=10)
        c.row_factory = sqlite3.Row
        return c

    def list(self, user: str) -> list[dict]:
        with self.conn() as c:
            rows = c.execute("SELECT * FROM journeys WHERE user = ? ORDER BY position, id", (user,)).fetchall()
        return [journey_of(r) for r in rows]

    def get(self, user: str, jid: int) -> dict | None:
        with self.conn() as c:
            r = c.execute("SELECT * FROM journeys WHERE user = ? AND id = ?", (user, jid)).fetchone()
        return journey_of(r) if r else None

    def nodes(self, user: str) -> list[dict]:
        """The change nodes this person uses on all their journeys."""
        with self.conn() as c:
            r = c.execute("SELECT value FROM settings WHERE user = ? AND key = 'nodes'", (user,)).fetchone()
        return json.loads(r["value"]) if r else []

    def set_nodes(self, user: str, nodes: list[dict]) -> None:
        with self.conn() as c:
            c.execute("INSERT INTO settings (user, key, value) VALUES (?, 'nodes', ?) "
                      "ON CONFLICT (user, key) DO UPDATE SET value = excluded.value",
                      (user, json.dumps(nodes, ensure_ascii=False)))

    def save(self, user: str, j: dict, jid: int | None = None) -> int:
        data = json.dumps({k: j[k] for k in ("stops", "walk", "transfer", "nodes", "common", "auto")},
                          ensure_ascii=False)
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


def journey_of(row) -> dict:
    data = json.loads(row["data"])
    return {"id": row["id"], "name": row["name"], "nodes": [], "common": True, "auto": False, **data}


def clean_stop(s) -> dict:
    if not isinstance(s, dict) or not STATION_ID.fullmatch(str(s.get("id", ""))):
        raise ValueError("stops")
    lines = s.get("lines") or []
    if not isinstance(lines, list) or len(lines) > 30:
        raise ValueError("lines")
    lines = sorted({str(x).strip()[:8] for x in lines if re.fullmatch(r"[A-Za-z0-9+]{1,8}", str(x).strip())})
    return {"id": str(s["id"]), "name": str(s.get("name") or s["id"]).strip()[:100], "lines": lines}


def clean_nodes(raw, limit: int) -> list[dict]:
    """Change nodes from the page: real stop ids, each once, at most limit."""
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > limit:
        raise ValueError("nodes")
    out: dict[str, dict] = {}
    for n in raw:
        node = clean_stop(n)
        out.setdefault(node["id"], node)
    return list(out.values())


def plan_nodes(j: dict, common: list[dict]) -> list[dict]:
    """The nodes one plan looks at: the journey's own, then (unless turned off for it) the person's common ones."""
    found: dict[str, dict] = {}
    for n in [*(j.get("nodes") or []), *(common if j.get("common", True) else [])]:
        found.setdefault(n["id"], n)
    stop_ids = {s["id"] for s in j["stops"]}
    return [n for n in found.values() if n["id"] not in stop_ids][:USED_NODES]


def clean_journey(body: dict) -> dict:
    """A journey from the page, checked: 2 to 5 stops with real ids, short names, short line lists."""
    raw = body.get("stops")
    if not isinstance(raw, list) or not 2 <= len(raw) <= MAX_STOPS:
        raise ValueError("stops")
    stops = [clean_stop(s) for s in raw]
    if any(stops[i]["id"] == stops[i + 1]["id"] for i in range(len(stops) - 1)):
        raise ValueError("same_stop")
    nodes = clean_nodes(body.get("nodes"), JOURNEY_NODES)
    name = str(body.get("name") or "").strip()[:80] or f"{stops[0]['name']} → {stops[-1]['name']}"
    walk = int(body.get("walk") or 0)
    transfer = int(body.get("transfer") if body.get("transfer") is not None else 2)
    if not (0 <= walk <= 60 and 0 <= transfer <= 30):
        raise ValueError("minutes")
    return {"name": name, "stops": stops, "walk": walk, "transfer": transfer, "nodes": nodes,
            "common": body.get("common", True) is not False, "auto": body.get("auto") is True}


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

        def _plan(self, j: dict, user: str, auto_once: bool = False) -> dict:
            now = clock()
            nodes = plan_nodes(j, store.nodes(user))
            walk, transfer = j.get("walk", 0), j.get("transfer", 2)
            auto = bool(j.get("auto") or auto_once)
            stop_ids = [s["id"] for s in j["stops"]]
            wanted = list(dict.fromkeys([*stop_ids[:-1], *(n["id"] for n in nodes)]))
            with ThreadPoolExecutor(max_workers=6) as pool:  # every stop at the same time
                jobs = {sid: pool.submit(source.board, sid, now) for sid in wanted}
                conn_job = pool.submit(source.connections, stop_ids[0], stop_ids[-1], stop_ids[1:-1],
                                       now + timedelta(minutes=walk), transfer) if auto else None
            boards = {}
            for sid, job in jobs.items():
                try:
                    boards[sid] = job.result()
                except UpstreamError:
                    if sid in stop_ids:
                        raise
                    # a node that does not answer is left out of this plan
            auto_data, auto_error = None, False
            if conn_job:
                try:
                    auto_data = conn_job.result()
                except UpstreamError:
                    auto_error = True
            result = plan(j["stops"], boards, now, walk, transfer, options=5 if nodes or auto else 4, nodes=nodes,
                          auto=auto_data)
            result.update(auto=auto, auto_saved=bool(j.get("auto")), auto_error=auto_error)
            return result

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
                    return self._json({"journeys": store.list(user), "nodes": store.nodes(user)})
                if url.path == "/api/stops":
                    text = (q.get("q") or "").strip()[:60]
                    return self._json({"stops": source.stops(text) if len(text) >= 2 else []})
                if url.path == "/api/lines":
                    sid = q.get("stop", "")
                    nxt = {x for x in (q.get("next") or "").split(",") if x}
                    if not STATION_ID.fullmatch(sid) or len(nxt) > 20 or not all(STATION_ID.fullmatch(x) for x in nxt):
                        raise ValueError("stops")
                    board = source.board(sid, clock())
                    return self._json({"lines": lines_towards(board, nxt or None)})
                m = re.fullmatch(r"/api/journeys/(\d+)/plan", url.path)
                if m:
                    j = store.get(user, int(m.group(1)))
                    if not j:
                        return self._json({"error": "not_found"}, 404)
                    return self._json(self._plan(j, user, auto_once=q.get("auto") == "1"))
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
                    return self._json(self._plan(clean_journey(body), user))
                if url.path == "/api/nodes":
                    nodes = clean_nodes(body.get("nodes"), COMMON_NODES)
                    store.set_nodes(user, nodes)
                    return self._json({"nodes": nodes})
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
