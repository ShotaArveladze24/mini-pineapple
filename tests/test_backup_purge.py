"""Backups older than BACKUP_KEEP_DAYS (8) are deleted after every backup and on the backup schedule.

    .venv/bin/python tests/test_backup_purge.py   (or python -m pytest tests)
"""
import gzip
import json
import os
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

DATA = Path(tempfile.mkdtemp(prefix="mini-purge-"))
ARCHIVES = DATA / "archives"
ARCHIVES.mkdir()
os.environ.update(DATA_DIR=str(DATA), ARCHIVE_DIR=str(ARCHIVES), TELEGRAM_ENABLED="false", HUB_SECRET="local-test",
                  APP_PASSWORD="x", BACKUP_HOUR="3")
os.environ.pop("BACKUP_DIR", None)
os.environ.pop("BACKUP_KEEP_DAYS", None)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app import backup, services as svc  # noqa: E402
from app.config import settings  # noqa: E402
from app.db import SessionLocal, init_db  # noqa: E402
from app.main import app  # noqa: E402

init_db()

NOW = datetime(2026, 12, 17, 9, 0, 0)


def touch(name: str, days_ago: float, folder: Path | None = None) -> str:
    when = NOW - timedelta(days=days_ago)
    folder = folder or settings.backup_dir
    if "{}" in name:
        name = name.format(when.strftime("%Y%m%d-%H%M%S" if folder == settings.backup_dir else "%Y%m%d_%H%M%S"))
    path = folder / name
    path.write_bytes(gzip.compress(b"{}") if name.endswith(".gz") else b"PK")
    os.utime(path, (when.timestamp(), when.timestamp()))
    return name


def names(folder: Path) -> set[str]:
    return {f.name for f in folder.iterdir() if f.is_file()}


def test_purge():
    assert settings.backup_keep_days == 8
    keep = {touch("data-{}.json.gz", d) for d in (0.2, 3, 7.9)}
    old = {touch("data-{}.json.gz", d) for d in (8.1, 12, 30)}
    old.add(touch("data-{}-before-restore.json.gz", 9))
    keep.add(touch("media-{}.zip", 5))
    old.add(touch("media-{}.zip", 12))
    keep.add(touch("uploaded-20261101-120000-old.json.gz", 46))   # uploaded for a restore: never automatic
    keep.add(touch("notes.txt", 50))                               # not a backup: never touched
    arch_keep = {touch("mini-pineapple_{}.tar.gz", d, ARCHIVES) for d in (2, 7)}
    arch_old = {touch("mini-pineapple_{}.tar.gz", d, ARCHIVES) for d in (9, 12)}

    removed = backup.purge_old(NOW)
    assert set(removed) == old | arch_old, sorted(set(removed) ^ (old | arch_old))
    assert names(settings.backup_dir) == keep
    assert names(ARCHIVES) == arch_keep
    with SessionLocal() as s:
        info = json.loads(svc.kv_get(s, "backup_purge"))
    assert info["last_removed"] == len(old | arch_old) and info["days"] == 8 and info["last_at"].startswith("2026-12-17")

    # Nothing more to delete: the last clean-up that deleted something is still shown
    assert backup.purge_old(NOW) == []
    with SessionLocal() as s:
        assert json.loads(svc.kv_get(s, "backup_purge"))["last_removed"] == len(old | arch_old)

    # After a long pause in backups the newest of each kind still stays
    later = NOW + timedelta(days=60)
    backup.purge_old(later)
    left = names(settings.backup_dir)
    newest_data = max((n for n in keep if n.startswith("data-")))
    assert left == {newest_data, *(n for n in keep if n.startswith(("media-", "uploaded-", "notes")))}, left
    assert len(names(ARCHIVES)) == 1


def test_after_backup_and_on_schedule():
    for f in settings.backup_dir.iterdir():
        f.unlink()
    old = touch("data-{}.json.gz", 10, settings.backup_dir)
    # A backup made now (button or schedule) cleans up as soon as it is written
    path = backup.make_data_backup()
    assert path.exists() and old not in names(settings.backup_dir)
    # The schedule cleans up even when no backup is due (one was already made today)
    old2 = touch("data-{}.json.gz", 11, settings.backup_dir)
    real_now = svc.now()
    backup.run_due(real_now.replace(hour=max(real_now.hour, 3)))
    assert old2 not in names(settings.backup_dir)


def test_page():
    with TestClient(app) as c:
        from app import i18n
        i18n.set_site_language("en")
        page = c.get("/backups", headers={"X-Hub-Secret": "local-test", "X-Hub-User": "tg-1", "X-Hub-Name": "T"}).text
        assert "Backups older than 8 days are deleted automatically" in page, page[:500]
        assert "Last clean-up:" in page


if __name__ == "__main__":
    test_purge()
    test_after_backup_and_on_schedule()
    test_page()
    print("ALL OK")
