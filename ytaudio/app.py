"""YT Audio: turns YouTube videos into small audio files on the Pi and plays them in the browser, behind Pineapple Hub.

    python3 app.py <app folder> <port> [--dev]

Paste a YouTube link: the Pi fetches only the audio with yt-dlp (github.com/yt-dlp/yt-dlp, Unlicense), converts it
with ffmpeg to AAC (.m4a, plays on iPhone and Android) at a low bitrate, and keeps it in <app folder>/library.
The phone then gets only that small file (about 22-58 MB an hour) instead of the video.
When the Admin switches the cleanup on, audio added more than 7 days ago is deleted every hour, except
files marked 📌 Keep.

<app folder> (~/Webapp_PNC/yt-audio on the Pi) holds:
  .env          HUB_SECRET, written by the hub when it registers the app
  venv/         yt-dlp (installed by deploy/ytaudio/install.sh, updated weekly by the yt-audio-update timer)
  library/      <track>.m4a and <track>.jpg
  ytaudio.db    tracks (📌 keep flag), jobs and their history, listening positions, settings
  work/, cache/ temporary files and yt-dlp's cache

Listens on 127.0.0.1 only and answers only requests that carry the hub's secret; without a secret it refuses
everything, unless started with --dev (local testing). Standard library only, apart from the yt-dlp and ffmpeg
programs it runs.
"""

from __future__ import annotations

import hmac
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

HERE = Path(__file__).resolve().parent
PAGE_FILE = HERE / "static" / "index.html"

# Audio qualities: AAC in .m4a, which every phone browser plays (Opus is smaller but not everywhere on iPhone)
QUALITIES = {
    "voice": ["-ac", "1", "-b:a", "48k"],    # ~22 MB an hour: talks, podcasts, lessons
    "standard": ["-b:a", "96k"],             # ~43 MB an hour
    "high": ["-b:a", "128k"],                # ~58 MB an hour
}
DEFAULT_QUALITY = "standard"
YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be",
                 "www.youtube-nocookie.com", "youtube-nocookie.com"}
VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
TRACK_ID = re.compile(r"[0-9a-f]{12}")
MAX_JOBS = 20            # waiting or running at the same time
MAX_BODY = 16 * 1024
RUNNING = ("fetching", "downloading", "converting")
PURGE_DAYS = 7           # automatic cleanup (when switched on): audio added more than this many days ago
HISTORY_DAYS = 180       # "Latest conversions" keeps this long
HISTORY_SHOWN = 50


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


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


def video_id(text: str) -> str:
    """The 11-character video id of a YouTube link (watch, youtu.be, shorts, live, embed, music), or of a bare id.
    Raises ValueError("not_youtube" / "playlist") otherwise."""
    text = (text or "").strip()
    if VIDEO_ID.fullmatch(text):
        return text
    if not re.match(r"https?://", text, re.IGNORECASE):
        text = "https://" + text
    url = urlparse(text)
    host = (url.hostname or "").lower()
    if host not in YOUTUBE_HOSTS:
        raise ValueError("not_youtube")
    query = parse_qs(url.query)
    parts = [p for p in url.path.split("/") if p]
    candidate = ""
    if host == "youtu.be":
        candidate = parts[0] if parts else ""
    elif query.get("v"):
        candidate = query["v"][0]
    elif len(parts) >= 2 and parts[0] in ("shorts", "live", "embed", "v", "e"):
        candidate = parts[1]
    if VIDEO_ID.fullmatch(candidate):
        return candidate
    raise ValueError("playlist" if query.get("list") else "not_youtube")


def error_code(stderr: str) -> str:
    """A short reason the page can explain, from yt-dlp's error text."""
    s = stderr.lower()
    if "confirm your age" in s or "age-restricted" in s or "age restricted" in s or "inappropriate for some" in s:
        return "age"
    if "not a bot" in s or "sign in to confirm" in s or "http error 429" in s:
        return "blocked"
    if "private video" in s or "members-only" in s or "join this channel" in s:
        return "private"
    if "premieres in" in s or "live event will begin" in s or "is not live" in s:
        return "live"
    if "video unavailable" in s or "has been removed" in s or "not available" in s:
        return "unavailable"
    if "unable to download" in s or "timed out" in s or "connection" in s or "network" in s:
        return "network"
    return "failed"


class Library:
    """The SQLite database (tracks, jobs, listening positions) and the files in library/."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.dir = folder / "library"
        self.work = folder / "work"
        self.db = folder / "ytaudio.db"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.work.mkdir(parents=True, exist_ok=True)
        with self.conn() as c:
            c.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS tracks (id TEXT PRIMARY KEY, video_id TEXT NOT NULL, quality TEXT NOT NULL,
                title TEXT NOT NULL, channel TEXT, duration REAL, size INTEGER, added_at TEXT, added_by TEXT,
                added_name TEXT, thumb INTEGER DEFAULT 0, UNIQUE (video_id, quality));
            CREATE TABLE IF NOT EXISTS jobs (id INTEGER PRIMARY KEY AUTOINCREMENT, video_id TEXT NOT NULL,
                quality TEXT NOT NULL, state TEXT NOT NULL, progress REAL DEFAULT 0, title TEXT, error TEXT,
                detail TEXT, track_id TEXT, created_at TEXT, updated_at TEXT, user TEXT, name TEXT);
            CREATE TABLE IF NOT EXISTS positions (user TEXT NOT NULL, track_id TEXT NOT NULL, pos REAL NOT NULL,
                updated_at TEXT, PRIMARY KEY (user, track_id));
            CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);
            """)
            # Columns added after the first version
            for table, column, kind in (("tracks", "keep", "INTEGER DEFAULT 0"), ("jobs", "finished_at", "TEXT"),
                                        ("jobs", "size", "INTEGER"), ("jobs", "removed", "TEXT")):
                if column not in {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
            # Jobs that were running when the app stopped start again
            c.execute(f"UPDATE jobs SET state='queued', progress=0 WHERE state IN {RUNNING}")

    def conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.db, timeout=10)
        c.row_factory = sqlite3.Row
        return c

    def audio_path(self, tid: str) -> Path:
        return self.dir / f"{tid}.m4a"

    def thumb_path(self, tid: str) -> Path:
        return self.dir / f"{tid}.jpg"

    # --- reading
    def tracks(self, user: str) -> list[dict]:
        with self.conn() as c:
            rows = c.execute(
                "SELECT t.*, p.pos FROM tracks t LEFT JOIN positions p ON p.track_id = t.id AND p.user = ? "
                "ORDER BY t.added_at DESC, t.rowid DESC", (user,)).fetchall()
        return [{"id": r["id"], "video_id": r["video_id"], "quality": r["quality"], "title": r["title"],
                 "channel": r["channel"] or "", "duration": r["duration"] or 0, "size": r["size"] or 0,
                 "added_at": r["added_at"], "added_by": r["added_by"] or "", "added_name": r["added_name"] or "",
                 "thumb": bool(r["thumb"]), "keep": bool(r["keep"]), "pos": r["pos"] or 0} for r in rows]

    def jobs(self) -> list[dict]:
        """Jobs waiting, running or failed (finished ones are in history())."""
        with self.conn() as c:
            rows = c.execute("SELECT * FROM jobs WHERE state != 'done' ORDER BY id").fetchall()
        return [{k: r[k] for k in ("id", "video_id", "quality", "state", "progress", "title", "error", "detail",
                                    "track_id", "user", "name")} for r in rows]

    def history(self) -> list[dict]:
        """The latest finished conversions, newest first, and what became of each file."""
        with self.conn() as c:
            rows = c.execute("SELECT j.*, t.id AS still FROM jobs j LEFT JOIN tracks t ON t.id = j.track_id "
                             "WHERE j.state = 'done' ORDER BY COALESCE(j.finished_at, j.updated_at) DESC, j.id DESC "
                             "LIMIT ?", (HISTORY_SHOWN,)).fetchall()
        return [{"id": r["id"], "video_id": r["video_id"], "quality": r["quality"], "title": r["title"] or "",
                 "created_at": r["created_at"], "finished_at": r["finished_at"] or r["updated_at"],
                 "size": r["size"] or 0, "name": r["name"] or "", "track_id": r["still"] or "",
                 "removed": "" if r["still"] else (r["removed"] or "deleted")} for r in rows]

    def setting(self, key: str, default: str = "") -> str:
        with self.conn() as c:
            row = c.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self.conn() as c:
            c.execute("INSERT INTO settings (key, value) VALUES (?, ?) "
                      "ON CONFLICT (key) DO UPDATE SET value = excluded.value", (key, value))

    def purge_on(self) -> bool:
        return self.setting("purge", "0") == "1"

    @staticmethod
    def purge_cutoff() -> str:
        return (datetime.now() - timedelta(days=PURGE_DAYS)).isoformat(timespec="seconds")

    def purgeable(self) -> list[str]:
        """Audio the cleanup would delete now: added more than PURGE_DAYS days ago and not kept."""
        with self.conn() as c:
            return [r["id"] for r in c.execute("SELECT id FROM tracks WHERE keep = 0 AND added_at < ?",
                                               (self.purge_cutoff(),))]

    def purge(self) -> int:
        """The scheduled cleanup: deletes old audio (when switched on) and forgets old history."""
        removed = 0
        if self.purge_on():
            for tid in self.purgeable():
                self.delete_track(tid, "purged")
                removed += 1
            self.set_setting("last_purge", json.dumps({"at": now(), "removed": removed}))
        old = (datetime.now() - timedelta(days=HISTORY_DAYS)).isoformat(timespec="seconds")
        with self.conn() as c:
            c.execute("DELETE FROM jobs WHERE state = 'done' AND COALESCE(finished_at, updated_at) < ?", (old,))
        return removed

    def settings(self) -> dict:
        try:
            last = json.loads(self.setting("last_purge", "null"))
        except ValueError:
            last = None
        return {"purge": self.purge_on(), "purge_days": PURGE_DAYS, "last_purge": last,
                "purgeable": len(self.purgeable())}

    def track(self, tid: str) -> sqlite3.Row | None:
        with self.conn() as c:
            return c.execute("SELECT * FROM tracks WHERE id = ?", (tid,)).fetchone()

    def library_bytes(self) -> int:
        with self.conn() as c:
            return c.execute("SELECT COALESCE(SUM(size), 0) FROM tracks").fetchone()[0]

    # --- changing
    def add_job(self, vid: str, quality: str, user: str, name: str) -> dict:
        with self.conn() as c:
            existing = c.execute("SELECT id FROM tracks WHERE video_id = ? AND quality = ?", (vid, quality)).fetchone()
            if existing:
                return {"exists": existing["id"]}
            dup = c.execute("SELECT id FROM jobs WHERE video_id = ? AND quality = ? AND state NOT IN ('done', 'failed')",
                            (vid, quality)).fetchone()
            if dup:
                return {"job": dup["id"]}
            waiting = c.execute("SELECT COUNT(*) FROM jobs WHERE state NOT IN ('done', 'failed')").fetchone()[0]
            if waiting >= MAX_JOBS:
                raise ValueError("queue_full")
            cur = c.execute("INSERT INTO jobs (video_id, quality, state, created_at, updated_at, user, name) "
                            "VALUES (?, ?, 'queued', ?, ?, ?, ?)", (vid, quality, now(), now(), user, name))
            return {"job": cur.lastrowid}

    def update_job(self, jid: int, **fields) -> None:
        fields["updated_at"] = now()
        sets = ", ".join(f"{k} = ?" for k in fields)
        with self.conn() as c:
            c.execute(f"UPDATE jobs SET {sets} WHERE id = ?", [*fields.values(), jid])

    def next_job(self) -> sqlite3.Row | None:
        with self.conn() as c:
            return c.execute("SELECT * FROM jobs WHERE state = 'queued' ORDER BY id LIMIT 1").fetchone()

    def job(self, jid: int) -> sqlite3.Row | None:
        with self.conn() as c:
            return c.execute("SELECT * FROM jobs WHERE id = ?", (jid,)).fetchone()

    def delete_job(self, jid: int) -> None:
        with self.conn() as c:
            c.execute("DELETE FROM jobs WHERE id = ?", (jid,))

    def add_track(self, tid: str, job: sqlite3.Row, info: dict, size: int, thumb: bool) -> None:
        with self.conn() as c:
            c.execute("INSERT INTO tracks (id, video_id, quality, title, channel, duration, size, added_at, added_by, "
                      "added_name, thumb) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                      (tid, job["video_id"], job["quality"], info["title"], info["channel"], info["duration"], size,
                       now(), job["user"], job["name"], int(thumb)))

    def delete_track(self, tid: str, reason: str = "deleted") -> None:
        with self.conn() as c:
            c.execute("DELETE FROM tracks WHERE id = ?", (tid,))
            c.execute("DELETE FROM positions WHERE track_id = ?", (tid,))
            c.execute("UPDATE jobs SET removed = ? WHERE track_id = ?", (reason, tid))
        for path in (self.audio_path(tid), self.thumb_path(tid)):
            path.unlink(missing_ok=True)

    def set_keep(self, tid: str, keep: bool) -> None:
        with self.conn() as c:
            c.execute("UPDATE tracks SET keep = ? WHERE id = ?", (int(keep), tid))

    def set_position(self, user: str, tid: str, pos: float) -> None:
        with self.conn() as c:
            c.execute("INSERT INTO positions (user, track_id, pos, updated_at) VALUES (?, ?, ?, ?) "
                      "ON CONFLICT (user, track_id) DO UPDATE SET pos = excluded.pos, updated_at = excluded.updated_at",
                      (user, tid, pos, now()))


class Cancelled(Exception):
    pass


class JobFailed(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(code)
        self.code, self.detail = code, detail[-1500:]


class Worker:
    """Runs the jobs one at a time in a background thread: metadata → audio download → conversion → library."""

    def __init__(self, lib: Library, ytdlp: list[str], ffmpeg: list[str], js_runtime: str = "node",
                 max_hours: float = 6, min_free_mb: int = 1500, thumbs: bool = True):
        self.lib, self.ytdlp, self.ffmpeg = lib, ytdlp, ffmpeg
        self.js_runtime, self.max_seconds, self.min_free = js_runtime, max_hours * 3600, min_free_mb * 1024 * 1024
        self.thumbs = thumbs
        self.wake = threading.Event()
        self.lock = threading.Lock()
        self.current: int | None = None
        self.proc: subprocess.Popen | None = None
        self.cancelled: set[int] = set()
        self._version = (None, "")

    def start(self) -> None:
        threading.Thread(target=self._loop, daemon=True, name="ytaudio-worker").start()

    def version(self) -> str:
        """yt-dlp's version (asked again when the program changes, e.g. after the weekly update)."""
        try:
            stamp = Path(self.ytdlp[-1]).stat().st_mtime
        except OSError:
            stamp = None
        if self._version[0] != stamp or not self._version[1]:
            try:
                out = subprocess.run([*self.ytdlp, "--version"], capture_output=True, text=True, timeout=30, check=False)
                self._version = (stamp, out.stdout.strip()[:40])
            except (OSError, subprocess.SubprocessError):
                self._version = (stamp, "")
        return self._version[1]

    def cancel(self, jid: int) -> bool:
        """Stops the job if it is the one running (the worker then deletes it); False if it is not running."""
        with self.lock:
            if self.current != jid:
                return False
            self.cancelled.add(jid)
            if self.proc and self.proc.poll() is None:
                self.proc.kill()
            return True

    def _loop(self) -> None:
        while True:
            job = self.lib.next_job()
            if job is None:
                self.wake.wait(timeout=30)
                self.wake.clear()
                continue
            with self.lock:
                self.current = job["id"]
            try:
                self._run(job)
            except Cancelled:
                self.lib.delete_job(job["id"])
            except JobFailed as err:
                self.lib.update_job(job["id"], state="failed", error=err.code, detail=err.detail)
            except Exception as err:  # noqa: BLE001 - keep the worker alive whatever happens
                self.lib.update_job(job["id"], state="failed", error="failed", detail=f"{type(err).__name__}: {err}")
            finally:
                with self.lock:
                    self.cancelled.discard(job["id"])
                    self.current, self.proc = None, None
                shutil.rmtree(self.lib.work / str(job["id"]), ignore_errors=True)

    def _check(self, jid: int) -> None:
        if jid in self.cancelled:
            raise Cancelled()

    def _popen(self, jid: int, args: list[str]) -> subprocess.Popen:
        with self.lock:
            self._check(jid)
            self.proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                         encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
            return self.proc

    def _stream(self, jid: int, args: list[str], timeout: float, on_line=None) -> tuple[int, str, str]:
        """Runs a program, passing each stdout line to on_line; kills it after `timeout` seconds."""
        proc = self._popen(jid, args)
        killer = threading.Timer(timeout, proc.kill)
        killer.start()
        err_chunks: list[str] = []
        err_reader = threading.Thread(target=lambda: err_chunks.append(proc.stderr.read()), daemon=True)
        err_reader.start()
        out_lines = []
        try:
            for line in proc.stdout:
                if on_line:
                    on_line(line)
                else:
                    out_lines.append(line)
            proc.wait()
        finally:
            killer.cancel()
            err_reader.join(timeout=5)
        self._check(jid)
        return proc.returncode, "".join(out_lines), "".join(err_chunks)

    def _ytdlp_args(self) -> list[str]:
        args = [*self.ytdlp, "--no-playlist", "--no-colors", "--socket-timeout", "30", "--retries", "3",
                "--cache-dir", str(self.lib.folder / "cache")]
        if self.js_runtime:
            args += ["--js-runtimes", self.js_runtime]
        return args

    def _run(self, job: sqlite3.Row) -> None:
        jid, vid = job["id"], job["video_id"]
        url = f"https://www.youtube.com/watch?v={vid}"
        work = self.lib.work / str(jid)
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)

        if shutil.disk_usage(self.lib.folder).free < self.min_free:
            raise JobFailed("disk_full")

        # 1. What the video is
        self.lib.update_job(jid, state="fetching", progress=0, error=None, detail=None)
        code, out, err = self._stream(jid, [*self._ytdlp_args(), "--dump-single-json", "--skip-download", "--", url],
                                      timeout=180)
        if code != 0:
            raise JobFailed(error_code(err), err)
        try:
            meta = json.loads(out)
        except ValueError:
            raise JobFailed("failed", (err or out)[-1500:]) from None
        info = {"title": (meta.get("title") or vid)[:300],
                "channel": (meta.get("channel") or meta.get("uploader") or "")[:200],
                "duration": float(meta.get("duration") or 0)}
        if meta.get("is_live") or meta.get("live_status") in ("is_live", "is_upcoming", "post_live"):
            raise JobFailed("live")
        if info["duration"] > self.max_seconds:
            raise JobFailed("too_long", f"{info['duration'] / 3600:.1f} h")
        self.lib.update_job(jid, title=info["title"])

        # 2. Only the audio (or the smallest stream that has it)
        self.lib.update_job(jid, state="downloading")
        last = [0.0]

        def download_progress(line: str) -> None:
            m = re.match(r"YTA (\d+) (\S+) (\S+)", line.strip())
            if not m:
                return
            done = int(m.group(1))
            total = next((float(v) for v in (m.group(2), m.group(3)) if v not in ("NA", "None", "0")), 0)
            if total and time.monotonic() - last[0] > 1:
                last[0] = time.monotonic()
                self.lib.update_job(jid, progress=round(min(done / total, 1) * 0.5, 3))

        code, _, err = self._stream(jid, [
            *self._ytdlp_args(), "-f", "bestaudio/best[height<=480]/best", "--no-part", "--no-mtime",
            "--newline", "--progress", "--progress-template",
            "download:YTA %(progress.downloaded_bytes)s %(progress.total_bytes)s %(progress.total_bytes_estimate)s",
            "-o", str(work / "source.%(ext)s"), "--", url], timeout=3600, on_line=download_progress)
        sources = [p for p in work.glob("source.*") if p.is_file()]
        if code != 0 or not sources:
            raise JobFailed(error_code(err), err)

        # 3. Small AAC file, fast start (it can play while it arrives)
        self.lib.update_job(jid, state="converting", progress=0.5)
        tid = secrets.token_hex(6)
        out_file = work / "audio.m4a"

        def convert_progress(line: str) -> None:
            key, _, value = line.strip().partition("=")
            if key == "out_time_us" and info["duration"] and value.isdigit() and time.monotonic() - last[0] > 1:
                last[0] = time.monotonic()
                share = min(int(value) / 1e6 / info["duration"], 1)
                self.lib.update_job(jid, progress=round(0.5 + share * 0.5, 3))

        code, _, err = self._stream(jid, [
            *self.ffmpeg, "-nostdin", "-hide_banner", "-v", "error", "-y", "-i", str(sources[0]), "-vn",
            "-map", "0:a:0", "-c:a", "aac", *QUALITIES[job["quality"]], "-map_metadata", "-1",
            "-metadata", f"title={info['title']}", "-metadata", f"artist={info['channel']}",
            "-movflags", "+faststart", "-progress", "pipe:1", "-nostats", str(out_file)],
            timeout=max(1800, info["duration"] * 1.5), on_line=convert_progress)
        if code != 0 or not out_file.is_file() or out_file.stat().st_size == 0:
            raise JobFailed("convert", err)

        thumb = self.thumbs and self._thumbnail(vid, work / "thumb.jpg")
        self._check(jid)
        os.replace(out_file, self.lib.audio_path(tid))
        if thumb:
            os.replace(work / "thumb.jpg", self.lib.thumb_path(tid))
        try:
            self.lib.add_track(tid, job, info, self.lib.audio_path(tid).stat().st_size, thumb)
        except sqlite3.IntegrityError:  # the same video and quality arrived meanwhile
            self.lib.audio_path(tid).unlink(missing_ok=True)
            self.lib.thumb_path(tid).unlink(missing_ok=True)
            with self.lib.conn() as c:
                tid = c.execute("SELECT id FROM tracks WHERE video_id = ? AND quality = ?",
                                (vid, job["quality"])).fetchone()["id"]
        self.lib.update_job(jid, state="done", progress=1, track_id=tid, finished_at=now(), removed=None,
                            size=self.lib.audio_path(tid).stat().st_size)

    @staticmethod
    def _thumbnail(vid: str, dest: Path) -> bool:
        """YouTube's small picture (320×180, ~15 KB), for the list and the phone's lock screen."""
        try:
            req = urllib.request.Request(f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg",
                                         headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=15) as r:
                data = r.read(512 * 1024)
        except OSError:
            return False
        if not data.startswith(b"\xff\xd8"):
            return False
        dest.write_bytes(data)
        return True


def make_handler(folder: Path, lib: Library, worker: Worker, dev: bool):
    cache = {"mtime": None, "secret": ""}

    def secret() -> str:
        try:
            mtime = (folder / ".env").stat().st_mtime
        except OSError:
            mtime = None
        if mtime != cache["mtime"]:
            cache.update(mtime=mtime, secret=read_secret(folder))
        return cache["secret"]

    class Handler(BaseHTTPRequestHandler):
        server_version = "YTAudio"
        sys_version = ""
        timeout = 300  # a phone that stops reading does not hold a thread for ever

        # --- answers
        def _headers(self, status: int, ctype: str, length: int, extra: dict | None = None,
                     cache_control: str = "no-store") -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(length))
            self.send_header("Cache-Control", cache_control)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()

        def _send(self, status: int, body: bytes, ctype: str) -> None:
            self._headers(status, ctype, len(body))
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, data: dict, status: int = 200) -> None:
            self._send(status, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def _file(self, path: Path, ctype: str, download_name: str = "") -> None:
            """A library file, with byte ranges (phones seek and resume with them). Files never change, so the
            browser may keep them: listening again costs no data."""
            try:
                f = path.open("rb")
            except OSError:
                return self._send(404, b"Not found", "text/plain")
            with f:
                size = os.fstat(f.fileno()).st_size
                start, end, status = 0, size - 1, 200
                m = re.fullmatch(r"bytes=(\d*)-(\d*)", (self.headers.get("Range") or "").strip())
                if m and (m.group(1) or m.group(2)):
                    if m.group(1):
                        start = int(m.group(1))
                        end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
                    else:
                        start = max(0, size - int(m.group(2)))
                    if start > end or start >= size:
                        return self._headers(416, "text/plain", 0, {"Content-Range": f"bytes */{size}"})
                    status = 206
                extra = {"Accept-Ranges": "bytes"}
                if status == 206:
                    extra["Content-Range"] = f"bytes {start}-{end}/{size}"
                if download_name:
                    extra["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(download_name)}"
                length = end - start + 1
                self._headers(status, ctype, length, extra, "private, max-age=31536000, immutable")
                if self.command == "HEAD":
                    return
                f.seek(start)
                try:
                    while length > 0:
                        chunk = f.read(min(256 * 1024, length))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        length -= len(chunk)
                except (BrokenPipeError, ConnectionResetError, TimeoutError):
                    pass

        # --- who is asking
        def _allowed(self) -> bool:
            expected = secret()
            if not expected:
                return dev
            return hmac.compare_digest(self.headers.get("X-Hub-Secret", "").encode(), expected.encode())

        def _user(self) -> tuple[str, str, bool]:
            user = (self.headers.get("X-Hub-User") or "").strip()[:64]
            name = unquote(self.headers.get("X-Hub-Name") or "")[:100]
            admin = self.headers.get("X-Hub-Admin") == "1"
            if dev and not user:
                return "dev", "Dev", True
            return user, name, admin

        def _body(self) -> dict:
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                raise ValueError("too_big")
            data = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(data, dict):
                raise ValueError("bad_request")  # noqa: TRY004 - answered as 400
            return data

        # --- routes
        def do_HEAD(self) -> None:
            self.do_GET()

        def do_GET(self) -> None:
            url = urlparse(self.path)
            if url.path == "/health":
                return self._send(200, b"ok", "text/plain")
            if not self._allowed():
                return self._send(403, b"Open this app from Pineapple Hub.", "text/plain; charset=utf-8")
            if url.path in ("/", "/index.html"):
                return self._send(200, PAGE_FILE.read_bytes(), "text/html; charset=utf-8")
            if url.path == "/api/state":
                user, _, admin = self._user()
                disk = shutil.disk_usage(folder)
                return self._json({
                    "tracks": lib.tracks(user), "jobs": lib.jobs(), "history": lib.history(),
                    "settings": lib.settings(), "me": {"user": user, "admin": admin},
                    "disk": {"free": disk.free, "library": lib.library_bytes()},
                    "engine": worker.version(), "max_hours": worker.max_seconds / 3600,
                })
            m = re.fullmatch(r"/media/([0-9a-f]{12})\.m4a", url.path)
            if m:
                name = ""
                if parse_qs(url.query).get("dl"):
                    row = lib.track(m.group(1))
                    if not row:
                        return self._send(404, b"Not found", "text/plain")
                    name = " ".join(re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", row["title"]).split())[:120] + ".m4a"
                return self._file(lib.audio_path(m.group(1)), "audio/mp4", name)
            m = re.fullmatch(r"/thumb/([0-9a-f]{12})\.jpg", url.path)
            if m:
                return self._file(lib.thumb_path(m.group(1)), "image/jpeg")
            return self._send(404, b"Not found", "text/plain")

        def do_POST(self) -> None:
            url = urlparse(self.path)
            if not self._allowed():
                return self._send(403, b"Open this app from Pineapple Hub.", "text/plain; charset=utf-8")
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self._json({"error": "bad_request"}, 415)
            user, name, admin = self._user()
            try:
                body = self._body()
                if url.path == "/api/add":
                    vid = video_id(str(body.get("url", ""))[:500])
                    quality = body.get("quality") if body.get("quality") in QUALITIES else DEFAULT_QUALITY
                    result = lib.add_job(vid, quality, user, name)
                    worker.wake.set()
                    return self._json(result)
                if url.path == "/api/settings":
                    if not admin:
                        return self._json({"error": "admin_only"}, 403)
                    if "purge" in body:
                        lib.set_setting("purge", "1" if body["purge"] is True else "0")
                        if lib.purge_on():
                            lib.purge()  # switched on: old audio goes now, not at the next hourly round
                    return self._json(lib.settings())
                m = re.fullmatch(r"/api/jobs/(\d+)/(remove|retry)", url.path)
                if m:
                    job = lib.job(int(m.group(1)))
                    if not job:
                        return self._json({"ok": True})
                    if m.group(2) == "retry":
                        if job["state"] == "failed":
                            lib.update_job(job["id"], state="queued", progress=0, error=None, detail=None)
                            worker.wake.set()
                        return self._json({"ok": True})
                    if not worker.cancel(job["id"]):  # a running job is deleted by the worker once stopped
                        lib.delete_job(job["id"])
                    return self._json({"ok": True})
                m = re.fullmatch(r"/api/tracks/([0-9a-f]{12})/(delete|position|keep)", url.path)
                if m:
                    row = lib.track(m.group(1))
                    if not row:
                        return self._json({"error": "not_found"}, 404)
                    if m.group(2) == "position":
                        pos = float(body.get("pos", 0))
                        if user and 0 <= pos <= (row["duration"] or 0) + 5:
                            lib.set_position(user, row["id"], pos)
                        return self._json({"ok": True})
                    if not (admin or (user and user == row["added_by"])):
                        return self._json({"error": "not_yours"}, 403)
                    if m.group(2) == "keep":
                        lib.set_keep(row["id"], body.get("keep") is True)
                        return self._json({"ok": True, "keep": body.get("keep") is True})
                    lib.delete_track(row["id"])
                    return self._json({"ok": True})
            except ValueError as err:
                return self._json({"error": str(err) if str(err).isidentifier() else "bad_request"}, 400)
            return self._send(404, b"Not found", "text/plain")

        def log_message(self, *args) -> None:  # keep the journal quiet
            pass

    return Handler


def purge_loop(lib: Library, every: float = 3600) -> None:
    """The scheduled cleanup, every hour (and soon after start)."""
    time.sleep(60)
    while True:
        try:
            removed = lib.purge()
            if removed:
                print(f"Cleanup: deleted {removed} audio older than {PURGE_DAYS} days", flush=True)
        except (OSError, sqlite3.Error) as err:
            print(f"Cleanup failed: {err}", flush=True)
        time.sleep(every)


def main(argv: list[str]) -> None:
    args = [a for a in argv if not a.startswith("--")]
    if len(args) != 2:
        sys.exit("usage: app.py <app folder> <port> [--dev]")
    folder, port = Path(args[0]).expanduser().resolve(), int(args[1])
    ytdlp = os.environ.get("YTA_YTDLP") or str(folder / "venv" / "bin" / "yt-dlp")
    lib = Library(folder)
    worker = Worker(lib, [ytdlp], [os.environ.get("YTA_FFMPEG") or "ffmpeg"],
                    js_runtime=os.environ.get("YTA_JS_RUNTIME", "node"),
                    max_hours=float(os.environ.get("YTA_MAX_HOURS") or 6),
                    min_free_mb=int(os.environ.get("YTA_MIN_FREE_MB") or 1500))
    worker.start()
    threading.Thread(target=purge_loop, args=(lib,), daemon=True, name="ytaudio-purge").start()
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(folder, lib, worker, "--dev" in argv))
    server.daemon_threads = True
    print(f"YT Audio on http://127.0.0.1:{port}, library in {lib.dir}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main(sys.argv[1:])
