"""Web routes: care log, medicines, health diary, milestones, documents, stock, family digest."""

from __future__ import annotations

import asyncio
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select

from . import care, diary, extras, i18n, meds
from . import services as svc
from . import vaccines as vx
from .config import settings
from .i18n import t
from .db import SessionLocal
from .models import (
    CareEvent,
    DiaryEntry,
    Document,
    HealthEntry,
    Measurement,
    Medicine,
    MedicineDose,
    Milestone,
    Photo,
    StockItem,
    TelegramChat,
)
from .web import DB, _date, get_or_404, go, render

router = APIRouter()


def _dt(value: str, default: datetime | None = None) -> datetime | None:
    if not value:
        return default
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        raise HTTPException(400, t("Invalid date/time"))


def _float(value: str) -> float | None:
    try:
        return svc.opt_float(value)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


# ---------------------------------------------------------------- care

CARE_MINUTES_AGO = 10  # milk and diapers are written down a little after they happened


@router.get("/care")
def care_page(request: Request, s: DB, day: str = "", days: int = 7, saved: int = 0):
    d = _date(day, svc.today())
    day0 = datetime.combine(d, datetime.min.time())
    days = days if days in (7, 14, 30) else 7
    sums = care.week_summaries(s, max(days, 7))
    shown = list(reversed(sums[:days]))  # oldest first, for charts
    chart = {"labels": [i18n.fmt(d0, "%a %d/%m") for d0, _ in shown],
             **{k: [sm[k] for _, sm in shown] for k in ("bottle_ml", "bottles", "wet", "dirty", "pumped_ml")}}
    return render(
        request, "care.html", st=care.status(s), now=svc.now(), day=d, today=svc.today(),
        summary=care.day_summary(s, day0), events=care.events_between(s, day0, day0 + timedelta(days=1)),
        week=sums[:7], describe=care.describe, ago=care.ago, fmt=care.fmt_duration,
        feed_labels=care.FEED_LABELS, diaper_labels=care.DIAPER_LABELS, bars=care.day_strip(s, day0),
        prev_day=d - timedelta(days=1), next_day=d + timedelta(days=1),
        saved=s.get(CareEvent, saved) if saved else None, minutes_ago=CARE_MINUTES_AGO,
        default_at=svc.now() - timedelta(minutes=CARE_MINUTES_AGO), last_bottle=care.last(s, "feed", "bottle"),
        bottle_ml=care.last_ml(s, "feed", 90), pump_ml=care.last_ml(s, "pump", 90),
        last_pump=s.scalar(select(CareEvent).where(CareEvent.kind == "pump", CareEvent.amount_ml.is_not(None))
                           .order_by(CareEvent.start_at.desc(), CareEvent.id.desc()).limit(1)),
        to_measure=care.pump_to_measure(s), pump_minutes=care.pump_minutes,
        days=days, chart=chart, avg=care.averages(shown), today_sum=sums[0][1],
    )


@router.post("/care/action")
def care_action(
    s: DB,
    action: Annotated[str, Form()],
    at: Annotated[str, Form()] = "",
    until: Annotated[str, Form()] = "",
    ml: Annotated[str, Form()] = "",
    minutes: Annotated[str, Form()] = "",
    notes: Annotated[str, Form()] = "",
):
    when = _dt(at)
    if action == "sleep_log":
        end = _dt(until)
        if not when or not end:
            raise HTTPException(400, t("Enter when the sleep started and ended"))
        try:
            ev = care.log_sleep(s, when, end, notes)
        except ValueError as exc:
            raise HTTPException(400, str(exc))
        return go(f"/care?day={ev.start_at.date().isoformat()}&saved={ev.id}")
    if action in ("bottle_formula", "bottle_breastmilk", "pump") and (not ml.strip().isdecimal() or not int(ml)):
        raise HTTPException(400, t("Enter the amount in ml"))
    if action in ("breast_left", "breast_right"):
        side = action.split("_")[1]
        if minutes.strip():
            ev = care.log_breast(s, side, int(minutes), when)
        else:
            ev = care.start_breast(s, side, when)
    elif action == "stop_feed":
        ev = care.stop_running(s, "feed", when)
    elif action in ("bottle_formula", "bottle_breastmilk"):
        ev = care.log_bottle(s, int(ml), "breastmilk" if action == "bottle_breastmilk" else "formula", when, notes)
    elif action in ("wet", "dirty", "both"):
        ev = care.log_diaper(s, action, when, notes)
    elif action == "sleep_start":
        ev = care.start_sleep(s, when)
    elif action == "sleep_stop":
        ev = care.stop_running(s, "sleep", when)
    elif action == "pump":
        ev = care.log_pump(s, int(ml), when)
    elif action == "pump_start":
        ev = care.start_pump(s)
    elif action == "pump_stop":
        ev = care.stop_running(s, "pump")
    elif action == "pump_save":  # the quantity of a stopped pumping (0: nothing came)
        if not ml.strip().isdecimal() or (minutes.strip() and not minutes.strip().isdecimal()):
            raise HTTPException(400, t("Enter the amount in ml"))
        ev = care.pump_to_measure(s)
        if ev:
            care.measure_pump(s, ev, int(ml), min(int(minutes), 1440) if minutes.strip() else None)
    elif action == "pump_cancel":
        ev = care.running(s, "pump") or care.pump_to_measure(s)
        if ev:
            s.delete(ev)
            s.commit()
        return go("/care#pump")
    else:
        raise HTTPException(400, t("Unknown action"))
    at_card = "#pump" if action.startswith("pump") else ""  # back to the pump card: its next step is there
    return go((f"/care?saved={ev.id}" if ev else "/care") + at_card)  # the page confirms it with a message that goes away by itself


@router.post("/care/{eid}/delete")
def care_delete(s: DB, eid: int):
    ev = get_or_404(s, CareEvent, eid)
    day = ev.start_at.date().isoformat()
    s.delete(ev)
    s.commit()
    return go(f"/care?day={day}")


# ---------------------------------------------------------------- trends

@router.get("/trends")
def trends_page(request: Request, s: DB, days: int = 7):
    days = days if days in (7, 14, 30) else 7
    sums = list(reversed(care.week_summaries(s, days)))  # oldest first, for charts
    chart = {
        "labels": [d0.strftime("%a %d/%m") for d0, _ in sums],
        "night": [round(sm["night_minutes"] / 60, 2) for _, sm in sums],
        "day": [round(sm["day_minutes"] / 60, 2) for _, sm in sums],
        "sleeps": [sm["sleeps"] for _, sm in sums],
        "longest": [round(sm["longest_sleep"] / 60, 2) for _, sm in sums],
        "feeds": [sm["feeds"] for _, sm in sums],
        "bottle_ml": [sm["bottle_ml"] for _, sm in sums],
        "wet": [sm["wet"] for _, sm in sums],
        "dirty": [sm["dirty"] for _, sm in sums],
    }
    strips = [(d0, care.day_strip(s, d0)) for d0, _ in reversed(sums)]  # newest first
    return render(
        request, "trends.html", days=days, sums=list(reversed(sums)), avg=care.averages(sums), chart=chart,
        strips=strips, fmt=care.fmt_duration, night=(care.NIGHT_START, care.NIGHT_END),
    )


# ---------------------------------------------------------------- daily diary

@router.get("/diary")
def diary_page(request: Request, s: DB, day: str = ""):
    d = _date(day, svc.today())
    day0 = datetime.combine(d, datetime.min.time())
    items = diary.timeline(s, d)
    return render(
        request, "diary.html", day=d, today=svc.today(), title=diary.title(s, d), summary=care.day_summary(s, day0),
        items=items, notes=[i for i in items if i["kind"] == "note"], photos=diary.photos(s, d),
        bars=care.day_strip(s, day0), moods=diary.MOODS, fmt=care.fmt_duration,
        prev_day=d - timedelta(days=1), next_day=d + timedelta(days=1), now=svc.now(),
    )


@router.post("/diary")
def diary_add(
    s: DB,
    text: Annotated[str, Form()] = "",
    mood: Annotated[str, Form()] = "",
    day: Annotated[str, Form()] = "",
    time: Annotated[str, Form()] = "",
):
    d = _date(day, svc.today())
    if time.strip():
        try:
            at = datetime.combine(d, svc.parse_time(time))
        except ValueError as exc:
            raise HTTPException(400, str(exc))
    else:
        at = svc.now() if d == svc.today() else datetime.combine(d, datetime.min.time()).replace(hour=12)
    try:
        diary.add_entry(s, text, at, mood)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return go(f"/diary?day={d.isoformat()}")


@router.post("/diary/{nid}/delete")
def diary_delete(s: DB, nid: int):
    n = get_or_404(s, DiaryEntry, nid)
    day = n.at.date().isoformat()
    s.delete(n)
    s.commit()
    return go(f"/diary?day={day}")


# ---------------------------------------------------------------- medicines

def _meds_ctx(s, **extra):
    meds_list = list(s.scalars(select(Medicine).order_by(Medicine.active.desc(), Medicine.name)))
    history = list(s.scalars(select(MedicineDose).order_by(MedicineDose.given_at.desc()).limit(40)))
    return dict(
        meds=meds_list, history=history, suggestion=lambda m: meds.suggestion(s, m),
        last_dose=lambda m: meds.last_dose(s, m), next_allowed=lambda m: meds.next_allowed(s, m),
        now=svc.now(), weight=meds.latest_weight(s), **extra,
    )


@router.get("/meds")
def meds_page(request: Request, s: DB):
    return render(request, "meds.html", **_meds_ctx(s, warning=None))


def _med_fields(name, kind, dose_text, times, mg_per_kg, max_mg_per_kg_day, concentration, min_interval, max_doses, notes):
    return dict(
        name=name.strip(), kind=kind if kind in ("regular", "as_needed") else "regular", dose_text=dose_text.strip(),
        times=",".join(t.strip() for t in times.split(",") if t.strip()), mg_per_kg=_float(mg_per_kg),
        max_mg_per_kg_day=_float(max_mg_per_kg_day), concentration_mg_per_ml=_float(concentration),
        min_interval_hours=_float(min_interval), max_doses_per_day=int(max_doses) if max_doses.strip().isdigit() else None,
        notes=notes.strip(),
    )


@router.post("/meds")
def meds_add(
    s: DB,
    name: Annotated[str, Form()],
    kind: Annotated[str, Form()] = "regular",
    dose_text: Annotated[str, Form()] = "",
    times: Annotated[str, Form()] = "",
    mg_per_kg: Annotated[str, Form()] = "",
    max_mg_per_kg_day: Annotated[str, Form()] = "",
    concentration: Annotated[str, Form()] = "",
    min_interval: Annotated[str, Form()] = "",
    max_doses: Annotated[str, Form()] = "",
    notes: Annotated[str, Form()] = "",
):
    s.add(Medicine(**_med_fields(name, kind, dose_text, times, mg_per_kg, max_mg_per_kg_day, concentration, min_interval, max_doses, notes)))
    s.commit()
    return go("/meds")


@router.post("/meds/{mid}")
def meds_update(
    s: DB, mid: int,
    name: Annotated[str, Form()],
    kind: Annotated[str, Form()] = "regular",
    dose_text: Annotated[str, Form()] = "",
    times: Annotated[str, Form()] = "",
    mg_per_kg: Annotated[str, Form()] = "",
    max_mg_per_kg_day: Annotated[str, Form()] = "",
    concentration: Annotated[str, Form()] = "",
    min_interval: Annotated[str, Form()] = "",
    max_doses: Annotated[str, Form()] = "",
    notes: Annotated[str, Form()] = "",
):
    med = get_or_404(s, Medicine, mid)
    for k, v in _med_fields(name, kind, dose_text, times, mg_per_kg, max_mg_per_kg_day, concentration, min_interval, max_doses, notes).items():
        setattr(med, k, v)
    s.commit()
    return go("/meds")


@router.post("/meds/{mid}/give")
def meds_give(
    request: Request, s: DB, mid: int,
    at: Annotated[str, Form()] = "",
    amount_mg: Annotated[str, Form()] = "",
    amount_text: Annotated[str, Form()] = "",
    notes: Annotated[str, Form()] = "",
    confirm: Annotated[str, Form()] = "",
):
    med = get_or_404(s, Medicine, mid)
    when = _dt(at, svc.now())
    mg = _float(amount_mg)
    if mg is None and not amount_text:
        sug = meds.suggestion(s, med)
        mg = sug.get("mg") if sug else None
    warnings = meds.check(s, med, when, mg)
    if warnings and not confirm:
        pending = {"mid": mid, "at": when.strftime("%Y-%m-%dT%H:%M"), "amount_mg": "" if mg is None else f"{mg:g}",
                   "amount_text": amount_text, "notes": notes, "name": med.name}
        return render(request, "meds.html", **_meds_ctx(s, warning={"messages": warnings, **pending}))
    meds.give(s, med, when, mg, amount_text, notes)
    return go("/meds")


@router.post("/meds/{mid}/toggle")
def meds_toggle(s: DB, mid: int):
    med = get_or_404(s, Medicine, mid)
    med.active = not med.active
    s.commit()
    return go("/meds")


@router.post("/meds/{mid}/delete")
def meds_delete(s: DB, mid: int):
    s.delete(get_or_404(s, Medicine, mid))
    s.commit()
    return go("/meds")


@router.post("/meds/doses/{did}/delete")
def meds_dose_delete(s: DB, did: int):
    s.delete(get_or_404(s, MedicineDose, did))
    s.commit()
    return go("/meds")


# ---------------------------------------------------------------- health diary

@router.get("/health")
def health_page(request: Request, s: DB):
    entries = extras.health_entries(s, since=svc.now() - timedelta(days=90))
    temps = [{"x": e.at.strftime("%Y-%m-%dT%H:%M"), "y": e.temperature_c} for e in reversed(entries) if e.temperature_c is not None]
    return render(request, "health.html", entries=entries, temps=temps, now=svc.now(), today=svc.today(),
                  fever=extras.FEVER_C, line=extras.health_line)


@router.post("/health")
def health_add(
    s: DB,
    at: Annotated[str, Form()] = "",
    temperature: Annotated[str, Form()] = "",
    method: Annotated[str, Form()] = "",
    symptoms: Annotated[str, Form()] = "",
    notes: Annotated[str, Form()] = "",
):
    try:
        extras.add_health(s, _float(temperature), symptoms, notes, _dt(at), method)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return go("/health")


@router.post("/health/{hid}/delete")
def health_delete(s: DB, hid: int):
    s.delete(get_or_404(s, HealthEntry, hid))
    s.commit()
    return go("/health")


@router.get("/health/summary")
def health_summary(request: Request, s: DB, start: str = "", end: str = ""):
    from . import percentiles as pc

    d_end = _date(end, svc.today())
    d_start = _date(start, d_end - timedelta(days=14))
    t0, t1 = datetime.combine(d_start, datetime.min.time()), datetime.combine(d_end + timedelta(days=1), datetime.min.time())
    profile = svc.get_profile(s)
    rows = list(s.scalars(select(Measurement).order_by(Measurement.measured_on.desc()).limit(6)))

    def pct(value, metric, on):
        return pc.label(pc.percentile(value, metric, profile.sex, profile.birth_date, on))

    doses = list(s.scalars(select(MedicineDose).where(MedicineDose.given_at >= t0, MedicineDose.given_at < t1).order_by(MedicineDose.given_at)))
    week = care.week_summaries(s)
    avg = {k: sum(sm[k] for _, sm in week) / len(week) for k in ("feeds", "bottle_ml", "diapers", "wet", "dirty", "sleep_minutes")}
    return render(
        request, "health_summary.html", profile=profile, start=d_start, end=d_end, today=svc.today(),
        entries=list(reversed(extras.health_entries(s, t0, t1))), doses=doses, rows=rows, pct=pct,
        vaccines=[d for d in vx.doses(s) if d.given_on], next_vax=vx.next_visit(s), avg=avg, fmt=care.fmt_duration,
        active_meds=meds.active(s), fever=extras.FEVER_C, active="health",
    )


# ---------------------------------------------------------------- milestones

@router.get("/milestones")
def milestones_page(request: Request, s: DB):
    items = extras.milestones(s)
    done = {m.title.lower() for m in items}
    recent = list(s.scalars(select(Photo).order_by(Photo.uploaded_at.desc()).limit(60)))
    return render(request, "milestones.html", items=items, today=svc.today(), profile=svc.get_profile(s),
                  suggestions=[t for t in extras.MILESTONE_SUGGESTIONS if t.lower() not in done], recent=recent)


@router.post("/milestones")
async def milestones_add(
    title: Annotated[str, Form()],
    achieved_on: Annotated[str, Form()] = "",
    notes: Annotated[str, Form()] = "",
    photo_id: Annotated[str, Form()] = "",
    photo: Annotated[UploadFile | None, File()] = None,
):
    data = await photo.read() if photo is not None and photo.filename else b""

    def _save():
        with SessionLocal() as s:
            pid = int(photo_id) if photo_id.isdigit() else None
            if data:
                pid = svc.save_photo(s, data, caption=title, source="web")[0].id
            extras.add_milestone(s, title, _date(achieved_on, svc.today()), notes, pid)

    await asyncio.to_thread(_save)
    return go("/milestones")


@router.post("/milestones/{mid}")
def milestones_update(
    s: DB, mid: int,
    title: Annotated[str, Form()],
    achieved_on: Annotated[str, Form()],
    notes: Annotated[str, Form()] = "",
    photo_id: Annotated[str, Form()] = "",
):
    m = get_or_404(s, Milestone, mid)
    m.title, m.achieved_on, m.notes = title.strip(), _date(achieved_on), notes.strip()
    m.photo_id = int(photo_id) if photo_id.isdigit() else None
    s.commit()
    return go("/milestones")


@router.post("/milestones/{mid}/delete")
def milestones_delete(s: DB, mid: int):
    s.delete(get_or_404(s, Milestone, mid))
    s.commit()
    return go("/milestones")


# ---------------------------------------------------------------- documents

@router.get("/documents")
def documents_page(request: Request, s: DB):
    docs = list(s.scalars(select(Document).order_by(Document.category, Document.title)))
    grouped = {cat: [d for d in docs if d.category == cat] for cat in extras.DOC_CATEGORIES}
    return render(request, "documents.html", grouped=grouped, categories=extras.DOC_CATEGORIES,
                  size=extras.human_size, total=len(docs))


@router.post("/documents")
async def documents_upload(
    files: Annotated[list[UploadFile], File()],
    title: Annotated[str, Form()] = "",
    category: Annotated[str, Form()] = "",
    notes: Annotated[str, Form()] = "",
):
    for f in files:
        data = await f.read()
        if not data:
            continue

        def _save(data=data, f=f):
            with SessionLocal() as s:
                extras.save_document(s, data, f.filename or "document", title if len(files) == 1 else "",
                                     category, f.content_type or "", "web", notes=notes)

        await asyncio.to_thread(_save)
    return go("/documents")


@router.post("/documents/{did}")
def documents_update(s: DB, did: int, title: Annotated[str, Form()], category: Annotated[str, Form()] = "other",
                     notes: Annotated[str, Form()] = ""):
    d = get_or_404(s, Document, did)
    d.title, d.category, d.notes = title.strip() or d.title, category, notes.strip()
    s.commit()
    return go("/documents")


@router.post("/documents/{did}/delete")
def documents_delete(s: DB, did: int):
    extras.delete_document(s, get_or_404(s, Document, did))
    return go("/documents")


@router.get("/media/doc/{did}")
def media_doc(s: DB, did: int, download: bool = False):
    d = get_or_404(s, Document, did)
    path = settings.doc_dir / d.filename
    if not path.is_file():
        raise HTTPException(404)
    disposition = "attachment" if download else "inline"
    return FileResponse(path, media_type=d.mime, filename=d.original_name, content_disposition_type=disposition)


# ---------------------------------------------------------------- stock

@router.get("/stock")
def stock_page(request: Request, s: DB):
    items = extras.stock_items(s)
    existing = {i.name.lower() for i in items}
    return render(request, "stock.html", items=items, is_low=extras.is_low, qty=extras.qty,
                  presets=[p for p in extras.STOCK_PRESETS if p[0].lower() not in existing])


@router.post("/stock")
def stock_add(
    s: DB,
    name: Annotated[str, Form()],
    unit: Annotated[str, Form()] = "pcs",
    quantity: Annotated[str, Form()] = "0",
    low_threshold: Annotated[str, Form()] = "0",
    step: Annotated[str, Form()] = "1",
    consume_on: Annotated[str, Form()] = "",
):
    s.add(StockItem(name=name.strip(), unit=unit.strip() or "pcs", quantity=_float(quantity) or 0,
                    low_threshold=_float(low_threshold) or 0, step=_float(step) or 1,
                    consume_on="diaper" if consume_on == "diaper" else ""))
    s.commit()
    return go("/stock")


@router.post("/stock/{sid}/adjust")
def stock_adjust(s: DB, sid: int, change: Annotated[str, Form()]):
    try:
        extras.adjust_stock(s, get_or_404(s, StockItem, sid), change)
    except ValueError:
        raise HTTPException(400, t("Use +10, -1 or a number"))
    return go(f"/stock#s{sid}")


@router.post("/stock/{sid}")
def stock_update(
    s: DB, sid: int,
    name: Annotated[str, Form()],
    unit: Annotated[str, Form()] = "pcs",
    low_threshold: Annotated[str, Form()] = "0",
    step: Annotated[str, Form()] = "1",
    consume_on: Annotated[str, Form()] = "",
):
    i = get_or_404(s, StockItem, sid)
    i.name, i.unit = name.strip() or i.name, unit.strip() or "pcs"
    i.low_threshold, i.step = _float(low_threshold) or 0, _float(step) or 1
    i.consume_on = "diaper" if consume_on == "diaper" else ""
    s.commit()
    return go("/stock")


@router.post("/stock/{sid}/delete")
def stock_delete(s: DB, sid: int):
    s.delete(get_or_404(s, StockItem, sid))
    s.commit()
    return go("/stock")


# ---------------------------------------------------------------- photos: family visibility, settings extras

@router.post("/photos/{pid}/private")
def photo_private(s: DB, pid: int):
    p = get_or_404(s, Photo, pid)
    p.private = not p.private
    s.commit()
    return go(f"/photos#p{pid}")


@router.post("/settings/chats/{chat_id}/role/{role}")
def settings_chat_role(s: DB, chat_id: int, role: str):
    c = get_or_404(s, TelegramChat, chat_id)
    c.role = "family" if role == "family" else "parent"
    c.approved = True
    s.commit()
    return go("/settings")


@router.post("/settings/care")
def settings_care(s: DB, feed_reminder_minutes: Annotated[str, Form()] = "0"):
    svc.kv_set(s, "feed_reminder_minutes", str(int(feed_reminder_minutes or 0)))
    return go("/settings")


@router.get("/photos/week")
def photos_week(request: Request, s: DB):
    """This week's photos with the family caption, to share in a WhatsApp group from the phone's share menu."""
    photos = extras.week_photos(s, limit=30)
    chosen = {p.id for p in extras.week_photos(s)}  # the same 10 the Telegram digest sends
    return render(request, "photos_week.html", active="photos_week", photos=photos, chosen=chosen,
                  caption=extras.family_caption(s), remind=extras.whatsapp_reminder_on(s))


@router.get("/photos/week/download")
def photos_week_download(s: DB, ids: str = ""):
    from fastapi.responses import Response

    wanted = [int(x) for x in ids.split(",") if x.strip().isdigit()][:100]
    if not wanted:
        raise HTTPException(400, t("Choose at least one photo"))
    name = f"photos-{svc.today():%Y-%m-%d}.zip"
    return Response(extras.week_photos_zip(s, wanted), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.post("/photos/week/reminder")
def photos_week_reminder(s: DB, on: Annotated[str, Form()] = ""):
    svc.kv_set(s, extras.WHATSAPP_REMIND_KEY, "1" if on else "0")
    return go("/photos/week")


@router.post("/settings/family/send")
async def settings_family_send(request: Request):
    bot_app = getattr(request.app.state, "bot", None)
    if bot_app is None:
        raise HTTPException(400, t("The Telegram bot is not running"))
    with SessionLocal() as s:
        if not svc.family_chat_ids(s):
            raise HTTPException(400, t("No family chats approved yet"))
        await extras.send_family_digest(bot_app.bot, s)
    return go("/settings")


@router.post("/settings/import-babybot")
async def settings_import_babybot(file: Annotated[UploadFile, File()]):
    data = await file.read()
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "babybot.db"
        path.write_bytes(data)

        def _run():
            with SessionLocal() as s:
                return care.import_babybot(s, str(path))

        try:
            await asyncio.to_thread(_run)
        except Exception as exc:
            raise HTTPException(400, t("Not a BabyBot database: {error}", error=exc))
    return go("/care")
