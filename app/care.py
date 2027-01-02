"""Feeding, sleep, diapers, pumping (merged from the BabyBot project)."""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from . import services as svc
from .i18n import LabelDict, N_, t, tn
from .config import settings
from .models import CareEvent, StockItem

FEED_LABELS = LabelDict({
    "breast_left": N_("🤱 Breast left"), "breast_right": N_("🤱 Breast right"),
    "bottle_formula": N_("🍼 Bottle (formula)"), "bottle_breastmilk": N_("🍼 Bottle (breast milk)"), "solids": N_("🥣 Solids"),
})
DIAPER_LABELS = LabelDict({"wet": N_("💧 Wet"), "dirty": N_("💩 Dirty"), "both": N_("💧💩 Both")})
SIDES = (N_("left"), N_("right"))
KIND_ICONS = {"feed": "🍼", "diaper": "🧷", "sleep": "😴", "pump": "🥛"}

NIGHT_START, NIGHT_END = 19, 7  # "night" sleep = 19:00–07:00, the rest counts as naps
FEED_SESSION_GAP = timedelta(minutes=20)  # feeds closer than this (e.g. switching breast) count as one feed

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
    return t("just now") if mins < 1 else t("{duration} ago", duration=fmt_duration(mins))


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


def log_sleep(s: Session, start: datetime, end: datetime, notes: str = "", source: str = "web") -> CareEvent:
    """Log a finished sleep after the fact (e.g. 13:10–14:40)."""
    if end <= start:
        end += timedelta(days=1)  # 21:30–06:10 crosses midnight
    if end - start > timedelta(hours=16):
        raise ValueError(t("A single sleep can't be longer than 16 hours - check the times"))
    return _add(s, kind="sleep", start_at=start, end_at=end, notes=notes, source=source)


def log_pump(s: Session, ml: int, at: datetime | None = None, source: str = "web") -> CareEvent:
    at = at or svc.now()
    return _add(s, kind="pump", start_at=at, end_at=at, amount_ml=ml, source=source)


def start_pump(s: Session, source: str = "web") -> CareEvent:
    """Start the pump timer; one that runs already goes on (two phones, a second tap)."""
    return running(s, "pump") or _add(s, kind="pump", start_at=svc.now(), end_at=None, source=source)


def pump_to_measure(s: Session) -> CareEvent | None:
    """A pumping that was stopped and still waits for its quantity (asked for a day, then left as it is)."""
    return s.scalar(select(CareEvent).where(CareEvent.kind == "pump", CareEvent.amount_ml.is_(None), CareEvent.source == "web",
                                            CareEvent.end_at > svc.now() - timedelta(days=1))
                    .order_by(CareEvent.start_at.desc(), CareEvent.id.desc()).limit(1))


def measure_pump(s: Session, ev: CareEvent, ml: int, minutes: int | None = None) -> CareEvent:
    """Save the quantity; the minutes only when they were corrected (e.g. the timer was stopped late)."""
    ev.amount_ml = ml
    if minutes is not None and minutes != pump_minutes(ev):
        ev.end_at = ev.start_at + timedelta(minutes=minutes)
    s.commit()
    return ev


def pump_minutes(ev: CareEvent) -> int:
    return max(round(_minutes(ev.start_at, _end(ev))), 1)


# ---------------------------------------------------------------- status & summaries

def last(s: Session, kind: str, detail_prefix: str = "") -> CareEvent | None:
    q = select(CareEvent).where(CareEvent.kind == kind)
    if detail_prefix:
        q = q.where(CareEvent.detail.startswith(detail_prefix))
    return s.scalar(q.order_by(CareEvent.start_at.desc()).limit(1))


def last_ml(s: Session, kind: str, default: int) -> int:
    """The previous quantity (kind: feed = bottle, or pump): the one proposed for the next record."""
    return s.scalar(select(CareEvent.amount_ml).where(CareEvent.kind == kind, CareEvent.amount_ml > 0)
                    .order_by(CareEvent.start_at.desc(), CareEvent.id.desc()).limit(1)) or default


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
        "feeding": running(s, "feed"), "pumping": running(s, "pump"),
    }


def events_between(s: Session, start: datetime, end: datetime) -> list[CareEvent]:
    return list(s.scalars(
        select(CareEvent).where(CareEvent.start_at >= start, CareEvent.start_at < end).order_by(CareEvent.start_at.desc())
    ))


def _end(ev: CareEvent) -> datetime:
    return ev.end_at or max(svc.now(), ev.start_at)


def _minutes(a: datetime, b: datetime) -> float:
    return max((b - a).total_seconds() / 60, 0)


def _overlap_minutes(ev: CareEvent, start: datetime, end: datetime) -> float:
    return _minutes(max(ev.start_at, start), min(_end(ev), end))


def _night_minutes(a: datetime, b: datetime, day0: datetime) -> float:
    """Minutes of [a, b) that fall in the night windows of day0 (00:00–07:00 and 19:00–24:00)."""
    windows = ((day0, day0 + timedelta(hours=NIGHT_END)), (day0 + timedelta(hours=NIGHT_START), day0 + timedelta(days=1)))
    return sum(_minutes(max(a, ws), min(b, we)) for ws, we in windows)


def is_night(dt: datetime) -> bool:
    return dt.hour >= NIGHT_START or dt.hour < NIGHT_END


def sleeps_overlapping(s: Session, start: datetime, end: datetime) -> list[CareEvent]:
    evs = s.scalars(
        select(CareEvent).where(
            CareEvent.kind == "sleep", CareEvent.start_at < end,
            or_(CareEvent.end_at.is_(None), CareEvent.end_at > start),
        ).order_by(CareEvent.start_at)
    )
    return [e for e in evs if _end(e) > start]


def feed_sessions(feeds: list[CareEvent]) -> list[list[CareEvent]]:
    """Group feeds that follow each other closely (left + right breast, top-up bottle) into one feed."""
    sessions: list[list[CareEvent]] = []
    for e in sorted(feeds, key=lambda e: e.start_at):
        if sessions and e.start_at - _end(sessions[-1][-1]) <= FEED_SESSION_GAP:
            sessions[-1].append(e)
        else:
            sessions.append([e])
    return sessions


def day_summary(s: Session, day_start: datetime) -> dict:
    day_end = day_start + timedelta(days=1)
    in_day = events_between(s, day_start, day_end)
    feeds = [e for e in in_day if e.kind == "feed"]
    breast = [e for e in feeds if e.detail.startswith("breast")]
    diapers = [e for e in in_day if e.kind == "diaper"]

    sessions = feed_sessions(feeds)
    starts = [ss[0].start_at for ss in sessions]
    gaps = [_minutes(a, b) for a, b in zip(starts, starts[1:])]

    sleeps = sleeps_overlapping(s, day_start, day_end)
    sleep_total = night = 0.0
    for e in sleeps:
        a, b = max(e.start_at, day_start), min(_end(e), day_end)
        sleep_total += _minutes(a, b)
        night += _night_minutes(a, b, day_start)
    started = [e for e in sleeps if e.start_at >= day_start]
    finished = [_minutes(e.start_at, e.end_at) for e in started if e.end_at]
    return {
        "feeds": len(sessions),
        "feed_events": len(feeds),
        "avg_feed_gap": sum(gaps) / len(gaps) if gaps else 0,
        "max_feed_gap": max(gaps, default=0),
        "breast_minutes": sum(_overlap_minutes(e, day_start, day_end) for e in breast if e.end_at),
        "bottle_ml": sum(e.amount_ml or 0 for e in feeds if e.detail.startswith("bottle")),
        "bottles": sum(1 for e in feeds if e.detail.startswith("bottle")),
        "diapers": len(diapers),
        "wet": sum(1 for e in diapers if e.detail in ("wet", "both")),
        "dirty": sum(1 for e in diapers if e.detail in ("dirty", "both")),
        "sleep_minutes": sleep_total,
        "night_minutes": night,
        "day_minutes": sleep_total - night,
        "sleeps": len(started),
        "naps": sum(1 for e in started if not is_night(e.start_at)),
        # longest uninterrupted sleep touching this day (a night sleep counts in full)
        "longest_sleep": max((_minutes(e.start_at, e.end_at) for e in sleeps if e.end_at), default=0),
        "avg_sleep": sum(finished) / len(finished) if finished else 0,
        "pumped_ml": sum(e.amount_ml or 0 for e in in_day if e.kind == "pump"),
        "logged": bool(in_day or sleeps),
        "active": bool(feeds or diapers),  # a day really tracked (used for averages)
    }


def week_summaries(s: Session, days: int = 7) -> list[tuple[datetime, dict]]:
    """Newest first, today included."""
    today0 = datetime.combine(svc.today(), datetime.min.time())
    return [(today0 - timedelta(days=i), day_summary(s, today0 - timedelta(days=i))) for i in range(days)]


AVG_KEYS = ("feeds", "avg_feed_gap", "bottle_ml", "bottles", "pumped_ml", "diapers", "wet", "dirty", "sleep_minutes", "night_minutes",
            "day_minutes", "sleeps", "naps", "longest_sleep", "avg_sleep")


def averages(summaries: list[tuple[datetime, dict]]) -> dict:
    """Daily averages over complete days with feeds or diapers logged (today is left out: it isn't over)."""
    today0 = datetime.combine(svc.today(), datetime.min.time())
    days = [sm for d0, sm in summaries if d0 < today0 and sm["active"]]
    out = {k: (sum(sm[k] for sm in days) / len(days) if days else 0) for k in AVG_KEYS}
    out["days"] = len(days)
    return out


def day_strip(s: Session, day0: datetime) -> list[dict]:
    """Bars for a 24-hour strip: sleep blocks, breast feeds, bottle/diaper ticks (left/width in % of the day)."""
    day1 = day0 + timedelta(days=1)
    pct = lambda dt: round(max(min((dt - day0).total_seconds() / 864, 100), 0), 2)  # 86400 s = 100 %
    out = []
    for e in sleeps_overlapping(s, day0, day1):
        a, b = max(e.start_at, day0), min(_end(e), day1)
        out.append({"kind": "sleep", "left": pct(a), "width": max(pct(b) - pct(a), 0.3),
                    "title": f"😴 {e.start_at:%H:%M}–{_end(e):%H:%M} ({fmt_duration(_minutes(e.start_at, _end(e)))})"
                             + ("" if e.end_at else " " + t("sleeping"))})
    for e in events_between(s, day0, day1):
        if e.kind == "feed":
            width = max(pct(min(_end(e), day1)) - pct(e.start_at), 0.5) if e.detail.startswith("breast") else 0.5
            out.append({"kind": "feed", "left": pct(e.start_at), "width": width, "title": describe(e)})
        elif e.kind == "diaper":
            out.append({"kind": "diaper", "left": pct(e.start_at), "width": 0.5, "title": describe(e)})
    return out


def stats_text(s: Session, days: int = 7) -> str:
    sums = week_summaries(s, days)
    avg = averages(sums)
    lines = [f"📈 Last {days} days (newest first)", "Day · 🍼 feeds · 🧷 diapers · 😴 sleep (sleeps, longest)"]
    for d0, sm in sums:
        if not sm["logged"]:
            lines.append(f"{d0:%a %d/%m} · —")
            continue
        lines.append(f"{d0:%a %d/%m} · 🍼 {sm['feeds']} · 🧷 {sm['diapers']} · 😴 {fmt_duration(sm['sleep_minutes'])}"
                     f" ({sm['sleeps']}×, longest {fmt_duration(sm['longest_sleep'])})")
    if avg["days"]:
        lines += [
            "", f"Average per day ({avg['days']} full days):",
            f"🍼 {avg['feeds']:.1f} feeds, one every {fmt_duration(avg['avg_feed_gap'])}" if avg["avg_feed_gap"] else f"🍼 {avg['feeds']:.1f} feeds",
            f"🧷 {avg['diapers']:.1f} diapers (💧 {avg['wet']:.1f} · 💩 {avg['dirty']:.1f})",
            f"😴 {fmt_duration(avg['sleep_minutes'])}: night {fmt_duration(avg['night_minutes'])}, naps {fmt_duration(avg['day_minutes'])}",
            f"   {avg['sleeps']:.1f} sleeps, average {fmt_duration(avg['avg_sleep'])}, longest {fmt_duration(avg['longest_sleep'])}",
        ]
    return "\n".join(lines)


def describe(ev: CareEvent) -> str:
    hm = ev.start_at.strftime("%H:%M")
    if ev.kind == "feed":
        label = FEED_LABELS.get(ev.detail, t("🍼 Feed"))
        if ev.detail.startswith("breast"):
            extra = f" {fmt_duration((ev.end_at - ev.start_at).total_seconds() / 60)}" if ev.end_at else " " + t("(running)")
        else:
            extra = f" {ev.amount_ml} ml" if ev.amount_ml else ""
        return f"{hm} {label}{extra}"
    if ev.kind == "diaper":
        return f"{hm} 🧷 " + t("Diaper {kind}", kind=DIAPER_LABELS.get(ev.detail, ev.detail))
    if ev.kind == "sleep":
        if ev.end_at:
            return f"{hm}–{ev.end_at:%H:%M} 😴 " + t("Sleep {duration}", duration=fmt_duration((ev.end_at - ev.start_at).total_seconds() / 60))
        return f"{hm} 😴 " + t("Sleeping…")
    if ev.kind == "pump":
        if not ev.end_at:
            return f"{hm} 🥛 " + t("Pumping…")
        what = t("Pumped {ml} ml", ml=ev.amount_ml) if ev.amount_ml is not None else t("Pumped, quantity to enter")
        return f"{hm} 🥛 {what}" + (f" · {fmt_duration(pump_minutes(ev))}" if ev.end_at > ev.start_at else "")
    return f"{hm} {ev.kind}"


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
        + (f" · bottles {sm['bottles']} ({sm['bottle_ml']} ml)" if sm["bottles"] else "")
        + (f" · every {fmt_duration(sm['avg_feed_gap'])}" if sm["avg_feed_gap"] else ""),
        f"🧷 Diapers: {sm['diapers']} (💧 {sm['wet']} · 💩 {sm['dirty']})",
        f"😴 Sleep: {fmt_duration(sm['sleep_minutes'])} (night {fmt_duration(sm['night_minutes'])}, naps {fmt_duration(sm['day_minutes'])})",
    ]
    if sm["sleeps"] or sm["longest_sleep"]:
        lines.append(f"   {sm['sleeps']} sleeps · longest {fmt_duration(sm['longest_sleep'])}"
                     + (f" · average {fmt_duration(sm['avg_sleep'])}" if sm["avg_sleep"] else ""))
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
