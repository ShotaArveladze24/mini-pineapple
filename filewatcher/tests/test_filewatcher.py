"""The File Watcher against the real apps and a real git repository:  python3 filewatcher/tests/test_filewatcher.py"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "filewatcher"))
import watch  # noqa: E402

LONG = "A summary that is long enough to recognise the same result when it was imported by hand before."


def port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def funding(summary, title="Call"):
    c = json.loads((ROOT / "fundscout/import/template.json").read_text())
    c["summary"] = summary
    c["opportunities"] = [{**c["opportunities"][0], "title": title, "funder": "Fund A", "topics": ["Digital inclusion"],
                           "apply_url": "https://fund-a.org/call", "info_url": None, "deadline": "2099-01-01",
                           "amount_min_usd": 200000, "amount_max_usd": 900000, "un_eligibility": "eligible"}]
    return c


def offers(product, price):
    return {"format": "offer-scout/1", "product": product, "summary": f"{price} {LONG}", "offers": [
        {"source": "stores", "title": "Bosch X", "brand": "Bosch", "model": "X1", "price_chf": price, "shop": "Fust", "url": "",
         "channel": "store", "store_address": "Rue 1, Genève", "availability": "yes", "delivery": "", "notes": None}]}


def main():
    watch.WAIT = 0
    procs = []
    with tempfile.TemporaryDirectory() as t:
        base = Path(t)
        ports = {}
        for code, folder in (("offerscout", "offer-scout"), ("fundscout", "funding-scout"), ("podcasts", "podcast-player")):
            (base / folder).mkdir()
            (base / folder / ".env").write_text("HUB_SECRET=s3cret\n")
            ports[folder] = port()
            procs.append(subprocess.Popen([sys.executable, str(ROOT / code / "app.py"), str(base / folder), str(ports[folder])],
                                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                          env={**os.environ, "PODCASTS_SEED": "", "HOME": t}))
        watch.APPS = {k: (f, ports[f]) for k, (f, _) in watch.APPS.items()}
        try:
            for p in ports.values():
                for _ in range(100):
                    try:
                        urllib.request.urlopen(f"http://127.0.0.1:{p}/health").read()
                        break
                    except OSError:
                        time.sleep(0.1)
            fund, scout = (watch.App(base, f, ports[f]) for f in ("funding-scout", "offer-scout"))
            wid = scout.call("GET", "/api/state")["watches"][0]["id"]  # the washing machine it starts with
            assert fund.call("GET", "/api/state")["watcher"] is None

            # the repository, as the scheduled tasks fill it
            origin, work = base / "origin.git", base / "work"
            git = lambda *a, **kw: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True,
                                                  capture_output=True, **kw)
            git("init", "-q", "--bare", "-b", "main", str(origin))
            watch.REPO = str(origin)
            w = watch.Watcher(base / "file-watcher")
            w.run()  # still empty
            assert w.state["problem"] == "" and w.state["files"] == {}, w.state
            git("clone", "-q", str(origin), str(work))
            git("-C", str(work), "checkout", "-q", "-B", "main")

            def push(name, data, at):
                (work / name).parent.mkdir(exist_ok=True)
                (work / name).write_text(data if isinstance(data, str) else json.dumps(data, ensure_ascii=False))
                git("-C", str(work), "add", "-A")
                git("-C", str(work), "commit", "-qm", name, env={**os.environ, "GIT_COMMITTER_DATE": f"2026-12-{at}T07:00:00Z"})
                git("-C", str(work), "push", "-q", "origin", "main")

            trends = json.loads((ROOT / "fundscout/import/trends-template.json").read_text())
            trends["summary"] = LONG
            trends["trends"] = [{**trends["trends"][0], "name": "AI skills", "evidence": [
                {"title": "News", "publisher": "P", "url": "https://p.org/n", "date": "2026-12-01"}]}]
            push("a-newer.json", offers("Lavatrice a carica dall'alto", 600), 31)
            push("json/z-older.json", offers("lavatrice a carica dall’alto", 700), 30)
            push("funding-scout-20261231.json", "```json\n" + json.dumps(funding(LONG)) + "\n```", 31)
            push("funding-trends-2026-12-31.json", trends, 31)
            push("broken.json", "{oops", 31)
            push("other.json", {"format": "recipes/1"}, 31)
            push("fridge.json", offers("Frigorifero", 500), 31)
            (work / "link.json").symlink_to("/etc/hostname")
            push("README.md", "x", 31)
            (w.inbox / "by-hand.json").write_text(json.dumps(funding("Another summary. " + LONG, "Second call")))
            w.run()
            got = {f["name"]: (f["status"], f["app"]) for f in w.state["files"].values()}
            assert got == {
                "a-newer.json": ("imported", "offer-scout"), "z-older.json": ("imported", "offer-scout"),
                "funding-scout-20261231.json": ("imported", "funding-scout"), "by-hand.json": ("imported", "funding-scout"),
                "funding-trends-2026-12-31.json": ("imported", "funding-scout"), "broken.json": ("failed", ""),
                "other.json": ("failed", ""), "fridge.json": ("waiting", "offer-scout")}, w.state
            d = scout.call("GET", f"/api/watches/{wid}")
            assert [(o["price"], o["prev_price"]) for o in d["offers"]] == [(600, 700)] and len(d["runs"]) == 2  # oldest first
            st = fund.call("GET", "/api/state")
            assert {(i["user_name"], i["filename"]) for i in st["imports"]} == {
                ("File Watcher", "by-hand.json"), ("File Watcher", "funding-scout-20261231.json")}
            assert len(st["watcher"]["files"]) == 3 and st["watcher"]["checked_at"] and not st["watcher"]["problem"]
            assert not list(w.inbox.glob("*.json")) and (w.inbox / "done" / "by-hand.json").is_file()

            # again: nothing twice; one imported by hand in the app is recognised; the waiting one goes in once it can
            fund.call("POST", "/api/import", {"text": json.dumps(funding("Third. " + LONG)), "filename": "x.json"})
            push("third.json", funding("Third. " + LONG), 31)
            req = urllib.request.Request(scout.url + "/api/watches", method="POST", headers={
                "X-Hub-Secret": "s3cret", "X-Hub-User": "1", "X-Hub-Admin": "1", "Content-Type": "application/json"},
                data=json.dumps({"product": "Frigorifero", "max_price": 1000, "agents": ["stores"]}).encode())
            urllib.request.urlopen(req).read()
            w = watch.Watcher(base / "file-watcher")
            w.run()
            got = {f["name"]: f["status"] for f in w.state["files"].values()}
            assert got["third.json"] == "known" and got["fridge.json"] == "imported", got
            assert len(fund.call("GET", "/api/state")["imports"]) == 3
            assert len(fund.call("GET", "/api/trends")["reports"]) == 1
            assert len(scout.call("GET", f"/api/watches/{wid}")["runs"]) == 2

            # an app that is off, GitHub that is off: kept for the next day, and said
            procs[1].terminate()
            procs[1].wait()
            push("fourth.json", funding("Fourth. " + LONG), 31)
            w.run()
            assert [f["status"] for f in w.state["files"].values() if f["name"] == "fourth.json"] == ["waiting"]
            origin.rename(base / "gone.git")
            w.run()
            assert w.state["problem"]
            pod = {"format": "podcast-episodes/1", "sources": [{"page": "https://site.org/p", "title": "P", "episodes": [
                {"title": "E", "audio_url": "https://site.org/e.mp3"}]}]}
            assert watch.format_of(pod) == "podcast-episodes"
            (w.inbox / "pod.json").write_text(json.dumps(pod))
            w.run()
            assert [(f["status"], f["detail"]) for f in w.state["files"].values() if f["name"] == "pod.json"] == [("imported", "1")]
        finally:
            for p in procs:
                p.terminate()
    print("ALL OK")


if __name__ == "__main__":
    main()
