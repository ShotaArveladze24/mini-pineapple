#!/usr/bin/env python3
"""File Watcher: every day at 07:45 it finds the JSON files made by Claude's scheduled tasks and imports each into its app.

    python3 watch.py ~/Webapp_PNC/file-watcher        look now (what the timer does)

Files come from two places: a private GitHub repository, where the scheduled tasks save them (read with a key that can
only read), and the folder inbox/, for files put there by hand. The "format" written in a file says which app it is for.
A file is imported once: its fingerprint is kept in state.json, which the apps read to show what happened. When an app
does not answer, the file is tried again the next day. Python standard library only. Docs: docs/FILEWATCHER.md
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

REPO = os.environ.get("FILEWATCHER_REPO", "git@github.com:ShotaArveladze24/pineapple-inbox.git")
MAX_BYTES = 900_000  # what every app accepts
WAIT = 60  # seconds between two tries when GitHub or an app does not answer
# file format (the part before "/") → app: its folder next to ours (with the hub's secret in .env), and its port
APPS = {
    "offer-scout": ("offer-scout", 8020),
    "funding-scout": ("funding-scout", 8021),
    "funding-trends": ("funding-scout", 8021),
    "podcast-episodes": ("podcast-player", 8022),
}
BY_CONTENT = {"offers": "offer-scout", "opportunities": "funding-scout", "trends": "funding-trends",
              "sources": "podcast-episodes"}  # for a file without a format


class Bad(Exception):
    """This file cannot be imported: not tried again."""


class Later(Exception):
    """Not now: tried again at the next run."""


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def plain(text) -> str:
    text = unicodedata.normalize("NFKD", str(text or ""))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", "".join(c for c in text if not unicodedata.combining(c)).lower()).split())


def read_json(text: str):
    for chunk in (text, text[text.find("{"):text.rfind("}") + 1]):  # also inside a ```json block
        try:
            data = json.loads(chunk)
        except ValueError:
            continue
        if isinstance(data, dict):
            return data
    raise Bad("not a JSON file")


def format_of(data: dict) -> str:
    kind = str(data.get("format") or "").split("/")[0]
    if not kind:
        kind = next((v for k, v in BY_CONTENT.items() if isinstance(data.get(k), list)), "")
    if kind not in APPS:
        raise Bad(f"no app for the format {str(data.get('format'))[:40]!r}")
    return kind


class App:
    """One of the web apps, called as the hub does."""

    def __init__(self, base: Path, folder: str, port: int):
        self.url, self.name, self.secret = f"http://127.0.0.1:{port}", folder, ""
        env = base / folder / ".env"
        if env.is_file():
            for line in env.read_text(encoding="utf-8").splitlines():
                if line.startswith("HUB_SECRET="):
                    self.secret = line.split("=", 1)[1].strip().strip("'\"")
        if not self.secret:
            raise Later(f"{folder} is not installed")

    def call(self, method: str, path: str, body: dict | None = None) -> dict:
        req = urllib.request.Request(self.url + path, method=method, data=None if body is None else json.dumps(body, ensure_ascii=False).encode(),
                                     headers={"Content-Type": "application/json", "X-Hub-Secret": self.secret,
                                              "X-Hub-User": "0", "X-Hub-Name": quote("File Watcher"), "X-Hub-Admin": "0"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            try:
                code = str(json.loads(e.read())["error"])
            except (ValueError, KeyError, TypeError):
                code = f"HTTP {e.code}"
            if e.code in (400, 404, 413, 422):
                raise Bad(code) from None
            raise Later(f"{self.name}: {code}") from None
        except (OSError, ValueError) as e:
            raise Later(f"{self.name} does not answer ({type(e).__name__})") from None


def same(summary: str, rows: list[dict]) -> bool:
    """Was this result imported by hand already? The summary, several sentences of its own, tells."""
    summary = summary.strip()
    return len(summary) > 40 and any(len(r.get("summary") or "") > 40 and summary.startswith(r["summary"]) for r in rows)


def to_funding(app: App, data: dict, text: str, name: str) -> tuple[str, str]:
    trends = format_of(data) == "funding-trends"
    rows = app.call("GET", "/api/trends")["reports"] if trends else app.call("GET", "/api/state")["imports"]
    if same(str(data.get("summary") or ""), rows):
        return "known", ""
    r = app.call("POST", "/api/import", {"text": text, "filename": name})
    return "imported", f"{r['kept']} / {r['count']}"


def to_offers(app: App, data: dict, text: str, name: str) -> tuple[str, str]:
    watches = app.call("GET", "/api/state")["watches"]
    product = plain(data.get("product"))
    if not product:
        raise Bad("the file does not say which product it is for")
    found = [w for w in watches if plain(w["product"]) == product] or \
            [w for w in watches if plain(w["product"]).startswith(product) or product.startswith(plain(w["product"]))]
    if len(found) != 1:  # it may be added, or renamed, later
        raise Later(f"no product named {str(data['product'])[:60]!r} in Offer Scout" if not found
                    else f"more than one product fits {str(data['product'])[:60]!r}")
    path = f"/api/watches/{found[0]['id']}"
    if same(str(data.get("summary") or ""), app.call("GET", path)["runs"]):
        return "known", ""
    r = app.call("POST", path + "/import", {"text": text})
    for _ in range(300):  # it opens every link: the next file waits for its turn
        if not app.call("GET", "/api/state")["running"]:
            break
        time.sleep(1)
    return "imported", f"{r['offers']} / {r['count']}"


def to_podcasts(app: App, data: dict, text: str, name: str) -> tuple[str, str]:
    r = app.call("POST", "/api/import", {"text": text})
    return "imported", str(r["episodes"])


IMPORT = {"offer-scout": to_offers, "funding-scout": to_funding, "funding-trends": to_funding,
          "podcast-episodes": to_podcasts}


class Watcher:
    def __init__(self, folder: Path):
        self.folder, self.inbox, self.repo = folder, folder / "inbox", folder / "repo"
        self.inbox.mkdir(parents=True, exist_ok=True)
        self.state_file = folder / "state.json"
        try:
            self.state = json.loads(self.state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.state = {"files": {}}

    def git(self, *args: str) -> str:
        key = self.folder / "key"
        ssh = f'ssh -i "{key}" -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=20 ' \
              f'-o StrictHostKeyChecking=accept-new -o UserKnownHostsFile="{self.folder / "known_hosts"}"'
        r = subprocess.run(["git", *args], capture_output=True, text=True, timeout=180,
                           env={**os.environ, "GIT_SSH_COMMAND": ssh, "GIT_TERMINAL_PROMPT": "0"})
        if r.returncode:
            raise OSError((r.stderr.strip().splitlines() or ["git failed"])[-1][:200])
        return r.stdout

    def fetch(self) -> str:
        """Bring the repository here. Returns "" or what went wrong."""
        problem = ""
        for n in range(3):
            if n:
                time.sleep(WAIT)
            try:
                if not (self.repo / ".git").is_dir():
                    self.git("clone", "-q", REPO, str(self.repo))
                elif self.git("-C", str(self.repo), "ls-remote", "--heads", "origin").strip():  # else: still empty
                    self.git("-C", str(self.repo), "fetch", "-q", "origin")
                    self.git("-C", str(self.repo), "remote", "set-head", "origin", "-a")
                    self.git("-C", str(self.repo), "reset", "-q", "--hard", "origin/HEAD")
                return ""
            except (OSError, subprocess.TimeoutExpired) as e:
                problem = str(e)
                if re.search(r"denied|not found|correct access", problem, re.I):
                    break  # the key or the repository is missing: waiting does not help
        return problem

    def candidates(self) -> list[Path]:
        """The JSON files, oldest first, so that the newest result is the last one an app gets."""
        found = [(p.stat().st_mtime, p) for p in self.inbox.glob("*") if p.is_file() and not p.is_symlink()
                 and p.suffix.lower() == ".json"]
        if (self.repo / ".git").is_dir():
            for p in self.repo.rglob("*.json"):
                if p.is_file() and not p.is_symlink() and ".git" not in p.relative_to(self.repo).parts:
                    at = self.git("-C", str(self.repo), "log", "-1", "--format=%ct", "--", str(p.relative_to(self.repo)))
                    found.append((float(at.strip() or 0), p))
        return [p for _, p in sorted(found, key=lambda f: (f[0], f[1].name))]

    def one(self, p: Path) -> dict:
        out = {"name": p.name, "app": "", "status": "failed", "detail": "", "at": now()}
        try:
            if p.stat().st_size > MAX_BYTES:
                raise Bad("the file is too big")
            text = p.read_bytes().decode("utf-8-sig", "replace")
            data = read_json(text)
            kind = format_of(data)
            out["app"] = APPS[kind][0]
            for n in range(3):
                try:
                    app = App(self.folder.parent, *APPS[kind])
                    out["status"], out["detail"] = IMPORT[kind](app, data, text, p.name)
                    break
                except Later as e:
                    out["status"], out["detail"] = "waiting", str(e)
                    if n == 2 or not re.search("does not answer|busy|HTTP 5", str(e)):
                        break
                    time.sleep(WAIT)
        except Bad as e:
            out["detail"] = str(e)
        except Exception as e:  # noqa: BLE001 - one strange file must not stop the others
            out["detail"] = f"{type(e).__name__}: {e}"[:200]
        return out

    def save(self) -> None:
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.state_file)

    def run(self) -> None:
        problem = self.fetch()
        self.state["problem"] = problem
        print(f"{now()} repository: {problem or 'ok'}")
        for p in self.candidates():
            mark = hashlib.sha256(p.read_bytes()).hexdigest()
            old = self.state["files"].get(mark)
            if not old or old["status"] == "waiting":
                old = self.state["files"][mark] = self.one(p)
                self.save()
                print(f"  {old['name']}: {old['status']} {old['app']} {old['detail']}".rstrip())
            if p.parent == self.inbox and old["status"] != "waiting":  # the folder shows only what is still to do
                to = self.inbox / ("failed" if old["status"] == "failed" else "done")
                to.mkdir(exist_ok=True)
                p.replace(to / p.name)
        self.state["checked_at"] = now()
        self.save()


def main() -> None:
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else "~/Webapp_PNC/file-watcher").expanduser().resolve()
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / ".lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            sys.exit("The File Watcher is running already.")
        Watcher(folder).run()


if __name__ == "__main__":
    main()
