"""Reproducible synthetic reconciliation benchmark. Never connects to the app database."""

from datetime import date, datetime, timedelta
from random import Random

from app.database import Base
from app.models import Transaction, User
from app.reconcile import owned, stage
from app.risk_models import BankLine
from sqlalchemy import create_engine
from sqlalchemy.orm import Session


def main():
    db_engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(db_engine)
    random = Random(27)
    with Session(db_engine, expire_on_commit=False) as db:
        u = User(email="synthetic@example.invalid", name="Benchmark", password_hash="disabled")
        db.add(u)
        db.flush()
        rows = []
        truth = {}
        aliases = set()
        for i in range(1000):
            day = date(2026, 1, 1) + timedelta(days=i % 110)
            merchant = (
                random.choice(
                    ["Corner Books", "Cafe Green", "Metro Pass", "Blue Taxi", "City Grocers"]
                )
                + " "
                + str(i)
            )
            cents = 10000 + i
            amt = cents / 100
            label = merchant
            if i % 10 != 9:
                t = Transaction(
                    user_id=u.id,
                    type="expense",
                    amount=amt,
                    category="other",
                    note=merchant,
                    date=datetime.combine(day, datetime.min.time()),
                )
                db.add(t)
                db.flush()
                truth[cents] = t.id
                if i % 10 in (7, 8):
                    aliases.add(cents)
                    label = "UPI " + merchant
                    db.add(
                        Transaction(
                            user_id=u.id,
                            type="expense",
                            amount=amt,
                            category="other",
                            note="Other store",
                            date=t.date,
                        )
                    )
            rows.append((day, label, -cents, "reference-" + str(i)))
        random.shuffle(rows)
        db.commit()
        stage(db, u, rows)
        db.commit()
        for _ in range(10):
            assert stage(db, u, rows).get("replayed")
            db.commit()
        lines = owned(db, BankLine, u.id)
        linked = [l for l in lines if l.transaction_id]
        correct = sum(l.transaction_id == truth.get(-l.cents) for l in linked)
        ranked = sum(
            bool(l.suggestions) and l.suggestions[0]["id"] == truth[-l.cents]
            for l in lines
            if -l.cents in aliases
        )
        print(
            f"{len(lines)} bank rows | {len(linked)} auto-linked | {correct} correct automatic links"
        )
        print(
            f"Alias rows ranked correctly: {ranked}/{len(aliases)} (with a same-price distractor)"
        )
        print(f"Extra bank rows after 10 replay attempts: {len(lines) - len(rows)}")
        assert len(lines) == 1000 and correct == len(linked) == 700 and ranked >= 180
    db_engine.dispose()


if __name__ == "__main__":
    main()
