"""Finance: expenses with categories, a medical-insurance flag (to submit / submitted / reimbursed) and reports."""

from __future__ import annotations

import csv
import io
import mimetypes
import re
import uuid
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from . import services as svc
from .config import settings
from .i18n import N_, t
from .models import Doctor, Expense, ExpenseCategory

CURRENCY_KEY = "finance_currency"
DEFAULT_CATEGORIES = [  # (name, icon, medical) — names are translated when created
    (N_("Doctors and visits"), "🩺", True), (N_("Pharmacy"), "💊", True), (N_("Hospital"), "🏥", True),
    (N_("Diapers and hygiene"), "🧷", False), (N_("Food and formula"), "🍼", False), (N_("Clothes"), "👕", False),
    (N_("Equipment and toys"), "🧸", False), (N_("Childcare"), "🏫", False), (N_("Other"), "💶", False),
]
INSURANCE = {"": N_("Not for the insurance"), "todo": N_("To submit"), "submitted": N_("Submitted"),
             "reimbursed": N_("Reimbursed")}
PERIODS = {"month": N_("This month"), "last_month": N_("Last month"), "year": N_("This year"),
           "last_year": N_("Last year"), "all": N_("All time"), "custom": N_("Custom dates")}


# ---------------------------------------------------------------- settings and categories

def currency(s: Session) -> str:
    return svc.kv_get(s, CURRENCY_KEY, "CHF") or "CHF"


def money(value: float | None, cur: str = "") -> str:
    if value is None:
        return ""
    txt = f"{value:,.2f}".replace(",", "'")  # 1'234.50, the Swiss way
    return f"{cur} {txt}".strip()


def ensure_categories(s: Session) -> None:
    if s.scalar(select(func.count(ExpenseCategory.id))):
        return
    for i, (name, icon, medical) in enumerate(DEFAULT_CATEGORIES):
        s.add(ExpenseCategory(name=t(name), icon=icon, medical=medical, position=i))
    s.commit()


def categories(s: Session) -> list[ExpenseCategory]:
    ensure_categories(s)
    return list(s.scalars(select(ExpenseCategory).order_by(ExpenseCategory.position, func.lower(ExpenseCategory.name))))


def save_category(s: Session, cat: ExpenseCategory | None, name: str, icon: str = "", medical: bool = False) -> ExpenseCategory:
    name = (name or "").strip()[:60]
    if not name:
        raise ValueError(t("Write the category name"))
    clash = s.scalar(select(ExpenseCategory).where(func.lower(ExpenseCategory.name) == name.lower()))
    if clash is not None and clash is not cat:
        raise ValueError(t("A category with this name already exists"))
    if cat is None:
        cat = ExpenseCategory(position=(s.scalar(select(func.max(ExpenseCategory.position))) or 0) + 1)
        s.add(cat)
    cat.name, cat.icon, cat.medical = name, (icon or "💶").strip()[:10], bool(medical)
    s.commit()
    return cat


def delete_category(s: Session, cat: ExpenseCategory) -> None:
    """Its expenses stay, without a category."""
    for e in s.scalars(select(Expense).where(Expense.category_id == cat.id)):
        e.category_id = None
    s.flush()
    s.delete(cat)
    s.commit()


def find_category(s: Session, word: str) -> ExpenseCategory | None:
    """For Telegram: exact name, then a name or word starting with it (pharm → Pharmacy)."""
    w = (word or "").strip().lower()
    if len(w) < 3:
        return None
    cats = categories(s)
    for c in cats:
        if c.name.lower() == w:
            return c
    for c in cats:
        if c.name.lower().startswith(w) or any(part.startswith(w) for part in re.split(r"\W+", c.name.lower())):
            return c
    return None


# ---------------------------------------------------------------- expenses

def insurance_state(e: Expense) -> str:
    if e.reimbursed is not None:
        return "reimbursed"
    if e.submitted:
        return "submitted"
    return "todo" if e.insurance else ""


def set_insurance(e: Expense, state: str, submitted_on: date | None = None, reimbursed: float | None = None) -> None:
    e.insurance = state in ("todo", "submitted", "reimbursed")
    e.submitted = state in ("submitted", "reimbursed")
    e.submitted_on = (submitted_on or e.submitted_on or svc.today()) if e.submitted else None
    e.reimbursed = (reimbursed if reimbursed is not None else e.reimbursed or 0.0) if state == "reimbursed" else None


def parse_amount(text: str) -> float:
    value = svc.parse_number((text or "").replace("'", "").replace("CHF", "").replace("€", "").strip())
    if value <= 0 or value > 10_000_000:
        raise ValueError(t("Write an amount greater than zero"))
    return round(value, 2)


def save_expense(s: Session, e: Expense | None, *, spent_on: date, amount: float, description: str = "", payee: str = "",
                 category_id: int | None = None, doctor_id: int | None = None, insurance: str | None = None,
                 submitted_on: date | None = None, reimbursed: float | None = None, notes: str = "",
                 source: str = "web") -> Expense:
    cat = s.get(ExpenseCategory, category_id) if category_id else None
    if e is None:
        e = Expense(source=source)
        s.add(e)
        if insurance is None:  # new medical bills are marked "to submit" unless said otherwise
            insurance = "todo" if cat is not None and cat.medical else ""
    e.spent_on, e.amount = spent_on, round(amount, 2)
    e.description, e.payee = (description or "").strip()[:300], (payee or "").strip()[:150]
    e.category_id = cat.id if cat else None
    e.doctor_id = doctor_id if doctor_id and s.get(Doctor, doctor_id) else None
    e.notes = (notes or "").strip()
    if insurance is not None:
        set_insurance(e, insurance if insurance in INSURANCE else "", submitted_on, reimbursed)
    s.commit()
    return e


def save_receipt(s: Session, e: Expense, data: bytes, original_name: str, mime: str = "") -> None:
    from .extras import safe_name

    remove_receipt(s, e, commit=False)
    original_name = safe_name(original_name or "receipt")
    sub = svc.now().strftime("%Y/%m")
    rel = f"{sub}/{uuid.uuid4().hex[:10]}_{original_name}"
    (settings.receipt_dir / sub).mkdir(parents=True, exist_ok=True)
    (settings.receipt_dir / rel).write_bytes(data)
    e.filename, e.original_name = rel, original_name
    e.mime = mime or mimetypes.guess_type(original_name)[0] or "application/octet-stream"
    s.commit()


def remove_receipt(s: Session, e: Expense, commit: bool = True) -> None:
    if e.filename:
        path = settings.receipt_dir / e.filename
        if path.is_file():
            path.unlink()
    e.filename = e.original_name = e.mime = ""
    if commit:
        s.commit()


def delete_expense(s: Session, e: Expense) -> None:
    remove_receipt(s, e, commit=False)
    s.delete(e)
    s.commit()


def mark_submitted(s: Session, ids: list[int], on: date | None = None) -> int:
    n = 0
    for e in s.scalars(select(Expense).where(Expense.id.in_(ids))):
        if not e.submitted:
            set_insurance(e, "submitted", on or svc.today())
            n += 1
    s.commit()
    return n


# ---------------------------------------------------------------- search and report

def period_range(period: str, start: date | None = None, end: date | None = None) -> tuple[date | None, date | None]:
    today = svc.today()
    if period == "month":
        return today.replace(day=1), today
    if period == "last_month":
        last = today.replace(day=1) - timedelta(days=1)
        return last.replace(day=1), last
    if period == "year":
        return today.replace(month=1, day=1), today
    if period == "last_year":
        return date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)
    if period == "custom":
        return start, end
    return None, None


def query(s: Session, *, start: date | None = None, end: date | None = None, category_id: int | None = None,
          insurance: str = "", q: str = "") -> list[Expense]:
    stmt = select(Expense).options(selectinload(Expense.category), selectinload(Expense.doctor))
    if start:
        stmt = stmt.where(Expense.spent_on >= start)
    if end:
        stmt = stmt.where(Expense.spent_on <= end)
    if category_id == -1:
        stmt = stmt.where(Expense.category_id.is_(None))
    elif category_id:
        stmt = stmt.where(Expense.category_id == category_id)
    if insurance == "todo":
        stmt = stmt.where(Expense.insurance.is_(True), Expense.submitted.is_(False))
    elif insurance == "submitted":
        stmt = stmt.where(Expense.submitted.is_(True), Expense.reimbursed.is_(None))
    elif insurance == "reimbursed":
        stmt = stmt.where(Expense.reimbursed.is_not(None))
    elif insurance == "insurance":
        stmt = stmt.where(Expense.insurance.is_(True))
    elif insurance == "none":
        stmt = stmt.where(Expense.insurance.is_(False))
    for word in (q or "").split():
        like = f"%{word}%"
        stmt = stmt.where(Expense.description.ilike(like) | Expense.payee.ilike(like) | Expense.notes.ilike(like))
    return list(s.scalars(stmt.order_by(Expense.spent_on.desc(), Expense.id.desc())))


def report(items: list[Expense]) -> dict:
    """Totals by category and by month, and the insurance situation."""
    by_cat: dict = {}
    by_month: dict = {}
    ins = {"todo": [0, 0.0], "submitted": [0, 0.0], "reimbursed": [0, 0.0]}
    reimbursed_total = 0.0
    for e in items:
        key = e.category_id or 0
        row = by_cat.setdefault(key, {"cat": e.category, "count": 0, "total": 0.0})
        row["count"] += 1
        row["total"] += e.amount
        m = e.spent_on.strftime("%Y-%m")
        by_month[m] = by_month.get(m, 0.0) + e.amount
        state = insurance_state(e)
        if state:
            ins[state][0] += 1
            ins[state][1] += e.amount
        if e.reimbursed:
            reimbursed_total += e.reimbursed
    total = sum(e.amount for e in items)
    cats = sorted(by_cat.values(), key=lambda r: -r["total"])
    for r in cats:
        r["share"] = (r["total"] / total * 100) if total else 0
    months = sorted(by_month.items())
    peak = max((v for _, v in months), default=0)
    return {"total": total, "count": len(items), "categories": cats, "insurance": ins,
            "months": [(m, v, (v / peak * 100) if peak else 0) for m, v in months],
            "reimbursed": reimbursed_total, "net": total - reimbursed_total}


def to_csv(items: list[Expense], cur: str) -> str:
    out = io.StringIO()
    w = csv.writer(out, delimiter=";")
    w.writerow([t("Date"), t("Amount") + f" ({cur})", t("Category"), t("Description"), t("Paid to"), t("Doctor"),
                t("Insurance"), t("Submitted on"), t("Reimbursed"), t("Notes"), t("Receipt")])
    for e in sorted(items, key=lambda x: (x.spent_on, x.id)):
        w.writerow([e.spent_on.isoformat(), f"{e.amount:.2f}", e.category.name if e.category else "", e.description,
                    e.payee, e.doctor.name if e.doctor else "", t(INSURANCE[insurance_state(e)]),
                    e.submitted_on.isoformat() if e.submitted_on else "",
                    f"{e.reimbursed:.2f}" if e.reimbursed is not None else "", e.notes, "✓" if e.filename else ""])
    return "﻿" + out.getvalue()  # BOM: Excel opens the accents correctly


# ---------------------------------------------------------------- Telegram

def parse_telegram(s: Session, text: str) -> dict:
    """'/expense 45.50 pharmacy paracetamol #insurance' → amount, category, description, insurance.
    The date can be given first or last: today, yesterday, 12/11 or 12/11/2026."""
    words = (text or "").split()
    spent_on = svc.today()
    for idx in (0, -1):
        # only words that are clearly dates: 12.50 is an amount, not 12 May
        if len(words) > 1 and ("/" in words[idx] or re.fullmatch(r"\d{4}-\d{2}-\d{2}", words[idx])
                               or words[idx].lower() in ("today", "yesterday", "oggi", "ieri")):
            try:
                spent_on = svc.parse_date(words[idx])
                words.pop(idx)
                break
            except ValueError:
                pass
    if not words:
        raise ValueError("usage")
    amount = parse_amount(words.pop(0))
    insurance = None
    rest = []
    for w in words:
        lw = w.lower()
        if lw in ("#insurance", "#ins", "#assicurazione", "#cassa", "#seguro", "#lamal", "#kk"):
            insurance = "todo"
        elif lw in ("#noinsurance", "#noins", "#private"):
            insurance = ""
        else:
            rest.append(w)
    cat = find_category(s, rest[0]) if rest else None
    if cat is not None:
        rest = rest[1:]
    if cat is None:
        cat = next((c for c in categories(s) if c.name == t("Other")), None)
    return {"spent_on": spent_on, "amount": amount, "category_id": cat.id if cat else None,
            "description": " ".join(rest), "insurance": insurance}


def expense_line(e: Expense, cur: str) -> str:
    icon = e.category.icon if e.category else "💶"
    state = {"todo": " 📤", "submitted": " ✅", "reimbursed": " 💰"}.get(insurance_state(e), "")
    what = " — ".join(x for x in (e.description, e.payee) if x) or (e.category.name if e.category else "")
    return f"#{e.id} {e.spent_on:%d/%m} {icon} {money(e.amount, cur)} {what}{state}".rstrip()


def report_text(s: Session, period: str = "month") -> str:
    cur = currency(s)
    start, end = period_range(period)
    items = query(s, start=start, end=end)
    r = report(items)
    title = t(PERIODS.get(period, PERIODS["month"]))
    lines = [f"💰 {title}: {money(r['total'], cur)} ({r['count']})"]
    for row in r["categories"]:
        name = f"{row['cat'].icon} {row['cat'].name}" if row["cat"] else "💶 " + t("No category")
        lines.append(f"{name}: {money(row['total'], cur)} · {row['share']:.0f}%")
    ins = r["insurance"]
    lines.append("")
    lines.append("🏥 " + t("Insurance") + f": 📤 {t('To submit')} {ins['todo'][0]} ({money(ins['todo'][1], cur)}) · "
                 f"✅ {t('Submitted')} {ins['submitted'][0]} · 💰 {t('Reimbursed')} {money(r['reimbursed'], cur)}")
    return "\n".join(lines)
