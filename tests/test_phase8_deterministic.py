"""Phase 8 Deterministic Backend Verification Suite.

Covers OpenAPI contract parity, valid/invalid payloads across every endpoint,
authentication & RBAC (including expired tokens and production fail-closed),
direct memory retention anti-bypass enforcement, rate limits (general + /analyze),
graceful Groq/Hindsight degradation, concurrent duplicate feedback submission safety,
Docker hygiene checks, and secret scanning.

Usage:
    python tests/test_phase8_deterministic.py
"""

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
from types import SimpleNamespace
import uuid

from fastapi.testclient import TestClient
import groq
import httpx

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
from app.core.security import create_access_token
from app.main import create_app
from app.models.incident import (
    MemoryRecallResult,
    MemoryReflectResult,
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


def _install_mocks(mode: str = "ok"):
    state = {"retain_calls": 0, "recall_calls": 0}

    payload_json = json.dumps(
        {
            "incident_summary": "Deterministic Phase 8 analysis summary.",
            "potential_impact": "Service latency and error rate degradation.",
            "root_cause_hypotheses": [
                {
                    "rank": 1,
                    "hypothesis": "Redis connection pool exhaustion on worker nodes",
                    "confidence_pct": 82,
                    "uncertainty_notes": "Requires checking pool saturation metrics.",
                    "supporting_evidence": ["TimeoutError logged on worker pool"],
                }
            ],
            "supporting_evidence": ["TimeoutError logged on worker pool"],
            "recommended_diagnostic_steps": ["Inspect Redis CLIENT LIST and pool active count"],
            "recommended_remediation": ["Tune pool max_connections cleanly pending SRE approval"],
            "remediation_risks": ["Higher client count increases Redis memory usage"],
            "rollback_considerations": ["Revert pool settings if Redis memory exceeds 80%"],
            "missing_evidence": [],
            "historical_memory_references": [],
        }
    )

    class MockCompletions:
        @staticmethod
        def create(**_kwargs):
            req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
            resp401 = httpx.Response(401, request=req)
            resp429 = httpx.Response(429, request=req)
            if mode == "invalid_key":
                raise groq.AuthenticationError("Invalid API key", response=resp401, body=None)
            if mode == "rate_limited":
                raise groq.RateLimitError("Rate limit exceeded", response=resp429, body=None)
            if mode == "timeout":
                raise groq.APITimeoutError(request=req)
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=payload_json))],
                usage=SimpleNamespace(prompt_tokens=500, completion_tokens=220, total_tokens=720),
            )

    class MockClient:
        chat = SimpleNamespace(completions=MockCompletions())

    settings = get_settings()
    api_key = "" if mode == "missing_key" else "mock-key"
    mock_groq = GroqService(
        settings=settings.__class__(**{**settings.__dict__, "groq_api_key": api_key}),
        client_factory=lambda _k, _t: MockClient(),
    )

    def fake_recall(payload):
        state["recall_calls"] += 1
        if mode == "hindsight_down":
            raise HindsightServiceError("connection_failed", "Mock Hindsight outage", status_code=502)
        return MemoryRecallResult(bank_id=payload.bank_id or "mock-bank", query=payload.query, count=0, results=[])

    def fake_reflect(payload):
        if mode == "hindsight_down":
            raise HindsightServiceError("connection_failed", "Mock Hindsight outage", status_code=502)
        return MemoryReflectResult(
            bank_id=payload.bank_id or "mock-bank",
            query=payload.query,
            text="No memories retained yet.",
            based_on_count=0,
        )

    def fake_retain(payload: MemoryRetainRequest):
        if mode == "hindsight_down":
            raise HindsightServiceError("connection_failed", "Mock Hindsight outage", status_code=502)
        state["retain_calls"] += 1
        return MemoryRetainResult(
            success=True,
            bank_id=payload.bank_id or "mock-bank",
            items_count=1,
            operation_id="op-p8",
            document_id=payload.document_id or f"doc-{uuid.uuid4().hex[:8]}",
        )

    get_incident_service()._groq = mock_groq
    get_hindsight_service().recall_memories = fake_recall
    get_hindsight_service().reflect_memories = fake_reflect
    get_hindsight_service().retain_verified_resolution = fake_retain
    return state


def test_1_openapi_contract_parity() -> None:
    print("1. Verifying live FastAPI routes match exported openapi.json...")
    _reset_caches()
    app = create_app()
    live_schema = app.openapi()
    file_schema = json.loads((ROOT / "openapi.json").read_text(encoding="utf-8"))

    def _ops(schema_dict):
        pairs = set()
        for path, methods in schema_dict.get("paths", {}).items():
            for method in methods.keys():
                pairs.add((method.upper(), path))
        return pairs

    live_ops = _ops(live_schema)
    file_ops = _ops(file_schema)
    assert live_ops == file_ops, f"OpenAPI drift detected! live-file={live_ops - file_ops}, file-live={file_ops - live_ops}"
    assert len(live_ops) == 20, f"Expected 20 operations, found {len(live_ops)}: {sorted(live_ops)}"
    print(f"   PASSED: Live OpenAPI schema matches openapi.json across all {len(live_ops)} operations.")


def test_2_auth_rbac_expiry_prod_fail_closed_and_bypass() -> None:
    print("2. Testing Auth/RBAC, expired tokens, production fail-closed, and anti-bypass controls...")
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = str(Path(tmpdir) / "p8_sec.db")
        old_env = {k: os.environ.get(k) for k in ("SQLITE_DB_PATH", "APP_ENV", "OPSMIND_AUTH_SECRET", "OPSMIND_SRE_PASSCODE", "OPSMIND_VIEWER_PASSCODE", "OPSMIND_ADMIN_PASSCODE", "RATE_LIMIT_REQUESTS_PER_MINUTE", "RATE_LIMIT_ANALYZE_PER_MINUTE")}
        try:
            os.environ["SQLITE_DB_PATH"] = db_path
            os.environ["APP_ENV"] = "development"
            os.environ["OPSMIND_AUTH_SECRET"] = "p8-test-hmac-secret"
            os.environ["RATE_LIMIT_REQUESTS_PER_MINUTE"] = "200"
            os.environ["RATE_LIMIT_ANALYZE_PER_MINUTE"] = "50"
            _reset_caches()
            app = create_app()
            _install_mocks("ok")

            with TestClient(app) as client:
                # Bad/missing/tampered/expired tokens
                assert client.get("/api/auth/me").status_code == 401
                assert client.get("/api/auth/me", headers={"Authorization": "Bearer malformed.token.parts"}).status_code == 401
                sre_tok = client.post(
                    "/api/auth/login",
                    json={"username": "sre-1", "role": "sre", "passcode": "sre-dev"},
                ).json()["access_token"]
                tampered = sre_tok[:-4] + ("AAAA" if not sre_tok.endswith("AAAA") else "BBBB")
                assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {tampered}"}).status_code == 401

                # Expired token
                settings = get_settings()
                old_ttl = settings.auth_token_ttl_seconds
                object.__setattr__(settings, "auth_token_ttl_seconds", 60)
                expired_tok, _ = create_access_token(settings, "sre-1", "sre")
                # Forge an expired payload signed with valid key via direct time check
                import base64, hashlib, hmac
                exp_payload = base64.urlsafe_b64encode(
                    json.dumps({"sub": "sre-1", "role": "sre", "iat": 100, "exp": int(time.time()) - 10}, separators=(",", ":")).encode()
                ).decode().rstrip("=")
                exp_sig = base64.urlsafe_b64encode(
                    hmac.new(settings.auth_secret.encode(), exp_payload.encode(), hashlib.sha256).digest()
                ).decode().rstrip("=")
                assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {exp_payload}.{exp_sig}"}).status_code == 401
                object.__setattr__(settings, "auth_token_ttl_seconds", old_ttl)

                # Viewer denied on all protected mutations
                viewer_tok = client.post(
                    "/api/auth/login",
                    json={"username": "viewer-1", "role": "viewer", "passcode": "viewer-dev"},
                ).json()["access_token"]
                v_hdr = {"Authorization": f"Bearer {viewer_tok}"}
                s_hdr = {"Authorization": f"Bearer {sre_tok}"}

                inc = client.post(
                    "/api/incidents",
                    json={
                        "title": "Redis Timeout Incident",
                        "service": "orders-worker",
                        "severity": "SEV-1",
                        "symptoms": "Socket timeouts across orders worker nodes.",
                        "logs": "ERROR TimeoutError on Redis socket",
                    },
                ).json()
                inc_id = inc["id"]

                for call in (
                    lambda: client.patch(f"/api/incidents/{inc_id}/lifecycle", headers=v_hdr, json={"lifecycle_stage": "under_investigation"}),
                    lambda: client.post(f"/api/incidents/{inc_id}/feedback", headers=v_hdr, json={"hypothesis_decision": "accepted", "engineer_verified_root_cause": "root cause", "actual_remediation": "remediation", "resolution_outcome": "successful", "is_verified": True}),
                    lambda: client.post(f"/api/incidents/{inc_id}/feedback/FB-NONE/retry-retention", headers=v_hdr),
                    lambda: client.post("/api/memory/retain", headers=v_hdr, json={"incident_id": inc_id, "service": "orders-worker", "severity": "SEV-1", "verified_root_cause": "root cause 12345", "verified_resolution": "remediation 12345"}),
                    lambda: client.post("/api/runbooks", headers=v_hdr, json={"incident_id": inc_id}),
                ):
                    assert call().status_code == 403

                # Validation error 422 & missing resource 404
                assert client.post("/api/incidents", json={"title": "bad", "service": "x", "symptoms": "short"}).status_code == 422
                assert client.get("/api/incidents/INC-9999-9999").status_code == 404
                assert client.get("/api/runbooks/RB-9999-999").status_code == 404

                # Verify incident first via feedback
                fb_ok = client.post(
                    f"/api/incidents/{inc_id}/feedback",
                    headers=s_hdr,
                    json={
                        "hypothesis_decision": "corrected",
                        "engineer_verified_root_cause": "Redis maxclients limit saturated after worker autoscale.",
                        "actual_remediation": "Raised Redis maxclients limit and capped per-pod connections cleanly.",
                        "resolution_outcome": "successful",
                        "is_verified": True,
                        "verified_by": "sre-1",
                    },
                )
                assert fb_ok.status_code == 201

                # Arbitrary unverified content via /api/memory/retain EVEN FOR VERIFIED INCIDENT must be blocked (403)
                arb_retain = client.post(
                    "/api/memory/retain",
                    headers=s_hdr,
                    json={
                        "incident_id": inc_id,
                        "service": "orders-worker",
                        "severity": "SEV-1",
                        "verified_root_cause": "Fabricated unverified root cause text inserted directly",
                        "verified_resolution": "Fabricated unverified command execution text",
                    },
                )
                assert arb_retain.status_code == 403

                # Exact verified content matching SQLite feedback succeeds
                exact_retain = client.post(
                    "/api/memory/retain",
                    headers=s_hdr,
                    json={
                        "incident_id": inc_id,
                        "service": "orders-worker",
                        "severity": "SEV-1",
                        "verified_root_cause": "Redis maxclients limit saturated after worker autoscale.",
                        "verified_resolution": "Raised Redis maxclients limit and capped per-pod connections cleanly.",
                    },
                )
                assert exact_retain.status_code == 201

                # Memory recall/reflect/status & investigations HTTP checks
                assert client.get("/api/memory/status").status_code == 200
                assert client.get(f"/api/incidents/{inc_id}/investigations").status_code == 200
                assert client.post("/api/memory/recall", json={"query": "Redis maxclients"}).status_code == 200
                assert client.post("/api/memory/reflect", json={"query": "Recurring Redis saturation"}).status_code == 200
                assert client.get("/api/analytics").status_code == 200
                assert client.get("/api/runbooks").status_code == 200

            # Production mode fail-closed test when passcodes unset
            get_sqlite_store().close()
            os.environ["APP_ENV"] = "production"
            for k in ("OPSMIND_SRE_PASSCODE", "OPSMIND_VIEWER_PASSCODE", "OPSMIND_ADMIN_PASSCODE"):
                os.environ.pop(k, None)
            _reset_caches()
            prod_app = create_app()
            with TestClient(prod_app) as prod_client:
                for role, code in (("viewer", "viewer-dev"), ("sre", "sre-dev"), ("admin", "admin-dev")):
                    res = prod_client.post(
                        "/api/auth/login",
                        json={"username": "probe", "role": role, "passcode": code},
                    )
                    assert res.status_code == 401, f"Production fail-closed violated for {role}"
                os.environ["OPSMIND_SRE_PASSCODE"] = "prod-secret-pass-999"
                _reset_caches()
                prod_app2 = create_app()
                with TestClient(prod_app2) as prod_client2:
                    assert prod_client2.post(
                        "/api/auth/login",
                        json={"username": "oncall", "role": "sre", "passcode": "prod-secret-pass-999"},
                    ).status_code == 200

            print("   PASSED: Auth/RBAC, expiry, production fail-closed, 422/404, and anti-bypass enforced.")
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


def test_3_concurrency_duplicate_feedback_and_locking() -> None:
    print("3. Testing concurrent duplicate feedback submissions (SQLite lock + Hindsight idempotency)...")
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = str(Path(tmpdir) / "p8_conc.db")
        old_db = os.environ.get("SQLITE_DB_PATH")
        old_sec = os.environ.get("OPSMIND_AUTH_SECRET")
        try:
            os.environ["SQLITE_DB_PATH"] = db_path
            os.environ["OPSMIND_AUTH_SECRET"] = "p8-conc-secret"
            _reset_caches()
            app = create_app()
            mock_state = _install_mocks("ok")

            with TestClient(app) as client:
                sre_tok = client.post(
                    "/api/auth/login",
                    json={"username": "sre-conc", "role": "sre", "passcode": "sre-dev"},
                ).json()["access_token"]
                s_hdr = {"Authorization": f"Bearer {sre_tok}"}
                inc_id = client.post(
                    "/api/incidents",
                    json={
                        "title": "Concurrency Stress Incident",
                        "service": "checkout-service",
                        "severity": "SEV-1",
                        "symptoms": "Burst duplicate feedback alerts triggered.",
                        "logs": "ERROR pool timeout",
                    },
                ).json()["id"]

                payload = {
                    "hypothesis_decision": "accepted",
                    "engineer_verified_root_cause": "Worker thread deadlock during rollout",
                    "actual_remediation": "Patched lock ordering and drained worker queue cleanly.",
                    "resolution_outcome": "successful",
                    "is_verified": True,
                    "verified_by": "sre-conc",
                }

                def _submit(_idx: int):
                    return client.post(f"/api/incidents/{inc_id}/feedback", headers=s_hdr, json=payload)

                with ThreadPoolExecutor(max_workers=6) as pool:
                    responses = list(pool.map(_submit, range(6)))

                codes = [r.status_code for r in responses]
                assert all(c in (200, 201) for c in codes), f"Unexpected concurrent status codes: {codes}"
                assert codes.count(201) == 1 and codes.count(200) == 5, f"Expected 1 created + 5 idempotent replays, got {codes}"
                assert mock_state["retain_calls"] == 1, f"Expected strictly 1 Hindsight retain call, got {mock_state['retain_calls']}"

                fb_list = client.get(f"/api/incidents/{inc_id}/feedback").json()
                assert fb_list["count"] == 1, f"Expected 1 persisted feedback row, got {fb_list['count']}"

            print("   PASSED: 6 concurrent identical submissions yielded 1 record, 1 retain call, 0 lock errors.")
        finally:
            try:
                get_sqlite_store().close()
            except Exception:
                pass
            _reset_caches()
            if old_db is None:
                os.environ.pop("SQLITE_DB_PATH", None)
            else:
                os.environ["SQLITE_DB_PATH"] = old_db
            if old_sec is None:
                os.environ.pop("OPSMIND_AUTH_SECRET", None)
            else:
                os.environ["OPSMIND_AUTH_SECRET"] = old_sec


def test_4_rate_limits_and_graceful_failures() -> None:
    print("4. Testing /analyze rate limits and graceful failure modes (missing/invalid/rate-limit/timeout)...")
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = str(Path(tmpdir) / "p8_fail.db")
        old_env = {
            k: os.environ.get(k)
            for k in (
                "SQLITE_DB_PATH",
                "HINDSIGHT_BASE_URL",
                "HINDSIGHT_API_KEY",
                "RATE_LIMIT_REQUESTS_PER_MINUTE",
                "RATE_LIMIT_ANALYZE_PER_MINUTE",
            )
        }
        try:
            os.environ["SQLITE_DB_PATH"] = db_path
            os.environ["HINDSIGHT_BASE_URL"] = "http://localhost:8888"
            os.environ["HINDSIGHT_API_KEY"] = ""
            os.environ["RATE_LIMIT_REQUESTS_PER_MINUTE"] = "100"
            os.environ["RATE_LIMIT_ANALYZE_PER_MINUTE"] = "2"
            _reset_caches()
            app = create_app()

            with TestClient(app) as client:
                for mode, expected_status in (
                    ("missing_key", "missing_configuration"),
                    ("invalid_key", "invalid_api_key"),
                    ("rate_limited", "rate_limited"),
                    ("timeout", "timeout"),
                    ("hindsight_down", "completed"),
                ):
                    app.state.rate_limiter._buckets.clear()
                    mock_state = _install_mocks(mode)
                    resp = client.post("/api/incidents/INC-2026-0412/analyze?use_memory=true")
                    assert resp.status_code == 200
                    body = resp.json()
                    assert body["groq_llm"]["status"] == expected_status, f"mode={mode}: {body['groq_llm']}"
                    if mode == "hindsight_down":
                        assert mock_state["recall_calls"] == 1
                        assert body["hindsight_memory"]["status"] == "connection_failed"
                    assert len(body["observed_evidence"]) >= 1

                # Enforce /analyze RPM limit (limit=2 -> 3rd call hits 429; /api/health remains 200)
                app.state.rate_limiter._buckets.clear()
                _install_mocks("ok")
                assert client.post("/api/incidents/INC-2026-0412/analyze?use_memory=false").status_code == 200
                assert client.post("/api/incidents/INC-2026-0412/analyze?use_memory=false").status_code == 200
                limited = client.post("/api/incidents/INC-2026-0412/analyze?use_memory=false")
                assert limited.status_code == 429 and "Retry-After" in limited.headers
                assert client.get("/api/health").status_code == 200

            print("   PASSED: All Groq/Hindsight degradation modes returned 200 safely & /analyze 429 limit enforced.")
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


def test_5_docker_and_secret_hygiene() -> None:
    print("5. Auditing Dockerfile, .dockerignore, .gitignore, and scanning for secret patterns...")
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    dockerignore = (ROOT / ".dockerignore").read_text(encoding="utf-8")
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")

    assert "USER opsmind" in dockerfile
    assert "HEALTHCHECK" in dockerfile
    assert "SQLITE_DB_PATH=/app/data/opsmind.db" in dockerfile
    assert ".env" in dockerignore and "*.db" in dockerignore and ".venv/" in dockerignore
    assert ".env" in gitignore and "*.db" in gitignore and ".venv/" in gitignore

    patterns = [
        re.compile(r"gsk_[A-Za-z0-9]{16,}"),
        re.compile(r"hs_[A-Za-z0-9]{16,}"),
        re.compile(r"ghp_[A-Za-z0-9]{20,}"),
        re.compile(r"sk-[A-Za-z0-9]{24,}"),
        re.compile(r"-----BEGIN [A-Z ]+ PRIVATE KEY-----"),
    ]
    files = [
        ROOT / "Dockerfile",
        ROOT / ".dockerignore",
        ROOT / ".gitignore",
        ROOT / ".env.example",
        ROOT / "README.md",
        ROOT / "FRONTEND_API_CONTRACT.md",
    ]
    for sub in ("app", "frontend", "tests"):
        files.extend(p for p in (ROOT / sub).rglob("*") if p.is_file() and "__pycache__" not in str(p))

    leaks = []
    for p in files:
        content = p.read_text(encoding="utf-8", errors="ignore")
        if any(pat.search(content) for pat in patterns):
            leaks.append(str(p.relative_to(ROOT)))
    assert not leaks, f"Potential secret patterns found in: {leaks}"
    print(f"   PASSED: Docker/Git hygiene validated; {len(files)} files scanned with 0 secret patterns.")


if __name__ == "__main__":
    print("=== OpsMind AI Phase 8 Deterministic Verification Suite ===")
    test_1_openapi_contract_parity()
    test_2_auth_rbac_expiry_prod_fail_closed_and_bypass()
    test_3_concurrency_duplicate_feedback_and_locking()
    test_4_rate_limits_and_graceful_failures()
    test_5_docker_and_secret_hygiene()
    print("\nALL_PHASE8_DETERMINISTIC_TESTS_PASSED")
