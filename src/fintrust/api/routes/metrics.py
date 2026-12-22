from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from fintrust.api.deps import get_db, require_roles
from fintrust.security.auth import Principal, Role
from fintrust.services.kpis import compute_kpis

router = APIRouter(prefix="/metrics", tags=["metrics"])


@router.get(
    "/kpis",
    summary="Business KPIs: preparation time saved, queue age, SLA attainment, acceptance and safety rates",
    responses={401: {"description": "Missing or invalid bearer token"}, 403: {"description": "Role not permitted"}},
)
def kpis(_: Principal = Depends(require_roles(Role.ANALYST, Role.AUDITOR, Role.ADMIN)), db: Session = Depends(get_db)) -> dict[str, Any]:
    return compute_kpis(db)
