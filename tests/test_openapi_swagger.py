from __future__ import annotations

from fastapi.testclient import TestClient

from fintrust.api.main import app

client = TestClient(app)


def test_root_redirects_to_swagger():
    r = client.get("/", follow_redirects=False)
    assert r.status_code in (302, 307) and r.headers["location"] == "/docs"


def test_swagger_ui_and_redoc_are_served():
    docs = client.get("/docs")
    assert docs.status_code == 200 and "swagger-ui" in docs.text and "persistAuthorization" in docs.text
    assert client.get("/redoc").status_code == 200


def test_openapi_declares_oauth2_password_flow_and_secures_case_routes():
    spec = client.get("/openapi.json").json()
    scheme = spec["components"]["securitySchemes"]["OAuth2PasswordBearer"]
    assert scheme["flows"]["password"]["tokenUrl"] == "/api/v1/auth/oauth2/token"
    for path, method in [("/api/v1/cases", "post"), ("/api/v1/cases/{case_id}/review", "post"), ("/api/v1/audit/verify", "get")]:
        op = spec["paths"][path][method]
        assert op["security"] == [{"OAuth2PasswordBearer": []}] and op["summary"]
    assert "security" not in spec["paths"]["/health"]["get"]
    assert {t["name"] for t in spec["tags"]} == {"auth", "cases", "audit", "metrics", "ops"}


def test_openapi_examples_are_valid_requests():
    spec = client.get("/openapi.json").json()
    ex = spec["components"]["schemas"]["ComplaintIn"]["examples"][0]
    assert ex["transaction_id"] == "TXN-98765" and "case_id" not in ex
    assert spec["components"]["schemas"]["ReviewDecisionIn"]["examples"][0]["decision"] == "APPROVE"


def test_swagger_authorize_flow_end_to_end():
    """What a user does in Swagger: Authorize (form login) -> submit the example -> analyst approves."""
    spec = client.get("/openapi.json").json()
    complaint = spec["components"]["schemas"]["ComplaintIn"]["examples"][0]
    review = spec["components"]["schemas"]["ReviewDecisionIn"]["examples"][0]

    def form_login(u: str, pw: str) -> dict[str, str]:
        r = client.post("/api/v1/auth/oauth2/token", data={"username": u, "password": pw, "grant_type": "password"})
        assert r.status_code == 200 and r.json()["token_type"] == "bearer"
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    cust = form_login("cust1024", "Customer@1024")
    created = client.post("/api/v1/cases", json=complaint, headers=cust)
    assert created.status_code == 201, created.text
    case_id = created.json()["case_id"]
    assert created.json()["status"] == "PENDING_HUMAN_REVIEW"

    analyst = form_login("analyst.priya", "Analyst@123")
    r = client.post(f"/api/v1/cases/{case_id}/review", json=review, headers=analyst)
    assert r.status_code == 200, r.text
    assert r.json()["decision"] == "APPROVE"


def test_oauth2_form_login_rejects_bad_password():
    r = client.post("/api/v1/auth/oauth2/token", data={"username": "cust1024", "password": "wrong-password"})
    assert r.status_code == 401
