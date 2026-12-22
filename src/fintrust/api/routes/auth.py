from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from fintrust.api.deps import get_db
from fintrust.persistence.db import append_audit
from fintrust.security.auth import authenticate, issue_token

router = APIRouter(prefix="/auth", tags=["auth"])

_ATTEMPTS: dict[str, deque[float]] = defaultdict(deque)
MAX_ATTEMPTS, WINDOW_S = 5, 60.0


class LoginIn(BaseModel):
    model_config = {"json_schema_extra": {"examples": [{"username": "analyst.priya", "password": "Analyst@123"}]}}

    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=6, max_length=128)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: str
    customer_id: str | None = None


@router.post("/token", response_model=TokenOut, summary="Log in (JSON) and receive a JWT")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)) -> TokenOut:
    return _login(body.username, body.password, request, db)


@router.post("/oauth2/token", response_model=TokenOut, summary="OAuth2 password flow (used by Swagger UI Authorize)")
def oauth2_login(request: Request, form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)) -> TokenOut:
    body = LoginIn(username=form.username, password=form.password)
    return _login(body.username, body.password, request, db)


def _login(username: str, password: str, request: Request, db: Session) -> TokenOut:
    key = f"{request.client.host if request.client else 'na'}:{username}"
    now = time.monotonic()
    q = _ATTEMPTS[key]
    while q and now - q[0] > WINDOW_S:
        q.popleft()
    if len(q) >= MAX_ATTEMPTS:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many login attempts; try again later")
    p = authenticate(username, password)
    if p is None:
        q.append(now)
        append_audit(db, actor=username, role="anonymous", action="LOGIN_FAILED", case_id=None)
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid credentials")
    q.clear()
    append_audit(db, actor=p.user_id, role=p.role.value, action="LOGIN_SUCCEEDED", case_id=None)
    return TokenOut(access_token=issue_token(p), role=p.role.value, customer_id=p.customer_id)
