"""Account-scoped transaction alerts, forecast backtests and operational controls."""

from collections import defaultdict
from datetime import date, datetime, timedelta
from statistics import median

import numpy as np
from sqlalchemy import select

from .finance import major, minor, month
from .ml import SpendingAnalyzer
from .models import Budget, Transaction, TwoFactorAuth
from .projections import Scenario, projection
from .reconcile import key, normalize, owned
from .risk_models import BankLine, Plan, Receipt, Refund, Review, Statement


def refunds(db, user):
    lines = owned(db, BankLine, user.id)
    batches = owned(db, Statement, user.id)
    valid = [s for s in batches if not s.difference]
    through = max((s.through for s in valid), default=None)
    result = []
    for case in owned(db, Refund, user.id):
        credits = [l for l in lines if l.refund_id == case.id]
        received = sum(l.cents for l in credits)
        left = case.promised - received
        stale = not through or through < date.today() - timedelta(days=1)
        status = (
            "Closed"
            if not left
            else "Refresh statement"
            if stale
            else "Overdue"
            if case.due < through
            else "Pending"
        )
        draft = (
            f"Hello {case.merchant}, I expected a refund of {user.currency}{major(case.promised):,.2f} "
            f"by {case.due}. My statement through {through} shows {user.currency}{major(received):,.2f} "
            f"credited. Could you confirm the status of the remaining {user.currency}{major(left):,.2f}?"
        )
        result.append(
            {
                "id": case.id,
                "merchant": case.merchant,
                "promised": major(case.promised),
                "received": major(received),
                "remaining": major(left),
                "due": case.due,
                "status": status,
                "credits": [l.id for l in credits],
                "purchase": case.purchase_id,
                "draft": draft if status == "Overdue" else "",
            }
        )
    return result


def warnings(db, uid):
    reviews = {r.key: r.decision for r in owned(db, Review, uid)}
    alerts = []

    def flag(identity, kind, amount, reason, ref):
        k = key(identity, kind, amount, reason)
        alerts.append(
            {
                "key": k,
                "kind": kind,
                "amount": amount,
                "reason": reason,
                "reference": ref,
                "decision": reviews.get(k),
            }
        )

    today = date.today()
    txs = sorted(
        [
            t
            for t in owned(db, Transaction, uid)
            if t.type == "expense" and today - timedelta(days=180) <= t.date.date() <= today
        ],
        key=lambda t: (t.date, t.id),
    )
    by_merchant = defaultdict(list)
    for t in txs:
        name = normalize(t.note)
        previous = by_merchant[name]
        if previous and name:
            last = previous[-1]
            age = (t.date.date() - last.date.date()).days
            if age <= 1 and minor(t.amount) == minor(last.amount):
                flag(
                    t.id,
                    "Possible duplicate",
                    t.amount,
                    "Same merchant and amount within one day",
                    t.note,
                )
            elif (
                len(previous) >= 2
                and 24 <= age <= 38
                and 24 <= (last.date - previous[-2].date).days <= 38
            ):
                usual = median([p.amount for p in previous[-3:]])
                if t.amount > usual * 1.08 and usual:
                    flag(
                        t.id,
                        "Recurring price rise",
                        t.amount,
                        f"Up {(t.amount / usual - 1) * 100:.0f}% vs prior median {usual:,.2f}",
                        t.note,
                    )
        previous.append(t)
    if len(txs) >= 10:
        detector = SpendingAnalyzer(uid, db)
        for a in detector.detect_anomalies():
            flag(
                a["transaction_id"],
                "Unusual spending",
                a["amount"],
                a["reason"],
                a["note"] or a["category"],
            )
    for line in owned(db, BankLine, uid):
        if line.status == "review" and line.cents < 0:
            flag(
                ("bank", line.id),
                "Unresolved debit",
                major(-line.cents),
                line.reason,
                line.merchant,
            )
    return sorted(alerts, key=lambda a: (bool(a["decision"]), -a["amount"]))


def measured(db, uid):
    """Replay the category linear forecast on complete contiguous historical periods."""
    today = date.today()
    months = defaultdict(lambda: defaultdict(int))
    for t in owned(db, Transaction, uid):
        if t.type == "expense" and t.date.date() < today.replace(day=1):
            months[t.date.strftime("%Y-%m")][t.category] += minor(t.amount)
    results = []
    for m in sorted(months)[-12:]:
        first = datetime.strptime(m, "%Y-%m")
        window = [month(first, -i).strftime("%Y-%m") for i in range(6, 0, -1)]
        history = []
        for k in window:
            if k in months:
                history.append(months[k])
            else:
                history = []
        if len(history) < 3:
            continue
        labels = set().union(*history)
        pred = 0
        for cat in labels:
            y = [row.get(cat, 0) for row in history]
            a, b = np.polyfit(range(len(y)), y, 1)
            pred += max(0, round(a * len(y) + b))
        actual = sum(months[m].values())
        results.append(
            {
                "month": m,
                "estimate": major(pred),
                "actual": major(actual),
                "baseline": major(sum(history[-1].values())),
                "error": major(abs(actual - pred)),
            }
        )
    k = len(results)
    mae = round(sum(r["error"] for r in results) / k, 2) if k else None
    naive = round(sum(abs(r["baseline"] - r["actual"]) for r in results) / k, 2) if k else None
    drift = None
    if len(months) >= 6:
        recent = [sum(months[k].values()) for k in sorted(months)[-6:]]
        before = sum(recent[:3])
        if before:
            drift = round((sum(recent[3:]) / before - 1) * 100, 1)
    decisions = [r.decision for r in owned(db, Review, uid)]
    return {
        "version": "Category OLS 2 · Isolation Forest 1",
        "tests": results,
        "mae": mae,
        "naive": naive,
        "shift": drift,
        "reviewed": len(decisions),
        "dismissed": round(100 * decisions.count("expected") / len(decisions), 1)
        if decisions
        else None,
        "worsening": sum(r["error"] for r in results[-3:]) > sum(r["error"] for r in results[-6:-3])
        if k >= 6
        else None,
    }


def controls(db, user):
    uid = user.id
    lines = owned(db, BankLine, uid)
    statements = owned(db, Statement, uid)
    docs = owned(db, Receipt, uid)
    txs = {t.id: t for t in owned(db, Transaction, uid)}
    reviewed = [l for l in lines if l.transaction_id]
    breaks = [
        l
        for l in reviewed
        if l.transaction_id not in txs
        or l.cents
        != minor(txs[l.transaction_id].amount)
        * (1 if txs[l.transaction_id].type == "income" else -1)
    ]
    latest = statements[0] if statements else None
    factor_enabled = db.scalar(select(TwoFactorAuth.enabled).where(TwoFactorAuth.user_id == uid))

    def control(name, passed, note):
        return {
            "name": name,
            "state": "Unknown" if passed is None else "Pass" if passed else "Review",
            "note": note,
        }

    failed = [s for s in statements if s.difference]
    issues = [d for d in docs if not d.line_id or d.fields["consistent"] is False]
    return [
        control(
            "Balance reconciliation",
            False
            if failed
            else True
            if statements and all(s.difference is not None for s in statements)
            else None,
            f"{len(failed)} mismatches · {sum(s.difference is None for s in statements)} without balance checks",
        ),
        control(
            "Posting integrity",
            not breaks if reviewed else None,
            f"{len(breaks)} mismatches across {len(reviewed)} links",
        ),
        control(
            "Unique transactions",
            len(set(l.transaction_id for l in reviewed)) == len(reviewed) if reviewed else None,
            "Database uniqueness per user and bank reference",
        ),
        control(
            "Receipt evidence",
            not issues if docs else None,
            f"{len(issues)} of {len(docs)} need review",
        ),
        control(
            "Statement recency",
            (date.today() - latest.through).days <= 1 if latest else None,
            f"Latest import covers through {latest.through}" if latest else "No bank rows",
        ),
        control(
            "Two-factor authentication",
            bool(factor_enabled),
            "Verified enrollment for your account",
        ),
        control(
            "Storage configuration",
            True if db.bind.dialect.name == "postgresql" else None,
            db.bind.dialect.name + " · persistence depends on deployment",
        ),
    ]


def budget_state(db, uid):
    caps = {b.category: minor(b.amount) for b in owned(db, Budget, uid)}
    spent = defaultdict(int)
    for t in owned(db, Transaction, uid):
        if t.type == "expense" and date.today().replace(day=1) <= t.date.date() <= date.today():
            spent["overall"] += minor(t.amount)
            spent[t.category] += minor(t.amount)
    return [{"name": k, "remaining": major(limit - spent[k])} for k, limit in caps.items()]


def risk_snapshot(db, uid):
    saved = db.scalar(select(Plan).where(Plan.user_id == uid))
    if not saved:
        return None
    p = Scenario.model_validate(saved.settings)
    return projection(p)


def starting_assumptions(db, uid):
    """Use recorded months, excluding bills/investments inferred as recurring."""
    from calendar import monthrange

    today = date.today()
    first = today.replace(day=1)
    history = [t for t in owned(db, Transaction, uid) if month(first, -6) <= t.date.date() < first]
    periods = {t.date.strftime("%Y-%m") for t in history if t.type == "expense"}
    salaries = [t for t in history if t.type == "income" and t.category == "salary"]
    if len(periods) < 2:
        return None

    def next_day(records):
        day = round(median(t.date.day for t in records))
        for m in (today, month(today, 1)):
            due = m.replace(day=min(monthrange(m.year, m.month)[1], day))
            if due > today:
                return (due - today).days

    payments = []
    fixed = set()
    groups = defaultdict(list)
    for t in history:
        if t.type == "expense" and t.category in ("rent", "bills", "investments") and t.note:
            groups[normalize(t.note)].append(t)
    for group in groups.values():
        if len(payments) >= 50:
            break
        if len(group) < 2 or len({t.date.strftime("%Y-%m") for t in group}) != len(group):
            continue
        if max(t.date.day for t in group) - min(t.date.day for t in group) > 5:
            continue
        if max(t.date.date() for t in group) < month(first, -1):
            continue
        fixed.update(t.id for t in group)
        investments = group[0].category == "investments"
        payments.append(
            {
                "label": group[0].note[:64],
                "day": next_day(group),
                "amount": major(round(median(minor(t.amount) for t in group))),
                "repeats": True,
                "kind": "investment" if investments else "bill",
                "flexible": investments,
            }
        )
    total_days = sum(monthrange(int(m[:4]), int(m[-2:]))[1] for m in periods)
    routine = sum(minor(t.amount) for t in history if t.type == "expense" and t.id not in fixed)
    pay = [minor(t.amount) for t in salaries]
    return {
        "salary": major(round(median(pay))) if pay else 0,
        "payday": next_day(salaries) if pay else 1,
        "daily": major(round(routine / total_days)),
        "payments": payments,
        "salary_variation": min(100, round(float(np.std(pay) / np.mean(pay)) * 100))
        if pay and np.mean(pay)
        else 0,
    }
