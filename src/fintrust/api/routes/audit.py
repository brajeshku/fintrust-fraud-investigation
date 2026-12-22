from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from fintrust.api.deps import get_db, require_roles
from fintrust.domain.schemas import AuditEventOut
from fintrust.persistence.anchor import anchor_audit_head, verify_anchors
from fintrust.persistence.db import AuditEvent, append_audit, verify_audit_chain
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


@router.post("/anchors", status_code=201, summary="Sign the current chain head and append it to the external anchor log")
def create_anchor(p: Principal = Depends(require_roles(Role.AUDITOR, Role.ADMIN)), db: Session = Depends(get_db)) -> dict[str, Any]:
    try:
        rec = anchor_audit_head(db, reason=f"requested by {p.user_id}")
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    append_audit(
        db,
        actor=p.user_id,
        role=p.role.value,
        action="AUDIT_ANCHORED",
        case_id=None,
        details={"anchor_no": rec["anchor_no"], "seq": rec["seq"]},
    )
    db.commit()
    return rec


@router.get("/anchors/verify", summary="Verify external anchors against the database (detects whole-chain rewrites)")
def verify_anchor_log(_: Principal = Depends(require_roles(Role.AUDITOR, Role.ADMIN)), db: Session = Depends(get_db)) -> dict[str, Any]:
    return verify_anchors(db)
