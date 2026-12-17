"""Phase 5 test suite: Engineer feedback, SQLite persistence, lifecycle, and end-to-end learning.

Uses an isolated temporary SQLite database and isolated Hindsight test memory bank so
neither the local runtime database nor the primary 'opsmind-incidents' bank is modified.

Run with:
    python tests/test_phase5_learning.py
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace
import uuid

from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.api.dependencies import (
    get_groq_service,
    get_hindsight_service,
    get_incident_service,
    get_sqlite_store,
)
from app.core.config import get_settings
from app.main import create_app
from app.models.incident import MemoryRecallItem, MemoryRecallResult
from app.services.groq_service import GroqService
from app.services.hindsight_service import HindsightService, HindsightServiceError


def _reset_app_caches() -> None:
    get_settings.cache_clear()
    get_sqlite_store.cache_clear()
    get_groq_service.cache_clear()
    get_hindsight_service.cache_clear()
    get_incident_service.cache_clear()


def _mock_groq_json_payload(hypothesis: str) -> str:
    return json.dumps(
        {
            "incident_summary": "Upstream 502 errors observed on service.",
            "potential_impact": "Elevated 502 error rate for API callers.",
            "root_cause_hypotheses": [
                {
                    "hypothesis": hypothesis,
                    "confidence_pct": 65,
                    "uncertainty_notes": "Initial automated hypothesis; needs engineer verification.",
                    "supporting_evidence": ["ERROR upstream 502"],
                }
            ],
            "supporting_evidence": ["ERROR upstream 502"],
            "recommended_diagnostic_steps": ["Check upstream pod endpoints and logs."],
            "recommended_remediation": ["Verify upstream health before shifting traffic."],
            "remediation_risks": ["Traffic shift could overload healthy replicas."],
            "rollback_considerations": ["Revert routing rule if 5xx climbs."],
            "missing_evidence": ["Missing endpoint slice history."],
            "historical_memory_references": [],
        }
    )


def run_deterministic_phase5_tests() -> None:
    print("1. Running deterministic Phase 5 feedback, lifecycle, idempotency, and SQLite restart tests...")
    with tempfile.TemporaryDirectory() as tmp_dir:
        db_file = str(Path(tmp_dir) / "test_opsmind.db")
        prev_db = os.environ.get("SQLITE_DB_PATH")
        os.environ["SQLITE_DB_PATH"] = db_file

        try:
            _reset_app_caches()
            app = create_app()

            # Configure deterministic mock Groq & controllable Hindsight on the singletons
            retain_calls = {"count": 0, "should_fail": False}

            class MockGroqClient:
                class chat:
                    class completions:
                        @staticmethod
                        def create(**kwargs):
                            return SimpleNamespace(
                                choices=[
                                    SimpleNamespace(
                                        message=SimpleNamespace(
                                            content=_mock_groq_json_payload(
                                                "Initial AI hypothesis: Transient upstream pod restart."
                                            )
                                        )
                                    )
                                ],
                                usage=SimpleNamespace(prompt_tokens=100, completion_tokens=80, total_tokens=180),
                            )

            settings = get_settings()
            mock_groq = GroqService(
                settings=settings.__class__(**{**settings.__dict__, "groq_api_key": "gsk_mock"}),
                client_factory=lambda _k, _t: MockGroqClient(),
            )
            hindsight_svc = get_hindsight_service()

            def fake_retain(payload):
                retain_calls["count"] += 1
                if retain_calls["should_fail"]:
                    raise HindsightServiceError(
                        code="operation_failed",
                        message="Simulated Hindsight outage",
                        status_code=502,
                    )
                return SimpleNamespace(
                    success=True,
                    bank_id=payload.bank_id or "test-bank",
                    items_count=1,
                    operation_id=None,
                    document_id=payload.document_id or f"incident-{payload.incident_id}",
                )

            hindsight_svc.retain_verified_resolution = fake_retain  # type: ignore[method-assign]
            app.dependency_overrides[get_groq_service] = lambda: mock_groq
            # Replace incident service's groq reference directly as well
            get_incident_service()._groq = mock_groq

            with TestClient(app) as client:
                auth_resp = client.post(
                    "/api/auth/login",
                    json={"username": "sre-test", "role": "sre", "passcode": "sre-dev"},
                )
                assert auth_resp.status_code == 200
                sre_headers = {"Authorization": f"Bearer {auth_resp.json()['access_token']}"}

                # Seeded synthetic incidents exist
                list_resp = client.get("/api/incidents")
                assert list_resp.status_code == 200
                assert len(list_resp.json()["items"]) == 6

                # Create new incident -> lifecycle_stage == submitted
                create_resp = client.post(
                    "/api/incidents",
                    json={
                        "title": "Deterministic Phase 5 Test Incident",
                        "service": "orders-api",
                        "severity": "SEV-2",
                        "symptoms": "Intermittent 502 errors after rollout.",
                        "logs": "ERROR upstream 502 connection reset",
                        "tags": ["networking", "502"],
                    },
                )
                assert create_resp.status_code == 201
                inc = create_resp.json()
                inc_id = inc["id"]
                assert inc["lifecycle_stage"] == "submitted"

                # Invalid direct lifecycle jump to verified without verified feedback -> 400
                bad_jump = client.patch(
                    f"/api/incidents/{inc_id}/lifecycle",
                    headers=sre_headers,
                    json={"lifecycle_stage": "verified"},
                )
                assert bad_jump.status_code == 400

                # Analyze -> lifecycle_stage == analyzed & investigation saved
                ana_resp = client.post(f"/api/incidents/{inc_id}/analyze?use_memory=false")
                assert ana_resp.status_code == 200
                assert client.get(f"/api/incidents/{inc_id}").json()["lifecycle_stage"] == "analyzed"
                inv_resp = client.get(f"/api/incidents/{inc_id}/investigations")
                assert inv_resp.status_code == 200 and inv_resp.json()["count"] == 1

                # a) Rejected AI hypothesis (not verified) -> under_investigation, NOT retained
                rej_resp = client.post(
                    f"/api/incidents/{inc_id}/feedback",
                    headers=sre_headers,
                    json={
                        "hypothesis_decision": "rejected",
                        "engineer_verified_root_cause": "Pod restart was a symptom, not root cause; still checking.",
                        "actual_remediation": "Enabled debug logging; no permanent fix yet.",
                        "resolution_outcome": "inconclusive",
                        "is_verified": False,
                        "bank_id": "test-isolated-bank",
                    },
                )
                assert rej_resp.status_code == 201
                rej_data = rej_resp.json()
                assert rej_data["learning_applied"] is False
                assert rej_data["feedback"]["hindsight_retention"]["status"] == "not_eligible"
                assert rej_data["incident"]["lifecycle_stage"] == "under_investigation"
                assert retain_calls["count"] == 0

                # b) Unverified successful feedback -> resolved (NOT verified), NOT retained
                unver_resp = client.post(
                    f"/api/incidents/{inc_id}/feedback",
                    headers=sre_headers,
                    json={
                        "hypothesis_decision": "corrected",
                        "engineer_verified_root_cause": "Suspected TLS timeout on sidecar proxy.",
                        "actual_remediation": "Restarted sidecar pods.",
                        "resolution_outcome": "successful",
                        "is_verified": False,
                        "bank_id": "test-isolated-bank",
                    },
                )
                assert unver_resp.status_code == 201
                assert unver_resp.json()["learning_applied"] is False
                assert unver_resp.json()["incident"]["lifecycle_stage"] == "resolved"
                assert retain_calls["count"] == 0

                # c) Failed remediation even with is_verified=True -> under_investigation, NOT retained
                fail_rem_resp = client.post(
                    f"/api/incidents/{inc_id}/feedback",
                    headers=sre_headers,
                    json={
                        "hypothesis_decision": "corrected",
                        "engineer_verified_root_cause": "Tested increasing connection pool timeout.",
                        "actual_remediation": "Bumped pool timeout to 60s; 502s continued.",
                        "resolution_outcome": "failed",
                        "is_verified": True,
                        "bank_id": "test-isolated-bank",
                    },
                )
                assert fail_rem_resp.status_code == 201
                assert fail_rem_resp.json()["learning_applied"] is False
                assert fail_rem_resp.json()["incident"]["lifecycle_stage"] == "under_investigation"
                assert retain_calls["count"] == 0

                # d) Hindsight retention failure -> feedback saved, learning_applied=False, retryable=True
                retain_calls["should_fail"] = True
                verified_payload = {
                    "hypothesis_decision": "corrected",
                    "engineer_verified_root_cause": "Stale DNS cache inside JVM caused 502s to terminated pod IP.",
                    "actual_remediation": "Set networkaddress.cache.ttl=15 and restarted orders-api.",
                    "resolution_outcome": "successful",
                    "is_verified": True,
                    "supporting_evidence": ["tcpdump showed SYN to terminated pod IP 10.42.1.19"],
                    "engineer_notes": "Confirmed via packet capture.",
                    "verified_by": "sre-lead",
                    "bank_id": "test-isolated-bank",
                }
                fail_ret_resp = client.post(
                    f"/api/incidents/{inc_id}/feedback",
                    headers=sre_headers,
                    json=verified_payload,
                )
                assert fail_ret_resp.status_code == 201
                fail_ret_data = fail_ret_resp.json()
                assert fail_ret_data["feedback_saved"] is True
                assert fail_ret_data["learning_applied"] is False
                assert fail_ret_data["feedback"]["hindsight_retention"]["status"] == "failed_retryable"
                assert fail_ret_data["feedback"]["hindsight_retention"]["retryable"] is True
                fb_id = fail_ret_data["feedback"]["feedback_id"]
                assert retain_calls["count"] == 1

                # e) Safe retry after Hindsight recovers -> retained=True, learning_applied=True
                retain_calls["should_fail"] = False
                retry_resp = client.post(
                    f"/api/incidents/{inc_id}/feedback/{fb_id}/retry-retention",
                    headers=sre_headers,
                )
                assert retry_resp.status_code == 200
                retry_data = retry_resp.json()
                assert retry_data["learning_applied"] is True
                assert retry_data["feedback"]["hindsight_retention"]["status"] == "retained"
                assert retain_calls["count"] == 2

                # f) Duplicate identical verified feedback -> idempotent, NO additional retain call!
                dup_resp = client.post(
                    f"/api/incidents/{inc_id}/feedback",
                    headers=sre_headers,
                    json=verified_payload,
                )
                assert dup_resp.status_code == 200
                dup_data = dup_resp.json()
                assert dup_data["learning_applied"] is True
                assert dup_data["feedback"]["hindsight_retention"]["deduplicated"] is True
                assert (
                    dup_data["feedback"]["hindsight_retention"]["status"]
                    == "already_retained_idempotent"
                )
                assert retain_calls["count"] == 2  # Must NOT increment!

                # g) Original AI analysis preserved separately from engineer correction
                inv_after = client.get(f"/api/incidents/{inc_id}/investigations").json()
                assert (
                    inv_after["items"][0]["analysis"]["structured_analysis"]["root_cause_hypotheses"][0][
                        "hypothesis"
                    ]
                    == "Initial AI hypothesis: Transient upstream pod restart."
                )
                assert dup_data["feedback"]["original_ai_hypothesis"] == (
                    "Initial AI hypothesis: Transient upstream pod restart."
                )

                # h) Fabricated memory references still rejected
                _, v_cnt, r_cnt = GroqService._validate_memory_references(
                    [{"memory_id": "fake-999", "summary": "fake", "source_type": "hindsight_memory"}],
                    recalled_memories=MemoryRecallResult(
                        bank_id="b", query="q", count=0, results=[]
                    ),
                    memory_enabled=True,
                )
                assert v_cnt == 0 and r_cnt == 1

            # i) Restart persistence check: close store, clear caches, start fresh app pointing to same SQLite DB
            get_sqlite_store().close()
            _reset_app_caches()
            restarted_app = create_app()
            with TestClient(restarted_app) as restarted_client:
                persisted_inc = restarted_client.get(f"/api/incidents/{inc_id}")
                assert persisted_inc.status_code == 200
                p_inc = persisted_inc.json()
                assert p_inc["lifecycle_stage"] == "verified"
                assert "Stale DNS cache" in p_inc["root_cause_summary"]
                persisted_fb = restarted_client.get(f"/api/incidents/{inc_id}/feedback").json()
                assert persisted_fb["count"] == 4
                persisted_inv = restarted_client.get(f"/api/incidents/{inc_id}/investigations").json()
                assert persisted_inv["count"] == 1
            get_sqlite_store().close()
        finally:
            try:
                get_sqlite_store().close()
            except Exception:
                pass
            _reset_app_caches()
            if prev_db is None:
                os.environ.pop("SQLITE_DB_PATH", None)
            else:
                os.environ["SQLITE_DB_PATH"] = prev_db

    print("   Deterministic Phase 5 tests PASSED.")


def run_live_end_to_end_learning_demo() -> int:
    settings = get_settings()
    if not settings.groq_configured or not settings.hindsight_configured:
        print("BLOCKED: GROQ_API_KEY and Hindsight config required for live Phase 5 learning demo.")
        return 2

    test_bank_id = f"opsmind-p5-learn-{uuid.uuid4().hex[:8]}"
    print(f"2. Running genuine end-to-end learning demo (isolated bank '{test_bank_id}')...")

    with tempfile.TemporaryDirectory() as tmp_dir:
        db_file = str(Path(tmp_dir) / "phase5_demo.db")
        prev_db = os.environ.get("SQLITE_DB_PATH")
        os.environ["SQLITE_DB_PATH"] = db_file
        hindsight_cleanup_svc = HindsightService(settings)

        try:
            _reset_app_caches()
            app = create_app()

            with TestClient(app) as client:
                auth_resp = client.post(
                    "/api/auth/login",
                    json={"username": "sre-demo", "role": "sre", "passcode": "sre-dev"},
                )
                assert auth_resp.status_code == 200
                sre_headers = {"Authorization": f"Bearer {auth_resp.json()['access_token']}"}

                # Step A: Submit Incident A
                inc_a_resp = client.post(
                    "/api/incidents",
                    json={
                        "title": "Payments gRPC Gateway HTTP 502 Errors After Headless Pod Scale-Up",
                        "service": "payments-grpc-gateway",
                        "environment": "production",
                        "severity": "SEV-1",
                        "symptoms": (
                            "Gateway pods intermittently return HTTP 502 when calling downstream worker pods "
                            "immediately after rolling deployment."
                        ),
                        "logs": (
                            "2026-12-17T10:01:02Z ERROR [payments-grpc-gw] upstream connect error: dial tcp 10.42.18.44:9090: connection refused\n"
                            "2026-12-17T10:01:04Z WARN  [envoy-edge] upstream_reset_before_response_headers"
                        ),
                        "reporter": "sre-demo",
                        "blast_radius": "22% of US-East payment confirmations failing with 502",
                        "tags": ["grpc", "kubernetes", "502", "jvm"],
                    },
                )
                assert inc_a_resp.status_code == 201, inc_a_resp.text
                inc_a_id = inc_a_resp.json()["id"]
                print(f"   Step A: Submitted Incident A ({inc_a_id})")

                # Step B: Analyze Incident A without historical memory (cold-start)
                cold_a = client.post(f"/api/incidents/{inc_a_id}/analyze?use_memory=false")
                assert cold_a.status_code == 200, cold_a.text
                cold_a_data = cold_a.json()
                assert cold_a_data["groq_llm"]["status"] == "completed", cold_a_data["groq_llm"]
                cold_a_hyp = cold_a_data["structured_analysis"]["root_cause_hypotheses"][0]["hypothesis"]
                print(f"   Step B: Incident A cold-start top hypothesis -> {cold_a_hyp}")

                # Step C: Submit engineer-verified root cause & successful remediation -> retain in Hindsight
                fb_resp = client.post(
                    f"/api/incidents/{inc_a_id}/feedback",
                    headers=sre_headers,
                    json={
                        "hypothesis_decision": "corrected",
                        "engineer_verified_root_cause": (
                            "JVM InetAddress cached the terminated headless pod IP 10.42.18.44 indefinitely "
                            "(default networkaddress.cache.ttl=-1) after Kubernetes pod replacement."
                        ),
                        "actual_remediation": (
                            "Configured JVM -Dsun.net.inetaddr.ttl=15 and switched gRPC client target "
                            "to dns:///headless-worker:9090 with round_robin load balancing."
                        ),
                        "resolution_outcome": "successful",
                        "is_verified": True,
                        "supporting_evidence": [
                            "Pod 10.42.18.44 was terminated 18 minutes prior during rollout",
                            "jcmd VM.system_properties showed networkaddress.cache.ttl=-1",
                        ],
                        "engineer_notes": "Verified in production; 502 rate dropped to 0% immediately.",
                        "verified_by": "principal-sre",
                        "bank_id": test_bank_id,
                    },
                )
                assert fb_resp.status_code == 201, fb_resp.text
                fb_data = fb_resp.json()
                assert fb_data["learning_applied"] is True, fb_data
                assert fb_data["feedback"]["hindsight_retention"]["status"] == "retained"
                assert fb_data["incident"]["lifecycle_stage"] == "verified"
                print(
                    f"   Step C: Retained verified feedback ({fb_data['feedback']['feedback_id']}) "
                    f"to bank '{test_bank_id}' (doc={fb_data['feedback']['hindsight_retention']['document_id']})"
                )

            # Step D: Restart application cleanly (same SQLite DB path)
            get_sqlite_store().close()
            _reset_app_caches()
            restarted_app = create_app()
            print("   Step D: Restarted FastAPI app with same SQLite database...")

            with TestClient(restarted_app) as client2:
                # Confirm Incident A & original AI analysis survived restart
                a_after_restart = client2.get(f"/api/incidents/{inc_a_id}").json()
                assert a_after_restart["lifecycle_stage"] == "verified"
                a_inv_after = client2.get(f"/api/incidents/{inc_a_id}/investigations").json()
                assert a_inv_after["count"] == 1

                # Step E: Submit differently worded similar Incident B
                inc_b_resp = client2.post(
                    "/api/incidents",
                    json={
                        "title": "Order Client Receiving 502 Connection Refused After Worker Autoscaling",
                        "service": "order-grpc-client",
                        "environment": "production",
                        "severity": "SEV-1",
                        "symptoms": (
                            "Following Kubernetes pod replacement on backend workers, Java order-grpc-client "
                            "keeps dialing an old pod IP and returning HTTP 502 Bad Gateway."
                        ),
                        "logs": (
                            "2026-12-17T11:15:10Z ERROR [order-grpc-client] dial tcp 10.42.22.19:9090: connection refused\n"
                            "2026-12-17T11:15:12Z WARN  [ingress] status=502 upstream_reset"
                        ),
                        "reporter": "sre-demo",
                        "blast_radius": "18% of order placements failing with 502",
                        "tags": ["grpc", "kubernetes", "502", "java"],
                    },
                )
                assert inc_b_resp.status_code == 201
                inc_b_id = inc_b_resp.json()["id"]
                print(f"   Step E: Submitted differently worded Incident B ({inc_b_id})")

                # Compare Incident B cold-start vs memory-enabled (paced for Groq free-tier 8k TPM)
                time.sleep(25.0)
                cold_b_resp = client2.post(f"/api/incidents/{inc_b_id}/analyze?use_memory=false")
                assert cold_b_resp.status_code == 200, cold_b_resp.text
                cold_b_data = cold_b_resp.json()
                assert cold_b_data["groq_llm"]["status"] == "completed", cold_b_data["groq_llm"]

                time.sleep(25.0)
                learned_b_resp = client2.post(
                    f"/api/incidents/{inc_b_id}/analyze?use_memory=true&bank_id={test_bank_id}"
                )
                assert learned_b_resp.status_code == 200, learned_b_resp.text
                learned_b_data = learned_b_resp.json()
                assert learned_b_data["groq_llm"]["status"] == "completed", learned_b_data["groq_llm"]

                cold_sa = cold_b_data["structured_analysis"]
                learned_sa = learned_b_data["structured_analysis"]
                assert learned_sa["telemetry_metrics"]["retrieved_memory_count"] >= 1
                assert learned_sa["telemetry_metrics"]["validated_memory_count"] >= 1
                assert any(
                    ref["source_type"] == "hindsight_memory" and ref["validated_against_recall"]
                    for ref in learned_sa["historical_memory_references"]
                )

                learned_text = (
                    learned_sa["root_cause_hypotheses"][0]["hypothesis"]
                    + " "
                    + " ".join(learned_sa["recommended_remediation"])
                ).lower()
                assert any(
                    kw in learned_text
                    for kw in ("inetaddr", "networkaddress.cache.ttl", "dns", "ttl")
                ), f"Expected learned DNS/JVM TTL knowledge in recommendations: {learned_text}"

                print(
                    f"   Cold-Start B Top Hyp ({cold_sa['root_cause_hypotheses'][0]['confidence_pct']}%): "
                    f"{cold_sa['root_cause_hypotheses'][0]['hypothesis']}"
                )
                print(
                    f"   Learned B Top Hyp    ({learned_sa['root_cause_hypotheses'][0]['confidence_pct']}%): "
                    f"{learned_sa['root_cause_hypotheses'][0]['hypothesis']}"
                )
                print(
                    f"   Learned B Top Remediation: {learned_sa['recommended_remediation'][0]}"
                )
                print(
                    f"   Retrieved={learned_sa['telemetry_metrics']['retrieved_memory_count']}, "
                    f"Validated={learned_sa['telemetry_metrics']['validated_memory_count']}"
                )
            get_sqlite_store().close()
            print("ALL_PHASE5_TESTS_PASSED")
            return 0
        finally:
            try:
                get_sqlite_store().close()
            except Exception:
                pass
            _reset_app_caches()
            if prev_db is None:
                os.environ.pop("SQLITE_DB_PATH", None)
            else:
                os.environ["SQLITE_DB_PATH"] = prev_db

            cleanup_client = None
            try:
                cleanup_client = hindsight_cleanup_svc.build_client(timeout=10.0)
                cleanup_client.delete_bank(test_bank_id)
                print(f"3. Cleaned up isolated test bank: {test_bank_id}")
            except Exception as exc:
                print(f"3. Note: test bank cleanup skipped ({type(exc).__name__}).")
            finally:
                if cleanup_client is not None:
                    try:
                        cleanup_client.close()
                    except Exception:
                        pass


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    run_deterministic_phase5_tests()
    return run_live_end_to_end_learning_demo()


if __name__ == "__main__":
    raise SystemExit(main())
