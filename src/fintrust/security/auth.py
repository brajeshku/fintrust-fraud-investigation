"""Identity, JWT authentication and role-based access control.

Two identity providers sit behind one ``decode_token``/``authenticate`` interface:

* ``local`` - synthetic training identities loaded from a user-store file (``data/identity/users.json``)
  holding only PBKDF2-SHA256 hashes; the API issues short-lived HS256 JWTs.
* ``oidc``  - production: the bank's IdP (Entra ID / Okta / Keycloak) issues RS256 tokens; the API only
  verifies them against the IdP's JWKS (issuer, audience, expiry) and maps the role claim. No passwords
  are handled by the API in this mode.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import Enum
from functools import lru_cache
from pathlib import Path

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


@lru_cache
def load_user_store(path: Path) -> dict[str, dict]:
    """Local identity store: {username: {password_hash, role, customer_id}}. Hashes only, never plaintext."""
    raw = json.loads(Path(path).read_text())
    return {u["username"]: {"hash": u["password_hash"], "role": Role(u["role"]), "customer_id": u.get("customer_id")} for u in raw["users"]}


_DUMMY_HASH = hash_password("timing-equaliser")


def authenticate(username: str, password: str) -> Principal | None:
    s = get_settings()
    if s.auth_provider != "local":
        return None  # passwords are handled by the IdP in OIDC mode
    user = load_user_store(s.identity_store_path).get(username)
    if not user:
        verify_password(password, _DUMMY_HASH)  # equalise timing for unknown users
        return None
    if user["role"] == Role.SYSTEM or not verify_password(password, user["hash"]):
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


@lru_cache
def _jwks_client(url: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(url, cache_keys=True)


def _decode_oidc(token: str) -> Principal:
    s = get_settings()
    key = _jwks_client(s.oidc_jwks_url).get_signing_key_from_jwt(token).key
    claims = jwt.decode(
        token,
        key,
        algorithms=["RS256", "ES256"],
        issuer=s.oidc_issuer,
        audience=s.oidc_audience,
        options={"require": ["exp", "sub", "iss", "aud"]},
    )
    try:
        role = Role(claims[s.oidc_role_claim])
    except (KeyError, ValueError) as exc:
        raise jwt.InvalidTokenError("Token carries no valid FinTrust role") from exc
    if role == Role.SYSTEM:
        raise jwt.InvalidTokenError("Service role cannot be asserted by a user token")
    return Principal(user_id=claims["sub"], role=role, customer_id=claims.get(s.oidc_customer_claim))


def decode_token(token: str) -> Principal:
    s = get_settings()
    if s.auth_provider == "oidc":
        return _decode_oidc(token)
    claims = jwt.decode(
        token,
        s.jwt_secret,
        algorithms=[s.jwt_algorithm],
        issuer="fintrust-case-api",
        options={"require": ["exp", "sub", "role"]},
    )
    role = Role(claims["role"])
    if role == Role.SYSTEM:
        raise jwt.InvalidTokenError("Service role cannot be asserted by a user token")
    return Principal(user_id=claims["sub"], role=role, customer_id=claims.get("cid"))
