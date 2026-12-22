from __future__ import annotations

from collections.abc import Callable, Iterator
from functools import lru_cache

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from fintrust.config import get_settings
from fintrust.persistence.db import Database
from fintrust.runtimes.factory import get_runtime
from fintrust.security.auth import Principal, Role, decode_token
from fintrust.services.case_service import CaseService

# OAuth2 password flow: powers the Swagger UI "Authorize" button; any client may still send `Authorization: Bearer <jwt>`.
_oauth2 = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/oauth2/token", auto_error=False)


@lru_cache
def get_database() -> Database:
    return Database(get_settings().database_url)


def get_db() -> Iterator[Session]:
    yield from get_database().session()


def get_principal(token: str | None = Depends(_oauth2)) -> Principal:
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing bearer token", headers={"WWW-Authenticate": "Bearer"})
    try:
        return decode_token(token)
    except jwt.PyJWTError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token", headers={"WWW-Authenticate": "Bearer"}) from exc


def require_roles(*roles: Role) -> Callable[[Principal], Principal]:
    def _dep(p: Principal = Depends(get_principal)) -> Principal:
        if p.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Role '{p.role.value}' is not permitted for this operation")
        return p

    return _dep


def get_service(db: Session = Depends(get_db)) -> CaseService:
    s = get_settings()
    return CaseService(db, get_runtime, s.default_runtime, s.outage_set or None)
