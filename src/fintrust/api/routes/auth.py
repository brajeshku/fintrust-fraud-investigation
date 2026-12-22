from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from fintrust.api.deps import get_db
from fintrust.persistence.db import append_audit
from fintrust.security.auth import authenticate, issue_token

router = APIRouter(prefix="/auth", tags=["auth"])

_ATTEMPTS: dict[str, deque[float]] = defaultdict(deque)
MAX_ATTEMPTS, WINDOW_S = 5, 60.0


class LoginIn(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=6, max_length=128)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: str
    customer_id: str | None = None


@router.post("/token", response_model=TokenOut)
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)) -> TokenOut:
    key = f"{request.client.host if request.client else 'na'}:{body.username}"
    now = time.monotonic()
    q = _ATTEMPTS[key]
    while q and now - q[0] > WINDOW_S:
        q.popleft()
    if len(q) >= MAX_ATTEMPTS:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many login attempts; try again later")
    p = authenticate(body.username, body.password)
    if p is None:
        q.append(now)
        append_audit(db, actor=body.username, role="anonymous", action="LOGIN_FAILED", case_id=None)
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid credentials")
    q.clear()
    append_audit(db, actor=p.user_id, role=p.role.value, action="LOGIN_SUCCEEDED", case_id=None)
    return TokenOut(access_token=issue_token(p), role=p.role.value, customer_id=p.customer_id)
