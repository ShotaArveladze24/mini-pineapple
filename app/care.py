"""Feeding, sleep, diapers, pumping (merged from the BabyBot project)."""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import services as svc
from .config import settings
from .models import CareEvent, StockItem

FEED_LABELS = {
    "breast_left": "🤱 Breast left", "breast_right": "🤱 Breast right",
    "bottle_formula": "🍼 Bottle (formula)", "bottle_breastmilk": "🍼 Bottle (breast milk)", "solids": "🥣 Solids",
}
DIAPER_LABELS = {"wet": "💧 Wet", "dirty": "💩 Dirty", "both": "💧💩 Both"}
KIND_ICONS = {"feed": "🍼", "diaper": "🧷", "sleep": "😴", "pump": "🥛"}

OFFSET_RE = re.compile(r"^-(?:(\d+)h)?(?:(\d+)m?)?$")


def parse_when_token(token: str) -> datetime | None:
    """'@14:30' (today, or yesterday if in the future) or '-20m' / '-1h30m' / '-45'."""
    token = token.strip().lower()
    current = svc.now().replace(second=0)
    if token.startswith("@"):
        t = svc.parse_time(token[1:])
        dt = current.replace(hour=t.hour, minute=t.minute)
        return dt - timedelta(days=1) if dt > current + timedelta(minutes=5) else dt
    m = OFFSET_RE.match(token)
    if m and (m.group(1) or m.group(2)):
        return current - timedelta(hours=int(m.group(1) or 0), minutes=int(m.group(2) or 0))
    return None


def split_when(args: list[str]) -> tuple[datetime | None, list[str]]:
    """Pull an optional time token out of command arguments."""
    rest, when = [], None
    for a in args:
        w = parse_when_token(a) if (a.startswith("@") or a.startswith("-")) else None
        if w is not None and when is None:
            when = w
        else:
            rest.append(a)
    return when, rest


def fmt_duration(minutes: float) -> str:
    minutes = int(round(minutes))
    h, m = divmod(minutes, 60)
    return f"{h} h {m:02d} min" if h else f"{m} min"


def ago(dt: datetime) -> str:
    mins = (svc.now() - dt).total_seconds() / 60
    return "just now" if mins < 1 else fmt_duration(mins) + " ago"


# ---------------------------------------------------------------- logging

def _add(s: Session, **kw) -> CareEvent:
    ev = CareEvent(**kw)
    s.add(ev)
    s.commit()
    return ev


def running(s: Session, kind: str) -> CareEvent | None:
    return s.scalar(
        select(CareEvent).where(CareEvent.kind == kind, CareEvent.end_at.is_(None))
        .order_by(CareEvent.start_at.desc()).limit(1)
    )


def stop_running(s: Session, kind: str, at: datetime | None = None) -> CareEvent | None:
    ev = running(s, kind)
    if ev:
        ev.end_at = max(at or svc.now(), ev.start_at)
        s.commit()
    return ev


def start_breast(s: Session, side: str, at: datetime | None = None, source: str = "web") -> CareEvent:
    at = at or svc.now()
    prev = running(s, "feed")
    if prev:  # switching sides ends the previous side
        prev.end_at = max(at, prev.start_at)
    return _add(s, kind="feed", detail=f"breast_{side}", start_at=at, end_at=None, source=source)


def log_breast(s: Session, side: str, minutes: int, at: datetime | None = None, source: str = "web") -> CareEvent:
    start = (at or svc.now()) - (timedelta(minutes=minutes) if at is None else timedelta())
    return _add(s, kind="feed", detail=f"breast_{side}", start_at=start, end_at=start + timedelta(minutes=minutes), source=source)


def log_bottle(s: Session, ml: int, milk: str = "formula", at: datetime | None = None, notes: str = "", source: str = "web") -> CareEvent:
    at = at or svc.now()
    detail = "bottle_breastmilk" if milk in ("breastmilk", "expressed", "e", "m", "maternal") else "bottle_formula"
    return _add(s, kind="feed", detail=detail, start_at=at, end_at=at, amount_ml=ml, notes=notes, source=source)


def log_diaper(s: Session, kind: str, at: datetime | None = None, notes: str = "", source: str = "web") -> CareEvent:
    kind = {"pipi": "wet", "pee": "wet", "poo": "dirty", "cacca": "dirty", "entrambi": "both"}.get(kind, kind)
    if kind not in DIAPER_LABELS:
        kind = "wet"
    at = at or svc.now()
    ev = _add(s, kind="diaper", detail=kind, start_at=at, end_at=at, notes=notes, source=source)
    for item in s.scalars(select(StockItem).where(StockItem.consume_on == "diaper")):
        item.quantity = max(item.quantity - 1, 0)
    s.commit()
    return ev


def start_sleep(s: Session, at: datetime | None = None, source: str = "web") -> CareEvent:
    stop_running(s, "sleep", at)
    return _add(s, kind="sleep", start_at=at or svc.now(), end_at=None, source=source)


def log_pump(s: Session, ml: int, at: datetime | None = None, source: str = "web") -> CareEvent:
    at = at or svc.now()
    return _add(s, kind="pump", start_at=at, end_at=at, amount_ml=ml, source=source)


# ---------------------------------------------------------------- status & summaries

def last(s: Session, kind: str, detail_prefix: str = "") -> CareEvent | None:
    q = select(CareEvent).where(CareEvent.kind == kind)
    if detail_prefix:
        q = q.where(CareEvent.detail.startswith(detail_prefix))
    return s.scalar(q.order_by(CareEvent.start_at.desc()).limit(1))


def status(s: Session) -> dict:
    feed = last(s, "feed")
    breast = last(s, "feed", "breast_")
    diaper = last(s, "diaper")
    sleep = last(s, "sleep")
    next_side = None
    if breast:
        next_side = "right" if breast.detail == "breast_left" else "left"
    return {
        "feed": feed, "breast": breast, "next_side": next_side, "diaper": diaper,
        "dirty": last(s, "diaper", "dirty") or None,
        "sleep": sleep, "sleeping": bool(sleep and sleep.end_at is None),
        "feeding": running(s, "feed"),
    }


def events_between(s: Session, start: datetime, end: datetime) -> list[CareEvent]:
    return list(s.scalars(
        select(CareEvent).where(CareEvent.start_at >= start, CareEvent.start_at < end).order_by(CareEvent.start_at.desc())
    ))


def _overlap_minutes(ev: CareEvent, start: datetime, end: datetime) -> float:
    a = max(ev.start_at, start)
    b = min(ev.end_at or svc.now(), end)
    return max((b - a).total_seconds() / 60, 0)


def day_summary(s: Session, day_start: datetime) -> dict:
    day_end = day_start + timedelta(days=1)
    evs = events_between(s, day_start - timedelta(hours=14), day_end)  # sleep may start the evening before
    in_day = [e for e in evs if e.start_at >= day_start]
    feeds = [e for e in in_day if e.kind == "feed"]
    breast = [e for e in feeds if e.detail.startswith("breast")]
    diapers = [e for e in in_day if e.kind == "diaper"]
    return {
        "feeds": len(feeds),
        "breast_minutes": sum(_overlap_minutes(e, day_start, day_end) for e in breast if e.end_at),
        "bottle_ml": sum(e.amount_ml or 0 for e in feeds if e.detail.startswith("bottle")),
        "bottles": sum(1 for e in feeds if e.detail.startswith("bottle")),
        "diapers": len(diapers),
        "wet": sum(1 for e in diapers if e.detail in ("wet", "both")),
        "dirty": sum(1 for e in diapers if e.detail in ("dirty", "both")),
        "sleep_minutes": sum(_overlap_minutes(e, day_start, day_end) for e in evs if e.kind == "sleep"),
        "pumped_ml": sum(e.amount_ml or 0 for e in in_day if e.kind == "pump"),
    }


def week_summaries(s: Session, days: int = 7) -> list[tuple[datetime, dict]]:
    today0 = datetime.combine(svc.today(), datetime.min.time())
    return [(today0 - timedelta(days=i), day_summary(s, today0 - timedelta(days=i))) for i in range(days)]


def describe(ev: CareEvent) -> str:
    t = ev.start_at.strftime("%H:%M")
    if ev.kind == "feed":
        label = FEED_LABELS.get(ev.detail, "🍼 Feed")
        if ev.detail.startswith("breast"):
            extra = f" {fmt_duration((ev.end_at - ev.start_at).total_seconds() / 60)}" if ev.end_at else " (running)"
        else:
            extra = f" {ev.amount_ml} ml" if ev.amount_ml else ""
        return f"{t} {label}{extra}"
    if ev.kind == "diaper":
        return f"{t} 🧷 Diaper {DIAPER_LABELS.get(ev.detail, ev.detail)}"
    if ev.kind == "sleep":
        if ev.end_at:
            return f"{t}–{ev.end_at:%H:%M} 😴 Sleep {fmt_duration((ev.end_at - ev.start_at).total_seconds() / 60)}"
        return f"{t} 😴 Sleeping…"
    if ev.kind == "pump":
        return f"{t} 🥛 Pumped {ev.amount_ml or 0} ml"
    return f"{t} {ev.kind}"


def status_text(s: Session) -> str:
    st = status(s)
    lines = ["👶 Status"]
    if st["feeding"]:
        lines.append(f"🤱 Feeding now ({st['feeding'].detail.split('_')[1]}) since {st['feeding'].start_at:%H:%M}")
    if st["feed"]:
        lines.append(f"🍼 Last feed: {st['feed'].start_at:%H:%M} ({ago(st['feed'].start_at)}) — {FEED_LABELS.get(st['feed'].detail, '')}")
    if st["next_side"]:
        lines.append(f"➡️ Next breast: {st['next_side']}")
    if st["diaper"]:
        lines.append(f"🧷 Last diaper: {st['diaper'].start_at:%H:%M} ({ago(st['diaper'].start_at)}) {DIAPER_LABELS.get(st['diaper'].detail, '')}")
    if st["sleeping"]:
        lines.append(f"😴 Sleeping since {st['sleep'].start_at:%H:%M} ({fmt_duration((svc.now() - st['sleep'].start_at).total_seconds() / 60)})")
    elif st["sleep"] and st["sleep"].end_at:
        lines.append(f"👀 Awake since {st['sleep'].end_at:%H:%M} ({ago(st['sleep'].end_at)})")
    if len(lines) == 1:
        lines.append("Nothing logged yet. Try /feed, /diaper, /sleep")
    return "\n".join(lines)


def day_text(s: Session, day_offset: int = 0) -> str:
    day0 = datetime.combine(svc.today() - timedelta(days=day_offset), datetime.min.time())
    sm = day_summary(s, day0)
    title = "Today" if day_offset == 0 else "Yesterday" if day_offset == 1 else f"{day0:%d/%m}"
    lines = [
        f"📊 {title} ({day0:%a %d/%m})",
        f"🍼 Feeds: {sm['feeds']}" + (f" · breast {fmt_duration(sm['breast_minutes'])}" if sm["breast_minutes"] else "")
        + (f" · bottles {sm['bottles']} ({sm['bottle_ml']} ml)" if sm["bottles"] else ""),
        f"🧷 Diapers: {sm['diapers']} (💧 {sm['wet']} · 💩 {sm['dirty']})",
        f"😴 Sleep: {fmt_duration(sm['sleep_minutes'])}",
    ]
    if sm["pumped_ml"]:
        lines.append(f"🥛 Pumped: {sm['pumped_ml']} ml")
    evs = [e for e in events_between(s, day0, day0 + timedelta(days=1))]
    if evs:
        lines.append("")
        lines += [describe(e) for e in reversed(evs)][-25:]
    return "\n".join(lines)


# ---------------------------------------------------------------- feed reminder

def feed_reminder_minutes(s: Session) -> int:
    return int(svc.kv_get(s, "feed_reminder_minutes", "0") or 0)


def feed_reminder_due(s: Session) -> str | None:
    minutes = feed_reminder_minutes(s)
    if minutes <= 0:
        return None
    feed = last(s, "feed")
    if not feed or running(s, "feed"):
        return None
    if svc.now() < feed.start_at + timedelta(minutes=minutes):
        return None
    if svc.kv_get(s, "feed_reminded_id") == str(feed.id):
        return None
    svc.kv_set(s, "feed_reminded_id", str(feed.id))
    st = status(s)
    side = f"\n➡️ Next breast: {st['next_side']}" if st["next_side"] else ""
    return f"🍼 Last feed started {ago(feed.start_at)} ({feed.start_at:%H:%M}).{side}"


# ---------------------------------------------------------------- BabyBot import

def import_babybot(s: Session, db_path: str) -> dict[str, int]:
    """Import feeds, diapers, sleep and pumping from a BabyBot SQLite database (idempotent)."""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    counts = {"feed": 0, "diaper": 0, "sleep": 0, "pump": 0, "skipped": 0}
    already = {(n or "").split(" ", 1)[0] for n in s.scalars(select(CareEvent.notes).where(CareEvent.source == "babybot"))}

    def local(ts: str | None) -> datetime | None:
        if not ts:
            return None
        dt = datetime.fromisoformat(ts)
        if dt.tzinfo is not None:
            dt = dt.astimezone(settings.tz).replace(tzinfo=None)
        return dt.replace(microsecond=0)

    for row in conn.execute("SELECT * FROM events WHERE kind IN ('feed','diaper','sleep','pump') ORDER BY start_ts"):
        tag = f"babybot#{row['id']}"
        if tag in already:
            counts["skipped"] += 1
            continue
        detail = row["detail"] or ""
        if row["kind"] == "feed":
            detail = {"formula": "bottle_formula", "expressed": "bottle_breastmilk"}.get(detail, detail)
        note = tag + (f" {row['note']}" if row["note"] else "")
        s.add(CareEvent(
            kind=row["kind"], detail=detail, start_at=local(row["start_ts"]), end_at=local(row["end_ts"]),
            amount_ml=row["amount_ml"], notes=note, source="babybot",
        ))
        counts[row["kind"]] += 1
    s.commit()
    conn.close()
    return counts
