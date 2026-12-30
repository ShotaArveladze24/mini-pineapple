"""Podcasts: podcasts and YouTube channels in one player, downloaded to the Pi, behind Pineapple Hub.

    python3 app.py <app folder> <port> [--dev]

Podcasts (feeds and sites with audio links) are shared by everybody. YouTube channels, playlists and videos belong to who
added them, and so do the app's own playlists: other people do not see them, the Admin sees them all. Favourites and
listening positions are personal. Every morning (06:00 unless changed) the Pi looks for new
episodes and downloads the newest ones of each source. That needs no AI: only a site without a feed or audio links is
read by Claude Code on the Pi, or by a request pasted into Claude (ai.py). Reading the internet is in net.py.

<app folder> (~/Webapp_PNC/podcast-player on the Pi) holds:
  .env          HUB_SECRET, written by the hub; CLAUDE_CODE_OAUTH_TOKEN (optional)
  podcasts.db   sources, episodes, playlists, favourites, positions, settings
  library/      the audio files; work/ is temporary

Listens on 127.0.0.1 only and answers only the hub (its secret), unless started with --dev. Standard library only,
apart from the programs it runs: yt-dlp (YouTube), ffmpeg, and claude if there is one.
"""
from __future__ import annotations

import hmac
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import ai  # noqa: E402
import net  # noqa: E402

PAGE_FILE = HERE / "static" / "index.html"
FIRST_SOURCE = "https://www.barberopodcast.it/"
VIDEOS = "youtube:videos"  # the source that holds single YouTube videos
MAX_BODY = 2 * 1024 * 1024
MAX_AUDIO = 1500 * 1024 * 1024
MIN_FREE = int(os.environ.get("PODCASTS_MIN_FREE_MB") or 2000) * 1024 * 1024
MAX_HOURS = 8
PAGE_SIZE = 50
TYPES = {"mp3": "audio/mpeg", "m4a": "audio/mp4", "aac": "audio/aac"}  # what every phone plays; the rest is converted
DEFAULTS = {"check_at": "06:00", "claude": "1"}
WAITING = ("queued", "downloading")


class Problem(Exception):
    def __init__(self, code: str, status: int = 400):
        super().__init__(code)
        self.code, self.status = code, status


def now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_env(folder: Path, key: str) -> str:
    try:
        text = (folder / ".env").read_text(encoding="utf-8")
    except OSError:
        return ""
    for line in text.splitlines():
        k, sep, value = line.partition("=")
        if sep and k.strip() == key:
            return value.strip().strip("'\"")
    return ""


class Store:
    def __init__(self, folder: Path):
        self.folder, self.lib, self.work = folder, folder / "library", folder / "work"
        shutil.rmtree(self.work, ignore_errors=True)
        for d in (self.lib, self.work):
            d.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        with self.conn() as c:
            c.executescript("""
            PRAGMA journal_mode = WAL;
            CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS sources (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL,
                feed TEXT NOT NULL UNIQUE, url TEXT NOT NULL DEFAULT '', title TEXT NOT NULL,
                author TEXT NOT NULL DEFAULT '', description TEXT NOT NULL DEFAULT '', image TEXT NOT NULL DEFAULT '',
                auto INTEGER NOT NULL DEFAULT 0, needs_ai INTEGER NOT NULL DEFAULT 0, added_by TEXT, added_name TEXT,
                added_at TEXT, checked_at TEXT, error TEXT);
            CREATE TABLE IF NOT EXISTS episodes (id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE, guid TEXT NOT NULL,
                title TEXT NOT NULL, description TEXT NOT NULL DEFAULT '', published TEXT NOT NULL DEFAULT '',
                duration INTEGER NOT NULL DEFAULT 0, audio_url TEXT NOT NULL, page_url TEXT NOT NULL DEFAULT '',
                image TEXT NOT NULL DEFAULT '', size INTEGER NOT NULL DEFAULT 0, first_seen TEXT NOT NULL,
                state TEXT NOT NULL DEFAULT '', progress REAL NOT NULL DEFAULT 0, file TEXT NOT NULL DEFAULT '',
                error TEXT, auto INTEGER NOT NULL DEFAULT 0, got_by TEXT, queued_at TEXT, UNIQUE (source_id, guid));
            CREATE INDEX IF NOT EXISTS episodes_by_source ON episodes (source_id, published);
            CREATE INDEX IF NOT EXISTS episodes_by_state ON episodes (state);
            CREATE TABLE IF NOT EXISTS states (user_id TEXT NOT NULL,
                episode_id INTEGER NOT NULL REFERENCES episodes(id) ON DELETE CASCADE, position REAL NOT NULL DEFAULT 0,
                played INTEGER NOT NULL DEFAULT 0, favorite TEXT, updated TEXT, PRIMARY KEY (user_id, episode_id));
            CREATE TABLE IF NOT EXISTS playlists (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL,
                name TEXT NOT NULL, created TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS playlist_items (
                playlist_id INTEGER NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
                episode_id INTEGER NOT NULL REFERENCES episodes(id) ON DELETE CASCADE, position INTEGER NOT NULL,
                PRIMARY KEY (playlist_id, episode_id));
            CREATE TABLE IF NOT EXISTS people (user_id TEXT PRIMARY KEY, name TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS source_users (source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
                user_id TEXT NOT NULL, PRIMARY KEY (source_id, user_id));
            CREATE TABLE IF NOT EXISTS video_users (episode_id INTEGER NOT NULL REFERENCES episodes(id) ON DELETE CASCADE,
                user_id TEXT NOT NULL, PRIMARY KEY (episode_id, user_id));
            UPDATE episodes SET state = 'queued', progress = 0 WHERE state = 'downloading';
            """)
            if not c.execute("SELECT 1 FROM settings WHERE key = 'owners'").fetchone():
                # once: what was on YouTube before it became personal goes to who had added it
                c.executescript("""
                INSERT OR IGNORE INTO people SELECT added_by, added_name FROM sources WHERE added_by != '' AND added_name != '';
                INSERT OR IGNORE INTO source_users SELECT id, added_by FROM sources WHERE kind = 'youtube' AND added_by != '';
                INSERT OR IGNORE INTO video_users SELECT e.id, e.got_by FROM episodes e JOIN sources s ON s.id = e.source_id
                    WHERE s.kind = 'videos' AND e.got_by != '';
                INSERT INTO settings VALUES ('owners', '1');
                """)

    def conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.folder / "podcasts.db", timeout=20)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys = ON")
        return c

    def one(self, sql: str, *args):
        c = self.conn()
        try:
            return c.execute(sql, args).fetchone()
        finally:
            c.close()

    def all(self, sql: str, *args) -> list[sqlite3.Row]:
        c = self.conn()
        try:
            return c.execute(sql, args).fetchall()
        finally:
            c.close()

    def run(self, sql: str, *args, count: bool = False) -> int:
        """The new id for an INSERT, else (or with count) how many rows changed."""
        c = self.conn()
        try:
            with self.lock, c:
                cur = c.execute(sql, args)
                return cur.lastrowid if sql.startswith("INSERT") and not count else cur.rowcount
        finally:
            c.close()

    def setting(self, key: str) -> str:
        r = self.one("SELECT value FROM settings WHERE key = ?", key)
        return r[0] if r else DEFAULTS.get(key, "")

    def set_setting(self, key: str, value: str) -> None:
        self.run("INSERT INTO settings VALUES (?, ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value", key, value)

    # ---------- who sees what: podcasts are for everybody, YouTube only for who added it and the Admin
    SEES_SOURCE = """(? OR s.kind IN ('rss', 'page')
        OR EXISTS (SELECT 1 FROM source_users u WHERE u.source_id = s.id AND u.user_id = ?))"""  # admin, person
    SEES = """(? OR s.kind IN ('rss', 'page')
        OR EXISTS (SELECT 1 FROM source_users u WHERE u.source_id = s.id AND u.user_id = ?)
        OR EXISTS (SELECT 1 FROM video_users u WHERE u.episode_id = e.id AND u.user_id = ?))"""  # admin, person, person

    def met(self, uid: str, name: str) -> None:
        """Remember a person's name, for the Admin."""
        r = self.one("SELECT name FROM people WHERE user_id = ?", uid)
        if uid and name and (not r or r["name"] != name):
            self.run("INSERT INTO people VALUES (?, ?) ON CONFLICT (user_id) DO UPDATE SET name = excluded.name", uid, name)

    def names(self, table: str, column: str, oid: int, but: str) -> str:
        """The other people a source or a video belongs to."""
        return ", ".join(r[0] for r in self.all(f"SELECT COALESCE(p.name, u.user_id) FROM {table} u LEFT JOIN people p "
                                                f"ON p.user_id = u.user_id WHERE u.{column} = ? AND u.user_id != ? "
                                                "ORDER BY 1", oid, but))

    # ---------- sources and their episodes
    def sources(self, uid: str, admin: bool) -> list[dict]:
        rows = [dict(r) for r in self.all(f"""SELECT s.*, COUNT(e.id) AS count, MAX(e.published) AS latest,
            SUM(e.state = 'ready') AS ready FROM sources s LEFT JOIN episodes e ON e.source_id = s.id AND {self.SEES}
            WHERE s.kind = 'videos' OR {self.SEES_SOURCE} GROUP BY s.id ORDER BY latest DESC, s.id DESC""",
                                              admin, uid, uid, admin, uid)]
        out = []
        for s in rows:
            by, name = s.pop("added_by"), s.pop("added_name")
            s["mine"], s["by"] = by == uid, name or ""
            if s["kind"] == "videos":  # one source for everybody's single videos: each person's own ones, and cover
                if not s["count"]:
                    continue
                s["mine"], s["by"] = False, ""
                s["image"] = self.one(f"SELECT e.image FROM episodes e JOIN sources s ON s.id = e.source_id WHERE "
                                      f"s.id = ? AND {self.SEES} ORDER BY e.id DESC", s["id"], admin, uid, uid)[0]
            elif s["kind"] == "youtube":
                s["mine"] = bool(self.one("SELECT 1 FROM source_users WHERE source_id = ? AND user_id = ?", s["id"], uid))
                s["by"] = self.names("source_users", "source_id", s["id"], uid) if admin else ""
            out.append(s)
        return out

    def source(self, sid: int, uid: str = "", admin: bool = True) -> sqlite3.Row:
        r = self.one(f"SELECT s.* FROM sources s WHERE s.id = ? AND (s.kind = 'videos' OR {self.SEES_SOURCE})", sid,
                     admin, uid)
        if not r:
            raise Problem("not_found", 404)
        return r

    def give(self, table: str, column: str, oid: int, uid: str) -> bool:
        """A source or a video belongs to this person too. False when it did already."""
        return bool(uid) and bool(self.run(f"INSERT OR IGNORE INTO {table} ({column}, user_id) SELECT ?, ? WHERE NOT "
                                           f"EXISTS (SELECT 1 FROM {table} WHERE {column} = ? AND user_id = ?)",
                                           oid, uid, oid, uid, count=True))

    def let_go(self, table: str, column: str, oid: int, uid: str) -> bool:
        """This person removes something of theirs. True when nobody else has it, so that it can be deleted. (The Admin
        removes other people's things too: then it was not theirs, and it is deleted.)"""
        with self.lock:
            had = self.run(f"DELETE FROM {table} WHERE {column} = ? AND user_id = ?", oid, uid)
            return not had or not self.one(f"SELECT 1 FROM {table} WHERE {column} = ?", oid)

    def delete_video(self, eid: int) -> None:
        self.remove_file(eid)
        self.run("DELETE FROM episodes WHERE id = ?", eid)

    def add_source(self, kind: str, feed: str, info: dict, auto: int, uid: str, name: str) -> tuple[int, bool]:
        """(id, True when it is new)"""
        with self.lock:
            old = self.one("SELECT id FROM sources WHERE feed = ?", feed)
            if old:
                return old["id"], False
            sid = self.run("INSERT INTO sources (kind, feed, url, title, author, description, image, auto, added_by, "
                           "added_name, added_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", kind, feed,
                           info.get("url") or "", info.get("title") or urlparse(feed).hostname or feed,
                           info.get("author") or "", info.get("description") or "", info.get("image") or "", auto,
                           uid, name, now_utc())
        return sid, True

    def add_episodes(self, sid: int, episodes: list[dict]) -> int:
        """Newest first in the list. Known ones get their new title, address and so on. Returns how many are new."""
        new = 0
        c = self.conn()
        try:
            with self.lock, c:
                known = {r[0] for r in c.execute("SELECT guid FROM episodes WHERE source_id = ?", (sid,))}
                for e in reversed(episodes):
                    new += e["guid"] not in known
                    known.add(e["guid"])
                    c.execute("""INSERT INTO episodes (source_id, guid, title, description, published, duration,
                        audio_url, page_url, image, size, first_seen) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT (source_id, guid) DO UPDATE SET title = excluded.title,
                        audio_url = excluded.audio_url,
                        description = COALESCE(NULLIF(excluded.description, ''), description),
                        page_url = COALESCE(NULLIF(excluded.page_url, ''), page_url),
                        image = COALESCE(NULLIF(excluded.image, ''), image),
                        published = COALESCE(NULLIF(published, ''), excluded.published),
                        duration = CASE WHEN file != '' AND duration > 0 THEN duration
                            WHEN excluded.duration > 0 THEN excluded.duration ELSE duration END""",
                              (sid, e["guid"], e["title"], e["description"], e["published"], e["duration"],
                               e["audio_url"], e["page_url"], e["image"], e["size"], now_utc()))
        finally:
            c.close()
        return new

    def delete_source(self, sid: int) -> None:
        files = [r[0] for r in self.all("SELECT file FROM episodes WHERE source_id = ? AND file != ''", sid)]
        self.run("DELETE FROM sources WHERE id = ?", sid)
        for f in files:
            (self.lib / f).unlink(missing_ok=True)

    # ---------- what a person sees
    EPISODE = """SELECT e.id, e.source_id, e.title, substr(e.description, 1, 1500) AS description, e.published,
        e.first_seen, e.duration, e.audio_url, e.page_url, COALESCE(NULLIF(e.image, ''), s.image) AS image, e.size,
        e.state, e.progress, e.error, e.auto, e.got_by, s.title AS source, s.kind, COALESCE(t.position, 0) AS position,
        COALESCE(t.played, 0) AS played, t.favorite IS NOT NULL AS favorite,
        EXISTS (SELECT 1 FROM source_users u WHERE u.source_id = s.id AND u.user_id = t0.id) OR
        EXISTS (SELECT 1 FROM video_users u WHERE u.episode_id = e.id AND u.user_id = t0.id) AS mine
        FROM (SELECT ? AS id) t0 CROSS JOIN episodes e JOIN sources s ON s.id = e.source_id
        LEFT JOIN states t ON t.episode_id = e.id AND t.user_id = t0.id """
    NEWEST = " ORDER BY COALESCE(NULLIF(e.published, ''), e.first_seen) DESC, e.id DESC"

    def _shown(self, rows, uid: str, admin: bool) -> list[dict]:
        out = [dict(r) for r in rows]
        for e in out:  # whose YouTube it is: only the Admin sees other people's
            e["by"] = "" if not admin or e["kind"] in ("rss", "page") else \
                self.names("video_users", "episode_id", e["id"], uid) if e["kind"] == "videos" else \
                self.names("source_users", "source_id", e["source_id"], uid)
        return out

    def episodes(self, uid: str, admin: bool, q: dict) -> dict:
        joins, where, args, order = "", [], [uid], self.NEWEST
        what = q.get("show", "")
        if q.get("playlist"):
            self.playlist(uid, int(q["playlist"]), admin)
            joins, order = "JOIN playlist_items p ON p.episode_id = e.id AND p.playlist_id = ?", " ORDER BY p.position"
            args.append(int(q["playlist"]))
        where.append(self.SEES)
        args += [admin, uid, uid]
        if q.get("source"):
            where.append("e.source_id = ?")
            args.append(int(q["source"]))
        if what == "favorites":
            where.append("t.favorite IS NOT NULL")
            order = " ORDER BY t.favorite DESC"
        elif what == "downloads":
            where.append("e.state != ''")
            order = " ORDER BY e.state = 'ready', e.queued_at DESC"
        elif what == "continue":
            where.append("t.position > 20 AND t.played = 0")
            order = " ORDER BY t.updated DESC"
        for word in str(q.get("q") or "").split()[:8]:
            where.append("(e.title || ' ' || e.description || ' ' || s.title) LIKE ? ESCAPE '\\'")
            args.append("%" + re.sub(r"([\\%_])", r"\\\1", word) + "%")
        limit = 1000 if q.get("playlist") else min(200, max(1, int(q.get("limit") or PAGE_SIZE)))
        offset = max(0, int(q.get("offset") or 0))
        rows = self.all(self.EPISODE + joins + " WHERE " + " AND ".join(where) + order
                        + " LIMIT ? OFFSET ?", *args, limit + 1, offset)
        return {"episodes": self._shown(rows[:limit], uid, admin), "more": len(rows) > limit}

    def episode(self, uid: str, admin: bool, eid: int) -> dict:
        r = self.one(self.EPISODE + "WHERE e.id = ? AND " + self.SEES, uid, eid, admin, uid, uid)
        if not r:
            raise Problem("not_found", 404)
        return self._shown([r], uid, admin)[0]

    def set_state(self, uid: str, eid: int, **fields) -> None:
        names = ", ".join(fields)
        self.run(f"INSERT INTO states (user_id, episode_id, {names}, updated) VALUES (?, ?, "
                 f"{', '.join('?' * len(fields))}, ?) ON CONFLICT (user_id, episode_id) DO UPDATE SET "
                 + ", ".join(f"{n} = excluded.{n}" for n in (*fields, "updated")), uid, eid, *fields.values(), now_utc())

    # ---------- playlists
    def playlists(self, uid: str, admin: bool) -> list[dict]:
        """A person's own; for the Admin also everybody else's, after them."""
        rows = [dict(r) for r in self.all(f"""SELECT p.id, p.name, p.user_id = ? AS mine,
            CASE WHEN p.user_id = ? THEN '' ELSE COALESCE(o.name, p.user_id) END AS by, COUNT(e.id) AS count,
            COALESCE(SUM(e.duration), 0) AS duration FROM playlists p LEFT JOIN people o ON o.user_id = p.user_id
            LEFT JOIN (SELECT i.playlist_id, e.id, e.duration FROM playlist_items i JOIN episodes e ON e.id = i.episode_id
                       JOIN sources s ON s.id = e.source_id WHERE {self.SEES}) e ON e.playlist_id = p.id
            WHERE ? OR p.user_id = ? GROUP BY p.id ORDER BY mine DESC, by COLLATE NOCASE, p.name COLLATE NOCASE""",
                                              uid, uid, admin, uid, uid, admin, uid)]
        for p in rows:
            p["images"] = [r[0] for r in self.all(f"""SELECT COALESCE(NULLIF(e.image, ''), s.image) AS i
                FROM playlist_items p JOIN episodes e ON e.id = p.episode_id JOIN sources s ON s.id = e.source_id
                WHERE p.playlist_id = ? AND i != '' AND {self.SEES} GROUP BY i ORDER BY MIN(p.position) LIMIT 4""",
                                                  p["id"], admin, uid, uid)]
        return rows

    def playlist(self, uid: str, pid: int, any_owner: bool = False) -> sqlite3.Row:
        r = self.one("SELECT * FROM playlists WHERE id = ? AND (? OR user_id = ?)", pid, any_owner, uid)
        if not r:
            raise Problem("not_found", 404)
        return r

    def playlist_add(self, uid: str, admin: bool, pid: int, eid: int) -> None:
        self.playlist(uid, pid)
        self.episode(uid, admin, eid)
        self.run("INSERT OR IGNORE INTO playlist_items SELECT ?, ?, COALESCE(MAX(position), 0) + 1 FROM playlist_items "
                 "WHERE playlist_id = ?", pid, eid, pid)

    def playlist_order(self, uid: str, pid: int, ids: list[int]) -> None:
        self.playlist(uid, pid)
        for n, eid in enumerate(ids[:1000], 1):
            self.run("UPDATE playlist_items SET position = ? WHERE playlist_id = ? AND episode_id = ?", n, pid, eid)

    # ---------- files
    def queue(self, eid: int, uid: str = "", auto: bool = False) -> None:
        self.run("UPDATE episodes SET state = 'queued', progress = 0, error = NULL, auto = ?, got_by = ?, queued_at = ? "
                 "WHERE id = ? AND state IN ('', 'error')", int(auto), uid, now_utc(), eid)

    def remove_file(self, eid: int, by_hand: bool = True) -> None:
        """by_hand: the morning check does not bring it back (auto = -1)"""
        r = self.one("SELECT file FROM episodes WHERE id = ?", eid)
        self.run("UPDATE episodes SET state = '', file = '', progress = 0, error = NULL, auto = ? WHERE id = ?",
                 -1 if by_hand else 0, eid)
        if r and r["file"]:
            (self.lib / r["file"]).unlink(missing_ok=True)

    def auto_downloads(self, sid: int, n: int) -> None:
        """Queue the n newest episodes, and delete the files of older ones that came the same way and nobody uses."""
        if n <= 0:
            return
        rows = self.all("SELECT e.id, e.state, e.auto FROM episodes e WHERE e.source_id = ?" + self.NEWEST, sid)
        for r in rows[:n]:
            if r["state"] in ("", "error") and r["auto"] != -1:
                self.queue(r["id"], auto=True)
        used = {r[0] for r in self.all("SELECT episode_id FROM playlist_items UNION SELECT episode_id FROM states "
                                       "WHERE favorite IS NOT NULL OR (position > 20 AND played = 0)")}
        for r in rows[n:]:
            if r["auto"] == 1 and r["state"] == "ready" and r["id"] not in used:
                self.remove_file(r["id"], by_hand=False)


# ------------------------------------------------------------------ YouTube

class YouTube:
    def __init__(self, folder: Path):
        beside = folder.parent / "yt-audio" / "venv" / "bin" / "yt-dlp"  # YT Audio's, kept up to date every week
        own = folder / "venv" / "bin" / "yt-dlp"
        self.exe = os.environ.get("PODCASTS_YTDLP") or str(own if own.is_file() else beside)
        self.cache = folder / "cache"

    def args(self, *more: str) -> list[str]:
        js = os.environ.get("PODCASTS_JS_RUNTIME", "node")
        return [self.exe, "--no-colors", "--socket-timeout", "30", "--retries", "3", "--cache-dir", str(self.cache),
                *(["--js-runtimes", js] if js else []), *more]

    def info(self, url: str, *more: str, timeout: float = 110) -> dict:
        try:
            r = subprocess.run(self.args("--dump-single-json", "--skip-download", *more, "--", url), timeout=timeout,
                               capture_output=True, text=True, stdin=subprocess.DEVNULL, check=False)
            data = json.loads(r.stdout) if r.returncode == 0 else None
        except (OSError, subprocess.SubprocessError, ValueError) as err:
            raise net.SourceError("youtube", str(err)[:300]) from None
        if not isinstance(data, dict):
            raise net.SourceError("youtube", r.stderr[-300:])
        return data

    @staticmethod
    def episode(v: dict) -> dict | None:
        vid = str(v.get("id") or "")
        if not net.VIDEO_ID.fullmatch(vid) or v.get("live_status") in ("is_live", "is_upcoming"):
            return None
        stamp = v.get("timestamp") or v.get("release_timestamp")
        day = str(v.get("upload_date") or "")
        when = datetime.fromtimestamp(stamp, timezone.utc).isoformat() if isinstance(stamp, (int, float)) else \
            f"{day[:4]}-{day[4:6]}-{day[6:8]}" if re.fullmatch(r"\d{8}", day) else ""
        url = f"https://www.youtube.com/watch?v={vid}"
        return {"guid": vid, "title": net.line_of(v.get("title")) or vid, "published": net.iso_date(when),
                "description": net.text_of(v.get("description")), "duration": int(v.get("duration") or 0),
                "audio_url": url, "page_url": url, "image": f"https://i.ytimg.com/vi/{vid}/mqdefault.jpg", "size": 0}

    def listing(self, url: str) -> dict:
        d = self.info(url, "--flat-playlist", "--playlist-end", "50", "--extractor-args", "youtubetab:approximate_date")
        episodes = [e for v in d.get("entries") or [] if isinstance(v, dict) and (e := self.episode(v))]
        pics = [t.get("url") for t in d.get("thumbnails") or [] if isinstance(t, dict)
                and t.get("height") and t.get("height") == t.get("width")]
        return {"title": net.line_of(d.get("channel") if url.endswith("/videos") else d.get("title"))
                or net.line_of(d.get("title")) or "YouTube", "author": net.line_of(d.get("channel") or d.get("uploader")),
                "description": net.text_of(d.get("description"), 2000), "url": url, "episodes": episodes,
                "image": net.clean_url(pics[-1]) if pics else (episodes[0]["image"] if episodes else "")}


# ------------------------------------------------------------------ the morning check

class Checker:
    def __init__(self, store: Store, youtube: YouTube, wake: threading.Event):
        self.store, self.youtube, self.wake = store, youtube, wake
        self.busy = threading.Lock()
        self.running = ""  # what it is doing now

    def add(self, url: str, auto: int, uid: str, name: str) -> dict:
        """Add whatever a pasted link is: a source, or a single YouTube video."""
        s, url = self.store, url.strip()[:2000]
        if "://" not in url:
            url = "https://" + url
        if vid := net.video_id(url):
            e = YouTube.episode(self.youtube.info(f"https://www.youtube.com/watch?v={vid}", "--no-playlist"))
            if not e:
                raise net.SourceError("live")
            sid, _ = s.add_source("videos", VIDEOS, {"title": "YouTube", "image": e["image"]}, 0, "", "")
            s.add_episodes(sid, [e])
            eid = s.one("SELECT id FROM episodes WHERE source_id = ? AND guid = ?", sid, vid)["id"]
            new = s.give("video_users", "episode_id", eid, uid)
            s.queue(eid, uid)
            self.wake.set()
            return {"episode": eid, "source": sid, "new": new}
        if (urlparse(url).hostname or "").lower() in net.YOUTUBE:
            feed = net.youtube_list(url)
            if not feed:
                raise net.SourceError("youtube_link")
            info = {**self.youtube.listing(feed), "kind": "youtube", "feed": feed}
        else:
            info = net.discover(url)
        sid, new = s.add_source(info["kind"], info["feed"] or info["url"], info, auto, uid, name)
        self._store(sid, info)
        if info["kind"] == "youtube" and s.give("source_users", "source_id", sid, uid) and not new:
            # somebody else had it: this person is not told, and gets at least the downloads they asked for
            new, auto = True, max(auto, s.source(sid)["auto"])
            s.run("UPDATE sources SET auto = ? WHERE id = ?", auto, sid)
        if new:
            s.auto_downloads(sid, auto)
            self.wake.set()
        return {"source": sid, "new": new, "count": len(info["episodes"]), "kind": info["kind"]}

    def _store(self, sid: int, info: dict) -> int:
        s = self.store
        new = s.add_episodes(sid, info["episodes"])
        s.run("UPDATE sources SET checked_at = ?, error = NULL, needs_ai = ?, "
              "image = COALESCE(NULLIF(?, ''), image), description = COALESCE(NULLIF(?, ''), description) WHERE id = ?",
              now_utc(), int(info.get("kind") == "page" and not info["episodes"]), info.get("image") or "",
              info.get("description") or "", sid)
        return new

    def refresh(self, src) -> int:
        """Look for new episodes of a source; returns how many. The problem, if any, is kept in the source."""
        s = self.store
        try:
            if src["kind"] == "videos":
                return 0
            if src["kind"] == "youtube":
                info = self.youtube.listing(src["feed"])
            elif src["kind"] == "rss":
                data, final = net.fetch(src["feed"])
                info = net.parse_feed(data, final)
                if not info or not info["episodes"]:
                    raise net.SourceError("no_audio")
            else:
                info = net.discover(src["feed"])
                if info["kind"] == "rss":
                    self._to_feed(src["id"], info["feed"])
            new = self._store(src["id"], info)
        except net.SourceError as err:
            s.run("UPDATE sources SET checked_at = ?, error = ? WHERE id = ?", now_utc(), err.code, src["id"])
            return 0
        return new

    def _to_feed(self, sid: int, feed: str) -> bool:
        """A site turned out to have a feed: from now on it is read like any other podcast."""
        try:
            self.store.run("UPDATE sources SET kind = 'rss', feed = ?, needs_ai = 0 WHERE id = ?", feed, sid)
        except sqlite3.IntegrityError:
            return False  # that feed is a source already
        return True

    def import_answer(self, found: list[dict], uid: str = "", name: str = "") -> dict:
        """The answer of an AI session (already checked by ai.parse_import)."""
        s, out = self.store, {"sources": 0, "episodes": 0}
        for f in found:
            src = next((r for r in s.all("SELECT * FROM sources WHERE kind = 'page'")
                        if f["page"].rstrip("/") in (r["feed"].rstrip("/"), r["url"].rstrip("/"))), None)
            info = {**f, "url": f["page"], "description": ""}
            feed = None
            if f["feed"]:
                try:
                    data, final = net.fetch(f["feed"])
                    feed = net.parse_feed(data, final)
                except net.SourceError:
                    pass
            if feed and feed["episodes"]:
                if not src:
                    sid, _ = s.add_source("rss", f["feed"], {**feed, "url": f["page"]}, 3, uid, name)
                elif self._to_feed(src["id"], f["feed"]):
                    sid = src["id"]
                else:
                    continue
                new = self._store(sid, {**feed, "kind": "rss"})
            elif f["episodes"]:
                sid = src["id"] if src else s.add_source("page", f["page"], info, 3, uid, name)[0]
                new = s.add_episodes(sid, f["episodes"])
                s.run("UPDATE sources SET checked_at = ?, error = NULL WHERE id = ?", now_utc(), sid)
            else:
                continue
            if src and f["title"] and src["title"] == urlparse(src["feed"]).hostname:
                s.run("UPDATE sources SET title = ? WHERE id = ?", f["title"], sid)
            s.auto_downloads(sid, s.source(sid)["auto"])
            out["sources"] += 1
            out["episodes"] += new
        self.wake.set()
        return out

    def ai_pages(self) -> list[str]:
        return [r["feed"] for r in self.store.all("SELECT feed FROM sources WHERE kind = 'page' AND needs_ai = 1")]

    def check_all(self) -> None:
        """Every source, then the sites that need Claude (if it is on the Pi), then the downloads."""
        if not self.busy.acquire(blocking=False):
            return
        s = self.store
        result = {"at": now_utc(), "new": 0, "errors": 0, "claude": ""}
        try:
            for src in s.all("SELECT * FROM sources WHERE kind != 'videos' ORDER BY id"):
                self.running = src["title"]
                result["new"] += self.refresh(src)
                row = s.one("SELECT auto, error FROM sources WHERE id = ?", src["id"])
                if row:
                    result["errors"] += bool(row["error"])
                    s.auto_downloads(src["id"], row["auto"])
                    self.wake.set()
            pages = self.ai_pages()
            if pages and s.setting("claude") == "1":
                self.running = "Claude"
                token = read_env(s.folder, "CLAUDE_CODE_OAUTH_TOKEN")
                try:
                    done = self.import_answer(ai.run_claude(pages, s.work / "claude", token))
                    result["new"] += done["episodes"]
                    result["claude"] = "ok"
                except ai.ImportProblem as err:
                    result["claude"] = str(err)
        finally:
            s.set_setting("last_check", json.dumps(result))
            self.running = ""
            self.busy.release()

    def due(self, now: datetime) -> bool:
        """Once a day from the chosen time on, so also later when the Pi was off at that time."""
        h, m = self.store.setting("check_at").split(":")
        start = now.replace(hour=int(h), minute=int(m), second=0, microsecond=0)
        if now < start:
            start -= timedelta(days=1)
        return self.store.setting("last_day") < start.isoformat()

    def seed(self) -> None:
        """The first podcast, once (someone who removes it does not find it back)."""
        try:
            self.add(FIRST_SOURCE, 3, "", "")
            self.store.set_setting("seeded", "1")
        except net.SourceError as err:
            print(f"First source: {err.code} {err.detail}", flush=True)

    def loop(self) -> None:
        minute = 0
        while True:
            try:
                if minute % 60 == 0 and not self.store.setting("seeded"):
                    self.seed()
                now = datetime.now()
                if self.due(now):
                    self.store.set_setting("last_day", now.isoformat())
                    self.check_all()
            except Exception as err:  # noqa: BLE001 - the loop must go on
                print(f"Check failed: {type(err).__name__}: {err}", flush=True)
            minute += 1
            time.sleep(60)


# ------------------------------------------------------------------ downloads, one at a time

class Cancelled(Exception):
    pass


class Downloader:
    def __init__(self, store: Store, youtube: YouTube, wake: threading.Event):
        self.store, self.youtube, self.wake = store, youtube, wake

    def loop(self) -> None:
        while True:
            # what a person asked for comes before the automatic ones
            job = self.store.one("SELECT * FROM episodes WHERE state = 'queued' ORDER BY auto > 0, queued_at, id")
            if job is None:
                self.wake.wait(30)
                self.wake.clear()
                continue
            self.download(job)

    def download(self, job) -> None:
        eid, work = job["id"], self.store.work / f"ep{job['id']}"
        code = ""
        try:
            work.mkdir(parents=True, exist_ok=True)
            self.store.run("UPDATE episodes SET state = 'downloading', progress = 0 WHERE id = ? AND state = 'queued'", eid)
            if shutil.disk_usage(self.store.folder).free < MIN_FREE:
                raise net.SourceError("disk_full")
            got = self._youtube(eid, job["audio_url"], work) if net.video_id(job["audio_url"]) else \
                self._fetch(eid, job["audio_url"], work)
            final = self._finish(got, work)
            name = f"{eid}-{int(time.time())}{final.suffix}"
            duration = self._duration(final)
            with self.store.lock:
                self._check(eid)
                os.replace(final, self.store.lib / name)
                self.store.run("UPDATE episodes SET state = 'ready', progress = 1, file = ?, size = ?, "
                               "duration = CASE WHEN ? > 0 THEN ? ELSE duration END WHERE id = ?", name,
                               (self.store.lib / name).stat().st_size, duration, duration, eid)
        except Cancelled:
            pass
        except net.SourceError as err:
            code = err.code
            print(f"Episode {eid}: {err.code} {err.detail}", flush=True)
        except Exception as err:  # noqa: BLE001 - the loop must go on
            code = "failed"
            print(f"Episode {eid}: {type(err).__name__}: {err}", flush=True)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        if code:
            self.store.run("UPDATE episodes SET state = 'error', error = ? WHERE id = ? AND state = 'downloading'", code, eid)

    def _check(self, eid: int) -> None:
        r = self.store.one("SELECT state FROM episodes WHERE id = ?", eid)
        if not r or r["state"] != "downloading":
            raise Cancelled  # stopped, or its source was removed

    def _progress(self, eid: int, share: float) -> None:
        self._check(eid)
        self.store.run("UPDATE episodes SET progress = ? WHERE id = ?", round(min(share, 1), 3), eid)

    def _fetch(self, eid: int, url: str, work: Path) -> Path:
        with net.open_url(url, timeout=60) as r, (work / "source").open("wb") as out:
            kind = (r.headers.get("Content-Type") or "").split(";")[0].lower()
            if kind.startswith(("text/", "image/", "application/json", "application/xml")):
                raise net.SourceError("no_audio", kind)
            total, done, last = int(r.headers.get("Content-Length") or 0), 0, 0.0
            try:
                while chunk := r.read(256 * 1024):
                    out.write(chunk)
                    done += len(chunk)
                    if done > MAX_AUDIO:
                        raise net.SourceError("too_long")
                    if time.monotonic() - last > 1:
                        last = time.monotonic()
                        self._progress(eid, done / total if total else 0)
            except (TimeoutError, ConnectionError) as err:
                raise net.SourceError("unreachable", str(err)) from None
            if not done or (total and done < total):
                raise net.SourceError("unreachable", f"{done} of {total} bytes")
        return work / "source"

    def _youtube(self, eid: int, url: str, work: Path) -> Path:
        args = self.youtube.args(
            "--no-playlist", "-f", "bestaudio[ext=m4a]/bestaudio/best[height<=480]/best", "--no-part", "--no-mtime",
            "--match-filters", f"!is_live & duration<?{MAX_HOURS * 3600}", "--newline", "--progress",
            "--progress-template", "download:POD %(progress.downloaded_bytes)s %(progress.total_bytes)s "
            "%(progress.total_bytes_estimate)s", "-o", str(work / "source.%(ext)s"), "--", url)
        try:
            proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                                    stdin=subprocess.DEVNULL)
        except OSError as err:
            raise net.SourceError("youtube", str(err)) from None
        killer = threading.Timer(3600, proc.kill)
        killer.start()
        tail, last = [], 0.0
        try:
            for line in proc.stdout:
                m = re.match(r"POD (\d+) (\S+) (\S+)", line)
                if not m:
                    tail = [*tail, line][-8:]
                elif time.monotonic() - last > 1:
                    last = time.monotonic()
                    total = next((float(v) for v in m.groups()[1:] if re.fullmatch(r"[\d.]+", v)), 0)
                    self._progress(eid, int(m.group(1)) / total if total else 0)
            proc.wait()
        finally:
            killer.cancel()
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        files = [p for p in work.glob("source.*") if p.is_file()]
        if proc.returncode or not files:
            text = "".join(tail)
            raise net.SourceError("too_long" if "does not pass filter" in text else "youtube", text[-500:])
        return files[0]

    @staticmethod
    def _probe(path: Path, what: str) -> str:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", what, "-of",
                            "default=nw=1:nk=1", f"file:{path}"], capture_output=True, text=True, timeout=120, check=False)
        return r.stdout.strip().split("\n")[0]

    def _duration(self, path: Path) -> int:
        try:
            return int(float(self._probe(path, "format=duration")))
        except ValueError:
            return 0

    def _finish(self, src: Path, work: Path) -> Path:
        """MP3 stays as it is; AAC goes into an .m4a that can start playing at once; anything else becomes AAC."""
        codec = self._probe(src, "stream=codec_name")
        if not codec:
            raise net.SourceError("no_audio", "not an audio file")
        if codec == "mp3":
            return src.rename(work / "audio.mp3")
        out = work / "audio.m4a"
        how = ["-c:a", "copy"] if codec == "aac" else ["-c:a", "aac", "-b:a", "96k"]
        r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", f"file:{src}", "-vn", "-map", "0:a:0", *how,
                            "-movflags", "+faststart", str(out)], capture_output=True, text=True, timeout=7200, check=False)
        if r.returncode or not out.is_file():
            raise net.SourceError("failed", r.stderr[-300:])
        return out


# ------------------------------------------------------------------ web

def make_handler(folder: Path, store: Store, checker: Checker, dev: bool = False):
    claude = {"at": 0.0, "status": ""}

    def claude_status() -> str:
        if time.monotonic() - claude["at"] > 60 or not claude["status"]:
            claude["status"] = ai.claude_status(read_env(folder, "CLAUDE_CODE_OAUTH_TOKEN"))
            claude["at"] = time.monotonic()
        return claude["status"]

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        timeout = 120

        def log_message(self, *args) -> None:
            pass

        def _head(self, status: int, ctype: str, length: int, extra: dict | None = None, cache: str = "no-store"):
            self.send_response(status)
            for k, v in {"Content-Type": ctype, "Content-Length": str(length), "Cache-Control": cache,
                         "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", **(extra or {})}.items():
                self.send_header(k, v)
            self.end_headers()

        def _send(self, status: int, body: bytes, ctype: str = "text/plain; charset=utf-8", extra=None) -> None:
            self._head(status, ctype, len(body), extra)
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, data, status: int = 200) -> None:
            self._send(status, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def _allowed(self) -> bool:
            expected = read_env(folder, "HUB_SECRET")
            if not expected:
                return dev
            return hmac.compare_digest(self.headers.get("X-Hub-Secret", "").encode(), expected.encode())

        def _user(self) -> tuple[str, str, bool]:
            uid = (self.headers.get("X-Hub-User") or "").strip()[:64]
            if dev and not uid:
                return "dev", "Dev", True
            return uid, unquote(self.headers.get("X-Hub-Name") or "")[:100], self.headers.get("X-Hub-Admin") == "1"

        def _media(self, eid: int, download: bool) -> None:
            uid, _, admin = self._user()
            r = store.one("SELECT e.title, e.file FROM episodes e JOIN sources s ON s.id = e.source_id WHERE e.id = ? AND "
                          "e.state = 'ready' AND " + store.SEES, eid, admin, uid, uid)
            try:
                f = (store.lib / r["file"]).open("rb") if r else None
            except OSError:
                f = None
            if not f:
                return self._send(404, b"Not found")
            with f:
                size = os.fstat(f.fileno()).st_size
                start, end, extra = 0, size - 1, {"Accept-Ranges": "bytes"}
                m = re.fullmatch(r"bytes=(\d*)-(\d*)", (self.headers.get("Range") or "").strip())
                if m and (m.group(1) or m.group(2)):
                    if m.group(1):
                        start, end = int(m.group(1)), min(int(m.group(2) or size), size - 1)
                    else:
                        start = max(0, size - int(m.group(2)))
                    if start > end:
                        return self._head(416, "text/plain", 0, {"Content-Range": f"bytes */{size}"})
                    extra["Content-Range"] = f"bytes {start}-{end}/{size}"
                ext = r["file"].rsplit(".", 1)[-1]
                if download:
                    name = " ".join(re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", r["title"]).split())[:120]
                    extra["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(name or 'audio')}.{ext}"
                self._head(206 if "Content-Range" in extra else 200, TYPES.get(ext, "audio/mp4"), end - start + 1, extra,
                           "private, max-age=86400")
                if self.command == "HEAD":
                    return
                f.seek(start)
                left = end - start + 1
                try:
                    while left > 0 and (chunk := f.read(min(256 * 1024, left))):
                        self.wfile.write(chunk)
                        left -= len(chunk)
                except OSError:  # the player closed the connection
                    self.close_connection = True

        # --- reading
        def do_HEAD(self) -> None:
            self.do_GET()

        def do_GET(self) -> None:
            url = urlparse(self.path)
            if url.path == "/health":
                return self._send(200, b"ok")
            if not self._allowed():
                return self._send(403, b"Open this app from Pineapple Hub.")
            uid, name, admin = self._user()
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            if url.path in ("/", "/index.html"):
                return self._send(200, PAGE_FILE.read_bytes(), "text/html; charset=utf-8")
            if m := re.fullmatch(r"/media/(\d{1,12})", url.path):
                return self._media(int(m.group(1)), bool(q.get("dl")))
            try:
                if url.path == "/api/state":
                    store.met(uid, name)
                    waiting = store.one("SELECT COUNT(*) FROM episodes e JOIN sources s ON s.id = e.source_id WHERE "
                                        "e.state IN ('queued', 'downloading') AND " + store.SEES, admin, uid, uid)[0]
                    return self._json({"sources": store.sources(uid, admin), "playlists": store.playlists(uid, admin),
                                       "me": {"id": uid, "admin": admin}, "waiting": waiting,
                                       # the name may be of somebody else's channel
                                       "checking": checker.running and (checker.running if admin else "…")})
                if url.path == "/api/episodes":
                    return self._json(store.episodes(uid, admin, q))
                if m := re.fullmatch(r"/api/episodes/(\d{1,12})", url.path):
                    return self._json(store.episode(uid, admin, int(m.group(1))))
                if url.path == "/api/search":
                    return self._json({"podcasts": net.search_podcasts(q.get("q", ""))})
                if url.path == "/api/settings":
                    size = store.one("SELECT COALESCE(SUM(size), 0), COUNT(*) FROM episodes WHERE state = 'ready'")
                    pages = checker.ai_pages()
                    return self._json({
                        "check_at": store.setting("check_at"), "claude": store.setting("claude") == "1",
                        "claude_status": claude_status() if admin else "", "pages": pages,
                        "request": ai.build_prompt(pages) if pages else "", "used": size[0], "files": size[1],
                        "free": shutil.disk_usage(folder).free, "last": json.loads(store.setting("last_check") or "null")})
            except net.SourceError as err:
                return self._json({"error": err.code}, 502)
            except Problem as err:
                return self._json({"error": err.code}, err.status)
            except (ValueError, OverflowError):
                return self._json({"error": "bad_request"}, 400)
            return self._send(404, b"Not found")

        # --- changing
        def do_POST(self) -> None:
            self._write()

        do_PUT = do_DELETE = do_POST

        def _write(self) -> None:
            length = self.headers.get("Content-Length") or "0"
            if not length.isdigit() or int(length) > MAX_BODY:
                self.close_connection = True
                return self._json({"error": "too_big"}, 413)
            raw = self.rfile.read(int(length))
            if not self._allowed():
                return self._send(403, b"Open this app from Pineapple Hub.")
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self._json({"error": "bad_request"}, 415)  # also keeps other sites' forms out
            uid, name, admin = self._user()
            try:
                body = json.loads(raw or b"{}")
                if not uid or not isinstance(body, dict):
                    raise Problem("bad_request")
                return self._json(self._act(self.command, urlparse(self.path).path, body, uid, name, admin) or {"ok": True})
            except net.SourceError as err:
                return self._json({"error": err.code}, 422)
            except ai.ImportProblem as err:
                return self._json({"error": str(err)}, 422)
            except Problem as err:
                return self._json({"error": err.code}, err.status)
            except (ValueError, TypeError, OverflowError):
                return self._json({"error": "bad_request"}, 400)

        def _act(self, method: str, path: str, body: dict, uid: str, name: str, admin: bool):
            def only_admin():
                if not admin:
                    raise Problem("admin_only", 403)

            def auto_of(v) -> int:
                return min(20, max(0, int(v)))

            if (method, path) == ("POST", "/api/sources"):
                return checker.add(str(body.get("url") or ""), auto_of(body.get("auto", 3)), uid, name)
            if (method, path) == ("POST", "/api/check"):
                threading.Thread(target=checker.check_all, daemon=True).start()
                return None
            if (method, path) == ("POST", "/api/import"):
                return checker.import_answer(ai.parse_import(str(body.get("text") or "")), uid, name)
            if (method, path) == ("PUT", "/api/settings"):
                only_admin()
                if "check_at" in body:
                    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(body["check_at"])):
                        raise Problem("bad_time")
                    store.set_setting("check_at", body["check_at"])
                if "claude" in body:
                    store.set_setting("claude", "1" if body["claude"] else "0")
                return None
            if (method, path) == ("POST", "/api/playlists"):
                title = net.line_of(body.get("name"), 80)
                if not title:
                    raise Problem("no_name")
                pid = store.run("INSERT INTO playlists (user_id, name, created) VALUES (?, ?, ?)", uid, title, now_utc())
                if body.get("episode"):
                    store.playlist_add(uid, admin, pid, int(body["episode"]))
                return {"id": pid}

            m = re.fullmatch(r"/api/(sources|episodes|playlists)/(\d{1,12})(?:/([a-z]+))?", path)
            if not m:
                raise Problem("not_found", 404)
            what, oid, action = m.group(1), int(m.group(2)), m.group(3) or ""
            if what == "sources":
                src = store.source(oid, uid, admin)
                if src["kind"] == "videos":
                    raise Problem("not_found", 404)  # its videos are removed one by one
                if method == "POST" and action == "check":
                    new = checker.refresh(src)
                    after = store.source(oid)
                    store.auto_downloads(oid, after["auto"])
                    checker.wake.set()
                    return {"new": new, "error": after["error"]}
                if method == "PUT" and not action:
                    store.run("UPDATE sources SET auto = ? WHERE id = ?", auto_of(body["auto"]), oid)
                    store.auto_downloads(oid, auto_of(body["auto"]))
                    checker.wake.set()
                    return None
                if method == "DELETE" and not action:
                    if src["kind"] == "youtube":  # who gets here has it, or is the Admin
                        return store.delete_source(oid) if store.let_go("source_users", "source_id", oid, uid) else None
                    if not admin and src["added_by"] != uid:
                        raise Problem("not_yours", 403)
                    return store.delete_source(oid)
            if what == "episodes" and method == "POST":
                e = store.episode(uid, admin, oid)
                if action == "download":
                    store.queue(oid, uid)
                    checker.wake.set()
                    return None
                if action == "remove":
                    if e["kind"] == "videos":
                        return store.delete_video(oid) if store.let_go("video_users", "episode_id", oid, uid) else None
                    if not admin and not e["mine"] and e["got_by"] != uid:
                        raise Problem("not_yours", 403)
                    return store.remove_file(oid)
                if action == "favorite":
                    return store.set_state(uid, oid, favorite=now_utc() if body.get("on") else None)
                if action == "position":
                    pos = float(body["position"])
                    if not 0 <= pos < 1e6:
                        raise Problem("bad_request")
                    return store.set_state(uid, oid, position=pos, played=int(bool(body.get("played"))))
            if what == "playlists":
                store.playlist(uid, oid)
                if method == "PUT" and not action:
                    if "name" in body:
                        title = net.line_of(body["name"], 80)
                        if not title:
                            raise Problem("no_name")
                        store.run("UPDATE playlists SET name = ? WHERE id = ?", title, oid)
                    if "order" in body:
                        store.playlist_order(uid, oid, [int(i) for i in body["order"]])
                    return None
                if method == "DELETE" and not action:
                    store.run("DELETE FROM playlists WHERE id = ?", oid)
                    return None
                if method == "POST" and action == "add":
                    return store.playlist_add(uid, admin, oid, int(body["episode"]))
                if method == "POST" and action == "remove":
                    store.run("DELETE FROM playlist_items WHERE playlist_id = ? AND episode_id = ?", oid,
                              int(body["episode"]))
                    return None
            raise Problem("not_found", 404)

    return Handler


def main(argv: list[str]) -> None:
    args = [a for a in argv if not a.startswith("--")]
    if len(args) != 2:
        sys.exit("usage: app.py <app folder> <port> [--dev]")
    folder, port = Path(args[0]).expanduser().resolve(), int(args[1])
    folder.mkdir(parents=True, exist_ok=True)
    store, youtube, wake = Store(folder), YouTube(folder), threading.Event()
    checker = Checker(store, youtube, wake)
    threading.Thread(target=Downloader(store, youtube, wake).loop, daemon=True).start()
    threading.Thread(target=checker.loop, daemon=True).start()
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(folder, store, checker, "--dev" in argv))
    server.daemon_threads = True
    print(f"Podcasts on http://127.0.0.1:{port}, files in {store.lib}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main(sys.argv[1:])
