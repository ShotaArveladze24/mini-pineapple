import os
import secrets
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _bool(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


def _int_list(value: str) -> set[int]:
    out = set()
    for part in value.replace(" ", "").split(","):
        if part.lstrip("-").isdigit():
            out.add(int(part))
    return out


class Settings:
    def __init__(self) -> None:
        self.telegram_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
        self.telegram_enabled = _bool("TELEGRAM_ENABLED", True) and bool(self.telegram_token)
        self.allowed_chat_ids = _int_list(os.getenv("TELEGRAM_ALLOWED_CHAT_IDS", ""))
        self.app_password = os.getenv("APP_PASSWORD", "")
        self.tz = ZoneInfo(os.getenv("TZ_NAME", "Europe/Zurich").strip() or "Europe/Zurich")
        self.daily_digest_hour = int(os.getenv("DAILY_DIGEST_HOUR", "8") or 8)
        self.vaccine_remind_days = int(os.getenv("VACCINE_REMIND_DAYS", "14") or 14)
        # Weekly family digest: weekday 0=Monday … 6=Sunday
        self.family_digest_weekday = int(os.getenv("FAMILY_DIGEST_WEEKDAY", "6") or 6)
        self.family_digest_hour = int(os.getenv("FAMILY_DIGEST_HOUR", "18") or 18)
        # Set to true when the app is served over HTTPS (e.g. behind Cloudflare Tunnel)
        self.cookie_secure = _bool("COOKIE_SECURE", False)
        self.public_url = os.getenv("PUBLIC_URL", "").strip().rstrip("/")
        # Set by Pineapple Hub (Admin → Apps): when present, only requests coming through the hub are accepted
        # and the hub's login replaces APP_PASSWORD. Remove it to go back to the password login.
        self.hub_secret = os.getenv("HUB_SECRET", "").strip()

        data_dir = os.getenv("DATA_DIR", "").strip()
        self.data_dir = Path(data_dir) if data_dir else BASE_DIR / "data"
        self.photo_dir = self.data_dir / "photos"
        self.thumb_dir = self.data_dir / "thumbs"
        self.doc_dir = self.data_dir / "documents"
        self.todo_dir = self.data_dir / "todo_files"  # to-do attachments
        self.receipt_dir = self.data_dir / "receipts"  # scanned bills of the Finance section
        backup_dir = os.getenv("BACKUP_DIR", "").strip()
        self.backup_dir = Path(backup_dir) if backup_dir else self.data_dir / "backups"
        self.backup_hour = int(os.getenv("BACKUP_HOUR", "3") or 3)
        # Backups older than this many days are deleted (after every backup and on the backup schedule); the newest
        # backup of each kind is always kept
        self.backup_keep_days = max(1, int(os.getenv("BACKUP_KEEP_DAYS", "8") or 8))
        # Full archives written by deploy/backup.sh (also cleaned up by age)
        self.archive_dir = Path(os.getenv("ARCHIVE_DIR", "").strip() or BASE_DIR / "backups")
        for d in (self.data_dir, self.photo_dir, self.thumb_dir, self.doc_dir, self.todo_dir, self.receipt_dir, self.backup_dir):
            d.mkdir(parents=True, exist_ok=True)

        # Session secret persisted on disk so logins survive restarts
        key_file = self.data_dir / "secret_key"
        if not key_file.exists():
            key_file.write_text(secrets.token_hex(32))
        self.secret_key = key_file.read_text().strip()


settings = Settings()
