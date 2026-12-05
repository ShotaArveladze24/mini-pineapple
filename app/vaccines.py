"""Vaccination tracker: Swiss schedule (BAG/EKIF 2026) + status, reminders, marking doses."""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import groupby

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import services as svc
from .i18n import LabelDict, N_, t, tn
from .models import VaccineDose

SCHEDULE_NAME = "Swiss Vaccination Plan 2026 (FOPH/BAG & EKIF)"
SCHEDULE_URL = "https://www.bag.admin.ch/de/schweizerischer-impfplan"
CATEGORY_LABELS = LabelDict({
    "basic": N_("basic"),
    "complementary": N_("complementary"),
    "passive": N_("passive immunisation"),
    "custom": N_("added by you"),
})

HEXA = ("DTPa-IPV-Hib-HBV", "6-in-1: diphtheria, tetanus, whooping cough, polio, Hib, hepatitis B")
PCV = ("PCV", "Pneumococcal")
ROTA = ("RV", "Rotavirus (oral drops)")
MENB = ("4CMenB", "Meningococcal B")
MMRV = ("MMRV", "Measles, mumps, rubella + chickenpox")
ACWY = ("MenACWY", "Meningococcal A, C, W, Y")


@dataclass(frozen=True)
class Item:
    key: str
    vaccine: tuple[str, str]
    dose: str
    category: str
    age_label: str
    due: tuple[str, int]  # ("m", months) or ("d", days) after birth
    end: tuple[str, int] | None = None  # exclusive end of the recommended window
    guidance: str = ""


# Source: Schweizerischer Impfplan 2026, Tabelle 1 and chapters 1.1–1.3 (BAG/EKIF, Feb 2026).
# A recommended age "12 months" means from the 1st birthday until the day before 13 months.
SWISS_2026: list[Item] = [
    Item("hexa-1", HEXA, "Dose 1 of 3", "basic", "2 months", ("m", 2), ("m", 3)),
    Item("pcv-1", PCV, "Dose 1 of 3", "basic", "2 months", ("m", 2), ("m", 3)),
    Item("rota-1", ROTA, "Dose 1 of 2", "complementary", "2 months", ("m", 2), ("d", 112),
         "Possible from 6 weeks. Must be given by 15 weeks + 6 days at the latest."),
    Item("menb-1", MENB, "Dose 1 of 3", "complementary", "3 months", ("m", 3), ("m", 4),
         "Ideally on a separate visit from the 2- and 4-month shots to reduce fever "
         "(can be combined with them, with paracetamol prophylaxis)."),
    Item("hexa-2", HEXA, "Dose 2 of 3", "basic", "4 months", ("m", 4), ("m", 5)),
    Item("pcv-2", PCV, "Dose 2 of 3", "basic", "4 months", ("m", 4), ("m", 5)),
    Item("rota-2", ROTA, "Dose 2 of 2", "complementary", "4 months", ("m", 4), ("d", 168),
         "At least 4 weeks after dose 1, by 23 weeks + 6 days at the latest. "
         "Not allowed from 24 weeks of age."),
    Item("menb-2", MENB, "Dose 2 of 3", "complementary", "5 months", ("m", 5), ("m", 6),
         "At least 2 months after dose 1."),
    Item("mmrv-1", MMRV, "Dose 1 of 2", "basic", "9 months", ("m", 9), ("m", 10)),
    Item("hexa-3", HEXA, "Dose 3 of 3 (booster)", "basic", "12 months", ("m", 12), ("m", 13),
         "Should be completed before 13 months. Not before 11 months."),
    Item("pcv-3", PCV, "Dose 3 of 3 (booster)", "basic", "12 months", ("m", 12), ("m", 13),
         "Should be completed before 13 months."),
    Item("mmrv-2", MMRV, "Dose 2 of 2", "basic", "12 months", ("m", 12), ("m", 13),
         "The three 12-month injections can be given on the same day or on separate visits."),
    Item("menb-3", MENB, "Dose 3 of 3", "complementary", "12–18 months", ("m", 12), ("m", 19),
         "At least 6 months after dose 2. Can be given together with MenACWY."),
    Item("acwy-1", ACWY, "1 or 2 doses (depends on vaccine)", "complementary", "12–18 months", ("m", 12), ("m", 19),
         "Can be given together with the 3rd MenB dose (\"meningococcal package\")."),
    Item("dtpaipv-4y", ("DTPa-IPV", "Diphtheria, tetanus, whooping cough, polio"), "Booster", "basic",
         "4–7 years", ("m", 48), ("m", 96), "Ideally when starting school."),
    Item("dtpa-11y", ("dTpa", "Diphtheria, tetanus, whooping cough"), "Booster", "basic",
         "11–15 years", ("m", 132), ("m", 192)),
    Item("hpv-1", ("HPV", "Human papillomavirus (HPV)"), "Dose 1 of 2", "basic", "11–14 years", ("m", 132), ("m", 180),
         "2-dose schedule if the 1st dose is given before the 15th birthday (otherwise 3 doses)."),
    Item("hpv-2", ("HPV", "Human papillomavirus (HPV)"), "Dose 2 of 2", "basic", "11–14 years", ("m", 138), None,
         "6 months after dose 1."),
    Item("acwy-11y", ACWY, "1 dose", "complementary", "11–15 years", ("m", 132), ("m", 192)),
    Item("menb-11y-1", MENB, "Dose 1 of 2", "complementary", "11–15 years", ("m", 132), ("m", 192)),
    Item("menb-11y-2", MENB, "Dose 2 of 2", "complementary", "11–15 years", ("m", 133), ("m", 192),
         "At least 1 month after dose 1."),
]


# ---------------------------------------------------------------- dates

def add_months(d: date, months: int) -> date:
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def _offset(birth: date, spec: tuple[str, int]) -> date:
    unit, n = spec
    return add_months(birth, n) if unit == "m" else birth + timedelta(days=n)


def rsv_dates(birth: date) -> tuple[date, date]:
    """Single long-acting RSV antibody dose in the 1st year, timing by birth month."""
    first_birthday = add_months(birth, 12) - timedelta(days=1)
    if birth.month >= 10 or birth.month <= 3:
        return birth + timedelta(days=3), first_birthday  # ideally in the first week
    return date(birth.year, 10, 1), first_birthday  # born April–September: in October


def planned_dates(item: Item, birth: date) -> tuple[date, date | None]:
    due = _offset(birth, item.due)
    end = _offset(birth, item.end) - timedelta(days=1) if item.end else None
    return due, end


# ---------------------------------------------------------------- plan

def doses(s: Session) -> list[VaccineDose]:
    return list(s.scalars(select(VaccineDose).order_by(VaccineDose.due_date, VaccineDose.sort, VaccineDose.id)))


RSV_TEXTS = (("RSV mAb", "RSV antibody (e.g. nirsevimab), one injection"), "Single dose", "passive", "1st RSV season",
             "Not needed if the mother received the RSV vaccine in pregnancy (births October–March). "
             "Born Oct–Mar: in the first week of life. Born Apr–Sep: in October.")


def translatable_texts() -> list[str]:
    """Plan texts are stored in English in the database and translated when shown."""
    out = [RSV_TEXTS[0][1], RSV_TEXTS[1], RSV_TEXTS[3], RSV_TEXTS[4]]
    for it in SWISS_2026:
        out += [it.vaccine[1], it.dose, it.age_label, it.guidance]
    return [x for x in dict.fromkeys(out) if x]


def load_schedule(s: Session, birth: date) -> int:
    """Add missing schedule doses and recalculate dates of planned ones. Returns number added."""
    existing = {d.schedule_key: d for d in s.scalars(select(VaccineDose).where(VaccineDose.schedule_key != ""))}
    added = 0
    rows = [("rsv-1", *RSV_TEXTS[:4], *rsv_dates(birth), RSV_TEXTS[4])] + [
        (it.key, it.vaccine, it.dose, it.category, it.age_label, *planned_dates(it, birth), it.guidance)
        for it in SWISS_2026
    ]
    for sort, (key, (code, name), dose, cat, age, due, end, guidance) in enumerate(rows):
        d = existing.get(key)
        if d is None:
            s.add(VaccineDose(
                schedule_key=key, vaccine=code, name=name, dose_label=dose, category=cat, age_label=age,
                due_date=due, window_end=end, guidance=guidance, sort=sort,
                reminded=due < svc.today(),  # don't send reminders for dates already past
            ))
            added += 1
        elif d.given_on is None and not d.due_manual and d.due_date != due:
            d.due_date, d.window_end = due, end
            d.reminded = due < svc.today()
    s.commit()
    return added


def recalculate(s: Session, birth: date | None) -> None:
    """Called when the birth date changes."""
    if birth and s.scalar(select(VaccineDose.id).where(VaccineDose.schedule_key != "").limit(1)):
        load_schedule(s, birth)


# ---------------------------------------------------------------- status

def status(d: VaccineDose, today: date | None = None) -> str:
    today = today or svc.today()
    if d.given_on:
        return "given"
    if d.skipped:
        return "skipped"
    if d.window_end and today > d.window_end:
        return "overdue"
    if today >= d.due_date:
        return "due"
    if (d.due_date - today).days <= 30:
        return "soon"
    return "planned"


STATUS_LABELS = LabelDict({
    "given": N_("✅ given"), "skipped": N_("⏭ skipped"), "overdue": N_("⚠️ overdue"),
    "due": N_("💉 due now"), "soon": N_("🔜 due soon"), "planned": N_("🗓 planned"),
})


def open_doses(s: Session) -> list[VaccineDose]:
    return [d for d in doses(s) if not d.given_on and not d.skipped]


def next_visit(s: Session) -> tuple[date, list[VaccineDose]] | None:
    """The earliest due date among open doses, with all doses due that day."""
    pending = open_doses(s)
    if not pending:
        return None
    first = pending[0].due_date
    return first, [d for d in pending if d.due_date == first]


def overdue(s: Session) -> list[VaccineDose]:
    return [d for d in open_doses(s) if status(d) == "overdue"]


def groups(items: list[VaccineDose]) -> list[tuple[str, date, list[VaccineDose]]]:
    """Group doses by visit (age label + due date), in date order."""
    out = []
    for (age, due), grp in groupby(items, key=lambda d: (d.age_label or "Other", d.due_date)):
        out.append((age, due, list(grp)))
    return out


def counts(s: Session) -> dict[str, int]:
    all_doses = doses(s)
    return {
        "total": len(all_doses),
        "given": sum(1 for d in all_doses if d.given_on),
        "skipped": sum(1 for d in all_doses if d.skipped),
        "overdue": sum(1 for d in all_doses if status(d) == "overdue"),
    }


def mark_given(s: Session, ids: list[int], on: date | None = None, product: str = "", lot: str = "",
               given_by: str = "", notes: str = "") -> list[VaccineDose]:
    on = on or svc.today()
    done = []
    for i in ids:
        d = s.get(VaccineDose, i)
        if d is None:
            continue
        d.given_on, d.skipped = on, False
        if product:
            d.product = product.strip()
        if lot:
            d.lot = lot.strip()
        if given_by:
            d.given_by = given_by.strip()
        if notes:
            d.notes = notes.strip()
        done.append(d)
    s.commit()
    return done


def mark_visit_given(s: Session, due: date, on: date | None = None, given_by: str = "") -> list[VaccineDose]:
    ids = [d.id for d in open_doses(s) if d.due_date == due]
    return mark_given(s, ids, on, given_by=given_by)


# ---------------------------------------------------------------- text (bot / reminders)

def dose_line(d: VaccineDose, with_id: bool = True) -> str:
    st = status(d)
    head = f"#{d.id} " if with_id else ""
    line = f"{head}{d.name} — {d.dose_label}"
    if st == "given":
        line += f" ✅ {d.given_on:%d/%m/%Y}"
    elif st == "skipped":
        line += " ⏭"
    elif st == "overdue":
        line += f" ⚠️ overdue (recommended until {d.window_end:%d/%m/%Y})"
    if d.category == "complementary":
        line += " (complementary)"
    return line


def days_text(d: date) -> str:
    n = (d - svc.today()).days
    if n == 0:
        return t("today")
    if n == 1:
        return t("tomorrow")
    if n == -1:
        return t("yesterday")
    if abs(n) < 60:
        return t("in {n} days", n=n) if n > 0 else t("{n} days ago", n=-n)
    months = round(abs(n) / 30.4)
    return t("in {n} months", n=months) if n > 0 else t("{n} months ago", n=months)


def visit_text(due: date, items: list[VaccineDose], title: str) -> str:
    age = items[0].age_label
    lines = [f"{title}", f"🗓 {due:%a %d/%m/%Y} · {age} · {days_text(due)}"]
    lines += [f"• {dose_line(d)}" for d in items]
    tips = {d.guidance for d in items if d.guidance}
    if tips:
        lines.append("")
        lines += [f"ℹ️ {t}" for t in sorted(tips)]
    return "\n".join(lines)


def summary_text(s: Session) -> str:
    c = counts(s)
    if not c["total"]:
        return ("💉 No vaccination plan yet.\nSet the birth date in the web app (Settings), "
                "then open Vaccines → Load Swiss schedule.")
    lines = [f"💉 Vaccinations: {c['given']} of {c['total'] - c['skipped']} given"]
    late = overdue(s)
    if late:
        lines.append("\n⚠️ Overdue:")
        lines += [f"• {dose_line(d)}" for d in late]
    nv = next_visit(s)
    if nv and not all(status(d) == "overdue" for d in nv[1]):
        lines.append("")
        lines.append(visit_text(nv[0], nv[1], "Next visit:"))
    elif not nv:
        lines.append("All planned doses are done 🎉")
    lines.append("\nMark as given: /vaccinated <id> [date]")
    return "\n".join(lines)


def digest_lines(s: Session) -> list[str]:
    """Vaccination lines for the morning summary: overdue + due within 7 days."""
    today = svc.today()
    items = [d for d in open_doses(s) if status(d) == "overdue" or (d.due_date - today).days <= 7]
    if not items:
        return []
    return ["\n💉 Vaccinations:"] + [f"• {d.due_date:%d/%m} {dose_line(d)}" for d in items]
