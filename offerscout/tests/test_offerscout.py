"""Tests for Offer Scout, against local fakes of the Anthropic API, Gemini, Telegram and shop pages (no key, no cost).

    <venv with anthropic>/bin/python offerscout/tests/test_offerscout.py
"""
import json
import os
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["OFFERSCOUT_ALLOW_LOCAL"] = "1"
import agents  # noqa: E402
import app  # noqa: E402

SEEN = {"anthropic": [], "gemini": [], "telegram": []}


def offers_json(base):
    return json.dumps({"summary": "Trovate due lavatrici sotto i 1000 CHF.", "offers": [
        {"title": "Electrolux EW6T4262", "brand": "Electrolux", "model": "EW6T4262", "price_chf": 749.0,
         "regular_price_chf": 999.0, "shop": "Galaxus", "url": f"{base}/shop/electrolux", "channel": "online",
         "store_address": None, "availability": "in stock", "delivery": "free", "notes": None},
        {"title": "AEG L6TB41270", "brand": "AEG", "model": "L6TB41270", "price_chf": 1099.0,
         "regular_price_chf": None, "shop": "Fust", "url": f"{base}/shop/aeg", "channel": "online",
         "store_address": None, "availability": None, "delivery": None, "notes": "above budget"},
        {"title": "Bauknecht WAT 6513", "brand": "Bauknecht", "model": "WAT6513", "price_chf": 899.0,
         "regular_price_chf": None, "shop": "MediaMarkt", "url": f"{base}/shop/missing", "channel": "store",
         "store_address": "Centre Balexert, Genève", "availability": None, "delivery": None, "notes": None},
    ]})


class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _out(self, code, data, ctype="application/json"):
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/v1beta/models?"):
            if self.headers.get("x-goog-api-key") != "AIzaTEST":
                return self._out(400, {"error": {"message": "API key not valid"}})
            return self._out(200, {"models": [
                {"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-3.1-flash", "supportedGenerationMethods": ["generateContent", "countTokens"]},
                {"name": "models/gemini-3.1-flash-lite", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-3.5-flash-preview", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/text-embedding-004", "supportedGenerationMethods": ["embedContent"]}]})
        if self.path == "/shop/electrolux":
            return self._out(200, "<html><span class=price>CHF&nbsp;749.–</span></html>".encode(), "text/html")
        if self.path == "/shop/aeg":
            return self._out(200, b"<html>1'099.-</html>", "text/html")
        return self._out(404, b"no", "text/html")

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        base = f"http://127.0.0.1:{self.server.server_address[1]}"
        if self.path.startswith("/v1/messages"):
            SEEN["anthropic"].append({"path": self.path, "body": body, "beta": self.headers.get("anthropic-beta"),
                                      "key": self.headers.get("x-api-key") or
                                      (self.headers.get("authorization") or "").removeprefix("Bearer ")})
            if body.get("x_fail"):
                return self._out(401, {"type": "error", "error": {"type": "authentication_error", "message": "bad"}})
            msg = {"id": "msg_1", "type": "message", "role": "assistant", "model": body["model"],
                   "stop_sequence": None, "container": None}
            if len(body["messages"]) == 1:  # first call of an agent: the search loop pauses
                return self._out(200, {**msg, "stop_reason": "pause_turn",
                                       "container": {"id": "cont_1", "expires_at": "2026-12-23T00:00:00Z"},
                                       "content": [{"type": "server_tool_use", "id": "srvtoolu_1", "name": "web_search",
                                                    "input": {"query": "lavatrice carica dall'alto"}}],
                                       "usage": {"input_tokens": 1000, "output_tokens": 100,
                                                 "server_tool_use": {"web_search_requests": 2, "web_fetch_requests": 0}}})
            return self._out(200, {**msg, "stop_reason": "end_turn",
                                   "content": [{"type": "text", "text": offers_json(base)}],
                                   "usage": {"input_tokens": 9000, "output_tokens": 900,
                                             "server_tool_use": {"web_search_requests": 3, "web_fetch_requests": 2}}})
        if "generateContent" in self.path:
            if "gemini-old" in self.path:
                return self._out(404, {"error": {"message": "model not found"}})
            SEEN["gemini"].append({"path": self.path, "body": body, "key": self.headers.get("x-goog-api-key")})
            text = "Ecco:\n```json\n" + offers_json(base) + "\n```"
            return self._out(200, {"candidates": [{"content": {"parts": [{"text": text}]},
                                                   "groundingMetadata": {"webSearchQueries": ["a", "b"]}}],
                                   "usageMetadata": {"promptTokenCount": 500, "candidatesTokenCount": 300}})
        if "/sendMessage" in self.path or self.path.startswith("/bot"):
            return self._out(404, {})
        return self._out(404, {})


class FakeTelegram(Fake):
    def do_POST(self):
        from urllib.parse import parse_qs
        data = parse_qs(self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode())
        SEEN["telegram"].append({"path": self.path, "chat": data["chat_id"][0], "text": data["text"][0]})
        return self._out(200, {"ok": True})


def serve(handler):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def test_units():
    for price, page, ok in ((749, "CHF 749.–", True), (749, "CHF 1749.–", False), (749, "749.00", True),
                            (749, "7490", False), (1099, "1'099.-", True), (1099, "1’099.–", True),
                            (1099, "1 099", True), (899.9, "899.90", True), (899.9, "899.95", False)):
        import re
        assert any(re.search(p, page) for p in agents.price_patterns(price)) == ok, (price, page)
    o = agents.clean_offer({"title": "x", "price_chf": "950", "shop": "Brack", "url": "javascript:alert(1)",
                            "model": "WT-12", "channel": "weird"}, 1000, "stores")
    assert o["url"] == "" and o["channel"] == "store" and o["price"] == 950 and o["key"] == "brack|wt12|store"
    assert agents.clean_offer({"title": "x", "price_chf": 1001, "shop": "s"}, 1000, "online") is None
    assert agents.clean_offer({"title": "x", "price_chf": None, "shop": "s"}, 1000, "online") is None
    assert agents.parse_json_answer('blah {"offers": [], "summary": "s"} end') == {"offers": [], "summary": "s"}
    os.environ.pop("OFFERSCOUT_ALLOW_LOCAL")
    try:
        assert agents.verify("http://127.0.0.1:1/x", 1) == "unreachable"      # never the Pi's own network
        assert agents.verify("http://192.168.1.1/x", 1) == "unreachable"
    finally:
        os.environ["OFFERSCOUT_ALLOW_LOCAL"] = "1"
    w = {"product": "Lavatrice", "details": "carica dall'alto", "max_price": 1000, "min_price": 350,
         "excluded_brands": ["Candy"]}
    p = agents.prompt_for("stores", w, "2026-12-22", "it")
    assert "1000 CHF" in p and "Geneva" in p and "Italian" in p and "1202" in p
    assert "350 to 1000 CHF" in p and "Excluded brands (never list them): Candy" in p
    assert "noeletv.ch" not in p                                                      # stores: physical shops only
    assert "galaxus.ch, toppreise.ch, noeletv.ch" in agents.prompt_for("online", w, "2026-12-22", "it")
    assert agents.clean_sites("https://www.NoeleTV.ch/fr/lavage, galaxus.ch\n\ngalaxus.ch") == ["noeletv.ch", "galaxus.ch"]
    for bad in ("not a site", "javascript:alert(1)"):
        try:
            agents.clean_sites(bad)
            raise AssertionError(bad)
        except ValueError:
            pass
    offer = {"title": "Candy TCAS275", "price_chf": 490, "shop": "s", "url": "https://shop.ch/1"}
    assert agents.clean_offer(offer, w, "online") is None                             # by title, no brand given
    assert agents.clean_offer({**offer, "brand": "CANDY"}, w, "online") is None
    assert agents.clean_offer({**offer, "title": "Haier X", "brand": "Haier"}, w, "online")
    assert agents.clean_offer({**offer, "title": "Haier X", "brand": "Haier", "price_chf": 349}, w, "online") is None
    assert agents.clean_offer(offer, 1000, "online")                                   # no product: no brand rule
    watch = {**w, "details": "", "agents": ["online", "stores", "deals"]}
    ep = agents.external_prompt(watch, "2026-12-23", "it")
    assert "Excluded brands, never list them: Candy" in ep and "from 350 to 1000 CHF, no product of Candy" in ep
    r = agents.parse_import({"offers": [offer, {**offer, "title": "Haier X", "brand": "Haier"}]}, watch)
    assert [o["brand"] for o in r["offers"]] == ["Haier"] and "1 of excluded brands" in r["notes"][0]


def test_excluded_brand_already_stored():
    with tempfile.TemporaryDirectory() as tmp:
        store = app.Store(Path(tmp))
        wid = store.watches()[0]["id"]
        rid = store.start_run(wid, "import", "import", "file")
        mk = lambda brand, price: agents.clean_offer({"title": brand, "brand": brand, "model": brand + "123",
                                                      "price_chf": price, "shop": "s"}, 1000, "online")
        found = [{**mk("Haier", 400), "brand": "Candy", "title": "Candy", "key": "s|candy|online"}, mk("Haier", 500),
                 mk("Beko", 300)]                       # Beko: below the minimum of 350
        for o in found:
            o["verified"] = "none"
        store.merge_offers(wid, rid, found)
        assert [o["brand"] for o in store.offers(wid)] == ["Haier"]
        w = store.watches()[0]
        assert (w["offers"], w["best_price"]) == (1, 500)


def test_import_compares_prices():
    with tempfile.TemporaryDirectory() as tmp:
        store = app.Store(Path(tmp))
        runner = app.Runner(Path(tmp), store)
        wid = store.watches()[0]["id"]
        mk = lambda shop, model, price: {"title": f"{shop} {model}", "brand": "Whirlpool", "model": model,
                                         "price_chf": price, "shop": shop, "url": "", "channel": "online"}
        first = {"offers": [mk("Galaxus", "TDLR 6230", 749), mk("Fust", "TDLR 7220", 899), mk("Brack", "WAT 6", 600)]}
        runner.run_import(wid, agents.parse_import(first, store.watch(wid)))
        assert store.runs(wid)[0]["new"] == 3 and store.runs(wid)[0]["drops"] == 0
        second = {"offers": [mk("Galaxus", "TDLR 6230", 699), mk("Fust", "TDLR 7220", 949), mk("Brack", "WAT 6", 600),
                             mk("Manor", "X1", 799)]}
        runner.run_import(wid, agents.parse_import(second, store.watch(wid)))
        run = store.runs(wid)[0]
        assert (run["new"], run["drops"], run["rises"], run["unchanged"]) == (1, 1, 1, 1), run
        assert "↘ Galaxus TDLR 6230: 749 → 699 CHF" in run["log"] and "↗ Fust TDLR 7220: 899 → 949 CHF" in run["log"]
        o = {x["shop"]: x for x in store.offers(wid)}
        assert o["Galaxus"]["prev_price"] == 749 and o["Galaxus"]["changed_run_id"] == run["id"]
        assert o["Fust"]["prev_price"] == 899 and o["Fust"]["changed_run_id"] == run["id"]
        assert o["Brack"]["changed_run_id"] is None and o["Brack"]["first_run_id"] != run["id"]
        assert o["Manor"]["first_run_id"] == run["id"]
        # a third import at the same prices: the changes are no longer marked as from this run
        runner.run_import(wid, agents.parse_import(second, store.watch(wid)))
        run3 = store.runs(wid)[0]
        assert (run3["drops"], run3["rises"], run3["unchanged"]) == (0, 0, 4)
        assert all(x["changed_run_id"] != run3["id"] for x in store.offers(wid))


def call(base, method, path, body=None, admin=False, user="111"):
    headers = {"X-Hub-Secret": "s3cret", "X-Hub-User": user, "X-Hub-Name": "Anna%20B", "X-Hub-Admin": "1" if admin else "0",
               "Content-Type": "application/json"}
    req = urllib.request.Request(base + path, method=method, headers=headers,
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read() or b"{}") if "json" in r.headers["Content-Type"] else None
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}") if "json" in (e.headers["Content-Type"] or "") else None


def wait_idle(runner):
    for _ in range(100):
        if not runner.busy.locked():
            return
        time.sleep(0.1)
    raise AssertionError("run did not finish")


def test_flow():
    fake, fbase = serve(Fake)
    tg, tbase = serve(FakeTelegram)
    os.environ["ANTHROPIC_BASE_URL"] = fbase
    os.environ["OFFERSCOUT_GEMINI_URL"] = fbase
    os.environ["OFFERSCOUT_TELEGRAM_URL"] = tbase
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / ".env").write_text("HUB_SECRET=s3cret\nTELEGRAM_BOT_TOKEN=123:abc\nHUB_URL=https://pi.example\n")
        store = app.Store(folder)
        runner = app.Runner(folder, store)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), app.make_handler(folder, store, runner))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        try:
            req = urllib.request.Request(base + "/api/state")
            try:
                urllib.request.urlopen(req)
                raise AssertionError("no secret accepted")
            except urllib.error.HTTPError as e:
                assert e.code == 403
            code, st = call(base, "GET", "/api/state")
            assert code == 200 and len(st["watches"]) == 1 and st["watches"][0]["max_price"] == 1000
            assert st["watches"][0]["owner_id"] is None and "anthropic_key" not in st["settings"]
            assert st["watches"][0]["min_price"] == 350 and st["watches"][0]["excluded_brands"] == ["Candy"]
            assert st["has_key"] is True and st["telegram"] is True             # no AI: imports only
            code, st = call(base, "GET", "/api/state", admin=True)   # the first Admin gets the seeded product
            wid = st["watches"][0]["id"]
            assert st["watches"][0]["owner_id"] == "111" and st["settings"]["anthropic_key"] == ""

            # no AI chosen: a run records it and calls nothing
            assert call(base, "POST", f"/api/watches/{wid}/run")[0] == 202
            wait_idle(runner)
            assert store.runs(wid)[0]["status"] == "no_key" and not SEEN["anthropic"]

            assert call(base, "PUT", "/api/settings", {"anthropic_key": "sk-ant-test1234"})[0] == 403  # not Admin
            assert st["settings"]["provider"] == "none" and st["has_key"]         # the default: imports only
            assert call(base, "PUT", "/api/settings", {"provider": "claude", "anthropic_key": "sk-ant-test1234",
                                                       "run_time": "06:45"},
                        admin=True)[0] == 200
            assert call(base, "PUT", "/api/settings", {"run_time": "7am"}, admin=True)[1]["error"] == "bad_time"
            assert call(base, "PUT", "/api/settings", {"always_sites": "x y"}, admin=True)[1]["error"] == "bad_site"
            assert call(base, "PUT", "/api/settings", {"always_sites": "brack.ch"})[0] == 403
            assert call(base, "PUT", "/api/settings", {"always_sites": "https://www.brack.ch/\ngalaxus.ch"},
                        admin=True)[0] == 200
            assert "brack.ch, galaxus.ch." in call(base, "GET", f"/api/watches/{wid}/prompt")[1]["prompt"]
            call(base, "PUT", "/api/settings", {"always_sites": "galaxus.ch\ntoppreise.ch\nnoeletv.ch"}, admin=True)
            assert call(base, "PUT", "/api/settings", {"anthropic_key": "a b"}, admin=True)[1]["error"] == "bad_key"
            env = (folder / ".env").read_text()
            assert "HUB_SECRET=s3cret" in env and "ANTHROPIC_API_KEY=sk-ant-test1234" in env
            assert oct((folder / ".env").stat().st_mode)[-3:] == "600"
            st = call(base, "GET", "/api/state", admin=True)[1]
            assert st["settings"]["anthropic_key"] == "…1234" and st["has_key"] and st["settings"]["run_time"] == "06:45"
            assert "sk-ant" not in json.dumps(call(base, "GET", "/api/state")[1])  # never sent to the browser

            # a Claude run: 3 agents, each pauses once and resumes on the same container
            assert call(base, "POST", f"/api/watches/{wid}/run")[0] == 202
            assert call(base, "POST", f"/api/watches/{wid}/run")[1]["error"] == "busy"
            wait_idle(runner)
            reqs = SEEN["anthropic"]
            assert len(reqs) == 6 and all(r["key"] == "sk-ant-test1234" for r in reqs)
            first, second = reqs[0]["body"], reqs[1]["body"]
            assert first["model"] == "claude-opus-5-6" and first["fallbacks"] == "default"
            assert "server-side-fallback-2026-07-01" in reqs[0]["beta"]
            assert [t["type"] for t in first["tools"]] == ["web_search_20260318", "web_fetch_20260318"]
            assert first["output_config"]["format"]["type"] == "json_schema" and first["output_config"]["effort"] == "medium"
            assert "container" not in first and second["container"] == "cont_1"
            assert [m["role"] for m in second["messages"]] == ["user", "assistant"]
            assert second["messages"][1]["content"][0]["type"] == "server_tool_use"
            run = store.runs(wid)[0]
            assert run["status"] == "ok" and run["found"] == 2 and run["new"] == 2 and run["searches"] == 15, run
            assert abs(run["cost_usd"] - 3 * (10000 / 1e6 * 4 + 1000 / 1e6 * 20 + 5 * 0.01)) < 1e-6
            offers = {o["shop"]: o for o in store.offers(wid)}
            assert set(offers) == {"Galaxus", "MediaMarkt"}                       # 1099 CHF dropped
            assert offers["Galaxus"]["verified"] == "found" and offers["MediaMarkt"]["verified"] == "unreachable"
            assert offers["MediaMarkt"]["store_address"] == "Centre Balexert, Genève"
            msg = SEEN["telegram"][-1]
            assert msg["chat"] == "111" and "/bot123:abc/" in msg["path"] and "749 CHF" in msg["text"] and "🆕" in msg["text"]
            assert "https://pi.example/hub" in msg["text"]
            sent = len(SEEN["telegram"])

            # same offers again: nothing new, so no message ("news" mode); Gemini this time
            call(base, "PUT", "/api/settings", {"provider": "gemini", "gemini_key": "AIzaTEST"}, admin=True)
            assert call(base, "POST", f"/api/watches/{wid}/run")[0] == 202
            wait_idle(runner)
            assert len(SEEN["gemini"]) == 3 and SEEN["gemini"][0]["key"] == "AIzaTEST"
            assert "/models/gemini-flash-latest:generateContent" in SEEN["gemini"][0]["path"]
            assert SEEN["gemini"][0]["body"]["tools"] == [{"google_search": {}}]
            run = store.runs(wid)[0]
            assert run["status"] == "ok" and run["new"] == 0 and run["provider"] == "gemini" and run["cost_usd"] is None
            assert len(SEEN["telegram"]) == sent

            # import of a result made elsewhere
            import json as _j
            tpl = _j.load(open(Path(__file__).parent.parent / "import" / "template.json"))
            assert tpl["format"] == agents.IMPORT_FORMAT
            r = call(base, "GET", f"/api/watches/{wid}/prompt")[1]
            r_prompt = r["prompt"]
            assert "every time, whatever else you search: galaxus.ch, toppreise.ch, noeletv.ch." in r["prompt"] and "Delivery postcode: 1202" in r["prompt"] and agents.TEMPLATE_URL in r["prompt"] and "1000 CHF" in r["prompt"] and "Geneva" in r["prompt"]
            assert call(base, "POST", f"/api/watches/{wid}/import", {"text": "hello"})[0] == 400
            assert call(base, "POST", f"/api/watches/{wid}/import", {"text": "{\"a\": 1}"})[0] == 400
            mine = dict(tpl, generated_by="Claude session", summary="Imported summary.", offers=tpl["offers"] + [
                {"source": "online", "title": "Siemens WP12T227CH", "model": "WP12T227CH", "price_chf": 865,
                 "shop": "Fust", "url": fbase + "/shop/electrolux", "channel": "online"},
                {"source": "deals", "title": "Too expensive", "price_chf": 1450, "shop": "Brack", "url": "https://brack.ch/x",
                 "channel": "online"}])
            code, r = call(base, "POST", f"/api/watches/{wid}/import", {"text": "Here it is:\n```json\n" + _j.dumps(mine) + "\n```"})
            assert code == 202 and r["offers"] == 1 and r["count"] == 4, r
            for _ in range(100):
                if not runner.busy.locked():
                    break
                time.sleep(0.05)
            run = store.runs(wid)[0]
            assert run["trigger"] == "import" and run["status"] == "ok" and run["summary"] == "Imported summary."
            assert "1 outside the price range" in run["log"] and run["model"] == "Claude session", run
            assert any(o["shop"] == "Fust" and o["last_run_id"] == run["id"] for o in store.offers(wid))
            assert "350 to 1000 CHF" in r_prompt and "Excluded brands, never list them: Candy" in r_prompt

            # minimum price and excluded brands
            mine2 = {"format": "offer-scout/1", "offers": [
                {"title": "Candy CST G282DM/1-S", "brand": None, "price_chf": 499, "shop": "Galaxus", "url": "", "channel": "online"},
                {"title": "Lavatrice CANDY top", "brand": "candy", "price_chf": 520, "shop": "Brack", "url": "", "channel": "online"},
                {"title": "Beko WTE", "brand": "Beko", "price_chf": 299, "shop": "Fust", "url": "", "channel": "online"},
                {"title": "Candyland? no: Whirlpool TDLR", "brand": "Whirlpool", "price_chf": 640, "shop": "Fust", "url": "", "channel": "online"}]}
            imp = agents.parse_import(mine2, store.watch(wid))
            assert [o["brand"] for o in imp["offers"]] == ["Whirlpool"], imp
            assert "3 offers left out (1 outside the price range, 2 of excluded brands)" in imp["notes"], imp["notes"]
            # only the Admin changes the price range; others can change the rest
            w0 = store.watch(wid)
            body = {"product": w0["product"], "details": w0["details"], "max_price": 5000, "min_price": 1,
                    "agents": w0["agents"], "excluded_brands": "Candy, Beko"}
            assert call(base, "PUT", f"/api/watches/{wid}", body)[0] == 200
            w1 = store.watch(wid)
            assert (w1["min_price"], w1["max_price"], w1["excluded_brands"]) == (350, 1000, ["Candy", "Beko"])
            assert call(base, "PUT", f"/api/watches/{wid}", {**body, "max_price": 1100, "min_price": 300}, admin=True)[0] == 200
            assert (store.watch(wid)["min_price"], store.watch(wid)["max_price"]) == (300, 1100)
            call(base, "PUT", f"/api/watches/{wid}", {**body, "max_price": 1000, "min_price": 350, "excluded_brands": ["Candy"]}, admin=True)

            # the key test, and a model that disappeared
            assert call(base, "POST", "/api/key-test", {})[0] == 403
            r = call(base, "POST", "/api/key-test", {}, admin=True)[1]
            assert r == {"ok": True, "model": "gemini-flash-latest", "model_ok": False, "suggested": "gemini-3.1-flash",
                         "count": 4}, r
            assert call(base, "POST", "/api/key-test", {"key": "wrong"}, admin=True)[1]["ok"] is False
            assert agents.best_flash(["gemini-flash-latest", "gemini-3.1-flash"]) == "gemini-flash-latest"
            call(base, "PUT", "/api/settings", {"gemini_model": "gemini-old"}, admin=True)
            runner.run(wid, "manual")
            run = store.runs(wid)[0]
            assert run["status"] == "ok" and run["model"] == "gemini-3.1-flash" and "gemini-old not found" in run["log"]
            assert store.settings()["gemini_model"] == "gemini-3.1-flash"
            assert "/models/gemini-3.1-flash:generateContent" in SEEN["gemini"][-1]["path"]

            # a price drop is noticed
            with store.conn() as c:
                c.execute("UPDATE offers SET price = 799 WHERE shop = 'Galaxus'")
            runner.run(wid, "manual")
            run = store.runs(wid)[0]
            assert run["drops"] == 1 and "↘️ 799→" in SEEN["telegram"][-1]["text"]
            g = {o["shop"]: o for o in store.offers(wid)}["Galaxus"]
            assert g["prev_price"] == 799 and g["lowest_price"] == 749

            # edit, pause, hide, new product, delete
            assert call(base, "PUT", f"/api/watches/{wid}", {"product": "Lavatrice", "max_price": 800,
                                                             "agents": ["online"]}, admin=True)[0] == 200
            assert store.watch(wid)["excluded_brands"] == ["Candy"] and store.watch(wid)["min_price"] == 0
            assert [o["shop"] for o in call(base, "GET", f"/api/watches/{wid}")[1]["offers"]] == ["Galaxus"]
            assert call(base, "PUT", f"/api/watches/{wid}", {"product": "x", "max_price": 800,
                                                             "agents": []})[1]["error"] == "agents_required"
            assert call(base, "POST", f"/api/watches/{wid}/enabled", {"enabled": False})[0] == 200
            assert store.watch(wid)["enabled"] == 0
            oid = store.offers(wid)[0]["id"]
            assert call(base, "POST", f"/api/offers/{oid}/hide", {"hidden": True})[0] == 200
            assert store.offers(wid)[0]["hidden"] == 1
            fr = {"product": "Frigorifero", "max_price": 600, "agents": ["stores", "nope"]}
            assert call(base, "POST", "/api/watches", fr, user="222")[1]["error"] == "admin_only"
            assert call(base, "POST", "/api/watches", {**fr, "min_price": 700}, admin=True)[1]["error"] == "bad_min_price"
            code, r = call(base, "POST", "/api/watches", fr, user="222", admin=True)
            assert code == 201 and store.watch(r["id"])["agents"] == ["stores"] and store.watch(r["id"])["owner_id"] == "222"
            assert call(base, "DELETE", f"/api/watches/{r['id']}")[0] == 200
            assert call(base, "GET", f"/api/watches/{r['id']}")[0] == 404

            # a failing agent is reported, the others go on
            def broken(*a):
                raise agents.AgentError("Gemini: error 429 quota")
            agents.PROVIDERS["gemini"], real = broken, agents.PROVIDERS["gemini"]
            try:
                call(base, "PUT", f"/api/watches/{wid}", {"product": "Lavatrice", "max_price": 1000,
                                                          "agents": ["online", "stores"], "notify": "news"})
                runner.run(wid, "manual")
            finally:
                agents.PROVIDERS["gemini"] = real
            run = store.runs(wid)[0]
            assert run["status"] == "error" and "429" in run["log"] and "⚠️" in SEEN["telegram"][-1]["text"]
        finally:
            srv.shutdown()
            fake.shutdown()
            tg.shutdown()


def test_scheduler():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        store = app.Store(folder)
        ran = []

        class R(app.Runner):
            def run(self, wid, trigger):
                ran.append((wid, trigger))
                store.start_run(wid, trigger, "claude", "m")
        runner = R(folder, store)
        stop = threading.Event()
        store.save_settings({"run_time": "00:00", "provider": "gemini"})
        orig = stop.wait
        calls = {"n": 0}

        def fast_wait(t):  # three ticks, then stop
            calls["n"] += 1
            return calls["n"] > 3
        stop.wait = fast_wait
        app.scheduler(store, runner, stop)
        assert ran == []                       # no key: waits, records nothing
        (folder / ".env").write_text("GEMINI_API_KEY=AIza-x\n")
        calls = {"n": 0}

        def fast_wait(t):  # three ticks, then stop
            calls["n"] += 1
            return calls["n"] > 3
        stop.wait = fast_wait
        app.scheduler(store, runner, stop)
        stop.wait = orig
        assert ran == [(1, "schedule")]        # once a day only
        store.save_settings({"run_time": "23:59"})


if __name__ == "__main__":
    test_units()
    test_excluded_brand_already_stored()
    test_import_compares_prices()
    test_flow()
    test_scheduler()
    print("ALL OK")
