"""Point-in-time liquidity and debt scenarios. No side effects or money movement."""

from datetime import date, timedelta
from decimal import Decimal
from math import ceil
from typing import Annotated, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .finance import major, minor, month

Cash = Annotated[Decimal, Field(ge=0, le=10**10, decimal_places=2)]
Day = Annotated[int, Field(ge=1, le=90)]


class Payment(BaseModel):
    label: str = Field(min_length=1, max_length=64)
    amount: Cash
    day: Day
    kind: Literal["bill", "income", "investment", "transfer"] = "bill"
    repeats: bool = False
    flexible: bool = False
    paid: bool = False


class Debt(BaseModel):
    label: str = Field(min_length=1, max_length=50)
    principal: Cash
    apr: float = Field(ge=0, le=100)
    payment: Cash
    day: Day
    limit: Cash = Decimal(0)
    variable: bool = False
    months: int = Field(default=0, ge=0, le=480)


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid")
    as_of: date
    opening: Decimal = Field(ge=-(10**10), le=10**10, decimal_places=2)
    cushion: Cash
    salary: Cash
    payday: Day
    daily: Cash
    payments: list[Payment] = Field(default_factory=list, max_length=60)
    debts: list[Debt] = Field(default_factory=list, max_length=15)
    delay: int = Field(default=0, ge=0, le=90)
    cut: int = Field(default=0, ge=0, le=100)
    shock: Cash = Decimal(0)
    shock_day: Day = 1
    defer: int = Field(default=0, ge=0, le=30)
    rate_shock: float = Field(default=0, ge=0, le=30)
    extra: Cash = Decimal(0)
    horizon: Literal[30, 60, 90] = 30
    volatility: int = Field(default=25, ge=0, le=100)
    salary_variation: int = Field(default=0, ge=0, le=100)
    goal: Cash = Decimal(0)
    confirmed: bool = False

    @model_validator(mode="after")
    def valid_date(self):
        if not date(2000, 1, 1) <= self.as_of <= date(2100, 1, 1):
            raise ValueError("Balance date out of supported range")
        return self


def debt_payment(debt, bump):
    rate = (debt.apr + (bump if debt.variable else 0)) / 1200
    balance = minor(debt.principal)
    if debt.months:
        return (
            round(balance * rate / (1 - (1 + rate) ** (-debt.months)))
            if rate > 1e-9
            else ceil(balance / debt.months)
        )
    return minor(debt.payment)


def payoff(debts, extra, bump, method):
    balances = [minor(d.principal) for d in debts]
    dues = [debt_payment(d, bump) for d in debts]
    rates = [(d.apr + (bump if d.variable else 0)) / 1200 for d in debts]
    budget = sum(dues) + minor(extra)
    interest = 0
    for step in range(601):
        if not any(balances):
            return {"months": step, "interest": major(interest)}
        left = budget
        for i, balance in enumerate(balances):
            accrued = round(balance * rates[i])
            interest += accrued
            due = min(balance + accrued, dues[i])
            balances[i] += accrued - due
            left -= due
        order = sorted(
            range(len(debts)), key=lambda i: -rates[i] if method == "avalanche" else balances[i]
        )
        for i in order:
            pay = min(left, balances[i])
            balances[i] -= pay
            left -= pay
    return {"months": None, "interest": None}


def dates(start, day, repeat, horizon):
    first = start + timedelta(days=day)
    for k in range(5 if repeat else 1):
        pos = (month(first, k) - start).days
        if pos > horizon:
            break
        yield pos


def schedule(p, stress):
    events = [[] for _ in range(p.horizon + 1)]

    def add(day, label, amount, kind):
        if 1 <= day <= p.horizon and amount:
            events[day].append({"name": label, "cents": amount, "kind": kind})

    for i, day in enumerate(dates(p.as_of, p.payday, True, p.horizon)):
        pay = minor(p.salary) * (100 - (p.cut if stress else 0)) // 100
        add(day + (p.delay if stress and not i else 0), "Salary", pay, "salary")
    for item in p.payments:
        for i, day in enumerate(dates(p.as_of, item.day, item.repeats, p.horizon)):
            if item.paid and not i:
                continue
            delta = p.defer if stress and item.flexible and item.kind != "income" else 0
            sign = 1 if item.kind == "income" else -1
            add(day + delta, item.label, sign * minor(item.amount), item.kind)
    balances = [minor(d.principal) for d in p.debts]
    for index, d in enumerate(p.debts):
        bump = p.rate_shock if stress and d.variable else 0
        for day in dates(p.as_of, d.day, True, p.horizon):
            balances[index] += round(balances[index] * (d.apr + bump) / 1200)
            payment = min(balances[index], debt_payment(d, bump))
            balances[index] -= payment
            add(day, d.label, -payment, "debt")
    if stress:
        add(p.shock_day, "Unexpected expense", -minor(p.shock), "shock")
    return events[1:]


def projection(p):
    baseline = schedule(p, False)
    events = schedule(p, True)

    def totals(rows):
        return np.array([sum(e["cents"] for e in group) for group in rows], dtype=np.int64)

    opening, daily, cushion = minor(p.opening), minor(p.daily), minor(p.cushion)
    original = opening + np.cumsum(totals(baseline) - daily)
    cash = opening + np.cumsum(totals(events) - daily)
    first = next((i + 1 for i, v in enumerate(cash) if v < 0), None)
    low = int(cash.min())
    min_now = min(opening, low)
    stale = (date.today() - p.as_of).days not in (0, 1)
    # Delay the next deposit only. A missed deposit stays outside the horizon.
    no_pay = original.copy()
    no_pay[p.payday - 1 :] -= minor(p.salary)
    limit = None
    if p.salary and p.payday <= p.horizon and min(original) >= 0:
        limit = next(
            (i + 1 - p.payday for i, value in enumerate(no_pay) if value < 0),
            p.horizon - p.payday + 1,
        )
    essential = np.array(
        [
            daily - sum(e["cents"] for e in group if e["kind"] in ("bill", "debt"))
            for group in events
        ]
    )
    runway = next((i for i, v in enumerate(np.cumsum(essential)) if v > opening), p.horizon)
    # Conditional scenarios, not fitted probabilities. Independent daily cost shocks,
    # one common salary multiplier per path. Seeded for like-for-like comparisons.
    rng = np.random.default_rng(314159)
    n = 3000
    draws = (
        rng.gamma(
            1 / (max(p.volatility, 1) / 100) ** 2, (max(p.volatility, 1) / 100) ** 2, (n, p.horizon)
        )
        if p.volatility
        else np.ones((n, p.horizon))
    )
    variable = np.rint(draws * daily)
    salaries = np.array(
        [sum(e["cents"] for e in group if e["kind"] == "salary") for group in events]
    )
    pay_noise = np.maximum(-1, rng.normal(0, p.salary_variation / 100, (n, 1)))
    paths = opening + np.cumsum(totals(events) - variable + np.rint(salaries * pay_noise), axis=1)
    lows = paths.min(axis=1)
    percentiles = np.percentile(paths, [5, 50, 95], axis=0).round()
    installments = sum(debt_payment(d, p.rate_shock) for d in p.debts)
    income = minor(p.salary) * (100 - p.cut) / 100
    lines = sum(minor(d.limit) for d in p.debts)
    used = sum(minor(d.principal) for d in p.debts if d.limit)
    return {
        "first": first,
        "low": major(low),
        "lowestDay": int(cash.argmin()) + 1,
        "end": major(int(cash[-1])),
        "bufferGap": major(max(0, cushion - min_now)),
        "runway": runway,
        "delayLimit": limit,
        "spendable": major(max(0, min_now - cushion)) if p.confirmed and not stale else None,
        "stale": stale,
        "simulation": {
            "paths": n,
            "below": round(float((lows < 0).mean()) * 100, 1),
            "downside": major(round(max(0, -np.percentile(lows, 5)))),
            "goal": round(float((paths[:, -1] >= minor(p.goal)).mean()) * 100, 1)
            if p.goal
            else None,
        },
        "debt": {
            "payment": major(installments),
            "ratio": round(100 * installments / income, 1) if income else None,
            "utilization": round(100 * used / lines, 1) if lines else None,
            "avalanche": payoff(p.debts, p.extra, p.rate_shock, "avalanche"),
            "snowball": payoff(p.debts, p.extra, p.rate_shock, "snowball"),
        },
        "days": [
            {
                "date": (p.as_of + timedelta(i + 1)).isoformat(),
                "base": major(int(original[i])),
                "cash": major(int(cash[i])),
                "range": [major(int(v)) for v in percentiles[:, i]],
                "events": [{"name": e["name"], "amount": major(e["cents"])} for e in group],
            }
            for i, group in enumerate(events)
        ],
    }
