"""All financial mutations are scoped to the authenticated owner."""

from datetime import date, datetime, time
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from ..database import get_db
from ..finance import major, minor
from ..models import Subscription, Transaction, User
from ..monitoring import (
    controls,
    measured,
    refunds,
    risk_snapshot,
    starting_assumptions,
    warnings,
)
from ..projections import Cash, Scenario, projection
from ..reconcile import (
    amount,
    audit,
    document_text,
    get,
    owned,
    parse_statement,
    save_receipt,
    stage,
    statement_text,
)
from ..risk_models import (
    BankLine,
    Event,
    Flow,
    Plan,
    Receipt,
    Refund,
    Review,
    Run,
    Statement,
)
from ..sandbox import drill
from ..security import current_user, rate_limit
from ..workflows import TASKS, TRIGGERS, interpret, run_flow

router = APIRouter(prefix="/api/risk", tags=["risk"])
DB = Annotated[Session, Depends(get_db)]
Owner = Annotated[User, Depends(current_user)]


def commit(db):
    try:
        db.commit()
    except (StaleDataError, IntegrityError):
        db.rollback()
        raise HTTPException(409, "This record changed. Refresh before retrying.")


@router.get("")
def overview(db: DB, user: Owner):
    uid = user.id
    plans = owned(db, Plan, uid)
    subs = [
        {
            "label": s.name,
            "amount": s.amount,
            "day": (s.next_renewal.date() - date.today()).days,
            "repeats": s.cycle == "monthly",
        }
        for s in owned(db, Subscription, uid)
        if s.active and 1 <= (s.next_renewal.date() - date.today()).days <= 90
    ]
    return {
        "history": starting_assumptions(db, uid),
        "plan": plans[0].settings if plans else None,
        "subs": subs,
        "today": date.today(),
        "batches": [
            {
                "id": s.id,
                "date": s.through,
                "difference": major(s.difference) if s.difference is not None else None,
                **s.summary,
            }
            for s in owned(db, Statement, uid)
        ],
        "lines": [
            {
                "id": l.id,
                "day": l.day,
                "merchant": l.merchant,
                "amount": major(l.cents),
                "status": l.status,
                "reason": l.reason,
                "candidates": l.suggestions,
                "revision": l.revision,
                "transaction": l.transaction_id,
                "refund": l.refund_id,
            }
            for l in owned(db, BankLine, uid)
        ],
        "receipts": [{"id": d.id, "line": d.line_id, **d.fields} for d in owned(db, Receipt, uid)],
        "refunds": refunds(db, user),
        "controls": controls(db, user),
        "performance": measured(db, uid),
        "flows": [
            {
                "id": f.id,
                "name": f.name,
                "trigger": f.trigger,
                "tasks": f.tasks,
                "enabled": f.enabled,
            }
            for f in owned(db, Flow, uid)
        ],
        "runs": [{"id": r.id, "at": r.created, **r.result} for r in owned(db, Run, uid)[:30]],
        "events": [
            {"id": e.id, "action": e.action, "at": e.created, "detail": e.detail}
            for e in owned(db, Event, uid)[:50]
        ],
        "triggers": TRIGGERS,
        "tasks": list(TASKS),
    }


@router.get("/alerts")
def alerts(db: DB, user: Owner):
    return warnings(db, user.id)


@router.get("/cashflow")
def cashflow(db: DB, user: Owner):
    return risk_snapshot(db, user.id)


@router.post("/scenarios")
def simulate(body: Scenario, user: Owner):
    return projection(body)


@router.put("/plan")
def save_plan(body: Scenario, db: DB, user: Owner):
    plan = db.scalar(select(Plan).where(Plan.user_id == user.id))
    if not plan:
        plan = Plan(user_id=user.id)
        db.add(plan)
    plan.settings = body.model_dump(mode="json")
    audit(db, user.id, "Plan saved", as_of=str(body.as_of), horizon=body.horizon)
    commit(db)
    return projection(body)


@router.post("/upload", dependencies=[rate_limit(40, 60)])
def upload(
    db: DB,
    user: Owner,
    kind: Annotated[Literal["receipt", "statement"], Form()],
    file: UploadFile | None = None,
    text: Annotated[str, Form(max_length=750000)] = "",
    opening: Annotated[str, Form()] = "",
    closing: Annotated[str, Form()] = "",
    account: Annotated[str, Form(min_length=1, max_length=50)] = "main",
):
    try:
        raw = document_text(file) if file else text.strip()
        if not raw:
            raise ValueError("Choose a file or enter text")
        if kind == "receipt":
            result = {"receipt": save_receipt(db, user.id, raw)}
        else:
            rows = parse_statement(statement_text(raw), user.currency)
            result = stage(
                db,
                user,
                rows,
                amount(opening) if opening else None,
                amount(closing) if closing else None,
                account,
            )
        commit(db)
        return result
    except HTTPException:
        raise
    except (StaleDataError, IntegrityError):
        raise HTTPException(409, "Import conflict. Reload the list before retrying.")
    except ValueError as e:
        raise HTTPException(422, str(e)[:180])
    except Exception:
        raise HTTPException(
            422,
            "Cannot read document. Check the layout or OCR installation, or paste text instead.",
        )


class Decision(BaseModel):
    revision: int
    action: Literal["link", "create", "ignore", "unlink"]
    transaction: int | None = None
    category: str = Field("other", min_length=1, max_length=40)


@router.post("/lines/{ident}")
def resolve(ident: int, body: Decision, db: DB, user: Owner):
    uid = user.id
    line = get(db, BankLine, uid, ident)
    if body.revision != line.revision:
        raise HTTPException(409, "Stale decision. Reload the review queue.")
    batch = get(db, Statement, uid, line.statement_id)
    if body.action in ("create", "link") and batch.difference:
        raise HTTPException(
            409, "Opening and closing balances disagree. Check or correct the batch first."
        )
    if line.status != "review" and body.action != "unlink":
        raise HTTPException(409, "Already resolved")
    previous = line.transaction_id
    if body.action == "unlink":
        line.transaction_id = None
        line.status = "review"
        line.reason = "Review reopened. Previous ledger entry retained."
    elif body.action == "ignore":
        if line.refund_id or db.scalar(
            select(Refund.id).where(Refund.user_id == uid, Refund.purchase_id == ident)
        ):
            raise HTTPException(409, "Keep rows linked to a refund case in review or post them")
        line.status = "ignored"
    else:
        kind = "income" if line.cents > 0 else "expense"
        if body.action == "link":
            txn = get(db, Transaction, uid, body.transaction)
            if (
                minor(txn.amount) != abs(line.cents)
                or txn.type != kind
                or abs((txn.date.date() - line.day).days) > 3
            ):
                raise HTTPException(409, "Transaction no longer matches")
        else:
            txn = Transaction(
                user_id=uid,
                type=kind,
                amount=major(abs(line.cents)),
                category=body.category,
                note=line.merchant,
                date=datetime.combine(line.day, time.min),
            )
            db.add(txn)
            db.flush()
        line.transaction_id = txn.id
        line.status = "matched"
        line.reason = "Reviewed by user"
        line.suggestions = [
            {"id": txn.id, "note": txn.note, "date": str(txn.date.date()), "similarity": 1}
        ]
    audit(
        db,
        uid,
        "Bank row " + body.action,
        line=ident,
        previous=previous,
        transaction=line.transaction_id,
    )
    commit(db)
    return {"ok": True}


class Balances(BaseModel):
    opening: float = Field(ge=-1e10, le=1e10, multiple_of=0.01)
    closing: float = Field(ge=-1e10, le=1e10, multiple_of=0.01)


@router.post("/batches/{ident}")
def verify(ident: int, body: Balances, db: DB, user: Owner):
    batch = get(db, Statement, user.id, ident)
    if batch.summary["skipped"]:
        raise HTTPException(409, "Overlapping references. Verify the original statements.")
    delta = sum(l.cents for l in owned(db, BankLine, user.id) if l.statement_id == ident)
    if minor(body.opening) + delta != minor(body.closing):
        raise HTTPException(409, "Opening + signed transactions must equal closing")
    batch.start_balance = minor(body.opening)
    batch.end_balance = minor(body.closing)
    batch.difference = 0
    audit(db, user.id, "Balances verified", statement=ident)
    commit(db)
    return {"ok": True}


@router.post("/receipts/{ident}/{line_id}")
def attach(ident: int, line_id: int, db: DB, user: Owner):
    receipt = get(db, Receipt, user.id, ident)
    if line_id:
        line = get(db, BankLine, user.id, line_id)
        if not receipt.fields["total"] or -line.cents != minor(receipt.fields["total"]):
            raise HTTPException(409, "Receipt total must equal debit")
    receipt.fields = {**receipt.fields, "manual": True}
    receipt.line_id = line_id or None
    audit(db, user.id, "Receipt link updated", receipt=ident, line=line_id)
    commit(db)
    return {"ok": True}


class Claim(BaseModel):
    purchase: int
    promised: Cash
    due: date


@router.post("/refunds")
def claim(body: Claim, db: DB, user: Owner):
    line = get(db, BankLine, user.id, body.purchase)
    if line.status == "ignored" or get(db, Statement, user.id, line.statement_id).difference:
        raise HTTPException(409, "Verify the statement and purchase first")
    if not 0 < minor(body.promised) <= -line.cents or body.due < line.day:
        raise HTTPException(422, "Check refund amount and due date")
    db.add(
        Refund(
            user_id=user.id,
            merchant=line.merchant,
            purchase_id=line.id,
            promised=minor(body.promised),
            due=body.due,
        )
    )
    audit(db, user.id, "Refund opened", purchase=line.id)
    commit(db)
    return {"ok": True}


@router.post("/refunds/{ident}/{credit}")
def allocate(ident: int, credit: int, db: DB, user: Owner):
    line = get(db, BankLine, user.id, credit)
    if ident and (
        line.status == "ignored" or get(db, Statement, user.id, line.statement_id).difference
    ):
        raise HTTPException(409, "Resolve balance discrepancies and reopen ignored rows first")
    if line.refund_id and ident:
        raise HTTPException(409, "This credit is already allocated")
    case = get(db, Refund, user.id, ident or line.refund_id)
    if ident:
        used = sum(l.cents for l in owned(db, BankLine, user.id) if l.refund_id == ident)
        if (
            not 0 < line.cents <= case.promised - used
            or line.day < get(db, BankLine, user.id, case.purchase_id).day
        ):
            raise HTTPException(
                422, "Credit must follow the purchase and fit the outstanding balance"
            )
    case.revision += 1
    line.refund_id = ident or None
    audit(db, user.id, "Refund allocation updated", case=case.id, credit=credit, linked=bool(ident))
    commit(db)
    return {"ok": True}


@router.post("/reviews/{key}/{decision}")
def review(key: str, decision: Literal["expected", "investigate", "reopen"], db: DB, user: Owner):
    if not any(a["key"] == key for a in warnings(db, user.id)):
        raise HTTPException(404, "Alert changed. Reload first.")
    row = db.scalar(select(Review).where(Review.user_id == user.id, Review.key == key))
    if decision == "reopen":
        if row:
            db.delete(row)
    elif row:
        row.decision = decision
    else:
        db.add(Review(user_id=user.id, key=key, decision=decision))
    audit(db, user.id, "Alert " + decision, alert=key[:10])
    commit(db)
    return {"ok": True}


class Prompt(BaseModel):
    text: str = Field(min_length=3, max_length=500)


@router.post("/interpret")
def suggest(body: Prompt, user: Owner):
    return interpret(body.text)


class Workflow(BaseModel):
    name: str = Field(min_length=1, max_length=90)
    tasks: list[str] = Field(min_length=1, max_length=6)
    trigger: str


@router.post("/flows")
def create(body: Workflow, db: DB, user: Owner):
    if body.trigger not in TRIGGERS or not set(body.tasks) <= TASKS.keys():
        raise HTTPException(422, "Choose a supported trigger and tasks")
    f = Flow(user_id=user.id, **body.model_dump())
    db.add(f)
    db.flush()
    audit(db, user.id, "Workflow created", flow=f.id)
    commit(db)
    return {"id": f.id}


@router.post("/flows/{ident}/{action}")
def invoke(ident: int, action: Literal["run", "toggle", "delete"], db: DB, user: Owner):
    flow = get(db, Flow, user.id, ident)
    if action == "run":
        run_flow(db, flow, str(uuid4()))
    elif action == "delete":
        db.delete(flow)
    else:
        flow.enabled = not flow.enabled
    audit(db, user.id, "Workflow " + action, flow=ident)
    commit(db)
    return {"ok": True}


@router.post("/drill", dependencies=[rate_limit(5, 60)])
def simulation(user: Owner):
    return drill()
