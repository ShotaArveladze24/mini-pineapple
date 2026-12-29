#!/usr/bin/env python3
"""Funding Scout tests: no network, no mail server (smtplib is replaced by a fake).
    python3 fundscout/tests/test_fundscout.py"""
import json
import smtplib
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "import"))
import app  # noqa: E402
import funding  # noqa: E402
import make_prompt  # noqa: E402
import trends  # noqa: E402

TODAY = "2026-12-25"
CRIT = {"topics": list(funding.DEFAULT_TOPICS), "keywords": [], "excluded": ["weapons"], "min_usd": 200_000,
        "max_usd": 5_000_000, "lang": "en"}


def opp(**kw):
    base = {"title": "Connect Youth Fund", "funder": "Fondation Alpha", "funder_type": "foundation",
            "funder_city": "Geneva", "funder_country": "Switzerland", "apply_url": "https://alpha.org/fund/apply",
            "info_url": "https://alpha.org/fund", "deadline": "2027-03-31", "deadline_text": "31 March 2027 17:00 CET",
            "amount_min_usd": 300000, "amount_max_usd": 1000000, "amount_text": "CHF 270,000 - 900,000",
            "topics": ["Youth in Technology"], "un_eligibility": "eligible", "eligibility": "UN agencies",
            "regions": "Africa", "description": "Skills.", "notes": None}
    base.update(kw)
    return base


def test_units():
    ok = lambda raw: funding.clean_call(raw, CRIT, TODAY)
    c, why = ok(opp())
    assert why is None and c["key"] == "url:alpha.org/fund/apply" and c["info_url"] == "https://alpha.org/fund"
    assert ok(opp(deadline="2026-12-24"))[1] == "expired"
    assert ok(opp(deadline=None))[1] is None                                         # rolling is kept
    assert ok(opp(amount_min_usd=10000, amount_max_usd=150000))[1] == "budget"       # below the minimum
    assert ok(opp(amount_min_usd=6e6, amount_max_usd=9e6))[1] == "budget"           # above the maximum
    assert ok(opp(amount_min_usd=50000, amount_max_usd=250000))[1] is None           # overlaps the range
    assert ok(opp(amount_min_usd=None, amount_max_usd=None))[1] is None              # not stated: kept
    assert ok(opp(amount_min_usd="USD 1'500'000", amount_max_usd="400,000"))[0]["amount_min_usd"] == 400000
    assert ok(opp(description="Small arms and weapons control"))[1] == "excluded"
    assert ok(opp(funder=""))[1] == "not_a_call"
    c = ok(opp(apply_url="javascript:alert(1)", info_url="", funder_type="Bank", un_eligibility="yes",
               deadline="31/03/2027"))[0]
    assert c["apply_url"] == "" and c["funder_type"] == "other" and c["un_eligibility"] == "unclear"
    assert c["deadline"] is None and c["key"] == "name:fondation alpha connect youth fund"
    assert ok(opp(apply_url="https://www.alpha.org/fund/apply/?utm_source=x"))[0]["key"] == "url:alpha.org/fund/apply"

    # the template: its sample entry is skipped; a ```json answer and a bare list are read
    tpl = json.loads((HERE.parent / "import" / "template.json").read_text())
    r = funding.parse_import(tpl, CRIT, TODAY)
    assert tpl["format"] == funding.FORMAT and r["calls"] == [] and r["count"] == 1 and "1 example" in r["notes"][0]
    r = funding.parse_import("Here:\n```json\n" + json.dumps({"opportunities": [opp(), opp()]}) + "\n```", CRIT, TODAY)
    assert len(r["calls"]) == 1                                                       # the same call twice
    assert len(funding.parse_import(json.dumps([opp()]), CRIT, TODAY)["calls"]) == 1
    for bad, code in (("hello", "not_json"), ('{"a": 1}', "no_calls")):
        try:
            funding.parse_import(bad, CRIT, TODAY)
            raise AssertionError(bad)
        except funding.ImportProblem as e:
            assert str(e) == code

    # the request, and the copy published in the repository
    p = funding.build_prompt({**CRIT, "keywords": ["e-learning"]})
    for s in ("Today is the day you run this", "- Digital Gender Divide", "from 200'000 USD to 5'000'000 USD",
              "Keywords to search for as well: e-learning.", "Leave out calls about: weapons.", funding.TEMPLATE_URL,
              "funding-scout-YYYY-MM-DD.json", "where the funder is based", "apply_url"):
        assert s in p, s
    for name, text in make_prompt.texts().items():
        assert (HERE.parent / "import" / name).read_text() == text, f"{name} is out of date: make_prompt.py"
    schema = json.loads((HERE.parent / "import" / "funding-scout.schema.json").read_text())
    assert set(schema["properties"]["opportunities"]["items"]["properties"]) == set(app.CALL_FIELDS)

    csv = funding.to_csv([{**opp(), "topics": ["A", "B"], "note": "=HYPERLINK(1)"}])
    assert csv.startswith("\ufefftitle,funder") and "A; B" in csv and "'=HYPERLINK(1)" in csv


SENT = []


class FakeSMTP:
    def __init__(self, host, port, timeout=None, context=None):
        self.host, self.port, self.logged = host, port, None

    def starttls(self, context=None):
        self.tls = True

    def login(self, user, pw):
        if pw != "s3cr et'pw":
            raise smtplib.SMTPAuthenticationError(535, b"no")
        self.logged = user

    def send_message(self, msg):
        SENT.append((self.host, self.port, self.logged, msg))

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def call(base, method, path, body=None, admin=False, user="111", raw=False):
    headers = {"X-Hub-Secret": "hs", "X-Hub-User": user, "X-Hub-Name": "Ann%20B", "X-Hub-Admin": "1" if admin else "0"}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(base + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req) as r:
            content = r.read()
            return r.status, (content if raw else json.loads(content)), r.headers
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}"), e.headers


def test_web():
    smtplib.SMTP = FakeSMTP
    app.today = lambda: TODAY
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / ".env").write_text("HUB_SECRET=hs\n")
        store = app.Store(folder)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), app.make_handler(folder, store))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        try:
            try:
                urllib.request.urlopen(base + "/api/state")
                raise AssertionError("no secret accepted")
            except urllib.error.HTTPError as e:
                assert e.code == 403
            assert urllib.request.urlopen(base + "/health").status == 200
            st = call(base, "GET", "/api/state")[1]
            assert st["criteria"]["topics"] == list(funding.DEFAULT_TOPICS) and st["criteria"]["min_usd"] == 200000
            assert st["criteria"]["max_usd"] == 5e6 and "smtp_host" not in st["settings"] and not st["mail_ready"]
            assert "Digital inclusion" in call(base, "GET", "/api/prompt")[1]["prompt"]

            # two files; the same call in both is merged and its deadline change noted
            f1 = {"format": funding.FORMAT, "generated_by": "Claude", "summary": "Two calls.", "opportunities": [
                opp(), opp(title="Women in ICT", funder="EU Digital", apply_url="https://eu.example2.eu/wict",
                           amount_min_usd=None, amount_max_usd=2e6, deadline=None, topics=["Digital Gender Divide"]),
                opp(title="Too small", apply_url="https://tiny.org/x", amount_min_usd=5000, amount_max_usd=20000),
                opp(title="Past", apply_url="https://old.org/x", deadline="2026-01-01")]}
            code, r, _ = call(base, "POST", "/api/import", {"text": json.dumps(f1), "filename": "a.json"})
            assert code == 201 and (r["count"], r["kept"], r["new"], r["updated"]) == (4, 2, 2, 0), r
            assert "2 left out: 1 expired, 1 budget" in r["notes"][0], r["notes"]
            f2 = {"opportunities": [opp(deadline="2027-04-15"), opp(title="Accessible Tech", funder="Gov Beta",
                                                                    apply_url="https://beta.gov/at")]}
            r = call(base, "POST", "/api/import", {"text": json.dumps(f2), "filename": "b.json"})[1]
            assert (r["new"], r["updated"]) == (1, 1) and any("deadline 2027-03-31 → 2027-04-15" in n for n in r["notes"])
            calls = call(base, "GET", "/api/calls")[1]["calls"]
            assert [c["title"] for c in calls] == ["Accessible Tech", "Connect Youth Fund", "Women in ICT"]  # by deadline
            alpha = calls[1]
            assert alpha["prev_deadline"] == "2027-03-31" and alpha["changed_import_id"] == r["id"]
            assert alpha["funder_city"] == "Geneva" and alpha["apply_url"] == "https://alpha.org/fund/apply"
            assert call(base, "POST", "/api/import", {"text": "nope"})[1]["error"] == "not_json"

            # favourites are per person, with a note
            assert call(base, "POST", f"/api/calls/{alpha['id']}/favorite", {"on": True})[0] == 200
            assert call(base, "POST", f"/api/calls/{alpha['id']}/favorite", {"on": True, "note": "ask HQ"})[0] == 200
            wict = [c for c in calls if c["title"] == "Women in ICT"][0]
            call(base, "POST", f"/api/calls/{wict['id']}/favorite", {"on": True})
            mine = [c for c in call(base, "GET", "/api/calls")[1]["calls"] if c["favorite"]]
            assert len(mine) == 2 and mine[0]["fav_note"] == "ask HQ"
            assert not [c for c in call(base, "GET", "/api/calls", user="222")[1]["calls"] if c["favorite"]]
            code, csv, h = call(base, "GET", "/api/favorites.csv", raw=True)
            assert code == 200 and "attachment" in h["Content-Disposition"] and b"ask HQ" in csv and b"Women in ICT" in csv
            j = json.loads(call(base, "GET", "/api/favorites.json", raw=True)[1])
            assert j["format"] == funding.FORMAT and len(j["opportunities"]) == 2
            assert len(funding.parse_import(j, CRIT, TODAY)["calls"]) == 2        # an export can be imported again
            assert "ask HQ" in call(base, "GET", "/api/favorites.txt")[1]["text"]

            # e-mail: not set up, then set up by the Admin
            assert call(base, "POST", "/api/favorites/mail", {"to": "a@b.org"})[1]["error"] == "no_smtp"
            s = {"smtp_host": "smtp.example.org", "smtp_port": 587, "smtp_security": "starttls",
                 "smtp_user": "fs@example.org", "smtp_from": "fs@example.org", "smtp_password": "s3cr et'pw"}
            assert call(base, "PUT", "/api/settings", s)[0] == 403
            assert call(base, "PUT", "/api/settings", s, admin=True)[0] == 200
            env = (folder / ".env").read_text()
            assert "SMTP_PASSWORD=b64:" in env and "s3cr" not in env and "HUB_SECRET=hs" in env
            st = call(base, "GET", "/api/state", admin=True)[1]
            assert st["mail_ready"] and st["settings"]["smtp_password"] == "…pw" and "s3cr" not in json.dumps(st)
            assert "smtp_password" not in call(base, "GET", "/api/state")[1]["settings"]
            assert call(base, "POST", "/api/favorites/mail", {"to": "x"})[1]["error"] == "bad_email"
            assert call(base, "POST", "/api/favorites/mail", {"to": "a@b.org\r\nBcc: z@z.org"})[1]["error"] == "bad_email"
            code, r, _ = call(base, "POST", "/api/favorites/mail", {"to": "boss@un.example.org, me@un.example.org"})
            assert code == 200 and r["sent"] == 2, r
            host, port, user, msg = SENT[-1]
            assert (host, port, user) == ("smtp.example.org", 587, "fs@example.org")
            assert msg["To"] == "boss@un.example.org, me@un.example.org" and "2 favourite calls" in msg["Subject"]
            parts = list(msg.iter_attachments())
            assert parts and parts[0].get_filename().endswith(".csv") and b"Connect Youth Fund" in parts[0].get_content().encode()
            assert "ask HQ" in msg.get_body(("html",)).get_content()
            assert call(base, "GET", "/api/state")[1]["me"]["email"] == "boss@un.example.org, me@un.example.org"
            assert call(base, "POST", "/api/mail-test", {"to": "a@b.org"})[0] == 403
            assert call(base, "POST", "/api/mail-test", {"to": "a@b.org"}, admin=True)[0] == 200
            call(base, "PUT", "/api/settings", {"smtp_password": "wrong"}, admin=True)
            assert call(base, "POST", "/api/favorites/mail", {"to": "a@b.org"})[1]["error"] == "smtp_auth"

            # the Admin's criteria: budget, topics, keywords
            assert call(base, "PUT", "/api/settings", {"min_usd": 300000}, )[0] == 403
            assert call(base, "PUT", "/api/settings", {"min_usd": 6e6}, admin=True)[1]["error"] == "bad_budget"
            assert call(base, "PUT", "/api/settings", {"topics": ""}, admin=True)[1]["error"] == "topics_required"
            assert call(base, "PUT", "/api/settings", {"min_usd": 500000, "max_usd": 3000000, "topics":
                        "Digital inclusion\nAI for Good\n\nai for good", "keywords": "e-learning"}, admin=True)[0] == 200
            cr = call(base, "GET", "/api/state")[1]["criteria"]
            assert cr["topics"] == ["Digital inclusion", "AI for Good"] and cr["min_usd"] == 500000
            p = call(base, "GET", "/api/prompt")[1]["prompt"]
            assert "- AI for Good" in p and "from 500'000 USD to 3'000'000 USD" in p and "e-learning" in p
            r = call(base, "POST", "/api/import", {"text": json.dumps({"opportunities": [
                opp(title="Mid", apply_url="https://mid.org/a", amount_min_usd=250000, amount_max_usd=400000)]})})[1]
            assert r["kept"] == 0 and "1 budget" in r["notes"][0]

            # hide, and undo an import
            assert call(base, "POST", f"/api/calls/{wict['id']}/hide", {"hidden": True})[0] == 200
            assert [c["hidden"] for c in call(base, "GET", "/api/calls")[1]["calls"] if c["id"] == wict["id"]] == [1]
            imports = call(base, "GET", "/api/state")[1]["imports"]
            b_id = [i for i in imports if i["filename"] == "b.json"][0]["id"]
            assert call(base, "DELETE", f"/api/imports/{b_id}")[0] == 403
            assert call(base, "DELETE", f"/api/imports/{b_id}", admin=True)[1]["removed"] == 1   # Accessible Tech
            assert len(call(base, "GET", "/api/calls")[1]["calls"]) == 2
            page = call(base, "GET", "/", raw=True)[1]
            assert b"Funding Scout" in page and b'href="/hub"' in page
        finally:
            srv.shutdown()


def trend(**kw):
    o = {k: v for k, v in opp().items() if k != "topics"}
    return {"name": "AI skills for public servants", "origin": "bdt", "areas": ["Digital inclusion"], "momentum":
            "rising", "score": 4, "why": "More money.", "evidence": [{"title": "Plan", "publisher": "Donor", "url":
            "https://donor.org/plan", "date": "2026-11-01"}], "keywords": ["AI literacy"], "funders": ["Donor"],
            "opportunities": [{**o, "kind": "open_call", "fit": "Good."}]} | kw


def test_trends():
    assert app.lines_of("\n".join(trends.DEFAULT_AREAS)) == list(trends.DEFAULT_AREAS)   # none is cut
    tpl = json.loads((HERE.parent / "import" / "trends-template.json").read_text())
    assert trends.is_trends(tpl) and trends.parse_import(tpl, CRIT, TODAY)["trends"] == []   # the sample is skipped
    schema = json.loads((HERE.parent / "import" / "funding-trends.schema.json").read_text())
    t_schema = schema["properties"]["trends"]["items"]["properties"]
    assert set(tpl["trends"][0]) == set(t_schema)
    assert set(tpl["trends"][0]["opportunities"][0]) == set(t_schema["opportunities"]["items"]["properties"])
    assert set(app.CALL_FIELDS) - {"topics"} <= set(tpl["trends"][0]["opportunities"][0])

    bad = trend(name="Odd", origin="x", momentum="?", score="9", evidence=[{"url": "javascript:x"}, "no"], opportunities=[
        opp(kind="open_call", deadline="2026-01-01"), opp(kind="?"), opp(kind="fund"), None, opp(title="")])
    p = trends.parse_import({"trends": [bad, trend(), trend(name="AI Skills for public servants!"), 3]}, CRIT, TODAY)
    odd = p["trends"][0]
    assert [t["name"] for t in p["trends"]] == ["Odd", "AI skills for public servants"] and p["count"] == 4
    assert (odd["origin"], odd["momentum"], odd["score"], odd["evidence"]) == ("new", "steady", 5, [])
    assert [o["kind"] for o in odd["opportunities"]] == ["signal"] and "1 without a source" in p["notes"]
    assert clean_score(float("nan")) is None and clean_score("inf") is None

    app.today = lambda: TODAY
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / ".env").write_text("HUB_SECRET=hs\n")
        srv = ThreadingHTTPServer(("127.0.0.1", 0), app.make_handler(folder, app.Store(folder)))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        send = lambda **kw: call(base, "POST", "/api/import", {"text": json.dumps({"format": trends.FORMAT, **kw})})
        try:
            r = send(summary="Up.", trends=[trend(score=3), trend(name="E-waste jobs", origin="new", opportunities=[
                {"kind": "signal", "title": "Pledge", "funder": "Bank"}])])
            assert r[0] == 201 and (r[1]["kind"], r[1]["kept"], r[1]["new"], r[1]["opportunities"]) == ("trends", 2, 2, 2)
            assert send()[1]["error"] == "no_trends"
            second = send(trends=[trend(score=5)])[1]
            assert second["new"] == 0
            got = call(base, "GET", "/api/trends")[1]
            ai, waste = got["trends"]
            assert [h["score"] for h in ai["history"]] == [3, 5] and ai["import_id"] == second["id"] != waste["import_id"]
            assert len(got["reports"]) == 2 and call(base, "GET", "/api/state")[1]["imports"] == []   # apart from calls

            # an opportunity goes into the calls, once; a signal cannot
            key = ai["opportunities"][0]["key"]
            assert call(base, "POST", f"/api/trends/{ai['id']}/call", {"key": key})[1]["added"] is True
            assert call(base, "POST", f"/api/trends/{ai['id']}/call", {"key": key})[1]["added"] is False
            assert call(base, "POST", f"/api/trends/{waste['id']}/call",
                        {"key": waste["opportunities"][0]["key"]})[0] == 404
            c = call(base, "GET", "/api/calls")[1]["calls"]
            assert len(c) == 1 and c[0]["topics"] == ["AI skills for public servants"]

            # following and hiding change the next requests; Admin only
            for what in ("follow", "hide"):
                assert call(base, "POST", f"/api/trends/{ai['id']}/{what}", {})[0] == 403
            call(base, "POST", f"/api/trends/{ai['id']}/follow", {"on": True}, admin=True)
            call(base, "POST", f"/api/trends/{waste['id']}/hide", {"hidden": True}, admin=True)
            p = call(base, "GET", "/api/prompt")[1]
            assert "- AI skills for public servants" in p["prompt"] and "leave them out: E-waste jobs." in p["trends"]
            assert "- Cybersecurity and trust" in p["trends"] and "itu.int/en/ITU-D/Pages/default.aspx" in p["trends"]
            assert "Only BDT, not the whole of ITU" in p["trends"]
            ai, waste = call(base, "GET", "/api/trends")[1]["trends"]
            assert ai["followed"] and waste["hidden"] and ai["opportunities"][0]["in_calls"]
            call(base, "POST", f"/api/trends/{ai['id']}/follow", {"on": False}, admin=True)
            assert call(base, "GET", "/api/state")[1]["criteria"]["topics"] == list(funding.DEFAULT_TOPICS)
            call(base, "PUT", "/api/settings", {"trend_areas": "Space\nOcean"}, admin=True)
            assert "Areas to watch:\n- Space\n- Ocean\n\n" in call(base, "GET", "/api/prompt")[1]["trends"]
            call(base, "PUT", "/api/settings", {"trend_areas": ""}, admin=True)
            assert "- Cybersecurity and trust" in call(base, "GET", "/api/prompt")[1]["trends"]

            # undoing a report brings the previous one back
            assert call(base, "DELETE", f"/api/reports/{second['id']}")[0] == 403
            assert call(base, "DELETE", f"/api/reports/{second['id']}", admin=True)[0] == 200
            assert [h["score"] for h in call(base, "GET", "/api/trends")[1]["trends"][0]["history"]] == [3]
        finally:
            srv.shutdown()


def clean_score(v):
    return trends.clean_trend(trend(score=v), [], TODAY)["score"]


if __name__ == "__main__":
    test_units()
    test_trends()
    test_web()
    print("ALL OK")
