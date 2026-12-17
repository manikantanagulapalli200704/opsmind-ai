"""Integration test suite for genuine Hindsight persistent memory (Phase 2).

Uses an isolated test memory bank so the primary 'opsmind-incidents' bank is never
polluted with synthetic test records.

Run with:
    python tests/test_hindsight_integration.py
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

from fastapi.testclient import TestClient

# Ensure project root is importable when executed directly.
ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.api.dependencies import get_groq_service, get_hindsight_service, get_incident_service
from app.core.config import get_settings
from app.main import create_app
from app.models.incident import (
    MemoryRecallRequest,
    MemoryReflectRequest,
    MemoryRetainRequest,
    Severity,
)
from app.services.hindsight_service import HindsightService


def main() -> int:
    settings = get_settings()
    service = HindsightService(settings)

    print("1. Checking Hindsight configuration and live connectivity...")
    conn = service.verify_connection()
    print(f"   connectivity_state = {conn.connectivity_state}")
    if conn.connectivity_state == "missing_configuration":
        print(f"   BLOCKED: {conn.error_detail}")
        print("   Configure HINDSIGHT_BASE_URL and HINDSIGHT_API_KEY in .env before running live tests.")
        return 2
    if conn.connectivity_state != "connected":
        print(f"   FAILED: {conn.error_detail}")
        return 1
    print(f"   Connected to Hindsight API version: {conn.api_version}")

    test_bank_id = os.getenv("HINDSIGHT_TEST_BANK_ID") or f"opsmind-incidents-test-{uuid.uuid4().hex[:8]}"
    print(f"2. Using isolated test memory bank: {test_bank_id}")

    incident_id = f"INC-TEST-{uuid.uuid4().hex[:6].upper()}"
    retain_payload = MemoryRetainRequest(
        incident_id=incident_id,
        service="checkout-pricing-worker",
        severity=Severity.SEV1,
        symptoms="Kubernetes pods restarted repeatedly with exit code 137 after release v2.18.4.",
        verified_root_cause=(
            "Unbounded in-memory promotional discount map caused JVM heap exhaustion under peak cart traffic."
        ),
        verified_resolution=(
            "Replaced unbounded HashMap with a bounded Caffeine LRU cache (max 50,000 entries, 10m TTL) "
            "and rolled out v2.18.5."
        ),
        tags=["kubernetes", "oomkill", "caffeine-cache", "integration-test"],
        bank_id=test_bank_id,
    )

    try:
        print("3. Retaining synthetic verified incident resolution...")
        retain_res = service.retain_verified_resolution(retain_payload)
        assert retain_res.success, f"Retain failed: {retain_res}"
        print(f"   Retained items_count={retain_res.items_count}, document_id={retain_res.document_id}")

        print("4. Recalling incident using a differently worded query...")
        differently_worded_query = (
            "Why did Java containers in checkout crash from running out of RAM and how was it fixed?"
        )
        recall_res = service.recall_memories(
            MemoryRecallRequest(query=differently_worded_query, bank_id=test_bank_id, max_tokens=2048)
        )
        assert recall_res.count > 0, "Expected at least 1 recalled memory for differently worded query."
        print(f"   Recalled {recall_res.count} result(s). Top match preview:")
        print(f"   -> {recall_res.results[0].text[:240]}")

        print("5. Reflecting over retained incident knowledge...")
        reflect_res = service.reflect_memories(
            MemoryReflectRequest(
                query=(
                    "Based on retained incidents, what caused container memory crashes in "
                    "checkout-pricing-worker and what fix prevented recurrence?"
                ),
                budget="low",
                include_facts=True,
                bank_id=test_bank_id,
            )
        )
        assert reflect_res.text.strip(), "Expected non-empty reflection text."
        print(f"   Reflect output (based_on_count={reflect_res.based_on_count}):")
        print(f"   -> {reflect_res.text[:350]}")

        print("6. Verifying persistence from a separate Python subprocess...")
        sub_code = (
            "import json; "
            "from app.core.config import get_settings; "
            "from app.models.incident import MemoryRecallRequest; "
            "from app.services.hindsight_service import HindsightService; "
            f"svc = HindsightService(get_settings()); "
            f"res = svc.recall_memories(MemoryRecallRequest(query={json.dumps(differently_worded_query)}, bank_id={json.dumps(test_bank_id)})); "
            "assert res.count > 0, 'Subprocess recall returned 0 items'; "
            "print(json.dumps({'count': res.count, 'top_id': res.results[0].id}))"
        )
        sub_proc = subprocess.run(
            [sys.executable, "-c", sub_code],
            cwd=str(ROOT_DIR),
            capture_output=True,
            text=True,
            check=False,
        )
        assert sub_proc.returncode == 0, f"Subprocess failed: {sub_proc.stderr or sub_proc.stdout}"
        print(f"   Subprocess recall verified: {sub_proc.stdout.strip()}")

        print("7. Verifying persistence after restarting FastAPI application...")
        get_settings.cache_clear()
        get_groq_service.cache_clear()
        get_hindsight_service.cache_clear()
        get_incident_service.cache_clear()

        restarted_app = create_app()
        with TestClient(restarted_app) as client:
            status_resp = client.get("/api/memory/status")
            assert status_resp.status_code == 200
            status_json = status_resp.json()
            assert status_json["connectivity_state"] == "connected", f"Unexpected status: {status_json}"

            recall_api_resp = client.post(
                "/api/memory/recall",
                json={"query": differently_worded_query, "bank_id": test_bank_id},
            )
            assert recall_api_resp.status_code == 200, f"API recall failed: {recall_api_resp.text}"
            api_data = recall_api_resp.json()
            assert api_data["count"] > 0, "Restarted FastAPI recall returned 0 items."
            print(f"   Restarted FastAPI recall verified: count={api_data['count']}")

        print("ALL_HINDSIGHT_INTEGRATION_TESTS_PASSED")
        return 0
    finally:
        # Clean up isolated test bank best-effort so test artifacts don't accumulate.
        client_cleanup = None
        try:
            client_cleanup = service.build_client(timeout=10.0)
            client_cleanup.delete_bank(test_bank_id)
            print(f"8. Cleaned up isolated test bank: {test_bank_id}")
        except Exception as cleanup_exc:
            print(f"8. Note: test bank cleanup skipped ({type(cleanup_exc).__name__}).")
        finally:
            if client_cleanup is not None:
                try:
                    client_cleanup.close()
                except Exception:
                    pass


if __name__ == "__main__":
    raise SystemExit(main())
