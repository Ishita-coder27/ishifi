"""Additive tables. Amounts are signed integer minor units in the owner's currency."""

from datetime import date, datetime

from sqlalchemy import JSON, BigInteger, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .database import Base
from .models import utcnow


class Owned:
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created: Mapped[datetime] = mapped_column(default=utcnow)


class ImportKey(Owned, Base):
    __tablename__ = "import_keys"
    __table_args__ = (UniqueConstraint("user_id", "key"),)
    key: Mapped[str] = mapped_column(String(100))


class Statement(Owned, Base):
    __tablename__ = "statements"
    __table_args__ = (UniqueConstraint("user_id", "key"),)
    key: Mapped[str]
    start_balance: Mapped[int | None] = mapped_column(BigInteger)
    end_balance: Mapped[int | None] = mapped_column(BigInteger)
    difference: Mapped[int | None] = mapped_column(BigInteger)
    through: Mapped[date]
    summary: Mapped[dict] = mapped_column(JSON)


class BankLine(Owned, Base):
    __tablename__ = "bank_lines"
    __table_args__ = (
        UniqueConstraint("user_id", "source_key"),
        UniqueConstraint("user_id", "transaction_id"),
    )
    source_key: Mapped[str]
    statement_id: Mapped[int] = mapped_column(index=True)
    day: Mapped[date]
    merchant: Mapped[str]
    cents: Mapped[int] = mapped_column(BigInteger)
    transaction_id: Mapped[int | None]
    status: Mapped[str] = mapped_column(default="review")
    reason: Mapped[str]
    suggestions: Mapped[list] = mapped_column(JSON, default=list)
    refund_id: Mapped[int | None]
    revision: Mapped[int] = mapped_column(default=1)
    __mapper_args__ = {"version_id_col": revision}


class Receipt(Owned, Base):
    __tablename__ = "receipt_evidence"
    __table_args__ = (UniqueConstraint("user_id", "key"),)
    key: Mapped[str]
    line_id: Mapped[int | None]
    fields: Mapped[dict] = mapped_column(JSON)


class Refund(Owned, Base):
    __tablename__ = "refund_cases"
    __table_args__ = (UniqueConstraint("user_id", "purchase_id"),)
    purchase_id: Mapped[int]
    merchant: Mapped[str]
    promised: Mapped[int] = mapped_column(BigInteger)
    due: Mapped[date]
    revision: Mapped[int] = mapped_column(default=1)
    __mapper_args__ = {"version_id_col": revision}


class Plan(Owned, Base):
    __tablename__ = "cash_plans"
    __table_args__ = (UniqueConstraint("user_id"),)
    settings: Mapped[dict] = mapped_column(JSON)


class Flow(Owned, Base):
    __tablename__ = "risk_workflows"
    name: Mapped[str]
    trigger: Mapped[str]
    tasks: Mapped[list] = mapped_column(JSON)
    enabled: Mapped[bool] = mapped_column(default=True)


class Run(Owned, Base):
    __tablename__ = "workflow_runs"
    __table_args__ = (UniqueConstraint("user_id", "key"),)
    key: Mapped[str]
    flow_id: Mapped[int]
    result: Mapped[dict] = mapped_column(JSON)


class Event(Owned, Base):
    __tablename__ = "risk_events"
    action: Mapped[str]
    detail: Mapped[dict] = mapped_column(JSON)


class Review(Owned, Base):
    __tablename__ = "alert_reviews"
    __table_args__ = (UniqueConstraint("user_id", "key"),)
    key: Mapped[str]
    decision: Mapped[str]


owned_tables = (Review, Event, Run, Flow, Plan, Refund, Receipt, BankLine, Statement, ImportKey)
