"""The list of documents (SQLite). The PDFs themselves are files: <data>/files/<owner>/<filename>."""

from __future__ import annotations

import re
import sqlite3
import threading
import unicodedata
from datetime import datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner TEXT NOT NULL,
    filename TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    place TEXT NOT NULL DEFAULT '',
    lat REAL,
    lon REAL,
    pages INTEGER NOT NULL,
    size INTEGER NOT NULL,
    mode TEXT NOT NULL,
    quality TEXT NOT NULL,
    created TEXT NOT NULL,
    taken_at TEXT,
    UNIQUE (owner, filename)
);
CREATE INDEX IF NOT EXISTS documents_owner ON documents (owner, created);
"""

FIELDS = ("id", "filename", "title", "tags", "notes", "place", "lat", "lon", "pages", "size", "mode", "quality",
          "created", "taken_at")


def clean_tags(value) -> list[str]:
    """Tags from a list or a comma-separated text: trimmed, lower case, no duplicates, at most 20."""
    if isinstance(value, str):
        value = value.split(",")
    out = []
    for tag in value or []:
        tag = re.sub(r"\s+", " ", str(tag)).strip().lower().lstrip("#")[:40]
        if tag and tag not in out:
            out.append(tag)
    return out[:20]


def slug(text: str, limit: int = 60) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-").lower()
    return text[:limit].strip("-")


def filename_for(when: datetime, title: str) -> str:
    name = when.strftime("%Y-%m-%d_%H-%M-%S")
    s = slug(title)
    return f"{name}_{s}.pdf" if s else f"{name}.pdf"


def _row(row) -> dict:
    doc = dict(zip(FIELDS, row))
    doc["tags"] = [t for t in doc["tags"].strip(",").split(",") if t]
    return doc


class Store:
    def __init__(self, data_dir: Path):
        self.data = Path(data_dir)
        (self.data / "files").mkdir(parents=True, exist_ok=True)
        (self.data / "thumbs").mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.db = sqlite3.connect(self.data / "docscan.db", check_same_thread=False)
        self.db.executescript(SCHEMA)

    def owner_dir(self, owner: str) -> Path:
        path = self.data / "files" / re.sub(r"[^a-z0-9-]", "_", owner)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def path(self, owner: str, doc: dict) -> Path:
        return self.owner_dir(owner) / doc["filename"]

    def thumb_path(self, doc_id: int) -> Path:
        return self.data / "thumbs" / f"{doc_id}.jpg"

    def free_name(self, owner: str, name: str) -> str:
        base, n = name[:-4], 1
        while (self.owner_dir(owner) / name).exists():
            n += 1
            name = f"{base}-{n}.pdf"
        return name

    def add(self, owner: str, pdf: bytes, thumb: bytes, *, when: datetime, title: str, tags: list[str], notes: str,
            place: str, lat, lon, pages: int, mode: str, quality: str, taken_at: datetime | None) -> dict:
        with self.lock:
            name = self.free_name(owner, filename_for(when, title))
            path = self.owner_dir(owner) / name
            path.write_bytes(pdf)
            cur = self.db.execute(
                "INSERT INTO documents (owner, filename, title, tags, notes, place, lat, lon, pages, size, mode, "
                "quality, created, taken_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (owner, name, title, "," + ",".join(tags) + "," if tags else "", notes, place, lat, lon, pages,
                 len(pdf), mode, quality, when.isoformat(timespec="seconds"),
                 taken_at.isoformat(timespec="seconds") if taken_at else None))
            self.db.commit()
            self.thumb_path(cur.lastrowid).write_bytes(thumb)
        return self.get(owner, cur.lastrowid)

    def get(self, owner: str, doc_id: int) -> dict | None:
        row = self.db.execute(f"SELECT {', '.join(FIELDS)} FROM documents WHERE owner = ? AND id = ?",
                              (owner, doc_id)).fetchone()
        return _row(row) if row else None

    def list(self, owner: str, query: str = "", tag: str = "", limit: int = 500) -> list[dict]:
        sql = f"SELECT {', '.join(FIELDS)} FROM documents WHERE owner = ?"
        args: list = [owner]
        if tag:
            sql += " AND tags LIKE ?"
            args.append(f"%,{tag.lower()},%")
        for word in query.lower().split()[:5]:
            sql += " AND (lower(title) LIKE ? OR tags LIKE ? OR lower(notes) LIKE ? OR lower(place) LIKE ? " \
                   "OR filename LIKE ?)"
            args += [f"%{word}%"] * 5
        sql += " ORDER BY created DESC, id DESC LIMIT ?"
        args.append(limit)
        return [_row(r) for r in self.db.execute(sql, args)]

    def tags(self, owner: str) -> list[dict]:
        counts: dict[str, int] = {}
        for (tags,) in self.db.execute("SELECT tags FROM documents WHERE owner = ?", (owner,)):
            for tag in tags.strip(",").split(","):
                if tag:
                    counts[tag] = counts.get(tag, 0) + 1
        return [{"tag": t, "count": n} for t, n in sorted(counts.items(), key=lambda x: (-x[1], x[0]))]

    def update(self, owner: str, doc_id: int, *, title: str, tags: list[str], notes: str, place: str, lat, lon,
               filename: str) -> dict:
        with self.lock:
            self.db.execute(
                "UPDATE documents SET title = ?, tags = ?, notes = ?, place = ?, lat = ?, lon = ?, filename = ? "
                "WHERE owner = ? AND id = ?",
                (title, "," + ",".join(tags) + "," if tags else "", notes, place, lat, lon, filename, owner, doc_id))
            self.db.commit()
        return self.get(owner, doc_id)

    def set_size(self, doc_id: int, size: int) -> None:
        with self.lock:
            self.db.execute("UPDATE documents SET size = ? WHERE id = ?", (size, doc_id))
            self.db.commit()

    def set_file(self, owner: str, doc_id: int, *, pages: int, size: int) -> dict:
        with self.lock:
            self.db.execute("UPDATE documents SET pages = ?, size = ? WHERE owner = ? AND id = ?",
                            (pages, size, owner, doc_id))
            self.db.commit()
        return self.get(owner, doc_id)

    def set_look(self, owner: str, doc_id: int, *, quality: str, mode: str) -> dict:
        with self.lock:
            self.db.execute("UPDATE documents SET quality = ?, mode = ? WHERE owner = ? AND id = ?",
                            (quality, mode, owner, doc_id))
            self.db.commit()
        return self.get(owner, doc_id)

    def delete(self, owner: str, doc_id: int) -> bool:
        doc = self.get(owner, doc_id)
        if not doc:
            return False
        with self.lock:
            self.db.execute("DELETE FROM documents WHERE owner = ? AND id = ?", (owner, doc_id))
            self.db.commit()
            self.path(owner, doc).unlink(missing_ok=True)
            self.thumb_path(doc_id).unlink(missing_ok=True)
        return True
