from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
SCENARIOS = json.loads((ROOT / "data/fixtures/scenarios.json").read_text())["scenarios"]


@pytest.fixture(autouse=True)
def _isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("FINTRUST_DATABASE_URL", f"sqlite:///{tmp_path}/test.db")
    monkeypatch.setenv("FINTRUST_CHECKPOINT_DB_PATH", f"{tmp_path}/ckpt.db")
    monkeypatch.setenv("FINTRUST_ADK_SESSION_DB_PATH", f"{tmp_path}/adk.db")
    monkeypatch.setenv("FINTRUST_AUDIT_ANCHOR_PATH", f"{tmp_path}/anchors.jsonl")
    monkeypatch.setenv("FINTRUST_LLM_PROVIDER", "offline")
    monkeypatch.delenv("FINTRUST_TOOL_OUTAGES", raising=False)
    from fintrust.api import deps
    from fintrust.config import get_settings
    from fintrust.runtimes.factory import get_runtime

    for c in (get_settings, deps.get_database, get_runtime):
        c.cache_clear()
    from fintrust.api.routes import auth

    auth._ATTEMPTS.clear()
    yield
    for c in (get_settings, deps.get_database, get_runtime):
        c.cache_clear()


@pytest.fixture
def scenarios() -> dict:
    return SCENARIOS


@pytest.fixture
def complaint_payload() -> dict:
    return dict(SCENARIOS["reference_unauthorized"]["complaint"])


@pytest.fixture
def client() -> TestClient:
    from fintrust.api.main import create_app

    return TestClient(create_app())


def _token(client: TestClient, user: str, pw: str) -> dict[str, str]:
    r = client.post("/api/v1/auth/token", json={"username": user, "password": pw})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
def customer(client: TestClient) -> dict[str, str]:
    return _token(client, "cust1024", "Customer@1024")


@pytest.fixture
def other_customer(client: TestClient) -> dict[str, str]:
    return _token(client, "cust2048", "Customer@2048")


@pytest.fixture
def analyst(client: TestClient) -> dict[str, str]:
    return _token(client, "analyst.priya", "Analyst@123")


@pytest.fixture
def analyst2(client: TestClient) -> dict[str, str]:
    return _token(client, "analyst.arjun", "Analyst@456")


@pytest.fixture
def auditor(client: TestClient) -> dict[str, str]:
    return _token(client, "auditor.meera", "Auditor@123")


@pytest.fixture
def admin(client: TestClient) -> dict[str, str]:
    return _token(client, "admin.ops", "Admin@123")
