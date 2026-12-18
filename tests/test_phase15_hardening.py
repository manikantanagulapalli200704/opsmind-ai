"""Phase 15 Verification Suite: SQLite Cold-Start Concurrency & Server-Side Identity Integrity.

Usage:
    python tests/test_phase15_hardening.py
"""

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import sys
import tempfile
from threading import Barrier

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
from app.db.sqlite_store import SQLiteStore
from app.main import create_app
from app.models.incident import MemoryRetainResult


def _reset_caches() -> None:
    get_settings.cache_clear()
    get_sqlite_store.cache_clear()
    get_groq_service.cache_clear()
    get_hindsight_service.cache_clear()
    get_incident_service.cache_clear()
    get_runbook_service.cache_clear()


def test_sqlite_cold_start_concurrency() -> None:
    print("1. Testing SQLite cold-start singleton concurrency & dashboard parallel load...")
    env_keys = ("SQLITE_DB_PATH", "APP_ENV", "OPSMIND_AUTH_SECRET")
    old_env = {k: os.environ.get(k) for k in env_keys}

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = str(Path(tmpdir) / "phase15_cold_start.db")
        direct_db_path = str(Path(tmpdir) / "phase15_direct_init.db")
        try:
            os.environ["SQLITE_DB_PATH"] = db_path
            os.environ["APP_ENV"] = "development"
            os.environ["OPSMIND_AUTH_SECRET"] = "phase15-test-secret-key-32chars"
            _reset_caches()

            # 1a. Concurrent first-access singleton initialization across 12 threads
            barrier = Barrier(12)

            def _hit_provider(idx: int):
                barrier.wait(timeout=10)
                if idx % 3 == 0:
                    return get_sqlite_store()
                if idx % 3 == 1:
                    return get_incident_service()._store
                return get_runbook_service()._store

            with ThreadPoolExecutor(max_workers=12) as pool:
                stores = list(pool.map(_hit_provider, range(12)))

            assert len({id(s) for s in stores}) == 1, "Expected single shared SQLiteStore singleton"
            assert len(stores[0].list_incidents()) == 6
            stores[0].close()

            # 1b. Concurrent direct SQLiteStore(db_path) construction against fresh DB
            direct_barrier = Barrier(6)

            def _direct_init(_idx: int):
                direct_barrier.wait(timeout=10)
                s = SQLiteStore(direct_db_path)
                count = len(s.list_incidents())
                s.close()
                return count

            with ThreadPoolExecutor(max_workers=6) as pool:
                counts = list(pool.map(_direct_init, range(6)))
            assert all(c == 6 for c in counts), f"Unexpected seed counts: {counts}"

            # 1c. Concurrent first dashboard HTTP load on fresh SQLite DB (zero 500s)
            fresh_http_db = str(Path(tmpdir) / "phase15_http_fresh.db")
            os.environ["SQLITE_DB_PATH"] = fresh_http_db
            _reset_caches()
            app = create_app()

            with TestClient(app) as client:
                http_barrier = Barrier(8)
                endpoints = [
                    "/api/health",
                    "/api/incidents",
                    "/api/analytics",
                    "/api/runbooks",
                    "/api/incidents",
                    "/api/analytics",
                    "/api/runbooks",
                    "/api/health",
                ]

                def _fetch(ep: str):
                    http_barrier.wait(timeout=10)
                    return client.get(ep)

                with ThreadPoolExecutor(max_workers=8) as pool:
                    responses = list(pool.map(_fetch, endpoints))

                statuses = [r.status_code for r in responses]
                assert all(code == 200 for code in statuses), (
                    f"Expected all 200s on cold-start dashboard load, got {statuses}"
                )

            print("   PASSED: Concurrent singleton init, direct WAL init, and cold-start dashboard load returned 200s.")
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


def test_server_side_identity_integrity() -> None:
    print("2. Testing server-side identity binding for reporter and verified_by...")
    env_keys = (
        "SQLITE_DB_PATH",
        "APP_ENV",
        "OPSMIND_AUTH_SECRET",
        "OPSMIND_VIEWER_PASSCODE",
        "OPSMIND_SRE_PASSCODE",
        "OPSMIND_ADMIN_PASSCODE",
        "OPSMIND_REQUIRE_AUTH",
    )
    old_env = {k: os.environ.get(k) for k in env_keys}

    with tempfile.TemporaryDirectory() as tmpdir:
        dev_db = str(Path(tmpdir) / "phase15_id_dev.db")
        prod_db = str(Path(tmpdir) / "phase15_id_prod.db")
        try:
            # 2a. Development mode: guest reporting preserved; authenticated caller cannot spoof
            os.environ["SQLITE_DB_PATH"] = dev_db
            os.environ["APP_ENV"] = "development"
            os.environ["OPSMIND_AUTH_SECRET"] = "phase15-identity-secret-32chars"
            os.environ.pop("OPSMIND_REQUIRE_AUTH", None)
            _reset_caches()
            app_dev = create_app()
            get_hindsight_service().retain_verified_resolution = lambda p: MemoryRetainResult(
                success=True,
                bank_id=p.bank_id or "opsmind-incidents",
                items_count=1,
                operation_id="op-p15",
                document_id=p.document_id or "doc-p15",
            )

            with TestClient(app_dev) as client:
                # Guest incident submission preserves guest reporter string
                guest_inc = client.post(
                    "/api/incidents",
                    json={
                        "title": "Guest Alert Submission Test",
                        "service": "edge-gateway",
                        "severity": "SEV-2",
                        "symptoms": "Elevated 502 rate on edge gateway nodes.",
                        "reporter": "pagerduty-guest",
                    },
                )
                assert guest_inc.status_code == 201
                assert guest_inc.json()["reporter"] == "pagerduty-guest"

                # Invalid Bearer token in dev mode is rejected (401) rather than treated as guest
                bad_tok_resp = client.post(
                    "/api/incidents",
                    headers={"Authorization": "Bearer invalid.token.sig"},
                    json={
                        "title": "Invalid Token Probe",
                        "service": "edge-gateway",
                        "symptoms": "Probe with forged bearer token.",
                        "reporter": "spoofed-user",
                    },
                )
                assert bad_tok_resp.status_code == 401

                # Authenticated SRE cannot spoof reporter or verified_by
                sre_tok = client.post(
                    "/api/auth/login",
                    json={"username": "alice-sre", "role": "sre", "passcode": "sre-dev"},
                ).json()["access_token"]
                sre_hdr = {"Authorization": f"Bearer {sre_tok}"}

                authed_inc = client.post(
                    "/api/incidents",
                    headers=sre_hdr,
                    json={
                        "title": "Authenticated Spoof Attempt",
                        "service": "billing-api",
                        "severity": "SEV-1",
                        "symptoms": "Timeout errors during database failover test.",
                        "reporter": "impersonated-admin",
                    },
                )
                assert authed_inc.status_code == 201
                inc_id = authed_inc.json()["id"]
                assert authed_inc.json()["reporter"] == "alice-sre", (
                    f"Expected reporter='alice-sre', got {authed_inc.json()['reporter']!r}"
                )

                fb_payload = {
                    "hypothesis_decision": "corrected",
                    "engineer_verified_root_cause": "Connection pool max_connections saturated during failover.",
                    "actual_remediation": "Raised pool size and enabled connection health probe.",
                    "resolution_outcome": "successful",
                    "is_verified": True,
                    "verified_by": "spoofed-principal-admin",
                }
                fb_resp = client.post(
                    f"/api/incidents/{inc_id}/feedback",
                    headers=sre_hdr,
                    json=fb_payload,
                )
                assert fb_resp.status_code == 201
                fb_data = fb_resp.json()
                assert fb_data["learning_applied"] is True
                assert fb_data["feedback"]["verified_by"] == "alice-sre"
                assert fb_data["incident"]["verified_by"] == "alice-sre"

                # Idempotent replay still returns 200 and preserves server-bound identity
                fb_replay = client.post(
                    f"/api/incidents/{inc_id}/feedback",
                    headers=sre_hdr,
                    json=fb_payload,
                )
                assert fb_replay.status_code == 200
                assert fb_replay.json()["feedback"]["hindsight_retention"]["deduplicated"] is True
                assert fb_replay.json()["feedback"]["verified_by"] == "alice-sre"

                # Persisted GET endpoints reflect authenticated identity
                fetched_inc = client.get(f"/api/incidents/{inc_id}").json()
                fetched_fb = client.get(f"/api/incidents/{inc_id}/feedback").json()["items"][0]
                assert fetched_inc["reporter"] == "alice-sre"
                assert fetched_inc["verified_by"] == "alice-sre"
                assert fetched_fb["verified_by"] == "alice-sre"

            # 2b. Production mode: strict auth + server-side reporter & verified_by binding
            get_sqlite_store().close()
            os.environ["SQLITE_DB_PATH"] = prod_db
            os.environ["APP_ENV"] = "production"
            os.environ["OPSMIND_VIEWER_PASSCODE"] = "viewer-prod-p15"
            os.environ["OPSMIND_SRE_PASSCODE"] = "sre-prod-p15"
            os.environ["OPSMIND_ADMIN_PASSCODE"] = "admin-prod-p15"
            _reset_caches()
            app_prod = create_app()

            with TestClient(app_prod) as prod_client:
                # Unauthenticated and viewer blocked on POST /incidents
                assert (
                    prod_client.post(
                        "/api/incidents",
                        json={"title": "Guest Blocked Prod", "service": "api", "symptoms": "Should return 401"},
                    ).status_code
                    == 401
                )
                v_tok = prod_client.post(
                    "/api/auth/login",
                    json={"username": "audit-viewer", "role": "viewer", "passcode": "viewer-prod-p15"},
                ).json()["access_token"]
                assert (
                    prod_client.post(
                        "/api/incidents",
                        headers={"Authorization": f"Bearer {v_tok}"},
                        json={"title": "Viewer Blocked Prod", "service": "api", "symptoms": "Should return 403"},
                    ).status_code
                    == 403
                )

                admin_tok = prod_client.post(
                    "/api/auth/login",
                    json={"username": "prod-admin", "role": "admin", "passcode": "admin-prod-p15"},
                ).json()["access_token"]
                prod_inc = prod_client.post(
                    "/api/incidents",
                    headers={"Authorization": f"Bearer {admin_tok}"},
                    json={
                        "title": "Production Authenticated Create",
                        "service": "checkout-api",
                        "severity": "SEV-1",
                        "symptoms": "Latency spike in checkout service.",
                        "reporter": "forged-sre-handle",
                    },
                )
                assert prod_inc.status_code == 201
                assert prod_inc.json()["reporter"] == "prod-admin"

            print("   PASSED: Server-side identity integrity enforced for reporter and verified_by; guest mode preserved.")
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


if __name__ == "__main__":
    print("=== OpsMind AI Phase 15 Hardening Verification Suite ===")
    test_sqlite_cold_start_concurrency()
    test_server_side_identity_integrity()
    print("\nALL_PHASE15_HARDENING_TESTS_PASSED")
