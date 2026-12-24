"""Small durable workflow runner. Local text classification and allowlisted tasks only."""

import calendar
import logging
import re
from datetime import datetime, timezone

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.multiclass import OneVsRestClassifier
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .database import SessionLocal
from .models import Transaction, User
from .monitoring import budget_state, controls, refunds, risk_snapshot, warnings
from .reconcile import audit, key, owned
from .risk_models import BankLine, Event, Flow, Run

TASKS = {
    "reconcile": [
        "review transactions",
        "reconcile statements",
        "check receipts",
        "match purchases",
        "unmatched bank entries",
    ],
    "alerts": [
        "unusual expenses",
        "suspicious charges",
        "duplicates",
        "anomaly detection",
        "fraud alerts",
    ],
    "refunds": [
        "pending refunds",
        "missing refund",
        "follow up refund",
        "track reimbursements",
        "overdue refunds",
    ],
    "cash": [
        "cash flow",
        "upcoming bills",
        "available cash",
        "balance forecast",
        "stress test",
        "calculate savings",
    ],
    "budgets": [
        "budget limits",
        "check budget",
        "monthly overspending",
        "remaining allowance",
        "spending caps",
    ],
    "controls": [
        "risk report",
        "review controls",
        "control failures",
        "financial risk",
        "audit",
        "financial health",
    ],
}
TRIGGERS = [
    "manual",
    "daily",
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
    "month-end",
    "statement",
    "salary",
    "budget",
    "anomaly",
    "refund-due",
]
examples = [(example, name) for name, words in TASKS.items() for example in words]
vector = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4))
training = vector.fit_transform([x for x, _ in examples])
classifier = OneVsRestClassifier(LogisticRegression(C=10)).fit(training, [n for _, n in examples])


def interpret(text):
    lower = text.lower()
    trigger = next((day for day in TRIGGERS[2:9] if day in lower), None)
    if not trigger:
        trigger = next(
            (
                name
                for name, regex in [
                    ("month-end", r"month(?:ly|.end| ends)|end of (the )?month"),
                    ("daily", r"every day|daily|each morning"),
                    ("salary", r"salary|payday"),
                    ("statement", r"upload|import"),
                    ("budget", r"over budget|exceeds? budget"),
                    ("anomaly", r"when.*unusual"),
                    ("refund-due", r"when.*refund"),
                ]
                if re.search(regex, lower)
            ),
            "manual",
        )
    tasks = []
    for phrase in re.split(r",|;|\band\b|\bthen\b", lower):
        vec = vector.transform([phrase])
        if vec.nnz:
            label = classifier.predict(vec)[0]
            if (vec @ training.T).max() >= 0.23 and label not in tasks:
                tasks.append(str(label))
    return {"trigger": trigger, "tasks": tasks}


def run_flow(db, flow, slot, *, runner="manual"):
    uid = flow.user_id
    token = key(flow.id, slot)
    if db.scalar(select(Run.id).where(Run.user_id == uid, Run.key == token)):
        return
    user = db.execute(select(User.id, User.currency).where(User.id == uid)).one()
    sections = []
    symbol = user.currency

    def money(n):
        return f"{symbol}{n:,.2f}"

    for task in flow.tasks:
        if task == "reconcile":
            lines = owned(db, BankLine, uid)
            waiting = [l for l in lines if l.status == "review"]
            sections.append(
                f"{len(waiting)} of {len(lines)} bank rows need review."
                if lines
                else "Upload a statement for reconciliation."
            )
        elif task == "alerts":
            open_items = [a for a in warnings(db, uid) if not a["decision"]]
            sections.append(
                f"{len(open_items)} open alerts."
                + " ".join(" " + a["kind"] + " · " + money(a["amount"]) for a in open_items[:3])
            )
        elif task == "refunds":
            cases = [c for c in refunds(db, user) if c["remaining"]]
            sections.append(
                f"{money(sum(c['remaining'] for c in cases))} pending across {len(cases)} refunds. "
                + " ".join(c["draft"] for c in cases[:3] if c["draft"])
            )
        elif task == "cash":
            proj = risk_snapshot(db, uid)
            if not proj or proj["spendable"] is None:
                sections.append("Refresh and confirm your cash plan. No current allowance.")
            else:
                upcoming = [
                    e["name"] for day in proj["days"][:7] for e in day["events"] if e["amount"] < 0
                ]
                sections.append(
                    f"Lowest close {money(proj['low'])}. Available beyond cushion {money(proj['spendable'])}. "
                    + "Next 7 days · "
                    + (", ".join(upcoming) or "no scheduled debits")
                )
        elif task == "controls":
            sections.append(
                "Controls · "
                + (
                    ", ".join(
                        c["name"] + " (" + c["state"] + ")"
                        for c in controls(db, user)
                        if c["state"] != "Pass"
                    )
                    or "All controls passed."
                )
            )
        elif task == "budgets":
            sections.append(
                " · ".join(
                    b["name"] + " remaining " + money(b["remaining"]) for b in budget_state(db, uid)
                )
                or "No budget set."
            )
    report = {
        "title": flow.name,
        "sections": sections,
        "trigger": flow.trigger,
        "runner": runner,
        "tasks": flow.tasks,
        "version": 1,
    }
    db.add(Run(user_id=uid, key=token, flow_id=flow.id, result=report))
    audit(db, uid, "Workflow completed", flow=flow.id, trigger=flow.trigger)
    db.flush()
    return True


def tick(now=None, *, runner="web"):
    now = now or datetime.now(timezone.utc)
    day = now.date()
    completed = failures = 0
    with SessionLocal() as db:
        ids = db.scalars(
            select(Flow.id).where(Flow.enabled.is_(True), Flow.trigger != "manual")
        ).all()
        for ident in ids:
            f = None
            slot = None
            try:
                f = db.get(Flow, ident)
                if not f or not f.enabled:
                    continue
                trigger = f.trigger
                if trigger in ("daily", calendar.day_name[day.weekday()].lower()) or (
                    trigger == "month-end"
                    and day.day == calendar.monthrange(day.year, day.month)[1]
                ):
                    slot = day.isoformat()
                elif trigger == "statement":
                    e = db.scalar(
                        select(Event)
                        .where(
                            Event.user_id == f.user_id,
                            Event.action == "Statement staged",
                            Event.created >= f.created,
                        )
                        .order_by(Event.id.desc())
                    )
                    if e:
                        slot = f"event-{e.id}"
                elif trigger == "salary":
                    t = db.scalar(
                        select(Transaction)
                        .where(
                            Transaction.user_id == f.user_id,
                            Transaction.type == "income",
                            Transaction.category == "salary",
                            Transaction.created_at >= f.created,
                            Transaction.date < datetime.combine(day, datetime.max.time()),
                        )
                        .order_by(Transaction.id.desc())
                    )
                    if t:
                        slot = f"salary-{t.id}"
                elif trigger in ("budget", "anomaly", "refund-due"):
                    if db.scalar(
                        select(Run.id).where(
                            Run.key == key(f.id, day.isoformat()), Run.user_id == f.user_id
                        )
                    ):
                        continue
                    if trigger == "budget" and any(
                        b["remaining"] < 0 for b in budget_state(db, f.user_id)
                    ):
                        slot = day.isoformat()
                    if trigger == "anomaly" and any(
                        not a["decision"] for a in warnings(db, f.user_id)
                    ):
                        slot = day.isoformat()
                    if trigger == "refund-due" and any(
                        c["status"] == "Overdue" for c in refunds(db, db.execute(
                            select(User.id, User.currency).where(User.id == f.user_id)
                        ).one())
                    ):
                        slot = day.isoformat()
                if slot:
                    inserted = run_flow(db, f, slot, runner=runner)
                    db.commit()
                    completed += int(bool(inserted))
            except IntegrityError:
                db.rollback()
                # Only an already committed slot is a successful concurrent run.
                if not slot or not db.scalar(select(Run.id).where(Run.key == key(ident, slot))):
                    failures += 1
            except Exception as exc:
                db.rollback()
                failures += 1
                logging.warning("Workflow needs retry (%s)", type(exc).__name__)
                if f:
                    audit(db, f.user_id, "Workflow failed · retry scheduled", flow=ident)
                    db.commit()
    return completed, failures


if __name__ == "__main__":
    try:
        completed, failures = tick(runner="independent")
    except Exception as exc:
        raise SystemExit(f"Scheduler unavailable ({type(exc).__name__})") from None
    print(f"Scheduled reports created: {completed}. Failed checks: {failures}.")
    if failures:
        raise SystemExit(1)
