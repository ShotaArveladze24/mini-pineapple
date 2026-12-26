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
A, C, B, X, N = "8500001", "8500002", "8500003", "8500009", "8500005"
NAMES = {A: "Genève, Alpha", C: "Genève, Bel-Air", B: "Genève, Bravo", X: "Genève, Xeres", N: "Genève, Nodo"}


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
       + [journey("t12-0", "12", "T", "Bravo", [(A, 6), (C, 12)], "A", live_platform="B")]
       + [journey(f"t7-{k}", "7", "T", "Nodo", [(A, 4 + 15 * k), (N, 8 + 15 * k)], "E") for k in range(4)],
    C: [journey(f"t20-{k}", "20", "B", "Bravo", [(C, 4 + 10 * k), (B, 12 + 10 * k)], "F") for k in range(8)]
       + [journey(f"t10-{k}", "10", "B", "Bravo", [(C, 10 + 10 * k), (B, 25 + 10 * k)], "G",
                  delay=1 if k == 1 else 0) for k in range(6)],
    X: [journey(f"t40-{k}", "40", "B", "Bravo", [(X, 5 + 10 * k), (B, 15 + 10 * k)], "J") for k in range(8)],
    N: [journey(f"t30-{k}", "30", "B", "Bravo", [(N, 11 + 15 * k), (B, 17 + 15 * k)], "H") for k in range(4)],
}


def section(line, frm, to, dep, arr, platform=""):
    return {"journey": {"number": line, "category": "T", "to": NAMES[to]}, "walk": None,
            "departure": {"station": {"id": frm, "name": NAMES[frm]}, "departure": t(dep), "delay": 0,
                          "platform": platform, "prognosis": {"departure": t(dep), "platform": None}},
            "arrival": {"station": {"id": to, "name": NAMES[to]}, "arrival": t(arr), "prognosis": {"arrival": t(arr)}}}


# The Swiss route planner: tram 18 to Bel-Air, then 3 minutes on foot
CONNECTIONS = {"connections": [{"sections": [
    section("18", A, C, 5, 9, "K"),
    {"journey": None, "walk": {"duration": 180}, "departure": {"station": {"id": C, "name": NAMES[C]}, "departure": t(9)},
     "arrival": {"station": {"id": B, "name": NAMES[B]}, "arrival": t(12)}}]}]}
calls = []


def fake_fetch(path, params):
    calls.append((path, dict(params)))
    q = dict(params)
    if path == "locations" and "x" in q:  # stops around a place
        return {"stations": [{"id": C, "name": NAMES[C], "coordinate": {"type": "WGS84", "x": 46.2042, "y": 6.1432},
                              "distance": 40, "icon": "bus"},
                             {"id": None, "name": "Rue X", "coordinate": {"x": 46.2, "y": 6.1}},
                             {"id": B, "name": NAMES[B], "coordinate": {"type": "WGS84", "x": 46.2061, "y": 6.1459},
                              "distance": 310, "icon": "tram"}]}
    if path == "locations" and q.get("query", "").isdigit():  # one stop, by its number
        return {"stations": [{"id": q["query"], "name": NAMES.get(q["query"], "?"),
                              "coordinate": {"type": "WGS84", "x": 46.21, "y": 6.15}}] if q["query"] in NAMES else []}
    if path == "locations":
        return {"stations": [{"id": sid, "name": n} for sid, n in NAMES.items() if q["query"].lower() in n.lower()]
                + [{"id": None, "name": "Somewhere"}]}
    if path == "connections":
        return CONNECTIONS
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
    boards = [src.board(A, NOW), src.board(C, NOW)]
    p = app.plan(stops, boards, NOW, walk_min=5, transfer_min=2)

    # At A: only the chosen lines that go on to Bel-Air (line 5 goes elsewhere), the next 4, with platforms
    a = p["departures"][0]
    assert [(d["line"], mins(d["exp"])) for d in a] == [("10", 3), ("12", 6), ("10", 14), ("10", 23)], a
    assert a[0]["platform"] == "C" and a[0]["catchable"] is False and a[1]["catchable"] is True  # 5 min walk
    assert a[1]["platform"] == "B" and a[1]["platform_changed"] is True     # live platform change
    assert a[2]["delay"] == 1 and mins(a[2]["sched"]) == 13 and mins(a[2]["arr_next"]) == 21
    # At Bel-Air: line 20 only
    assert [d["line"] for d in p["departures"][1]] == ["20"] * 4 and p["departures"][1][0]["platform"] == "F"

    # Ways: tram 12 at +6 reaches Bel-Air at +12 → line 20 at +14 → Bravo +22: the best
    opts = p["options"]
    best = [o for o in opts if o["best"]]
    assert len(best) == 1 and mins(best[0]["dep"]) == 6 and mins(best[0]["arr"]) == 22, opts
    assert [s["line"] for s in best[0]["steps"]] == ["12", "20"] and best[0]["steps"][1]["wait"] == 2
    assert mins(best[0]["leave"]) == 1 and best[0]["minutes"] == 16
    # the 10 at +3 cannot be caught (walk); the 10 at +14 (1 late) reaches Bel-Air +21 → 20 at +24 → +32
    later = next(o for o in opts if mins(o["dep"]) == 14)
    assert mins(later["arr"]) == 32 and later["steps"][1]["platform"] == "F"
    assert len(opts) <= 4 and all(mins(o["dep"]) >= 5 for o in opts)

    # Choosing line 10 at Bel-Air too: staying on the same bus counts, with no change time
    stops[1]["lines"] = ["10"]
    p = app.plan(stops, boards, NOW, walk_min=0, transfer_min=5)
    first = next(o for o in p["options"] if mins(o["dep"]) == 3)
    assert first["steps"][1]["stay_on"] is True and mins(first["arr"]) == 25

    # Lines leaving A towards Bel-Air, for choosing them
    lines = app.lines_towards(boards[0], C)
    assert [(x["line"], x["category"]) for x in lines] == [("10", "B"), ("12", "T")]
    assert [x["line"] for x in app.lines_towards(boards[0], None)] == ["5", "7", "10", "12"]


def test_nodes_and_auto():
    src = app.Source(fake_fetch)
    stops = [{"id": A, "name": NAMES[A], "lines": []}, {"id": B, "name": NAMES[B], "lines": []}]
    boards = {sid: src.board(sid, NOW) for sid in (A, N, X, C)}
    nodes = [{"id": X, "name": NAMES[X], "lines": []}, {"id": N, "name": NAMES[N], "lines": []}]

    # Without nodes: line 10 straight, +3 → +25
    p = app.plan(stops, boards, NOW)
    best = next(o for o in p["options"] if o["best"])
    assert (mins(best["dep"]), mins(best["arr"]), best["via"]) == (3, 25, []) and p["without_nodes"] is None

    # With nodes: tram 7 to Nodo (+4 → +8), bus 30 (+11) → Bravo +17. Xeres leads nowhere: ignored
    p = app.plan(stops, boards, NOW, nodes=nodes, options=5)
    best = next(o for o in p["options"] if o["best"])
    assert (mins(best["dep"]), mins(best["arr"])) == (4, 17) and [s["line"] for s in best["steps"]] == ["7", "30"]
    assert best["via"] == [NAMES[N]] and best["steps"][1]["wait"] == 3 and best["changes"] == 1
    assert best["steps"][1]["from_id"] == N and best["steps"][1]["platform"] == "H"
    plain = p["without_nodes"]  # what the best way without nodes would be: line 10, +3 → +25, 8 minutes later
    assert (mins(plain["dep"]), mins(plain["arr"]), plain["minutes"], plain["later_by"]) == (3, 25, 22, 8)
    assert not any(X in (s["from_id"], s["to_id"]) for o in p["options"] for s in o["steps"])
    assert [(d["stop"]["id"], d["next"]["id"]) for d in p["node_departures"]] == [(N, B)]
    assert [d["line"] for d in p["node_departures"][0]["deps"]] == ["30"] * 4
    # the straight 10 at +3 arrives later than the 7 at +4: not worth showing
    assert all(mins(o["dep"]) != 3 for o in p["options"])

    # A node is only used with the lines taken at the stop: with line 10 only, Nodo does not help
    stops[0]["lines"] = ["10"]
    p = app.plan(stops, boards, NOW, nodes=nodes, options=5)
    assert next(o for o in p["options"] if o["best"])["via"] == []
    # The same bus going through a node is no change: one step, like the straight way
    p = app.plan(stops, boards, NOW, nodes=[{"id": C, "name": NAMES[C], "lines": []}], options=5)
    best = next(o for o in p["options"] if o["best"])
    assert len(best["steps"]) == 1 and best["via"] == [] and mins(best["arr"]) == 25
    assert len({(o["dep"], o["arr"]) for o in p["options"]}) == len(p["options"])  # no twice the same way
    stops[0]["lines"] = []

    # 🤖 The route planner's connection joins the options and wins here: tram 18 +5 → Bel-Air +9, walk → +12
    p = app.plan(stops, boards, NOW, nodes=nodes, options=5, auto=CONNECTIONS)
    best = next(o for o in p["options"] if o["best"])
    assert best["auto"] is True and (mins(best["dep"]), mins(best["arr"])) == (5, 12), best
    assert best["steps"][0]["platform"] == "K" and best["steps"][1]["walk"] is True and best["steps"][1]["minutes"] == 3
    assert p["without_nodes"]["later_by"] == 5 and p["without_nodes"]["via"] == [NAMES[N]]  # vs the best planned one
    # one that starts on foot leaves when the walk starts
    on_foot = {"connections": [{"sections": [
        {"journey": None, "walk": {"duration": 240}, "departure": {"station": {"id": A, "name": NAMES[A]}},
         "arrival": {"station": {"id": C, "name": NAMES[C]}}}, section("18", C, B, 9, 15)]}]}
    w = app.auto_ways(on_foot, NOW, timedelta(0))[0]
    assert (mins(w["dep"]), mins(w["arr"]), w["steps"][0]["minutes"], w["changes"]) == (5, 15, 4, 0)
    # one that cannot be caught any more is left out
    late = app.plan(stops, boards, NOW, walk_min=6, auto=CONNECTIONS)
    assert not any(o["auto"] for o in late["options"])

    # Which nodes a plan looks at: the journey's, then the common ones (unless turned off), never a journey stop
    j = {"stops": stops, "nodes": [nodes[1]], "common": True}
    common = [nodes[0], {"id": A, "name": NAMES[A], "lines": []}, nodes[1]]
    assert [n["id"] for n in app.plan_nodes(j, common)] == [N, X]
    assert [n["id"] for n in app.plan_nodes({**j, "common": False}, common)] == [N]


def test_second_start_and_end():
    """Leave from Alpha (line 10) or from Xeres (2 min more on foot, line 40); arrive at Bravo, or at Bel-Air and
    walk 6 minutes: the four ways are planned and compared."""
    src = app.Source(fake_fetch)
    boards = {sid: src.board(sid, NOW) for sid in (A, X)}
    stops = [{"id": A, "name": NAMES[A], "lines": ["10"], "alt": {"id": X, "name": NAMES[X], "lines": [], "walk": 2}},
             {"id": B, "name": NAMES[B], "lines": [], "alt": {"id": C, "name": NAMES[C], "lines": [], "walk": 6}}]
    p = app.plan(stops, boards, NOW, walk_min=0, transfer_min=2, options=6)
    e = {(x["from"], x["to"]): x for x in p["ends"]}
    assert len(e) == 4
    assert mins(e[NAMES[A], NAMES[B]]["arr"]) == 25                       # 10 at +3
    ac = e[NAMES[A], NAMES[C]]                                           # 10 at +3 → Bel-Air +10, then 6 min on foot
    assert mins(ac["arr"]) == 10 and mins(ac["door_arr"]) == 16 and ac["to_alt"] and ac["walk_after"] == 6
    xb = e[NAMES[X], NAMES[B]]                                           # 2 min walk, 40 at +5 → Bravo +15: best
    assert xb["best"] and mins(xb["arr"]) == 15 and mins(xb["leave"]) == 3 and xb["from_alt"] and xb["later_by"] == 0
    assert ac["later_by"] == 1 and e[NAMES[A], NAMES[B]]["later_by"] == 10
    assert e[NAMES[X], NAMES[C]]["arr"] is None                          # line 40 never reaches Bel-Air
    assert p["ends"][0] is xb and p["ends"][-1]["arr"] is None           # best first, no connection last
    best = [o for o in p["options"] if o["best"]][0]
    assert best["from_stop"] == NAMES[X] and best["from_alt"] and mins(best["door_arr"]) == 15
    # departures at Xeres (towards both arrivals) and at Alpha towards Bel-Air
    ed = {(d["stop"]["id"], d["next"]["id"]): d for d in p["end_departures"]}
    assert set(ed) == {(X, B), (X, C), (A, C)} and ed[X, B]["deps"][0]["line"] == "40" and ed[X, C]["deps"] == []
    assert ed[X, B]["deps"][0]["catchable"] is True                      # +5, 2 min walk
    assert p["stops"][0]["alt"]["walk"] == 2 and p["stops"][1]["alt"]["id"] == C

    # walking 6 minutes to Xeres misses the 40 at +5: the next one, at +15, arrives at +25
    stops[0]["alt"]["walk"] = 6
    p = app.plan(stops, boards, NOW, walk_min=0, transfer_min=2, options=6)
    xb = [x for x in p["ends"] if x["from"] == NAMES[X] and x["to"] == NAMES[B]][0]
    assert mins(xb["dep"]) == 15 and mins(xb["arr"]) == 25 and not xb["best"]
    assert [x for x in p["ends"] if x["best"]][0]["to"] == NAMES[C]     # Alpha → Bel-Air, at the door at +16

    # without alternatives nothing is compared
    p = app.plan([{"id": A, "name": NAMES[A], "lines": ["10"]}, {"id": B, "name": NAMES[B], "lines": []}],
                 boards, NOW)
    assert p["ends"] == [] and p["end_departures"] == []


# The national register's CSV (a few rows, the real columns that matter)
REGISTER = """\ufeffsloid;number;designation;designationOperational;trafficPointElementType;wgs84East;wgs84North;designationOfficial;servicePointBusinessOrganisationAbbreviationFr
ch:1:sloid:2:0:1;8500002;A;01;BOARDING_PLATFORM;6.14346;46.20487;Genève, Bel-Air;TPG
ch:1:sloid:2:0:2;8500002;C;00;BOARDING_PLATFORM;6.14298;46.20507;Genève, Bel-Air;TPG
ch:1:sloid:2:0:3;8500002;F;05;BOARDING_PLATFORM;6.14465;46.20366;Genève, Bel-Air;TPG
ch:1:sloid:2:0:4;8500002;;;BOARDING_AREA;6.1434;46.2042;Genève, Bel-Air;TPG
ch:1:sloid:3:0:1;8500003;;07;BOARDING_PLATFORM;6.1500;46.2100;Genève, Bravo;TPN
ch:1:sloid:9:0:1;8500009;X;;BOARDING_PLATFORM;6.30;46.50;Thonon, Xeres;TPG
ch:1:sloid:7:0:1;8500007;A;;BOARDING_PLATFORM;7.44;46.95;Bern, Bahnhof;BERNMOBIL
ch:1:sloid:8:0:1;8500008;B;;BOARDING_PLATFORM;0;0;Genève, Nowhere;TPG
"""


def test_platforms():
    stops = app.parse_platforms(REGISTER.lstrip("\ufeff").splitlines())
    assert set(stops) == {C, B, X}                    # Geneva area, or TPG anywhere; Bern and no position left out
    assert [x["p"] for x in stops[C]["platforms"]] == ["A", "C", "F"] and stops[C]["name"] == NAMES[C]
    assert stops[B]["platforms"][0]["p"] == "07"      # no letter: the operational number
    assert abs(stops[C]["lat"] - 46.2045333) < 1e-5   # the middle of its platforms

    folder = Path(tempfile.mkdtemp(prefix="tpgj-"))
    pf = app.Platforms(folder, download=lambda: app.parse_platforms(REGISTER.lstrip("\ufeff").splitlines()))
    assert pf.stops == {} and pf.due()
    try:
        pf.refresh()                                  # fewer than 50 stops: refused, nothing written
        raise AssertionError("refresh should refuse")
    except app.UpstreamError:
        pass
    assert not (folder / "platforms.json").exists()
    big = {f"85{i:05d}": {"name": f"S{i}", "lat": 46.2 + i / 1e4, "lon": 6.1, "platforms": [{"p": "A", "lat": 46.2 + i / 1e4, "lon": 6.1}]} for i in range(60)}
    pf.download = lambda: big | stops
    pf.refresh()
    assert not pf.due() and app.Platforms(folder).stops[C]["platforms"][1]["p"] == "C"   # kept on disk
    near = pf.nearby(46.2045, 6.1432)
    assert near[0]["id"] == C and near[0]["platforms"][0]["p"] == "A" and len(near) <= app.NEARBY
    assert all(app.metres(46.2045, 6.1432, x["lat"], x["lon"]) <= app.NEARBY_RADIUS for x in near)
    assert pf.nearby(46.95, 7.44) == []
    assert pf.of(C)["id"] == C and pf.of("8599999") is None


def test_cache():
    calls.clear()
    src = app.Source(fake_fetch)
    src.board(A, NOW)
    src.board(A, NOW)
    assert [c[0] for c in calls] == ["stationboard"], calls  # one page (fewer than 50 departures), cached
    assert "fields[]" in calls[0][1]
    assert src.stops("bel") == [{"id": C, "name": NAMES[C]}]


def serve(folder: Path, platforms=None):
    store = app.Store(folder)
    server = ThreadingHTTPServer(("127.0.0.1", 0), app.make_handler(folder, store, app.Source(fake_fetch), False,
                                                                    clock=lambda: NOW, platforms=platforms))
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


def test_web_platforms():
    folder = Path(tempfile.mkdtemp(prefix="tpgj-"))
    (folder / ".env").write_text("HUB_SECRET=s3cret\n")
    pf = app.Platforms(folder)
    pf.stops = app.parse_platforms(REGISTER.lstrip("\ufeff").splitlines())
    server, base = serve(folder, pf)
    try:
        calls.clear()
        r = call(base + "/api/nearby?lat=46.2045&lon=6.1432")[1]
        assert r["platforms"] is True and r["stops"][0]["id"] == C and len(r["stops"][0]["platforms"]) == 3
        assert not [c for c in calls if c[0] == "locations"]          # worked out on the Pi: the place stays there
        p = call(base + f"/api/platforms?stop={C}")[1]
        assert p["name"] == NAMES[C] and [x["p"] for x in p["platforms"]] == ["A", "C", "F"]
        assert call(base + f"/api/platforms?stop={A}")[1]["platforms"] == []   # not in the register: the source
    finally:
        server.shutdown()


def test_arrival_platform():
    """Each option says the platform it arrives at, for the compass; an arrival stop that does not answer is no error."""
    src = app.Source(lambda path, params: {"station": {"name": "x"}, "stationboard": [
        journey("z", "20", "B", "Loop", [(B, 3)], "R"), journey("z2", "20", "B", "Bravo", [(B, 9)], "")]})
    assert src.arrival_platforms(B, NOW) == {("20", "Loop"): "R"}

    folder = Path(tempfile.mkdtemp(prefix="tpgj-"))
    (folder / ".env").write_text("HUB_SECRET=s3cret\n")
    BOARDS[B] = [journey("y", "20", "B", "Bravo", [(B, 12)], "R")]
    server, base = serve(folder)
    try:
        j = {"stops": [{"id": C, "name": NAMES[C], "lines": ["20"]}, {"id": B, "name": NAMES[B]}]}
        jid = call(base + "/api/journeys", j)[1]["id"]
        assert {o["arr_platform"] for o in call(base + f"/api/journeys/{jid}/plan")[1]["options"]} == {"R"}
        app.Source.arrival_platforms, kept = (lambda *a: (_ for _ in ()).throw(app.UpstreamError("down"))), app.Source.arrival_platforms
        try:
            status, p = call(base + f"/api/journeys/{jid}/plan")
        finally:
            app.Source.arrival_platforms = kept
        assert status == 200 and {o["arr_platform"] for o in p["options"]} == {""}
    finally:
        server.shutdown()
        del BOARDS[B]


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
        # a second departure and arrival stop
        two = {**j, "stops": [{**j["stops"][0], "alt": {"id": X, "name": NAMES[X], "lines": ["40"], "walk": 2}},
                              j["stops"][1], {**j["stops"][2], "walk": 3, "alt": {"id": N, "name": NAMES[N]}}]}
        status, res = call(base + "/api/journeys", two)
        assert status == 200, res
        saved = [x for x in call(base + "/api/journeys")[1]["journeys"] if x["id"] == res["id"]][0]
        assert saved["stops"][0]["alt"] == {"id": X, "name": NAMES[X], "lines": ["40"], "walk": 2}
        assert saved["stops"][2]["walk"] == 3 and saved["stops"][2]["alt"]["walk"] == 0
        status, p = call(base + f"/api/journeys/{res['id']}/plan")
        assert status == 200 and len(p["ends"]) == 4 and any(c["from_alt"] for c in p["ends"])
        call(base + f"/api/journeys/{res['id']}/delete", {})
        bad = lambda **k: {**j, "stops": [{**j["stops"][0], **k}, j["stops"][1], j["stops"][2]]}  # noqa: E731
        assert call(base + "/api/journeys", bad(alt={"id": A, "name": "A"}))[1]["error"] == "same_stop"
        assert call(base + "/api/journeys", bad(alt={"id": C, "name": "C"}))[1]["error"] == "same_stop"
        assert call(base + "/api/journeys", bad(alt={"id": X, "name": "X", "walk": 99}))[1]["error"] == "minutes"
        assert call(base + "/api/journeys", bad(alt={"id": "x1", "name": "X"}))[1]["error"] == "stops"
        # the compass: stops around a place, and one stop's next departures
        near = call(base + "/api/nearby?lat=46.20419&lon=6.14321")[1]["stops"]
        assert [x["id"] for x in near] == [C, B] and near[0]["lat"] == 46.2042 and near[0]["icon"] == "bus"
        sent = [c[1] for c in calls if c[0] == "locations" and "x" in c[1]][-1]
        assert (sent["x"], sent["y"]) == ("46.204", "6.143")                   # rounded before it leaves the Pi
        assert call(base + "/api/nearby?lat=500&lon=6")[0] == 400
        assert call(base + "/api/nearby?lat=a&lon=6")[0] == 400
        b = call(base + f"/api/board?stop={C}")[1]
        assert b["name"] == NAMES[C] and len(b["departures"]) == 8 and b["departures"][0]["line"] == "20"
        assert call(base + "/api/board?stop=../x")[0] == 400
        # no platform register yet: a stop chosen by name is placed by the timetable source
        assert call(base + f"/api/platforms?stop={C}")[1] == {"id": C, "name": NAMES[C], "lat": 46.21, "lon": 6.15, "platforms": []}
        assert call(base + "/api/platforms?stop=8599999")[0] == 404
        assert call(base + "/api/platforms?stop=x")[0] == 400

        call(base + f"/api/journeys/{jid}/delete", {})
        assert call(base + "/api/journeys")[1]["journeys"] == []

        # Common change nodes, used by every journey (unless turned off for one); 🤖 for one look or always
        assert call(base + "/api/journeys")[1]["nodes"] == []
        node = {"id": N, "name": NAMES[N], "lines": ["30", "x y"]}
        assert call(base + "/api/nodes", {"nodes": [node, node]})[1] == {"nodes": [{"id": N, "name": NAMES[N], "lines": ["30"]}]}
        assert call(base + "/api/nodes", {"nodes": [{"id": "../x"}]})[1]["error"] == "stops"
        assert call(base + "/api/nodes", {"nodes": [node] * 9})[1]["error"] == "nodes"
        assert call(base + "/api/journeys", user="222")[1]["nodes"] == []
        direct = {"stops": [{"id": A, "name": NAMES[A]}, {"id": B, "name": NAMES[B]}]}
        jid = call(base + "/api/journeys", direct)[1]["id"]
        saved = call(base + "/api/journeys")[1]["journeys"][0]
        assert (saved["nodes"], saved["common"], saved["auto"], saved["compass"]) == ([], True, False, False)
        # 🧭 open the compass straight away when this journey is chosen
        call(base + f"/api/journeys/{jid}", direct | {"compass": True})
        assert call(base + "/api/journeys")[1]["journeys"][0]["compass"] is True
        call(base + f"/api/journeys/{jid}", direct | {"compass": "yes"})
        assert call(base + "/api/journeys")[1]["journeys"][0]["compass"] is False
        p = call(base + f"/api/journeys/{jid}/plan")[1]
        best = next(o for o in p["options"] if o["best"])
        assert best["via"] == [NAMES[N]] and p["auto"] is False and p["nodes"] == [{"id": N, "name": NAMES[N]}]
        call(base + f"/api/journeys/{jid}", {**direct, "common": False})
        assert call(base + f"/api/journeys/{jid}/plan")[1]["nodes"] == []
        calls.clear()
        p = call(base + f"/api/journeys/{jid}/plan?auto=1")[1]
        assert p["auto"] is True and p["auto_saved"] is False and any(o["auto"] for o in p["options"])
        conn = next(c[1] for c in calls if c[0] == "connections")
        assert (conn["from"], conn["to"], conn["time"]) == (A, B, "07:30")
        assert call(base + f"/api/journeys/{jid}/plan")[1]["auto"] is False      # only for that one look
        call(base + f"/api/journeys/{jid}", {**direct, "auto": True, "nodes": [node]})
        p = call(base + f"/api/journeys/{jid}/plan")[1]
        assert p["auto_saved"] is True and p["nodes"] == [{"id": N, "name": NAMES[N]}]
        lines = call(base + f"/api/lines?stop={A}&next={B},{N}")[1]["lines"]
        assert [x["line"] for x in lines] == ["7", "10"]
    finally:
        server.shutdown()


if __name__ == "__main__":
    test_plan()
    test_nodes_and_auto()
    test_second_start_and_end()
    test_platforms()
    test_cache()
    test_web_platforms()
    test_arrival_platform()
    test_web()
    print("ALL OK")
