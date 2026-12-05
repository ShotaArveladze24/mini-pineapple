"""Medicines: regular (e.g. vitamin D) and as-needed (e.g. fever medicine) with safety checks.

No dosing values are built in: mg/kg, intervals and maximums must come from your
pediatrician or the package leaflet.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import services as svc
from .i18n import LabelDict, N_, t, tn
from .models import Measurement, Medicine, MedicineDose


def latest_weight(s: Session) -> tuple[float, object] | None:
    m = s.scalar(select(Measurement).where(Measurement.weight_kg.is_not(None)).order_by(Measurement.measured_on.desc()).limit(1))
    return (m.weight_kg, m.measured_on) if m else None


def suggestion(s: Session, med: Medicine) -> dict | None:
    """Dose from weight × mg/kg, also in ml if the concentration is known."""
    if not med.mg_per_kg:
        return None
    w = latest_weight(s)
    if not w:
        return {"error": t("Add a weight measurement to calculate the dose.")}
    mg = round(w[0] * med.mg_per_kg, 1)
    out = {"mg": mg, "weight": w[0], "weight_date": w[1]}
    if med.concentration_mg_per_ml:
        out["ml"] = round(mg / med.concentration_mg_per_ml, 2)
    if med.max_mg_per_kg_day:
        out["max_day_mg"] = round(w[0] * med.max_mg_per_kg_day, 1)
    stale = (svc.today() - w[1]).days
    if stale > 14:
        out["stale_days"] = stale
    return out


def doses_since(s: Session, med: Medicine, since: datetime) -> list[MedicineDose]:
    return list(s.scalars(
        select(MedicineDose).where(MedicineDose.medicine_id == med.id, MedicineDose.given_at >= since)
        .order_by(MedicineDose.given_at.desc())
    ))


def last_dose(s: Session, med: Medicine) -> MedicineDose | None:
    return s.scalar(select(MedicineDose).where(MedicineDose.medicine_id == med.id).order_by(MedicineDose.given_at.desc()).limit(1))


def next_allowed(s: Session, med: Medicine) -> datetime | None:
    last = last_dose(s, med)
    if not last or not med.min_interval_hours:
        return None
    return last.given_at + timedelta(hours=med.min_interval_hours)


def check(s: Session, med: Medicine, at: datetime, amount_mg: float | None) -> list[str]:
    """Warnings for a dose about to be logged."""
    warnings = []
    last = s.scalar(
        select(MedicineDose).where(MedicineDose.medicine_id == med.id, MedicineDose.given_at <= at)
        .order_by(MedicineDose.given_at.desc()).limit(1)
    )
    if last and med.min_interval_hours:
        gap = (at - last.given_at).total_seconds() / 3600
        if gap < med.min_interval_hours:
            warnings.append(t(
                "Only {gap} h since the last dose ({last}); minimum interval is {min} h (next at {next}).",
                gap=f"{gap:.1f}", last=f"{last.given_at:%H:%M}", min=f"{med.min_interval_hours:g}",
                next=f"{last.given_at + timedelta(hours=med.min_interval_hours):%H:%M}",
            ))
    day = [d for d in doses_since(s, med, at - timedelta(hours=24)) if d.given_at <= at]
    if med.max_doses_per_day and len(day) + 1 > med.max_doses_per_day:
        warnings.append(t("This would be dose {n} in 24 h; maximum is {max}.", n=len(day) + 1, max=med.max_doses_per_day))
    if med.max_mg_per_kg_day and amount_mg:
        w = latest_weight(s)
        if w:
            limit = w[0] * med.max_mg_per_kg_day
            total = sum(d.amount_mg or 0 for d in day) + amount_mg
            if total > limit:
                warnings.append(t("{total} mg in 24 h exceeds the maximum of {limit} mg ({per_kg} mg/kg/day × {kg} kg).",
                                  total=f"{total:g}", limit=f"{limit:.0f}", per_kg=f"{med.max_mg_per_kg_day:g}", kg=f"{w[0]:g}"))
    return warnings


def give(s: Session, med: Medicine, at: datetime | None = None, amount_mg: float | None = None,
         amount_text: str = "", notes: str = "") -> MedicineDose:
    if amount_mg is None and not amount_text:
        sug = suggestion(s, med)
        if sug and "mg" in sug:
            amount_mg = sug["mg"]
    if not amount_text:
        if amount_mg is not None:
            amount_text = f"{amount_mg:g} mg"
            if med.concentration_mg_per_ml:
                amount_text += f" ({amount_mg / med.concentration_mg_per_ml:.2f} ml)"
        else:
            amount_text = med.dose_text
    d = MedicineDose(medicine_id=med.id, given_at=at or svc.now(), amount_mg=amount_mg, amount_text=amount_text, notes=notes)
    s.add(d)
    s.commit()
    return d


def active(s: Session) -> list[Medicine]:
    return list(s.scalars(select(Medicine).where(Medicine.active.is_(True)).order_by(Medicine.kind.desc(), Medicine.name)))


def find(s: Session, name: str) -> Medicine | None:
    name = name.strip().lower()
    meds = active(s)
    return next((m for m in meds if m.name.lower() == name), None) or next((m for m in meds if name in m.name.lower()), None)


def slots(med: Medicine) -> list[str]:
    return [t.strip() for t in med.times.split(",") if t.strip()]


def due_regular(s: Session) -> list[tuple[Medicine, str]]:
    """Regular medicines whose time slot has come today and that haven't been given for that slot."""
    current = svc.now()
    today0 = datetime.combine(current.date(), datetime.min.time())
    out = []
    for med in active(s):
        if med.kind != "regular":
            continue
        given_today = len(doses_since(s, med, today0))
        for i, slot in enumerate(slots(med)):
            try:
                t = svc.parse_time(slot)
            except ValueError:
                continue
            if current.time() < t or given_today > i:
                continue
            key = f"med_reminded:{med.id}:{current.date().isoformat()}:{slot}"
            if svc.kv_get(s, key):
                continue
            svc.kv_set(s, key, "1")
            out.append((med, slot))
    return out


def status_line(s: Session, med: Medicine) -> str:
    last = last_dose(s, med)
    line = f"💊 {med.name}" + (f" — {med.dose_text}" if med.dose_text else "")
    if med.kind == "regular" and med.times:
        line += f" · daily at {med.times}"
    if last:
        line += f"\n   last: {last.given_at:%d/%m %H:%M} ({last.amount_text})"
    nxt = next_allowed(s, med)
    if nxt and nxt > svc.now():
        line += f"\n   ⏳ next allowed at {nxt:%H:%M}"
    sug = suggestion(s, med)
    if sug and "mg" in sug:
        line += f"\n   dose for {sug['weight']:g} kg: {sug['mg']:g} mg" + (f" = {sug['ml']:g} ml" if "ml" in sug else "")
    return line
