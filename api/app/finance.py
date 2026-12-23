"""Shared accounting conventions for the dashboard, analytics and risk tools."""

from calendar import monthrange
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select

from .models import Transaction


def minor(value):
    return int((Decimal(str(value)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def major(cents):
    return cents / 100


def month(date, offset):
    y, m = divmod(date.year * 12 + date.month - 1 + offset, 12)
    return date.replace(year=y, month=m + 1, day=min(date.day, monthrange(y, m + 1)[1]))


def annual_cost(sub):
    return minor(sub.amount) * (12 if sub.cycle == "monthly" else 1)


def monthly_cash(db, uid, n=6):
    """Sum both sides over the same observed calendar months. Skip incomplete current month."""
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    start = today.replace(day=1)
    rows = db.scalars(
        select(Transaction).where(
            Transaction.user_id == uid,
            Transaction.date >= month(start, -n),
            Transaction.date < today + timedelta(days=1),
        )
    ).all()
    periods = defaultdict(lambda: [0, 0])
    for row in rows:
        periods[row.date.strftime("%Y-%m")][row.type == "expense"] += minor(row.amount)
    closed = [periods[k] for k in sorted(periods) if k != today.strftime("%Y-%m")]
    return closed or list(periods.values())
