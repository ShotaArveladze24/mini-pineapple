"""Tests for TPG Journey: python tpgjourney/tests/test_tpgjourney.py (or python -m pytest tpgjourney/tests).

The timetable source is replaced by a fake one in transport.opendata.ch's format (no network)."""
import json
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app

TZ = timezone(timedelta(hours=1))
NOW = datetime(2026, 12, 17, 7, 30, tzinfo=TZ)
A, C, B, X = "8500001", "8500002", "8500003", "8500009"
NAMES = {A: "Genève, Alpha", C: "Genève, Bel-Air", B: "Genève, Bravo", X: "Genève, Xeres"}


def t(minutes: float) -> str:
    return (NOW + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%S%z")


def journey(trip, line, cat, to, calls, platform="", delay=0, live_platform=None):
    """calls: [(station, scheduled minutes from now)]; the delay applies to the whole trip."""
    first = calls[0]
    return {"number": line, "category": cat, "to": to, "trip": {"id": trip},
            "stop": {"departure": t(first[1]), "delay": delay, "platform": platform,
                     "prognosis": {"departure": t(first[1] + delay), "platform": live_platform}},
            "passList": [{"station": {"id": sid}, "arrival": t(m), "departure": t(m),
                          "prognosis": {"arrival": t(m + delay), "departure": t(m + delay)}} for sid, m in calls]}


BOARDS = {
    A: [journey(f"t10-{k}", "10", "B", "Bravo", [(A, 3 + 10 * k), (C, 10 + 10 * k), (B, 25 + 10 * k)], "C",
                delay=1 if k == 1 else 0) for k in range(6)]
       + [journey(f"t5-{k}", "5", "B", "Elsewhere", [(A, 1 + 7 * k), (X, 9 + 7 * k)], "D") for k in range(6)]
       + [journey("t12-0", "12", "T", "Bravo", [(A, 6), (C, 12)], "A", live_platform="B")],
    C: [journey(f"t20-{k}", "20", "B", "Bravo", [(C, 4 + 10 * k), (B, 12 + 10 * k)], "F") for k in range(8)]
       + [journey(f"t10-{k}", "10", "B", "Bravo", [(C, 10 + 10 * k), (B, 25 + 10 * k)], "G",
                  delay=1 if k == 1 else 0) for k in range(6)],
    X: [journey(f"t30-{k}", "30", "B", "Bravo", [(X, 10 + 5 * k), (B, 14 + 5 * k)], "H") for k in range(12)],
}
calls = []


def fake_fetch(path, params):
    calls.append((path, dict(params)))
    q = dict(params)
    if path == "locations":
        return {"stations": [{"id": sid, "name": n} for sid, n in NAMES.items() if q["query"].lower() in n.lower()]
                + [{"id": None, "name": "Somewhere"}]}
    sid = q["id"]
    if "datetime" in q:
        return {"station": {"name": NAMES[sid]}, "stationboard": []}
    return {"station": {"name": NAMES[sid]}, "stationboard": BOARDS.get(sid, [])}


def mins(iso):
    return round((datetime.fromisoformat(iso) - NOW).total_seconds() / 60)


def test_plan():
    src = app.Source(fake_fetch)
    stops = [{"id": A, "name": NAMES[A], "lines": ["10", "12"]}, {"id": C, "name": NAMES[C], "lines": ["20"]},
             {"id": B, "name": NAMES[B], "lines": []}]
    boards = {A: src.board(A, NOW), C: src.board(C, NOW)}
    p = app.plan(stops, boards, NOW, walk_min=5, transfer_min=2)
    assert p["routes"] == []                                      # one route only: nothing to compare

    # At A: only the chosen lines that go on to Bel-Air (line 5 goes elsewhere), the next 4, with platforms
    a = p["departures"][0][0]["departures"]
    assert [(d["line"], mins(d["exp"])) for d in a] == [("10", 3), ("12", 6), ("10", 14), ("10", 23)], a
    assert a[0]["platform"] == "C" and a[0]["catchable"] is False and a[1]["catchable"] is True  # 5 min walk
    assert a[1]["platform"] == "B" and a[1]["platform_changed"] is True     # live platform change
    assert a[2]["delay"] == 1 and mins(a[2]["sched"]) == 13 and mins(a[2]["arr_next"]) == 21
    # At Bel-Air: line 20 only
    c = p["departures"][1][0]["departures"]
    assert [d["line"] for d in c] == ["20"] * 4 and c[0]["platform"] == "F" and c[0]["next_name"] == NAMES[B]

    # Ways: tram 12 at +6 reaches Bel-Air at +12 → line 20 at +14 → Bravo +22: the best
    opts = p["options"]
    best = [o for o in opts if o["best"]]
    assert len(best) == 1 and mins(best[0]["dep"]) == 6 and mins(best[0]["arr"]) == 22, opts
    assert [s["line"] for s in best[0]["steps"]] == ["12", "20"] and best[0]["steps"][1]["wait"] == 2
    assert mins(best[0]["leave"]) == 1 and best[0]["minutes"] == 16
    # the 10 at +3 cannot be caught (walk); the 10 at +14 (1 late) reaches Bel-Air +21 → 20 at +24 → +32
    later = [o for o in opts if mins(o["dep"]) == 14][0]
    assert mins(later["arr"]) == 32 and later["steps"][1]["platform"] == "F"
    assert len(opts) <= 4 and all(mins(o["dep"]) >= 5 for o in opts)

    # Choosing line 10 at Bel-Air too: staying on the same bus counts, with no change time
    stops[1]["lines"] = ["10"]
    p = app.plan(stops, boards, NOW, walk_min=0, transfer_min=5)
    first = [o for o in p["options"] if mins(o["dep"]) == 3][0]
    assert first["steps"][1]["stay_on"] is True and mins(first["arr"]) == 25

    # Lines leaving A towards Bel-Air, for choosing them
    lines = app.lines_towards(boards[A], C)
    assert [(x["line"], x["category"]) for x in lines] == [("10", "B"), ("12", "T")]
    assert [x["line"] for x in app.lines_towards(boards[A], None)] == ["5", "10", "12"]
    assert [x["line"] for x in app.lines_towards(boards[A], [C, X])] == ["5", "10", "12"]


def test_alternatives():
    """Change at Bel-Air (lines 10, 12 then 20) or at Xeres (line 5 then 30): every route is compared."""
    src = app.Source(fake_fetch)
    stops = [{"id": A, "name": NAMES[A], "lines": ["5", "10", "12"]},
             {"id": C, "name": NAMES[C], "lines": ["20"], "alts": [{"id": X, "name": NAMES[X], "lines": []}]},
             {"id": B, "name": NAMES[B], "lines": []}]
    boards = {sid: src.board(sid, NOW) for sid in (A, C, X)}

    # Walking 5 min: Bel-Air wins (tram 12 at +6 → 20 at +14 → +22); Xeres: 5 at +8 → Xeres +16 → 30 at +20 → +24
    p = app.plan(stops, boards, NOW, walk_min=5, transfer_min=2)
    r = p["routes"]
    assert [x["via"] for x in r] == [[NAMES[C]], [NAMES[X]]], r
    assert r[0]["best"] and mins(r[0]["arr"]) == 22 and r[0]["later_by"] == 0
    assert not r[1]["best"] and mins(r[1]["arr"]) == 24 and r[1]["later_by"] == 2
    assert [x["line"] for x in r[1]["lines"]] == ["5", "30"]
    best = [o for o in p["options"] if o["best"]][0]
    assert best["via"] == [NAMES[C]] and mins(best["arr"]) == 22
    assert {tuple(o["via"]) for o in p["options"]} == {(NAMES[C],), (NAMES[X],)}  # both routes among the options
    # departures at both stations of the change point, towards the end
    assert [s["name"] for s in p["departures"][1]] == [NAMES[C], NAMES[X]]
    assert p["departures"][1][1]["departures"][0]["line"] == "30"
    # at the start: lines towards either Bel-Air or Xeres, each with where it gets first
    a = p["departures"][0][0]["departures"]
    assert ("5", NAMES[X]) in [(d["line"], d["next_name"]) for d in a]
    assert p["stops"][1]["alts"] == [{"id": X, "name": NAMES[X], "lines": []}]

    # Leaving straight away: 5 at +1 → Xeres +9 → 30 at +15 → +19 beats Bel-Air (+22)
    p = app.plan(stops, boards, NOW, walk_min=0, transfer_min=2)
    assert p["routes"][0]["via"] == [NAMES[X]] and mins(p["routes"][0]["arr"]) == 19
    assert [o for o in p["options"] if o["best"]][0]["via"] == [NAMES[X]]
    assert p["routes"][1]["later_by"] == 3

    # A route with no connection (no line from Xeres when only line 99 is chosen) is listed last, without times
    stops[1]["alts"][0]["lines"] = ["99"]
    p = app.plan(stops, boards, NOW, walk_min=0, transfer_min=2)
    assert p["routes"][-1]["via"] == [NAMES[X]] and p["routes"][-1]["arr"] is None and p["routes"][-1]["count"] == 0


def test_cache():
    calls.clear()
    src = app.Source(fake_fetch)
    src.board(A, NOW)
    src.board(A, NOW)
    assert [c[0] for c in calls] == ["stationboard"], calls  # one page (fewer than 50 departures), cached
    assert "fields[]" in calls[0][1]
    assert src.stops("bel") == [{"id": C, "name": NAMES[C]}]


def serve(folder: Path):
    store = app.Store(folder)
    server = ThreadingHTTPServer(("127.0.0.1", 0), app.make_handler(folder, store, app.Source(fake_fetch), False,
                                                                    clock=lambda: NOW))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


def call(url, body=None, user="111", secret="s3cret"):
    h = {"X-Hub-User": user}
    if secret:
        h["X-Hub-Secret"] = secret
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=h, method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read() or b"null") if "json" in r.headers.get("Content-Type", "") else None
    except urllib.error.HTTPError as err:
        body = err.read()
        try:
            return err.code, json.loads(body)
        except ValueError:
            return err.code, None


def test_web():
    folder = Path(tempfile.mkdtemp(prefix="tpgj-"))
    (folder / ".env").write_text("HUB_SECRET=s3cret\n")
    server, base = serve(folder)
    try:
        assert call(base + "/api/journeys", secret=None)[0] == 403
        assert call(base + "/api/journeys", secret="nope")[0] == 403
        assert call(base + "/api/stops?q=bel")[1] == {"stops": [{"id": C, "name": NAMES[C]}]}
        assert [x["line"] for x in call(base + f"/api/lines?stop={A}&next={C}")[1]["lines"]] == ["10", "12"]
        assert call(base + "/api/lines?stop=../etc")[0] == 400

        j = {"stops": [{"id": A, "name": NAMES[A], "lines": ["10", "12", "<b>"]}, {"id": C, "name": NAMES[C], "lines": ["20"]},
                       {"id": B, "name": NAMES[B]}], "walk": 5, "transfer": 2}
        status, res = call(base + "/api/journeys", j)
        assert status == 200
        jid = res["id"]
        saved = call(base + "/api/journeys")[1]["journeys"]
        assert len(saved) == 1 and saved[0]["name"] == "Genève, Alpha → Genève, Bravo"
        assert saved[0]["stops"][0]["lines"] == ["10", "12"]          # "<b>" refused
        status, p = call(base + f"/api/journeys/{jid}/plan")
        assert status == 200 and len(p["departures"]) == 2 and sum(o["best"] for o in p["options"]) == 1

        # Each person sees only their journeys
        assert call(base + "/api/journeys", user="222")[1]["journeys"] == []
        assert call(base + f"/api/journeys/{jid}/plan", user="222")[0] == 404
        assert call(base + f"/api/journeys/{jid}", {**j, "name": "Mine"}, user="222")[0] == 404
        call(base + f"/api/journeys/{jid}/delete", {}, user="222")
        assert len(call(base + "/api/journeys")[1]["journeys"]) == 1

        # Edit, preview, checks
        assert call(base + f"/api/journeys/{jid}", {**j, "name": "Work"})[1] == {"id": jid}
        assert call(base + "/api/journeys")[1]["journeys"][0]["name"] == "Work"
        assert call(base + "/api/plan", j)[0] == 200
        assert call(base + "/api/journeys", {**j, "stops": j["stops"][:1]})[1]["error"] == "stops"
        assert call(base + "/api/journeys", {**j, "stops": [j["stops"][0], j["stops"][0]]})[1]["error"] == "same_stop"
        assert call(base + "/api/journeys", {**j, "walk": 500})[1]["error"] == "minutes"
        bad = {**j, "stops": [{"id": "1; drop", "name": "x"}, j["stops"][2]]}
        assert call(base + "/api/journeys", bad)[1]["error"] == "stops"
        # alternatives: only at change points, at most 2, never the same station twice
        alt = {"id": X, "name": NAMES[X], "lines": ["30"]}
        withalt = {**j, "stops": [j["stops"][0], {**j["stops"][1], "alts": [alt]}, j["stops"][2]]}
        status, res = call(base + "/api/journeys", withalt)
        assert status == 200
        saved = [x for x in call(base + "/api/journeys")[1]["journeys"] if x["id"] == res["id"]][0]
        assert saved["stops"][1]["alts"] == [alt] and saved["stops"][0]["alts"] == []
        status, p = call(base + f"/api/journeys/{res['id']}/plan")
        assert status == 200 and len(p["routes"]) == 2 and len(p["departures"][1]) == 2
        assert [x["line"] for x in call(base + f"/api/lines?stop={A}&next={C},{X}")[1]["lines"]] == ["5", "10", "12"]
        call(base + f"/api/journeys/{res['id']}/delete", {})
        assert call(base + "/api/journeys", {**j, "stops": [{**j["stops"][0], "alts": [alt]}, j["stops"][2]]})[1]["error"] == "alts"
        assert call(base + "/api/journeys", {**withalt, "stops": [j["stops"][0], {**j["stops"][1], "alts": [alt] * 3}, j["stops"][2]]})[1]["error"] == "alts"
        assert call(base + "/api/journeys", {**withalt, "stops": [j["stops"][0], {**j["stops"][1], "alts": [{**j["stops"][1]}]}, j["stops"][2]]})[1]["error"] == "same_stop"
        assert call(base + "/api/journeys", {**withalt, "stops": [j["stops"][0], {**j["stops"][1], "alts": [{"id": A, "name": "A"}]}, j["stops"][2]]})[1]["error"] == "same_stop"
        call(base + f"/api/journeys/{jid}/delete", {})
        assert call(base + "/api/journeys")[1]["journeys"] == []
    finally:
        server.shutdown()


if __name__ == "__main__":
    test_plan()
    test_alternatives()
    test_cache()
    test_web()
    print("ALL OK")
