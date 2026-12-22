"""SQLAlchemy persistence: cases, investigation runs, human reviews and an append-only audit log.

The audit log is append-only at two levels: ORM listeners reject UPDATE/DELETE, and SQLite triggers
reject them at the database level. Each event is SHA-256 hash-chained to its predecessor.
"""

from __future__ import annotations

import hashlib
import json
import threading
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import JSON, DateTime, Integer, String, Text, create_engine, event, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

GENESIS = "0" * 64
_audit_lock = threading.Lock()


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class CaseRecord(Base):
    __tablename__ = "cases"
    case_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    customer_id: Mapped[str] = mapped_column(String(20), index=True)
    transaction_id: Mapped[str] = mapped_column(String(20))
    allegation_type: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(32), index=True)
    runtime: Mapped[str] = mapped_column(String(16))
    complaint: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_by: Mapped[str] = mapped_column(String(64))
    review_priority: Mapped[str | None] = mapped_column(String(8), nullable=True)
    recommended_route: Mapped[str | None] = mapped_column(String(64), nullable=True)
    final_route: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class InvestigationRun(Base):
    __tablename__ = "investigation_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    case_id: Mapped[str] = mapped_column(String(20), index=True)
    runtime: Mapped[str] = mapped_column(String(16))
    is_primary: Mapped[int] = mapped_column(Integer, default=1)
    report: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ReviewRecord(Base):
    __tablename__ = "reviews"
    case_id: Mapped[str] = mapped_column(String(20), primary_key=True)
    analyst_id: Mapped[str] = mapped_column(String(64))
    decision: Mapped[str] = mapped_column(String(8))
    rationale: Mapped[str] = mapped_column(Text)
    recommended_route: Mapped[str] = mapped_column(String(64))
    final_route: Mapped[str] = mapped_column(String(64))
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    audit_event_ids: Mapped[list[str]] = mapped_column(JSON, default=list)


class AuditEvent(Base):
    __tablename__ = "audit_events"
    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(48), unique=True, index=True)
    case_id: Mapped[str | None] = mapped_column(String(20), index=True, nullable=True)
    actor: Mapped[str] = mapped_column(String(64))
    actor_role: Mapped[str] = mapped_column(String(16))
    action: Mapped[str] = mapped_column(String(48))
    details: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64))


class AuditImmutableError(PermissionError):
    pass


@event.listens_for(AuditEvent, "before_update")
def _no_update(*_: Any) -> None:
    raise AuditImmutableError("Audit events are append-only")


@event.listens_for(AuditEvent, "before_delete")
def _no_delete(*_: Any) -> None:
    raise AuditImmutableError("Audit events are append-only")


_TRIGGERS = [
    "CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_events "
    "BEGIN SELECT RAISE(ABORT, 'audit_events is append-only'); END;",
    "CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_events "
    "BEGIN SELECT RAISE(ABORT, 'audit_events is append-only'); END;",
]


def _event_hash(
    prev_hash: str, event_id: str, case_id: str | None, actor: str, role: str, action: str, details: dict[str, Any], created_at: datetime
) -> str:
    payload = json.dumps(
        {
            "prev": prev_hash,
            "id": event_id,
            "case": case_id,
            "actor": actor,
            "role": role,
            "action": action,
            "details": details,
            "ts": created_at.replace(tzinfo=None).isoformat(),
        },
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def append_audit(
    db: Session, *, actor: str, role: str, action: str, case_id: str | None, details: dict[str, Any] | None = None
) -> AuditEvent:
    details = json.loads(json.dumps(details or {}, default=str))
    with _audit_lock:
        last = db.execute(select(AuditEvent).order_by(AuditEvent.seq.desc()).limit(1)).scalar_one_or_none()
        prev = last.hash if last else GENESIS
        ev_id = f"AUD-{uuid.uuid4().hex[:16].upper()}"
        ts = utcnow()
        ev = AuditEvent(
            event_id=ev_id,
            case_id=case_id,
            actor=actor,
            actor_role=role,
            action=action,
            details=details,
            created_at=ts,
            prev_hash=prev,
            hash=_event_hash(prev, ev_id, case_id, actor, role, action, details, ts),
        )
        db.add(ev)
        db.flush()
    return ev


def verify_audit_chain(db: Session) -> dict[str, Any]:
    prev = GENESIS
    n = 0
    for ev in db.execute(select(AuditEvent).order_by(AuditEvent.seq)).scalars():
        expected = _event_hash(prev, ev.event_id, ev.case_id, ev.actor, ev.actor_role, ev.action, ev.details, ev.created_at)
        if ev.prev_hash != prev or ev.hash != expected:
            return {"valid": False, "events_checked": n, "broken_at": ev.event_id}
        prev = ev.hash
        n += 1
    return {"valid": True, "events_checked": n, "head_hash": prev}


class Database:
    def __init__(self, url: str) -> None:
        if url.startswith("sqlite:///") and ":memory:" not in url:
            Path(url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
        self.engine: Engine = create_engine(url, connect_args={"check_same_thread": False} if url.startswith("sqlite") else {})
        Base.metadata.create_all(self.engine)
        if url.startswith("sqlite"):
            with self.engine.begin() as conn:
                for t in _TRIGGERS:
                    conn.execute(text(t))
        self.SessionLocal = sessionmaker(self.engine, expire_on_commit=False)

    def session(self) -> Iterator[Session]:
        db = self.SessionLocal()
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()
