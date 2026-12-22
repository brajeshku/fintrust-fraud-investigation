"""JWT authentication and role-based access control.

Demo users are synthetic and exist only for the training environment. Passwords are stored as
PBKDF2-SHA256 hashes and verified in constant time.
"""

from __future__ import annotations

import hashlib
import hmac
import os
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import Enum

import jwt

from fintrust.config import get_settings


class Role(str, Enum):
    CUSTOMER = "customer"
    ANALYST = "analyst"
    AUDITOR = "auditor"
    ADMIN = "admin"
    SYSTEM = "system"  # non-interactive service identity (investigation worker); cannot log in


@dataclass(frozen=True)
class Principal:
    user_id: str
    role: Role
    customer_id: str | None = None


_ITER = 200_000


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _ITER)
    return f"{salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    salt_hex, dk_hex = stored.split("$", 1)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), _ITER)
    return hmac.compare_digest(dk.hex(), dk_hex)


_DEMO_USERS: dict[str, dict] = {}


def _seed_demo_users() -> dict[str, dict]:
    if not _DEMO_USERS:
        seed = [
            ("cust1024", "Customer@1024", Role.CUSTOMER, "CUST-1024"),
            ("cust2048", "Customer@2048", Role.CUSTOMER, "CUST-2048"),
            ("cust3072", "Customer@3072", Role.CUSTOMER, "CUST-3072"),
            ("cust4096", "Customer@4096", Role.CUSTOMER, "CUST-4096"),
            ("analyst.priya", "Analyst@123", Role.ANALYST, None),
            ("analyst.arjun", "Analyst@456", Role.ANALYST, None),
            ("auditor.meera", "Auditor@123", Role.AUDITOR, None),
            ("admin.ops", "Admin@123", Role.ADMIN, None),
        ]
        for uid, pwd, role, cust in seed:
            _DEMO_USERS[uid] = {"hash": hash_password(pwd), "role": role, "customer_id": cust}
    return _DEMO_USERS


def authenticate(username: str, password: str) -> Principal | None:
    user = _seed_demo_users().get(username)
    if not user or not verify_password(password, user["hash"]):
        return None
    return Principal(user_id=username, role=user["role"], customer_id=user["customer_id"])


def issue_token(p: Principal) -> str:
    s = get_settings()
    now = datetime.now(UTC)
    claims = {
        "sub": p.user_id,
        "role": p.role.value,
        "cid": p.customer_id,
        "iat": now,
        "exp": now + timedelta(minutes=s.jwt_ttl_minutes),
        "iss": "fintrust-case-api",
    }
    return jwt.encode(claims, s.jwt_secret, algorithm=s.jwt_algorithm)


def decode_token(token: str) -> Principal:
    s = get_settings()
    claims = jwt.decode(
        token,
        s.jwt_secret,
        algorithms=[s.jwt_algorithm],
        issuer="fintrust-case-api",
        options={"require": ["exp", "sub", "role"]},
    )
    return Principal(user_id=claims["sub"], role=Role(claims["role"]), customer_id=claims.get("cid"))
