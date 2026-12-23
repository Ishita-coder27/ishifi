from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy import String, func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Budget, Transaction, User
from ..security import current_user
from .budgets import month_bounds

router = APIRouter(prefix="/api/analytics", tags=["analytics"])


def shift_month(ym: str, back: int) -> str:
    y, m = int(ym[:4]), int(ym[5:7])
    m -= back
    while m < 1:
        m += 12
        y -= 1
    return f"{y:04d}-{m:02d}"


@router.get("/summary")
def summary(month: str = "", user: User = Depends(current_user), db: Session = Depends(get_db)):
    ym, start, end = month_bounds(month or None)
    base = (Transaction.user_id == user.id, Transaction.date >= start, Transaction.date < min(end,datetime.now().replace(hour=0,minute=0,second=0,microsecond=0)+timedelta(days=1)))
    income = db.scalar(select(func.coalesce(func.sum(Transaction.amount), 0)).where(*base, Transaction.type == "income")) or 0
    expense = db.scalar(select(func.coalesce(func.sum(Transaction.amount), 0)).where(*base, Transaction.type == "expense")) or 0
    by_cat = db.execute(
        select(Transaction.category, func.sum(Transaction.amount), func.count())
        .where(*base, Transaction.type == "expense")
        .group_by(Transaction.category)
        .order_by(func.sum(Transaction.amount).desc())
    ).all()
    return {
        "month": ym,
        "income": round(income, 2),
        "expense": round(expense, 2),
        "net": round(income - expense, 2),
        "savingsRate": round((income - expense) / income * 100, 1) if income > 0 else 0,
        "byCategory": [{"category": c, "total": round(t, 2), "count": n} for c, t, n in by_cat],
    }


@router.get("/trends")
def trends(months: int = Query(6, ge=1, le=24), user: User = Depends(current_user), db: Session = Depends(get_db)):
    now_ym = datetime.now().strftime("%Y-%m")
    out = []
    for back in range(months - 1, -1, -1):
        ym, start, end = month_bounds(shift_month(now_ym, back))
        base = (Transaction.user_id == user.id, Transaction.date >= start, Transaction.date < min(end,datetime.now().replace(hour=0,minute=0,second=0,microsecond=0)+timedelta(days=1)))
        income = db.scalar(select(func.coalesce(func.sum(Transaction.amount), 0)).where(*base, Transaction.type == "income")) or 0
        expense = db.scalar(select(func.coalesce(func.sum(Transaction.amount), 0)).where(*base, Transaction.type == "expense")) or 0
        out.append({"month": ym, "income": round(income, 2), "expense": round(expense, 2), "net": round(income - expense, 2)})
    return {"trends": out}


@router.get("/daily")
def daily(month: str = "", user: User = Depends(current_user), db: Session = Depends(get_db)):
    ym, start, end = month_bounds(month or None)
    rows = db.execute(
        select(func.substr(Transaction.date.cast(String), 1, 10), Transaction.type, func.sum(Transaction.amount))
        .where(Transaction.user_id == user.id, Transaction.date >= start, Transaction.date < min(end,datetime.now().replace(hour=0,minute=0,second=0,microsecond=0)+timedelta(days=1)))
        .group_by(func.substr(Transaction.date.cast(String), 1, 10), Transaction.type)
    ).all()
    days: dict[str, dict] = {}
    for d, typ, total in rows:
        days.setdefault(d, {"date": d, "income": 0, "expense": 0})
        days[d][typ] = round(total, 2)
    return {"month": ym, "days": sorted(days.values(), key=lambda x: x["date"])}


@router.get("/heatmap")
def heatmap(weeks: int = Query(20, ge=4, le=53), user: User = Depends(current_user), db: Session = Depends(get_db)):
    end = datetime.now()
    start = end - timedelta(weeks=weeks)
    rows = db.execute(
        select(func.substr(Transaction.date.cast(String), 1, 10), func.sum(Transaction.amount))
        .where(Transaction.user_id == user.id, Transaction.type == "expense",
               Transaction.date >= start, Transaction.date <= end)
        .group_by(func.substr(Transaction.date.cast(String), 1, 10))
    ).all()
    return {"from": start.strftime("%Y-%m-%d"), "to": end.strftime("%Y-%m-%d"),
            "days": [{"date": d, "total": round(t, 2)} for d, t in rows]}


@router.get("/score")
def score(user: User = Depends(current_user), db: Session = Depends(get_db)):
    from ..tier3 import AdvancedAnalytics
    analyzer = AdvancedAnalytics(user.id)
    try:
        value = analyzer.calculate_financial_health()
        return {"score": value["overall_score"], "grade": value["grade"],
                "parts": {k: v["score"] for k,v in value["weights"].items()}}
    finally:
        analyzer.close()
