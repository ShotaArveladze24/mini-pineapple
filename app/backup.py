"""Local backups on the Raspberry Pi, and restoring them without overwriting anything.

* Data backup (every day): every table of the database, as gzipped JSON  -> data-YYYYMMDD-HHMMSS.json.gz
* Media backup (every week): photos, thumbnails, documents, to-do attachments  -> media-YYYYMMDD-HHMMSS.zip
* Clean-up: backups older than BACKUP_KEEP_DAYS (8) are deleted after every backup and on the backup schedule,
  except the newest one of each kind. Files uploaded for a restore are never deleted automatically.

Every record has a permanent unique id (uid). Restoring adds only the records and files that are missing:
anything that already exists is kept as it is, never overwritten.
"""

from __future__ import annotations

import asyncio
import gzip
import json
import logging
import re
import shutil
import threading
import zipfile
from datetime import date, datetime, timedelta
from pathlib import Path

from sqlalchemy import Date, DateTime, Integer, and_, select
from sqlalchemy.exc import IntegrityError

from . import services as svc
from .config import settings
from .db import Base, SessionLocal, new_uid
from .i18n import t

log = logging.getLogger(__name__)
FORMAT = "mini-pineapple-backup"
VERSION = 1
NAME_RX = re.compile(r"^(data|media)-(\d{8}-\d{6})(?:-[\w-]+)?\.(json\.gz|zip)$")
UPLOAD_RX = re.compile(r"^uploaded-\d{8}-\d{6}-[\w.-]+\.(json\.gz|zip)$")
ARCHIVE_RX = re.compile(r"^mini-pineapple_(\d{8}_\d{6})\.tar\.gz$")  # deploy/backup.sh
SKIP_KV = ("backup_",)  # backup bookkeeping stays out of the backups
_lock = threading.Lock()


def media_dirs() -> dict[str, Path]:
    return {"photos": settings.photo_dir, "thumbs": settings.thumb_dir, "documents": settings.doc_dir,
            "todo_files": settings.todo_dir, "receipts": settings.receipt_dir}


def _stamp() -> str:
    return svc.now().strftime("%Y%m%d-%H%M%S")


def _free_name(name: str) -> str:
    """Never replace an existing backup: add -2, -3… when a file with this name already exists."""
    stem, dot, ext = name.partition(".")
    n = 1
    while (settings.backup_dir / name).exists():
        n += 1
        name = f"{stem}-{n}{dot}{ext}"
    return name


# ---------------------------------------------------------------- listing

def list_backups() -> list[dict]:
    out = []
    for f in settings.backup_dir.iterdir() if settings.backup_dir.exists() else []:
        if not f.is_file():
            continue
        m = NAME_RX.match(f.name)
        uploaded = bool(UPLOAD_RX.match(f.name))
        if not m and not uploaded:
            continue
        kind = "data" if f.name.endswith(".json.gz") else "media"
        when = datetime.strptime(m[2], "%Y%m%d-%H%M%S") if m else datetime.fromtimestamp(f.stat().st_mtime)
        out.append({"name": f.name, "kind": kind, "when": when, "size": f.stat().st_size, "uploaded": uploaded,
                    "note": f.name.split(m[2], 1)[1].split(".", 1)[0].lstrip("-") if m else ""})
    return sorted(out, key=lambda b: b["when"], reverse=True)


def backup_path(name: str) -> Path:
    """The backup file with this name; refuses anything that is not a backup in the backup folder."""
    if not (NAME_RX.match(name) or UPLOAD_RX.match(name)):
        raise FileNotFoundError(name)
    path = settings.backup_dir / name
    if not path.is_file():
        raise FileNotFoundError(name)
    return path


def last_backup(kind: str) -> datetime | None:
    times = [b["when"] for b in list_backups() if b["kind"] == kind and not b["uploaded"]]
    return max(times) if times else None


def status() -> dict:
    with SessionLocal() as s:
        error = svc.kv_get(s, "backup_error")
        restore = json.loads(svc.kv_get(s, "backup_restore") or "{}")
        purge = json.loads(svc.kv_get(s, "backup_purge") or "{}")
    free = shutil.disk_usage(settings.backup_dir).free
    return {"last_data": last_backup("data"), "last_media": last_backup("media"), "error": error, "restore": restore,
            "free": free, "dir": str(settings.backup_dir), "hour": settings.backup_hour,
            "keep_days": settings.backup_keep_days, "purge": purge}


def _set_kv(key: str, value: str) -> None:
    with SessionLocal() as s:
        svc.kv_set(s, key, value)


# ---------------------------------------------------------------- making backups

def _ser(v):
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    return v


def export_data() -> dict:
    tables = {}
    with SessionLocal() as s:  # one read transaction: a consistent snapshot
        for table in Base.metadata.sorted_tables:
            rows = [dict(r) for r in s.execute(table.select()).mappings()]
            if table.name == "kv":
                rows = [r for r in rows if not r["key"].startswith(SKIP_KV)]
            tables[table.name] = [{k: _ser(v) for k, v in r.items()} for r in rows]
    return {"format": FORMAT, "version": VERSION, "kind": "data", "created": svc.now().isoformat(), "tables": tables}


def make_data_backup(note: str = "") -> Path:
    with _lock:
        data = export_data()
        name = _free_name(f"data-{_stamp()}{'-' + note if note else ''}.json.gz")
        tmp = settings.backup_dir / (name + ".part")
        with gzip.open(tmp, "wt", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
        path = tmp.replace(settings.backup_dir / name)
        log.info("Data backup written: %s (%d KB)", name, path.stat().st_size // 1024)
    purge_old()  # after every completed backup
    return path


def _media_files():
    for top, root in media_dirs().items():
        if root.exists():
            for f in sorted(root.rglob("*")):
                if f.is_file() and not f.name.endswith(".part"):
                    yield f, f"{top}/{f.relative_to(root).as_posix()}"


def make_media_backup() -> Path:
    with _lock:
        files = list(_media_files())
        size = sum(f.stat().st_size for f, _ in files)
        free = shutil.disk_usage(settings.backup_dir).free
        if free < size * 1.1 + 200 * 1024 * 1024:
            raise OSError(t("Not enough free space for the media backup: {need} MB needed, {free} MB free",
                            need=size // 2**20 + 200, free=free // 2**20))
        name = _free_name(f"media-{_stamp()}.zip")
        tmp = settings.backup_dir / (name + ".part")
        # photos and most documents are already compressed: store them as they are (fast on the Pi)
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED, allowZip64=True, strict_timestamps=False) as z:
            z.writestr("manifest.json", json.dumps({"format": FORMAT, "version": VERSION, "kind": "media",
                                                    "created": svc.now().isoformat(), "files": len(files)}))
            for f, arc in files:
                z.write(f, arc)
        path = tmp.replace(settings.backup_dir / name)
        log.info("Media backup written: %s (%d files, %d MB)", name, len(files), path.stat().st_size // 2**20)
    purge_old()  # after every completed backup
    return path


def _archives() -> list[dict]:
    """The full archives of deploy/backup.sh (database + photos, .tar.gz), newest first."""
    out = []
    for d in {settings.archive_dir, settings.backup_dir}:
        for f in d.glob("mini-pineapple_*.tar.gz") if d.exists() else []:
            m = ARCHIVE_RX.match(f.name)
            if m and f.is_file():
                out.append({"path": f, "when": datetime.strptime(m[1], "%Y%m%d_%H%M%S")})
    return sorted(out, key=lambda a: a["when"], reverse=True)


def purge_old(current: datetime | None = None) -> list[str]:
    """Deletes the backups older than BACKUP_KEEP_DAYS days: the app's data and media backups and the archives of
    deploy/backup.sh. The newest of each kind always stays (so a long pause in backups never leaves none), and files
    uploaded for a restore are never deleted automatically. Returns the names deleted."""
    current = current or svc.now()
    cutoff = current - timedelta(days=settings.backup_keep_days)
    removed: list[str] = []
    with _lock:
        for kind in ("data", "media"):
            auto = [b for b in list_backups() if b["kind"] == kind and not b["uploaded"]]
            for b in auto[1:]:
                if b["when"] < cutoff:
                    (settings.backup_dir / b["name"]).unlink(missing_ok=True)
                    removed.append(b["name"])
        for a in _archives()[1:]:
            if a["when"] < cutoff:
                a["path"].unlink(missing_ok=True)
                removed.append(a["path"].name)
        for part in settings.backup_dir.glob("*.part"):  # leftovers of an interrupted backup
            if part.stat().st_mtime < (datetime.now() - timedelta(hours=6)).timestamp():
                part.unlink(missing_ok=True)
    info = {"checked": current.isoformat(timespec="seconds"), "days": settings.backup_keep_days}
    try:
        with SessionLocal() as s:
            before = json.loads(svc.kv_get(s, "backup_purge") or "{}")
            info["last_at"], info["last_removed"] = before.get("last_at"), before.get("last_removed", 0)
            if removed:
                info["last_at"], info["last_removed"] = info["checked"], len(removed)
            svc.kv_set(s, "backup_purge", json.dumps(info))
    except Exception:  # the clean-up itself is done; only its note failed
        log.exception("Could not record the backup clean-up")
    if removed:
        log.info("Backup clean-up: deleted %d older than %d days: %s", len(removed), settings.backup_keep_days,
                 ", ".join(removed))
    return removed


def run_due(current: datetime | None = None) -> list[str]:
    """Daily data backup and weekly media backup, from the configured hour (03:00 by default)."""
    current = current or svc.now()
    done = []
    if current.hour < settings.backup_hour:
        return done
    try:
        last = last_backup("data")
        if not last or last.date() < current.date():
            done.append(make_data_backup().name)
        last = last_backup("media")
        if not last or current - last >= timedelta(days=6, hours=20):
            done.append(make_media_backup().name)
        if done:
            _set_kv("backup_error", "")
    except Exception as exc:
        log.exception("Backup failed")
        _set_kv("backup_error", f"{current:%d/%m/%Y %H:%M} · {exc}")
    try:
        purge_old(current)  # the scheduled clean-up, also when no backup was due
    except OSError:
        log.exception("Backup clean-up failed")
    return done


async def backup_loop() -> None:
    await asyncio.sleep(90)
    while True:
        try:
            await asyncio.to_thread(run_due)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Backup loop error")
        await asyncio.sleep(600)


# ---------------------------------------------------------------- restoring

def _deser(col, v):
    if v is None:
        return None
    if isinstance(col.type, DateTime) and isinstance(v, str):
        return datetime.fromisoformat(v)
    if isinstance(col.type, Date) and isinstance(v, str):
        return date.fromisoformat(v[:10])
    return v


def _self_ordered(rows: list[dict], fk_name: str) -> list[dict]:
    """Rows of a self-referencing table (folders inside folders): parents before children."""
    by_id = {r["id"]: r for r in rows}
    depth: dict = {}

    def d(r, seen=()):
        if r["id"] in depth:
            return depth[r["id"]]
        parent = by_id.get(r.get(fk_name))
        depth[r["id"]] = 0 if parent is None or parent["id"] in seen else d(parent, seen + (r["id"],)) + 1
        return depth[r["id"]]

    return sorted(rows, key=lambda r: (d(r), r["id"]))


def _unique_match(s, table, vals):
    """An existing row with the same value in a unique column (e.g. a label or playlist with the same name)."""
    groups = [[c] for c in table.columns if c.unique and c.name != "uid" and not c.primary_key]
    groups += [list(con.columns) for con in table.constraints if con.__class__.__name__ == "UniqueConstraint"]
    for cols in groups:
        if all(vals.get(c.name) is not None for c in cols):
            row = s.execute(select(table).where(and_(*[c == vals[c.name] for c in cols]))).mappings().first()
            if row:
                return row
    return None


def restore_data(data: dict) -> dict:
    """Add the records of a data backup that are missing here. Existing records are never changed."""
    if data.get("format") != FORMAT or data.get("kind") != "data":
        raise ValueError(t("This is not a Mini Pineapple data backup"))
    report = {"added": 0, "kept": 0, "skipped": 0, "tables": {}}
    with SessionLocal() as s:
        idmap: dict[str, dict] = {}
        for table in Base.metadata.sorted_tables:
            rows = data["tables"].get(table.name) or []
            if not rows:
                continue
            pk = list(table.primary_key.columns)
            auto = len(pk) == 1 and pk[0].name == "id" and isinstance(pk[0].type, Integer)
            fks = [(c, fk.column.table.name) for c in table.columns for fk in c.foreign_keys]
            self_fk = next((c.name for c, ref in fks if ref == table.name), None)
            if self_fk:
                rows = _self_ordered(rows, self_fk)
            have = {u: p for u, p in s.execute(select(table.c.uid, pk[0])) if u} if "uid" in table.c else {}
            m = idmap.setdefault(table.name, {})
            added = kept = skipped = 0
            singleton = table.name == "baby_profile" and s.execute(select(pk[0])).first() is not None
            for row in rows:
                vals = {c.name: _deser(c, row[c.name]) for c in table.columns if c.name in row}
                uid = vals.get("uid")
                if uid and uid in have:  # already here: keep ours
                    m[row.get(pk[0].name)] = have[uid]
                    kept += 1
                    continue
                if table.name == "kv" and str(vals.get("key", "")).startswith(SKIP_KV):
                    continue
                if singleton:  # one baby profile: keep the current one
                    m[row.get("id")] = s.execute(select(pk[0])).scalar()
                    kept += 1
                    continue
                if not auto:  # natural keys (settings, Telegram chats): add only if missing
                    if s.execute(select(table).where(and_(*[c == vals.get(c.name) for c in pk]))).first():
                        kept += 1
                        continue
                    vals["uid"] = uid or new_uid()
                    with s.begin_nested():
                        s.execute(table.insert().values(**vals))
                    added += 1
                    continue
                ok = True
                for col, ref in fks:  # point to the records' ids in this database
                    v = vals.get(col.name)
                    if v is None:
                        continue
                    new = idmap.get(ref, {}).get(v)
                    if new is None:
                        if col.nullable:
                            vals[col.name] = None
                        else:
                            ok = False
                            break
                    else:
                        vals[col.name] = new
                if not ok:  # its parent record is missing from the backup
                    skipped += 1
                    continue
                old_id = vals.pop("id", None)
                vals["uid"] = uid or new_uid()
                try:
                    with s.begin_nested():
                        res = s.execute(table.insert().values(**vals))
                    m[old_id] = res.inserted_primary_key[0]
                    have[vals["uid"]] = m[old_id]
                    added += 1
                except IntegrityError:  # same name already here: keep ours, attach the backup's children to it
                    match = _unique_match(s, table, vals)
                    if match is not None:
                        m[old_id] = match["id"]
                        kept += 1
                    else:
                        skipped += 1
            report["added"] += added
            report["kept"] += kept
            report["skipped"] += skipped
            if added or skipped:
                report["tables"][table.name] = {"added": added, "kept": kept, "skipped": skipped}
        s.commit()
        report["missing_files"] = _missing_files(s)
    return report


def _missing_files(s) -> int:
    from .models import Document, Expense, Photo, TodoAttachment

    n = 0
    for model, root in ((Photo, settings.photo_dir), (Document, settings.doc_dir), (TodoAttachment, settings.todo_dir),
                        (Expense, settings.receipt_dir)):
        for (rel,) in s.execute(select(model.filename)):
            if rel and not (root / rel).is_file():
                n += 1
    return n


def restore_media(path: Path) -> dict:
    """Copy the files of a media backup that are missing here. Existing files are never overwritten."""
    roots = {k: v.resolve() for k, v in media_dirs().items()}
    report = {"added": 0, "kept": 0, "skipped": 0}
    with zipfile.ZipFile(path) as z:
        try:
            manifest = json.loads(z.read("manifest.json"))
        except KeyError:
            manifest = {}
        if manifest.get("format") != FORMAT or manifest.get("kind") != "media":
            raise ValueError(t("This is not a Mini Pineapple media backup"))
        todo_list = []
        for info in z.infolist():
            if info.is_dir() or info.filename == "manifest.json":
                continue
            top, _, rel = info.filename.partition("/")
            root = roots.get(top)
            dest = (root / rel).resolve() if root and rel else None
            if dest is None or root not in dest.parents:  # unknown folder or a path that leaves it
                report["skipped"] += 1
                continue
            if dest.exists():
                report["kept"] += 1
                continue
            todo_list.append((info, dest))
        need = sum(i.file_size for i, _ in todo_list)
        free = shutil.disk_usage(settings.data_dir).free
        if need > free - 100 * 1024 * 1024:
            raise OSError(t("Not enough free space: {need} MB needed, {free} MB free", need=need // 2**20, free=free // 2**20))
        for info, dest in todo_list:
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_name(dest.name + ".part")
            with z.open(info) as src, open(tmp, "wb") as out:
                shutil.copyfileobj(src, out, 1024 * 1024)
            tmp.replace(dest)
            report["added"] += 1
    return report


def restore(name: str) -> dict:
    """Restore one backup file (data or media). A data backup of the current state is made first."""
    path = backup_path(name)
    if name.endswith(".json.gz"):
        with gzip.open(path, "rt", encoding="utf-8") as f:
            data = json.load(f)
        if data.get("format") != FORMAT or data.get("kind") != "data":
            raise ValueError(t("This is not a Mini Pineapple data backup"))
        make_data_backup("before-restore")
        with _lock:
            report = restore_data(data)
            from . import todo

            with SessionLocal() as s:
                todo.sync_calendar(s)  # restored tasks and calendar entries agree again
        report["kind"] = "data"
    else:
        with _lock:
            report = restore_media(path)
        report["kind"] = "media"
    report.update(name=name, at=svc.now().isoformat(timespec="minutes"))
    _set_kv("backup_restore", json.dumps(report))
    return report


def save_upload(fileobj, original_name: str) -> str:
    """Store an uploaded backup file in the backup folder (checked, not restored yet)."""
    from .extras import safe_name

    low = original_name.lower()
    ext = ".json.gz" if low.endswith(".json.gz") else ".zip" if low.endswith(".zip") else ""
    if not ext:
        raise ValueError(t("Choose a .json.gz (data) or .zip (media) backup file"))
    base = re.sub(r"[^\w.-]+", "_", safe_name(original_name[: -len(ext)]))[:60] or "backup"
    name = _free_name(f"uploaded-{_stamp()}-{base}{ext}")
    dest = settings.backup_dir / name
    tmp = dest.with_name(name + ".part")
    with open(tmp, "wb") as out:
        shutil.copyfileobj(fileobj, out, 1024 * 1024)
    try:
        if ext == ".zip":
            with zipfile.ZipFile(tmp) as z:
                ok = json.loads(z.read("manifest.json")).get("format") == FORMAT
        else:
            with gzip.open(tmp, "rt", encoding="utf-8") as f:
                ok = f.read(200).find(FORMAT) >= 0
    except Exception:
        ok = False
    if not ok:
        tmp.unlink(missing_ok=True)
        raise ValueError(t("This file is not a Mini Pineapple backup"))
    tmp.replace(dest)
    return name
