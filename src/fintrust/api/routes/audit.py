from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from fintrust.api.deps import get_db, require_roles
from fintrust.domain.schemas import AuditEventOut
from fintrust.persistence.db import AuditEvent, verify_audit_chain
from fintrust.security.auth import Principal, Role

router = APIRouter(prefix="/audit", tags=["audit"])


@router.get("/events", response_model=list[AuditEventOut], summary="Global append-only audit log (auditor/admin)")
def list_events(
    limit: int = Query(100, ge=1, le=1000), _: Principal = Depends(require_roles(Role.AUDITOR, Role.ADMIN)), db: Session = Depends(get_db)
) -> list[AuditEventOut]:
    rows = db.execute(select(AuditEvent).order_by(AuditEvent.seq.desc()).limit(limit)).scalars()
    return [AuditEventOut.model_validate(e, from_attributes=True) for e in rows]


@router.get("/verify", summary="Verify the tamper-evident SHA-256 hash chain")
def verify(_: Principal = Depends(require_roles(Role.AUDITOR, Role.ADMIN)), db: Session = Depends(get_db)) -> dict[str, Any]:
    return verify_audit_chain(db)
