"""Centralised, environment-driven configuration (12-factor)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FINTRUST_", env_file=".env", extra="ignore")

    env: Literal["dev", "test", "prod"] = "dev"
    database_url: str = f"sqlite:///{PROJECT_ROOT / 'var' / 'fintrust.db'}"
    checkpoint_db_path: str = str(PROJECT_ROOT / "var" / "langgraph_checkpoints.db")
    # sync: investigation runs inside the request (201). async: request enqueues (202) and a worker drains the queue.
    processing_mode: Literal["sync", "async"] = "sync"
    embedded_worker: bool = True  # in async mode, run a worker thread inside the API process
    worker_poll_seconds: float = 1.0
    worker_lease_seconds: float = 600.0
    adk_session_db_path: str = str(PROJECT_ROOT / "var" / "adk_sessions.db")
    fixtures_dir: Path = PROJECT_ROOT / "data" / "fixtures"
    policies_dir: Path = PROJECT_ROOT / "data" / "policies"

    jwt_secret: str = Field(default="dev-only-change-me-0123456789abcdef", min_length=32)
    jwt_algorithm: str = "HS256"
    jwt_ttl_minutes: int = 30

    # Identity: "local" = hashed user store file (synthetic demo identities);
    # "oidc" = tokens issued by the bank's IdP (Entra ID/Okta/Keycloak), verified against its JWKS.
    auth_provider: Literal["local", "oidc"] = "local"
    identity_store_path: Path = PROJECT_ROOT / "data" / "identity" / "users.json"
    oidc_issuer: str = ""
    oidc_audience: str = "fintrust-case-api"
    oidc_jwks_url: str = ""
    oidc_role_claim: str = "fintrust_role"
    oidc_customer_claim: str = "customer_id"

    # External tamper-evidence anchors for the audit chain (WORM/object-lock storage in production).
    audit_anchor_path: Path = PROJECT_ROOT / "var" / "audit_anchors.jsonl"
    audit_anchor_key: str = Field(default="dev-only-anchor-key-0123456789abcdef", min_length=32)

    # Business KPIs / SLA (hours from case creation to analyst decision, by AI-assigned priority)
    sla_hours_high: float = 4.0
    sla_hours_medium: float = 24.0
    sla_hours_low: float = 72.0
    manual_prep_baseline_minutes: float = 45.0  # analyst evidence-gathering time per case before automation

    default_runtime: Literal["langgraph", "adk"] = "langgraph"
    llm_provider: Literal["offline", "gemini", "openai"] = "offline"
    llm_model: str = "gemini-2.0-flash"
    llm_timeout_seconds: float = 20.0

    rag_mode: Literal["hybrid", "semantic", "lexical"] = "semantic"
    rag_top_k: int = 3
    rag_min_score: float = 0.12  # lexical (hashed BoW) relevance gate
    rag_semantic_min_score: float = 0.70  # dense cosine relevance gate, calibrated on data/eval/policy_queries.json
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_cache_dir: Path = PROJECT_ROOT / "var" / "models"
    high_value_threshold_inr: float = 25000.0

    # Comma-separated list of evidence tools to simulate as unavailable (outage testing).
    tool_outages: str = ""

    max_complaint_chars: int = 4000

    @model_validator(mode="after")
    def _no_default_secret_in_prod(self) -> Settings:
        if self.env == "prod" and self.jwt_secret.startswith("dev-only"):
            raise ValueError("FINTRUST_JWT_SECRET must be set to a strong secret when FINTRUST_ENV=prod")
        if self.env == "prod" and self.audit_anchor_key.startswith("dev-only"):
            raise ValueError("FINTRUST_AUDIT_ANCHOR_KEY must be set to a strong secret when FINTRUST_ENV=prod")
        if self.auth_provider == "oidc" and not (self.oidc_issuer and self.oidc_jwks_url):
            raise ValueError("FINTRUST_OIDC_ISSUER and FINTRUST_OIDC_JWKS_URL are required when FINTRUST_AUTH_PROVIDER=oidc")
        if self.env == "prod" and self.tool_outages:
            raise ValueError("Simulated tool outages are not permitted in prod")
        return self

    @property
    def outage_set(self) -> set[str]:
        return {t.strip() for t in self.tool_outages.split(",") if t.strip()}


@lru_cache
def get_settings() -> Settings:
    return Settings()
