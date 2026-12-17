"""Phase 8 End-to-End Live Learning, Runbooks & Analytics Demonstration.

Demonstrates the complete OpsMind AI lifecycle against live Hindsight Cloud and Groq:
  Submit Incident A -> Cold-Start Analysis -> Verified Correction -> Retain ->
  Restart Backend -> Submit Incident B -> Cold-Start vs Memory-Enabled Comparison ->
  Verified Historical Reference Check -> Advisory Runbook Creation -> Analytics Verification.

Uses an isolated temp SQLite database and an isolated Hindsight test bank.

Usage:
    python tests/test_phase8_e2e_live.py
"""

import json
import os
from pathlib import Path
import sys
import tempfile
import time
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
from app.main import create_app
from app.services.hindsight_service import HindsightService


def _reset_caches() -> None:
    get_settings.cache_clear()
    get_sqlite_store.cache_clear()
    get_groq_service.cache_clear()
    get_hindsight_service.cache_clear()
    get_incident_service.cache_clear()
    get_runbook_service.cache_clear()


def run_e2e_demo() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    bank_id = f"opsmind-p8-e2e-{uuid.uuid4().hex[:8]}"
    prev_db = os.environ.get("SQLITE_DB_PATH")
    prev_secret = os.environ.get("OPSMIND_AUTH_SECRET")
    hindsight_cleanup = None

    print(f"=== OpsMind AI Phase 8 End-to-End Live Learning Verification ===")
    print(f"Isolated Hindsight Bank: {bank_id}")

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = str(Path(tmpdir) / "phase8_e2e.db")
        os.environ["SQLITE_DB_PATH"] = db_path
        os.environ["OPSMIND_AUTH_SECRET"] = "phase8-e2e-secret"

        try:
            _reset_caches()
            hindsight_cleanup = HindsightService(get_settings())
            app = create_app()

            with TestClient(app) as client:
                sre_tok = client.post(
                    "/api/auth/login",
                    json={"username": "sre-phase8", "role": "sre", "passcode": "sre-dev"},
                ).json()["access_token"]
                sre_headers = {"Authorization": f"Bearer {sre_tok}"}

                # 1. Submit Incident A
                inc_a = client.post(
                    "/api/incidents",
                    json={
                        "title": "Billing Queue Worker RabbitMQ Channel Leak After Batch Retry",
                        "service": "billing-queue-worker",
                        "environment": "production",
                        "severity": "SEV-1",
                        "symptoms": (
                            "Worker throughput stalled at 0 msg/sec while RabbitMQ channel count hit 2048 ceiling."
                        ),
                        "logs": (
                            "2026-12-17T14:01:12Z ERROR [billing-worker] pika.exceptions.ChannelClosedByBroker: (406, 'PRECONDITION_FAILED - channel_max reached')\n"
                            "2026-12-17T14:01:15Z WARN  [rabbitmq-broker] open_channels=2048 connection=10.22.4.18"
                        ),
                        "reporter": "sre-phase8",
                        "blast_radius": "Invoice generation delayed 100%",
                        "tags": ["rabbitmq", "worker", "channels"],
                    },
                ).json()
                inc_a_id = inc_a["id"]
                print(f"1. Submitted Incident A: {inc_a_id}")

                # 2. Cold-start analysis on Incident A
                cold_a = client.post(f"/api/incidents/{inc_a_id}/analyze?use_memory=false").json()
                assert cold_a["groq_llm"]["status"] == "completed", cold_a["groq_llm"]
                cold_a_telem = cold_a["analysis_telemetry"]
                print(
                    f"2. Cold-start A completed: latency={cold_a_telem['analysis_latency_ms']}ms, "
                    f"tokens={cold_a_telem['total_tokens']}"
                )

                # 3. Engineer-verified correction + live Hindsight retention
                fb_a = client.post(
                    f"/api/incidents/{inc_a_id}/feedback",
                    headers=sre_headers,
                    json={
                        "hypothesis_decision": "corrected",
                        "engineer_verified_root_cause": (
                            "Exception handler inside retry loop opened a new AMQP channel per failed task "
                            "without closing the previous channel on transient serialization errors."
                        ),
                        "actual_remediation": (
                            "Wrapped AMQP publish in context-managed pooled channels with explicit channel.close() "
                            "in finally block and restarted billing-queue-worker."
                        ),
                        "resolution_outcome": "successful",
                        "is_verified": True,
                        "supporting_evidence": [
                            "RabbitMQ management metrics showed unclosed channels climbing linearly with retries"
                        ],
                        "verified_by": "sre-phase8",
                        "bank_id": bank_id,
                    },
                ).json()
                assert fb_a["learning_applied"] is True, fb_a
                assert fb_a["incident"]["lifecycle_stage"] == "verified"
                print(
                    f"3. Verified correction retained: status={fb_a['feedback']['hindsight_retention']['status']}, "
                    f"doc={fb_a['feedback']['hindsight_retention']['document_id']}"
                )

            # 4. Restart backend on same SQLite DB
            get_sqlite_store().close()
            _reset_caches()
            app_restarted = create_app()
            print("4. Restarted FastAPI backend on same SQLite database.")

            with TestClient(app_restarted) as client2:
                sre_tok2 = client2.post(
                    "/api/auth/login",
                    json={"username": "sre-phase8", "role": "sre", "passcode": "sre-dev"},
                ).json()["access_token"]
                sre_headers2 = {"Authorization": f"Bearer {sre_tok2}"}

                assert client2.get(f"/api/incidents/{inc_a_id}").json()["lifecycle_stage"] == "verified"

                # 5. Submit differently worded Incident B
                inc_b = client2.post(
                    "/api/incidents",
                    json={
                        "title": "Async Notification Dispatcher AMQP Broker Rejecting New Sessions",
                        "service": "notification-dispatcher",
                        "environment": "production",
                        "severity": "SEV-1",
                        "symptoms": (
                            "Notification jobs stalled because AMQP broker refuses new channels after retry storms."
                        ),
                        "logs": (
                            "2026-12-17T14:22:09Z ERROR [notif-dispatcher] AMQP channel_max limit exceeded during task retries\n"
                            "2026-12-17T14:22:11Z WARN  [amqp-cluster] client 10.22.9.31 leaked 2048 open channels"
                        ),
                        "reporter": "sre-phase8",
                        "blast_radius": "Transactional email and webhook delivery paused",
                        "tags": ["amqp", "channels", "retry-storm"],
                    },
                ).json()
                inc_b_id = inc_b["id"]
                print(f"5. Submitted differently worded Incident B: {inc_b_id}")

                # 6. Cold-start analysis on Incident B (respect Groq free tier TPM)
                time.sleep(25.0)
                cold_b = client2.post(f"/api/incidents/{inc_b_id}/analyze?use_memory=false").json()
                assert cold_b["groq_llm"]["status"] == "completed", cold_b["groq_llm"]
                cold_b_sa = cold_b["structured_analysis"]
                cold_b_telem = cold_b["analysis_telemetry"]
                print(
                    f"6. Cold-start B: latency={cold_b_telem['analysis_latency_ms']}ms, "
                    f"tokens={cold_b_telem['total_tokens']}, "
                    f"top_hyp({cold_b_sa['root_cause_hypotheses'][0]['confidence_pct']}%)="
                    f"{cold_b_sa['root_cause_hypotheses'][0]['hypothesis'][:95]}..."
                )

                # 7. Memory-enabled analysis on Incident B
                time.sleep(25.0)
                mem_b = client2.post(
                    f"/api/incidents/{inc_b_id}/analyze?use_memory=true&bank_id={bank_id}"
                ).json()
                assert mem_b["groq_llm"]["status"] == "completed", mem_b["groq_llm"]
                mem_b_sa = mem_b["structured_analysis"]
                mem_b_telem = mem_b["analysis_telemetry"]
                assert mem_b_telem["retrieved_memory_count"] >= 1, mem_b_telem
                assert mem_b_telem["validated_memory_count"] >= 1, mem_b_telem
                assert any(
                    ref["source_type"] == "hindsight_memory" and ref["validated_against_recall"]
                    for ref in mem_b_sa["historical_memory_references"]
                ), mem_b_sa["historical_memory_references"]
                print(
                    f"7. Memory-enabled B: latency={mem_b_telem['analysis_latency_ms']}ms, "
                    f"tokens={mem_b_telem['total_tokens']}, "
                    f"retrieved={mem_b_telem['retrieved_memory_count']}, "
                    f"validated={mem_b_telem['validated_memory_count']}, "
                    f"top_hyp({mem_b_sa['root_cause_hypotheses'][0]['confidence_pct']}%)="
                    f"{mem_b_sa['root_cause_hypotheses'][0]['hypothesis'][:95]}..."
                )

                # 8. Create Advisory Runbook from verified Incident A
                rb = client2.post(
                    "/api/runbooks",
                    headers=sre_headers2,
                    json={"incident_id": inc_a_id},
                )
                assert rb.status_code == 201, rb.text
                rb_data = rb.json()
                assert rb_data["advisory_only"] is True
                print(
                    f"8. Created Advisory Runbook: {rb_data['runbook_id']} "
                    f"(advisory_only={rb_data['advisory_only']}, category={rb_data['category']})"
                )

                # 9. Verify Analytics reflects actual SQLite records
                analytics = client2.get("/api/analytics").json()
                assert analytics["total_incidents"] == 8
                assert analytics["verified_resolutions"] >= 1
                assert analytics["total_runbooks"] == 1
                assert analytics["memory_utilization"]["successful_memory_retentions"] == 1
                assert analytics["memory_utilization"]["memory_enabled_investigations"] >= 1
                assert analytics["memory_utilization"]["cold_start_investigations"] >= 2
                assert analytics["memory_utilization"]["memory_hit_rate"] > 0
                assert analytics["token_usage"]["total_tokens"] > 0
                assert analytics["latency_metrics"]["avg_analysis_latency_ms"] is not None
                print(
                    "9. Analytics verified: "
                    f"total_incidents={analytics['total_incidents']}, "
                    f"verified={analytics['verified_resolutions']}, "
                    f"runbooks={analytics['total_runbooks']}, "
                    f"avg_latency={analytics['latency_metrics']['avg_analysis_latency_ms']}ms, "
                    f"avg_cold={analytics['latency_metrics']['avg_cold_start_latency_ms']}ms, "
                    f"avg_mem={analytics['latency_metrics']['avg_memory_enabled_latency_ms']}ms, "
                    f"hit_rate={analytics['memory_utilization']['memory_hit_rate']}, "
                    f"total_tokens={analytics['token_usage']['total_tokens']}"
                )

            print("ALL_PHASE8_LIVE_E2E_PASSED")
            return 0
        finally:
            try:
                get_sqlite_store().close()
            except Exception:
                pass
            _reset_caches()
            if prev_db is None:
                os.environ.pop("SQLITE_DB_PATH", None)
            else:
                os.environ["SQLITE_DB_PATH"] = prev_db
            if prev_secret is None:
                os.environ.pop("OPSMIND_AUTH_SECRET", None)
            else:
                os.environ["OPSMIND_AUTH_SECRET"] = prev_secret

            if hindsight_cleanup is not None:
                client_cleanup = None
                try:
                    client_cleanup = hindsight_cleanup.build_client(timeout=20.0)
                    client_cleanup.delete_bank(bank_id)
                    print(f"10. Cleaned up isolated Hindsight bank: {bank_id}")
                except Exception as exc:
                    print(f"10. Note: bank cleanup warning ({type(exc).__name__}).")
                finally:
                    if client_cleanup is not None:
                        try:
                            client_cleanup.close()
                        except Exception:
                            pass


if __name__ == "__main__":
    raise SystemExit(run_e2e_demo())
