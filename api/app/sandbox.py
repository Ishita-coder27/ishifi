"""Fault drills against disposable storage only."""

import sqlite3
from contextlib import closing
from datetime import date

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from .database import Base
from .models import User
from .reconcile import owned, receipt_fields, stage
from .risk_models import BankLine, Refund


def drill():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    results = []

    def check(name, ok, detail):
        results.append({"name": name, "state": "Pass" if ok else "Review", "note": detail})

    today = date.today()
    batch = [(today, "Example shop", -141600, "sample")]
    with Session(engine, expire_on_commit=False) as db:
        user = User(name="Sample", email="sample@example.invalid", password_hash="disabled")
        db.add(user)
        db.commit()
        stage(db, user, batch)
        db.rollback()
        check(
            "Interrupted import",
            not owned(db, BankLine, user.id),
            "Rolled back an uncommitted batch",
        )
        stage(db, user, batch)
        db.commit()
        retry = stage(db, user, batch)
        lines = owned(db, BankLine, user.id)
        check(
            "Duplicate retry",
            retry.get("replayed") and len(lines) == 1,
            f"{len(lines)} debit after two submissions",
        )
        other = User(name="Other", email="test@example.invalid", password_hash="disabled")
        db.add(other)
        db.flush()
        check(
            "Account separation",
            not owned(db, BankLine, other.id),
            "Second account has no matching records",
        )
        r = Refund(
            user_id=user.id,
            merchant="Example shop",
            purchase_id=lines[0].id,
            promised=141600,
            due=today,
        )
        db.add(r)
        db.flush()
        stage(db, user, [(today, "Example shop refund", 50000, "credit1")])
        check(
            "Partial refund",
            sum(l.cents for l in owned(db, BankLine, user.id) if l.refund_id == r.id) == 50000,
            "One partial credit, 916.00 outstanding",
        )
        wrong = receipt_fields("Demo\nSubtotal 1200\nTax 216\nTotal 1216")
        check(
            "Incorrect receipt",
            wrong["consistent"] is False,
            "Subtotal and tax disagree with total",
        )

        def unavailable(*args):
            raise TimeoutError

        try:
            stage(db, user, [(today, "Test", -2500, "offline")], matcher=unavailable)
        except TimeoutError:
            db.rollback()
        check(
            "Model unavailable",
            len(owned(db, BankLine, user.id)) == 1,
            "Unfinished work rolled back. Input is safe to retry.",
        )
        db.rollback()
        with closing(sqlite3.connect(":memory:")) as restored:
            db.connection().connection.driver_connection.backup(restored)
            check(
                "Restore rehearsal",
                restored.execute("select count(*) from bank_lines").fetchone()[0] == 1
                and restored.execute("pragma integrity_check").fetchone()[0] == "ok",
                "Restored a synthetic database and checked row counts",
            )
    engine.dispose()
    return results
