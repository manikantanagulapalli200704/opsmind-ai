"""Phase 7 test suite: Analytics, Runbooks, RBAC Security, Rate Limiting, CORS, and Secret Scan.

Uses isolated temporary SQLite databases and deterministic mocks so live Groq/Hindsight
quotas and production memory banks remain untouched.

Usage:
    python tests/test_phase7_security_and_apis.py
"""

import os
from pathlib import Path
import json
import re
import sys
import tempfile
from types import SimpleNamespace
import uuid

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.api.dependencies import (
    get_groq_service,
    get_hindsight_service,
    get_incident_service,
    get_runbook_service,
    get_sqlite_store,
)
from app.core.config import get_settings
from app.core.security import verify_passcode
from app.main import create_app
from app.models.incident import (
    MemoryRecallResult,
    MemoryRetainRequest,
    MemoryRetainResult,
)
from app.services.groq_service import GroqService
from app.services.hindsight_service import HindsightServiceError


def _reset_caches() -> None:
    get_settings.cache_clear()
    get_sqlite_store.cache_clear()
    get_groq_service.cache_clear()
    get_hindsight_service.cache_clear()
    get_incident_service.cache_clear()
    get_runbook_service.cache_clear()


def _install_deterministic_mocks(fail_retention: bool = False):
    retain_counter = {"calls": 0}

    payload_json = json.dumps(
        {
            "incident_summary": "Mock structured summary for Phase 7 database incident.",
            "potential_impact": "Checkout requests delayed or timing out waiting for Postgres connections.",
            "root_cause_hypotheses": [
                {
                    "rank": 1,
                    "hypothesis": "Pool limit exhaustion under burst traffic",
                    "confidence_pct": 78,
                    "uncertainty_notes": "Requires PgBouncer active client inspection.",
                    "supporting_evidence": ["waiting_clients=140 logged"],
                }
            ],
            "supporting_evidence": ["waiting_clients=140 logged"],
            "recommended_diagnostic_steps": [
                "Inspect PgBouncer SHOW POOLS active/waiting metrics",
                "Check recent container deploy diff",
            ],
            "recommended_remediation": ["Evaluate adjusting connection pool max size cleanly"],
            "remediation_risks": ["Increasing pool size raises DB backend memory footprint"],
            "rollback_considerations": ["Restore previous pool config if DB CPU exceeds 85%"],
            "missing_evidence": [],
            "historical_memory_references": [],
        }
    )

    class MockGroqClient:
        class chat:
            class completions:
                @staticmethod
                def create(**_kwargs):
                    return SimpleNamespace(
                        choices=[SimpleNamespace(message=SimpleNamespace(content=payload_json))],
                        usage=SimpleNamespace(prompt_tokens=600, completion_tokens=250, total_tokens=850),
                    )

    settings = get_settings()
    mock_groq = GroqService(
        settings=settings.__class__(**{**settings.__dict__, "groq_api_key": "mock-groq-key"}),
        client_factory=lambda _k, _t: MockGroqClient(),
    )

    def fake_recall(payload):
        return MemoryRecallResult(bank_id=payload.bank_id or "mock-bank", count=0, results=[])

    def fake_retain(payload: MemoryRetainRequest):
        retain_counter["calls"] += 1
        if fail_retention:
            raise HindsightServiceError(
                code="operation_failed",
                message="Simulated upstream timeout",
                status_code=502,
            )
        return MemoryRetainResult(
            success=True,
            bank_id=payload.bank_id or "mock-bank",
            items_count=1,
            operation_id="op-phase7",
            document_id=payload.document_id or f"doc-{uuid.uuid4().hex[:8]}",
        )

    get_incident_service()._groq = mock_groq
    get_hindsight_service().recall_memories = fake_recall
    get_hindsight_service().retain_verified_resolution = fake_retain
    return retain_counter


def test_security_analytics_and_runbooks() -> None:
    print("1. Testing Auth/RBAC, Bypass Prevention, Analytics, Runbooks & Restart Persistence...")
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = str(Path(tmpdir) / "phase7_test.db")
        old_env = {
            k: os.environ.get(k)
            for k in (
                "SQLITE_DB_PATH",
                "APP_ENV",
                "OPSMIND_AUTH_SECRET",
                "CORS_ALLOWED_ORIGINS",
                "RATE_LIMIT_REQUESTS_PER_MINUTE",
            )
        }
        try:
            os.environ["SQLITE_DB_PATH"] = db_path
            os.environ["APP_ENV"] = "development"
            os.environ["OPSMIND_AUTH_SECRET"] = "phase7-test-secret-key"
            os.environ["CORS_ALLOWED_ORIGINS"] = "http://localhost:5173,http://127.0.0.1:8000"
            os.environ["RATE_LIMIT_REQUESTS_PER_MINUTE"] = "120"

            _reset_caches()
            app = create_app()
            _install_deterministic_mocks(fail_retention=False)

            with TestClient(app) as client:
                # 1a. Verify invalid passcode rejected (401) and fail-closed in production when unset
                bad_login = client.post(
                    "/api/auth/login",
                    json={"username": "attacker", "role": "sre", "passcode": "wrong"},
                )
                assert bad_login.status_code == 401

                prod_settings = get_settings()
                object.__setattr__(prod_settings, "app_env", "production")
                assert verify_passcode(prod_settings, "sre", "sre-dev") is False
                object.__setattr__(prod_settings, "app_env", "development")

                # 1b. Authenticate as viewer and sre
                viewer_login = client.post(
                    "/api/auth/login",
                    json={"username": "readonly-user", "role": "viewer", "passcode": "viewer-dev"},
                )
                assert viewer_login.status_code == 200
                viewer_headers = {"Authorization": f"Bearer {viewer_login.json()['access_token']}"}

                sre_login = client.post(
                    "/api/auth/login",
                    json={"username": "lead-sre", "role": "sre", "passcode": "sre-dev"},
                )
                assert sre_login.status_code == 200
                sre_headers = {"Authorization": f"Bearer {sre_login.json()['access_token']}"}

                me_resp = client.get("/api/auth/me", headers=sre_headers)
                assert me_resp.status_code == 200
                assert me_resp.json()["role"] == "sre"
                assert client.get("/api/auth/me").status_code == 401

                # 1c. Create incident & check initial Analytics
                inc_resp = client.post(
                    "/api/incidents",
                    json={
                        "title": "Checkout DB Connection Pool Exhaustion",
                        "service": "checkout-db-proxy",
                        "severity": "SEV-1",
                        "symptoms": "Requests timing out waiting for Postgres connections.",
                        "logs": "ERROR pgbouncer pool_size exhausted waiting_clients=140",
                        "tags": ["postgres", "database"],
                    },
                )
                assert inc_resp.status_code == 201
                inc_id = inc_resp.json()["id"]

                # 1d. RBAC enforcement: unauthenticated -> 401, viewer -> 403
                assert (
                    client.patch(
                        f"/api/incidents/{inc_id}/lifecycle",
                        json={"lifecycle_stage": "under_investigation"},
                    ).status_code
                    == 401
                )
                assert (
                    client.patch(
                        f"/api/incidents/{inc_id}/lifecycle",
                        headers=viewer_headers,
                        json={"lifecycle_stage": "under_investigation"},
                    ).status_code
                    == 403
                )
                assert (
                    client.post(
                        "/api/runbooks",
                        headers=viewer_headers,
                        json={"incident_id": inc_id},
                    ).status_code
                    == 403
                )

                # 1e. Prevent direct /api/memory/retain bypass before verified feedback -> 403 even for SRE
                bypass_resp = client.post(
                    "/api/memory/retain",
                    headers=sre_headers,
                    json={
                        "incident_id": inc_id,
                        "service": "checkout-db-proxy",
                        "severity": "SEV-1",
                        "verified_root_cause": "Unverified bypass root cause claim",
                        "verified_resolution": "Unverified bypass remediation claim",
                    },
                )
                assert bypass_resp.status_code == 403

                # 1f. Runbook creation blocked before verification -> 400
                unverified_rb = client.post(
                    "/api/runbooks",
                    headers=sre_headers,
                    json={"incident_id": inc_id},
                )
                assert unverified_rb.status_code == 400

                # 1g. Run analysis (cold start) -> records latency & tokens in SQLite
                ana = client.post(f"/api/incidents/{inc_id}/analyze?use_memory=false")
                assert ana.status_code == 200

                # 1h. Submit verified successful feedback -> retained in mock Hindsight & lifecycle == verified
                fb = client.post(
                    f"/api/incidents/{inc_id}/feedback",
                    headers=sre_headers,
                    json={
                        "hypothesis_decision": "accepted",
                        "engineer_verified_root_cause": "PgBouncer max_client_conn too low after traffic double.",
                        "actual_remediation": "Raised PgBouncer pool limit from 100 to 250 cleanly.",
                        "resolution_outcome": "successful",
                        "is_verified": True,
                        "verified_by": "lead-sre",
                    },
                )
                assert fb.status_code == 201
                assert fb.json()["learning_applied"] is True
                assert fb.json()["incident"]["lifecycle_stage"] == "verified"

                # 1i. Now create advisory runbook from verified resolution -> 201
                rb_resp = client.post(
                    "/api/runbooks",
                    headers=sre_headers,
                    json={"incident_id": inc_id},
                )
                assert rb_resp.status_code == 201
                rb_data = rb_resp.json()
                assert rb_data["advisory_only"] is True
                assert rb_data["incident_id"] == inc_id
                assert rb_data["category"] == "database"
                assert len(rb_data["diagnostic_steps"]) >= 2
                assert len(rb_data["risks"]) >= 1
                assert len(rb_data["rollback_instructions"]) >= 1
                rb_id = rb_data["runbook_id"]

                # Idempotent replay for same feedback returns same runbook
                rb_dup = client.post(
                    "/api/runbooks",
                    headers=sre_headers,
                    json={"incident_id": inc_id},
                )
                assert rb_dup.json()["runbook_id"] == rb_id

                # 1j. Analytics endpoint matches SQLite counts & telemetry
                analytics = client.get("/api/analytics").json()
                assert analytics["total_incidents"] == 7
                assert analytics["verified_resolutions"] >= 1
                assert analytics["total_runbooks"] == 1
                assert analytics["memory_utilization"]["successful_memory_retentions"] == 1
                assert analytics["token_usage"]["total_tokens"] == 850
                assert analytics["latency_metrics"]["avg_analysis_latency_ms"] is not None
                assert "SEV-1" in analytics["severity_distribution"]
                assert len(analytics["trends"]) >= 1

                # 1k. Security headers & CORS origin enforcement
                cors_ok = client.options(
                    "/api/incidents",
                    headers={
                        "Origin": "http://localhost:5173",
                        "Access-Control-Request-Method": "GET",
                    },
                )
                assert cors_ok.headers.get("access-control-allow-origin") == "http://localhost:5173"

                cors_blocked = client.options(
                    "/api/incidents",
                    headers={
                        "Origin": "https://untrusted-site.example",
                        "Access-Control-Request-Method": "GET",
                    },
                )
                assert "access-control-allow-origin" not in cors_blocked.headers

                sec_check = client.get("/api/health")
                assert sec_check.headers.get("x-content-type-options") == "nosniff"
                assert sec_check.headers.get("x-frame-options") == "DENY"

            # 1l. Verify SQLite restart persistence for Runbooks & Analytics
            get_sqlite_store().close()
            _reset_caches()
            restarted_app = create_app()
            with TestClient(restarted_app) as client2:
                rb_list = client2.get("/api/runbooks").json()
                assert rb_list["total"] == 1
                assert client2.get(f"/api/runbooks/{rb_id}").status_code == 200
                analytics2 = client2.get("/api/analytics").json()
                assert analytics2["total_incidents"] == 7
                assert analytics2["total_runbooks"] == 1

            print("   PASSED: Auth/RBAC, bypass prevention, Analytics, Runbooks, CORS, and restart persistence.")

            # 1m. Rate limiting enforcement (exempting /api/health)
            get_sqlite_store().close()
            os.environ["RATE_LIMIT_REQUESTS_PER_MINUTE"] = "3"
            _reset_caches()
            limited_app = create_app()
            with TestClient(limited_app) as lim_client:
                assert lim_client.get("/api/incidents").status_code == 200
                assert lim_client.get("/api/incidents").status_code == 200
                assert lim_client.get("/api/incidents").status_code == 200
                fourth = lim_client.get("/api/incidents")
                assert fourth.status_code == 429
                assert "Retry-After" in fourth.headers
                # /api/health must remain exempt from API rate limiting
                assert lim_client.get("/api/health").status_code == 200
            get_sqlite_store().close()
            print("   PASSED: Sliding-window API rate limit returns 429 while /api/health stays exempt.")

        finally:
            try:
                get_sqlite_store().close()
            except Exception:
                pass
            _reset_caches()
            for k, v in old_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


def test_no_leaked_secrets_in_repo_files() -> None:
    print("2. Scanning project files for accidentally hardcoded secrets (redacted check)...")
    patterns = [
        re.compile(r"gsk_[A-Za-z0-9]{16,}"),
        re.compile(r"hs_[A-Za-z0-9]{16,}"),
        re.compile(r"ghp_[A-Za-z0-9]{20,}"),
        re.compile(r"sk-[A-Za-z0-9]{24,}"),
        re.compile(r"-----BEGIN [A-Z ]+ PRIVATE KEY-----"),
    ]
    scan_dirs = [ROOT / "app", ROOT / "frontend", ROOT / "tests"]
    scan_files = [
        ROOT / "Dockerfile",
        ROOT / ".dockerignore",
        ROOT / ".env.example",
        ROOT / ".gitignore",
        ROOT / "README.md",
        ROOT / "FRONTEND_API_CONTRACT.md",
    ]
    for d in scan_dirs:
        if d.exists():
            scan_files.extend(p for p in d.rglob("*") if p.is_file() and "__pycache__" not in str(p))

    findings = []
    for path in scan_files:
        text = path.read_text(encoding="utf-8", errors="ignore")
        for pat in patterns:
            if pat.search(text):
                findings.append(str(path.relative_to(ROOT)))
                break

    assert not findings, f"Potential secret pattern found in: {findings}"
    print(f"   PASSED: Scanned {len(scan_files)} non-.env project files; 0 secret patterns found.")


if __name__ == "__main__":
    print("=== OpsMind AI Phase 7 Security, Analytics & Runbooks Test Suite ===")
    test_security_analytics_and_runbooks()
    test_no_leaked_secrets_in_repo_files()
    print("\nALL PHASE 7 DETERMINISTIC TESTS PASSED")
