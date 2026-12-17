"""Phase 9 Verification Suite: Public Deployment Auth, AI Quota RBAC, Bank Restrictions & Demo Guards.

Usage:
    python tests/test_phase9_public_security.py
"""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace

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
from app.main import create_app
from app.models.incident import MemoryRecallResult, MemoryReflectResult, MemoryStatusResponse
from app.services.groq_service import GroqService


def _reset_caches() -> None:
    get_settings.cache_clear()
    get_sqlite_store.cache_clear()
    get_groq_service.cache_clear()
    get_hindsight_service.cache_clear()
    get_incident_service.cache_clear()
    get_runbook_service.cache_clear()


def _install_mocks() -> None:
    payload_json = json.dumps(
        {
            "incident_summary": "Phase 9 public-security test analysis.",
            "potential_impact": "Service disruption",
            "root_cause_hypotheses": [
                {
                    "rank": 1,
                    "hypothesis": "Pool exhaustion under burst load",
                    "confidence_pct": 80,
                    "uncertainty_notes": "Check pool metrics",
                    "supporting_evidence": ["timeout logged"],
                }
            ],
            "supporting_evidence": ["timeout logged"],
            "recommended_diagnostic_steps": ["Inspect connection pool"],
            "recommended_remediation": ["Tune pool limits cleanly"],
            "remediation_risks": ["Higher DB connections"],
            "rollback_considerations": ["Revert config if CPU > 85%"],
            "missing_evidence": [],
            "historical_memory_references": [],
        }
    )

    class MockClient:
        chat = SimpleNamespace(
            completions=SimpleNamespace(
                create=lambda **_kw: SimpleNamespace(
                    choices=[SimpleNamespace(message=SimpleNamespace(content=payload_json))],
                    usage=SimpleNamespace(prompt_tokens=300, completion_tokens=150, total_tokens=450),
                )
            )
        )

    settings = get_settings()
    get_incident_service()._groq = GroqService(
        settings=settings.__class__(**{**settings.__dict__, "groq_api_key": "mock-key"}),
        client_factory=lambda _k, _t: MockClient(),
    )
    hs = get_hindsight_service()
    hs.recall_memories = lambda p: MemoryRecallResult(
        bank_id=p.bank_id or settings.hindsight_bank_id,
        query=p.query,
        count=0,
        results=[],
    )
    hs.reflect_memories = lambda p: MemoryReflectResult(
        bank_id=p.bank_id or settings.hindsight_bank_id,
        query=p.query,
        text="Mock reflection.",
        based_on_count=0,
    )
    hs.get_memory_explorer_status = lambda: MemoryStatusResponse(
        provider="Hindsight Persistent Memory",
        status="connected",
        connectivity_state="connected",
        configured=True,
        bank_id=settings.hindsight_bank_id,
        api_version="1.3.0",
        notice="Mock connected",
        records_count=0,
        capabilities=[],
    )


def test_public_deployment_controls() -> None:
    print("1. Testing public-mode authentication, AI-endpoint RBAC, bank restrictions & fail-closed signing...")
    env_keys = (
        "SQLITE_DB_PATH",
        "APP_ENV",
        "OPSMIND_AUTH_SECRET",
        "OPSMIND_VIEWER_PASSCODE",
        "OPSMIND_SRE_PASSCODE",
        "OPSMIND_ADMIN_PASSCODE",
        "OPSMIND_REQUIRE_AUTH",
        "OPSMIND_RESTRICT_BANK_OVERRIDE",
        "OPSMIND_ALLOWED_BANK_IDS",
        "HINDSIGHT_BANK_ID",
    )
    old_env = {k: os.environ.get(k) for k in env_keys}

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = str(Path(tmpdir) / "phase9_pub.db")
        try:
            os.environ["SQLITE_DB_PATH"] = db_path
            os.environ["APP_ENV"] = "production"
            os.environ["HINDSIGHT_BANK_ID"] = "opsmind-prod-bank"
            os.environ["OPSMIND_VIEWER_PASSCODE"] = "viewer-prod-pass-123"
            os.environ["OPSMIND_SRE_PASSCODE"] = "sre-prod-pass-456"
            os.environ["OPSMIND_ADMIN_PASSCODE"] = "admin-prod-pass-789"
            os.environ.pop("OPSMIND_AUTH_SECRET", None)
            os.environ.pop("OPSMIND_REQUIRE_AUTH", None)
            os.environ.pop("OPSMIND_RESTRICT_BANK_OVERRIDE", None)
            os.environ.pop("OPSMIND_ALLOWED_BANK_IDS", None)

            # 1a. Missing OPSMIND_AUTH_SECRET in production must fail closed even with passcodes set
            _reset_caches()
            app_no_secret = create_app()
            with TestClient(app_no_secret) as c_fail:
                assert (
                    c_fail.post(
                        "/api/auth/login",
                        json={"username": "oncall", "role": "sre", "passcode": "sre-prod-pass-456"},
                    ).status_code
                    == 401
                )

            # 1b. With strong secret set, test full production access controls
            get_sqlite_store().close()
            os.environ["OPSMIND_AUTH_SECRET"] = "prod-signing-secret-must-be-at-least-32-chars"
            _reset_caches()
            prod_app = create_app()
            _install_mocks()

            with TestClient(prod_app) as client:
                # Health remains open for orchestrator probes
                assert client.get("/api/health").status_code == 200

                # Unauthenticated guest blocked (401) from sensitive incident/memory/AI/analytics/runbooks endpoints
                for method, path, body in (
                    ("GET", "/api/incidents", None),
                    ("GET", "/api/incidents/INC-2026-0412", None),
                    ("GET", "/api/incidents/INC-2026-0412/investigations", None),
                    ("GET", "/api/incidents/INC-2026-0412/feedback", None),
                    ("POST", "/api/incidents", {"title": "Unauthorized", "service": "api", "symptoms": "unauthorized probe"}),
                    ("POST", "/api/incidents/INC-2026-0412/analyze", None),
                    ("GET", "/api/memory/status", None),
                    ("POST", "/api/memory/recall", {"query": "pool timeout"}),
                    ("POST", "/api/memory/reflect", {"query": "recurring timeout"}),
                    ("GET", "/api/analytics", None),
                    ("GET", "/api/runbooks", None),
                    ("GET", "/api/runbooks/RB-2026-001", None),
                ):
                    res = client.request(method, path, json=body)
                    assert res.status_code == 401, f"Expected 401 for unauthenticated {method} {path}, got {res.status_code}"

                viewer_tok = client.post(
                    "/api/auth/login",
                    json={"username": "auditor", "role": "viewer", "passcode": "viewer-prod-pass-123"},
                ).json()["access_token"]
                sre_tok = client.post(
                    "/api/auth/login",
                    json={"username": "oncall", "role": "sre", "passcode": "sre-prod-pass-456"},
                ).json()["access_token"]
                v_hdr = {"Authorization": f"Bearer {viewer_tok}"}
                s_hdr = {"Authorization": f"Bearer {sre_tok}"}

                # Viewer can read & recall, but is blocked (403) from AI-consuming /analyze & /reflect and POST /incidents
                assert client.get("/api/incidents", headers=v_hdr).status_code == 200
                assert client.get("/api/analytics", headers=v_hdr).status_code == 200
                assert client.get("/api/runbooks", headers=v_hdr).status_code == 200
                assert client.get("/api/memory/status", headers=v_hdr).status_code == 200
                assert client.post("/api/memory/recall", headers=v_hdr, json={"query": "pool timeout"}).status_code == 200

                assert client.post("/api/incidents/INC-2026-0412/analyze", headers=v_hdr).status_code == 403
                assert client.post("/api/memory/reflect", headers=v_hdr, json={"query": "patterns"}).status_code == 403
                assert (
                    client.post(
                        "/api/incidents",
                        headers=v_hdr,
                        json={"title": "Viewer Create", "service": "api", "symptoms": "blocked viewer create"},
                    ).status_code
                    == 403
                )

                # Arbitrary bank override rejected (403) across analyze, recall, reflect, feedback, retain
                assert (
                    client.post(
                        "/api/incidents/INC-2026-0412/analyze?use_memory=true&bank_id=rogue-bank",
                        headers=s_hdr,
                    ).status_code
                    == 403
                )
                assert (
                    client.post(
                        "/api/memory/recall",
                        headers=s_hdr,
                        json={"query": "pool timeout", "bank_id": "rogue-bank"},
                    ).status_code
                    == 403
                )
                assert (
                    client.post(
                        "/api/memory/reflect",
                        headers=s_hdr,
                        json={"query": "pool timeout", "bank_id": "rogue-bank"},
                    ).status_code
                    == 403
                )
                assert (
                    client.post(
                        "/api/incidents/INC-2026-0412/feedback",
                        headers=s_hdr,
                        json={
                            "hypothesis_decision": "accepted",
                            "engineer_verified_root_cause": "Verified root cause 12345",
                            "actual_remediation": "Verified remediation 12345",
                            "resolution_outcome": "successful",
                            "is_verified": True,
                            "bank_id": "rogue-bank",
                        },
                    ).status_code
                    == 403
                )

                # SRE works with default bank (no override) and /analyze passes cleanly
                assert (
                    client.post(
                        "/api/incidents/INC-2026-0412/analyze?use_memory=true",
                        headers=s_hdr,
                    ).status_code
                    == 200
                )

            print("   PASSED: Public auth, AI RBAC, bank restrictions, and fail-closed production signing enforced.")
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


def test_prepare_demo_safety_guards() -> None:
    print("2. Testing scripts/prepare_demo.py safety guards against main bank/DB modification...")
    res_bank = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "prepare_demo.py"), "--bank-id", "opsmind-incidents"],
        capture_output=True,
        text=True,
    )
    assert res_bank.returncode == 2, f"Expected exit code 2 for opsmind-incidents guard, got {res_bank.returncode}"

    res_db = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "prepare_demo.py"), "--db-path", "data/opsmind.db"],
        capture_output=True,
        text=True,
    )
    assert res_db.returncode == 2, f"Expected exit code 2 for opsmind.db guard, got {res_db.returncode}"
    print("   PASSED: prepare_demo.py blocks seeding/resetting main bank 'opsmind-incidents' or 'opsmind.db'.")


if __name__ == "__main__":
    print("=== OpsMind AI Phase 9 Public Security & Demo Guard Suite ===")
    test_public_deployment_controls()
    test_prepare_demo_safety_guards()
    print("\nALL_PHASE9_SECURITY_TESTS_PASSED")
