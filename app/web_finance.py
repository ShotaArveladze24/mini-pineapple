"""Web routes: Finance (expenses, insurance submissions, categories, report and CSV export)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response

from . import finance as fin
from . import services as svc
from .config import settings
from .i18n import t
from .models import Expense, ExpenseCategory
from .web import DB, get_or_404, go, render

router = APIRouter(prefix="/finance")
MAX_RECEIPT = 15 * 1024 * 1024


def _d(value: str, default: date | None = None) -> date | None:
    if not value:
        return default
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(400, t("Invalid date"))


def _id(value: str) -> int | None:
    return int(value) if value.lstrip("-").isdigit() else None


def _filters(period: str, start: str, end: str, cat: str, ins: str, q: str) -> dict:
    period = period if period in fin.PERIODS else "month"
    d1, d2 = fin.period_range(period, _d(start), _d(end))
    return {"period": period, "start": d1, "end": d2, "cat": _id(cat), "ins": ins, "q": q.strip()}


def page(request: Request, s, active: str, template: str, **ctx):
    from . import doctors as dr

    cur = fin.currency(s)
    todo = fin.query(s, insurance="todo")
    return render(request, template, active=active, cur=cur, money=fin.money, cats=fin.categories(s),
                  INSURANCE=fin.INSURANCE, PERIODS=fin.PERIODS, state=fin.insurance_state, today=svc.today(),
                  to_submit=len(todo), to_submit_total=sum(e.amount for e in todo), doctors=dr.list_doctors(s), **ctx)


async def _receipt(s, e: Expense, receipt: UploadFile | None) -> None:
    if receipt is None or not receipt.filename:
        return
    data = await receipt.read()
    if len(data) > MAX_RECEIPT:
        raise HTTPException(400, t("The file is too big (max {n} MB)", n=MAX_RECEIPT // 1048576))
    if data:
        fin.save_receipt(s, e, data, receipt.filename, receipt.content_type or "")


# ---------------------------------------------------------------- expenses

@router.get("")
def finance_page(request: Request, s: DB, period: str = "month", start: str = "", end: str = "", cat: str = "",
                 ins: str = "", q: str = ""):
    f = _filters(period, start, end, cat, ins, q)
    items = fin.query(s, start=f["start"], end=f["end"], category_id=f["cat"], insurance=f["ins"], q=f["q"])
    return page(request, s, "finance", "finance.html", items=items, f=f, total=sum(e.amount for e in items))


def _expense_fields(spent_on, amount, description, payee, category_id, doctor_id, insurance, submitted_on, reimbursed,
                    notes) -> dict:
    try:
        value = fin.parse_amount(amount)
        back = fin.parse_amount(reimbursed) if insurance == "reimbursed" and reimbursed.strip() else None
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return dict(spent_on=_d(spent_on, svc.today()), amount=value, description=description, payee=payee,
                category_id=_id(category_id), doctor_id=_id(doctor_id), insurance=None if insurance == "auto" else ("" if insurance == "none" else insurance),
                submitted_on=_d(submitted_on), reimbursed=back, notes=notes)


@router.post("")
async def finance_add(
    s: DB,
    amount: Annotated[str, Form()],
    spent_on: Annotated[str, Form()] = "",
    description: Annotated[str, Form()] = "",
    payee: Annotated[str, Form()] = "",
    category_id: Annotated[str, Form()] = "",
    doctor_id: Annotated[str, Form()] = "",
    insurance: Annotated[str, Form()] = "auto",
    notes: Annotated[str, Form()] = "",
    receipt: Annotated[UploadFile | None, File()] = None,
):
    e = fin.save_expense(s, None, **_expense_fields(spent_on, amount, description, payee, category_id, doctor_id,
                                                    insurance, "", "", notes))
    await _receipt(s, e, receipt)
    return go(f"/finance#x{e.id}")


@router.post("/submitted")
def finance_submitted(s: DB, ids: Annotated[list[int], Form()] = [], on: Annotated[str, Form()] = ""):  # noqa: B006
    fin.mark_submitted(s, ids, _d(on, svc.today()))
    return go("/finance?period=all&ins=submitted")


@router.post("/currency")
def finance_currency(s: DB, currency: Annotated[str, Form()] = "CHF"):
    svc.kv_set(s, fin.CURRENCY_KEY, (currency.strip().upper() or "CHF")[:5])
    return go("/finance/categories")


# ---------------------------------------------------------------- report

@router.get("/report")
def finance_report(request: Request, s: DB, period: str = "year", start: str = "", end: str = "", cat: str = "",
                   ins: str = ""):
    f = _filters(period, start, end, cat, ins, "")
    items = fin.query(s, start=f["start"], end=f["end"], category_id=f["cat"], insurance=f["ins"])
    return page(request, s, "finance_report", "finance_report.html", f=f, r=fin.report(items))


@router.get("/report.csv")
def finance_csv(s: DB, period: str = "year", start: str = "", end: str = "", cat: str = "", ins: str = ""):
    f = _filters(period, start, end, cat, ins, "")
    items = fin.query(s, start=f["start"], end=f["end"], category_id=f["cat"], insurance=f["ins"])
    name = f"expenses-{f['start'] or 'start'}-{f['end'] or svc.today()}.csv"
    return Response(fin.to_csv(items, fin.currency(s)), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ---------------------------------------------------------------- categories

@router.get("/categories")
def finance_categories(request: Request, s: DB):
    from sqlalchemy import func, select

    counts = dict(s.execute(select(Expense.category_id, func.count(Expense.id)).group_by(Expense.category_id)).all())
    return page(request, s, "finance_categories", "finance_categories.html", counts=counts)


@router.post("/categories")
def finance_category_add(s: DB, name: Annotated[str, Form()], icon: Annotated[str, Form()] = "",
                         medical: Annotated[str, Form()] = ""):
    try:
        fin.save_category(s, None, name, icon, bool(medical))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return go("/finance/categories")


@router.post("/categories/{cid}")
def finance_category_update(s: DB, cid: int, name: Annotated[str, Form()], icon: Annotated[str, Form()] = "",
                            medical: Annotated[str, Form()] = ""):
    try:
        fin.save_category(s, get_or_404(s, ExpenseCategory, cid), name, icon, bool(medical))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return go("/finance/categories")


@router.post("/categories/{cid}/delete")
def finance_category_delete(s: DB, cid: int):
    fin.delete_category(s, get_or_404(s, ExpenseCategory, cid))
    return go("/finance/categories")


# ---------------------------------------------------------------- one expense

@router.get("/{eid}")
def expense_page(request: Request, s: DB, eid: int):
    return page(request, s, "finance", "finance_expense.html", e=get_or_404(s, Expense, eid))


@router.post("/{eid}")
async def expense_update(
    s: DB,
    eid: int,
    amount: Annotated[str, Form()],
    spent_on: Annotated[str, Form()] = "",
    description: Annotated[str, Form()] = "",
    payee: Annotated[str, Form()] = "",
    category_id: Annotated[str, Form()] = "",
    doctor_id: Annotated[str, Form()] = "",
    insurance: Annotated[str, Form()] = "",
    submitted_on: Annotated[str, Form()] = "",
    reimbursed: Annotated[str, Form()] = "",
    notes: Annotated[str, Form()] = "",
    receipt: Annotated[UploadFile | None, File()] = None,
):
    e = get_or_404(s, Expense, eid)
    fin.save_expense(s, e, **_expense_fields(spent_on, amount, description, payee, category_id, doctor_id, insurance,
                                             submitted_on, reimbursed, notes))
    await _receipt(s, e, receipt)
    return go(f"/finance/{eid}")


@router.post("/{eid}/delete")
def expense_delete(s: DB, eid: int):
    fin.delete_expense(s, get_or_404(s, Expense, eid))
    return go("/finance")


@router.get("/{eid}/receipt")
def expense_receipt(s: DB, eid: int, download: bool = False):
    e = get_or_404(s, Expense, eid)
    path = settings.receipt_dir / e.filename if e.filename else None
    if path is None or not path.is_file():
        raise HTTPException(404, t("Not found"))
    # only pictures and PDFs open in the browser; anything else (e.g. an .html file) is downloaded
    viewable = (e.mime.startswith("image/") and "svg" not in e.mime) or e.mime == "application/pdf"
    inline = viewable and not download
    return FileResponse(path, media_type=e.mime if viewable else "application/octet-stream",
                        filename=e.original_name or "receipt", content_disposition_type="inline" if inline else "attachment",
                        headers={"X-Content-Type-Options": "nosniff"})


@router.post("/{eid}/receipt/delete")
def expense_receipt_delete(s: DB, eid: int):
    fin.remove_receipt(s, get_or_404(s, Expense, eid))
    return go(f"/finance/{eid}")
