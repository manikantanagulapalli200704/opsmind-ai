"""Safely prepare an isolated OpsMind AI hackathon demonstration dataset & Hindsight bank.

Never deletes or seeds the main production Hindsight bank ('opsmind-incidents') or .env.
Default targets:
  - SQLITE_DB_PATH=data/opsmind_demo.db
  - HINDSIGHT_BANK_ID=opsmind-demo

Usage:
    python scripts/prepare_demo.py --reset
    python scripts/prepare_demo.py --reset --full
"""

import argparse
import glob
import os
from pathlib import Path
import sys
import time

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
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

PROTECTED_MAIN_BANKS = {"opsmind-incidents", "production", "prod"}


def _reset_caches() -> None:
    get_settings.cache_clear()
    get_sqlite_store.cache_clear()
    get_groq_service.cache_clear()
    get_hindsight_service.cache_clear()
    get_incident_service.cache_clear()
    get_runbook_service.cache_clear()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Prepare isolated OpsMind AI demo data.")
    parser.add_argument(
        "--db-path",
        default="data/opsmind_demo.db",
        help="Isolated SQLite file path for demo mode (default: data/opsmind_demo.db).",
    )
    parser.add_argument(
        "--bank-id",
        default="opsmind-demo",
        help="Isolated Hindsight bank ID for demo mode (default: opsmind-demo).",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Reset ONLY the isolated demo SQLite DB and isolated demo Hindsight bank first.",
    )
    parser.add_argument(
        "--full",
        action="store_true",
        help="Also run Incident B cold-start vs memory-enabled comparison, create runbook, and print analytics.",
    )
    return parser.parse_args()


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    args = parse_args()
    bank_id = args.bank_id.strip()
    if bank_id.lower() in PROTECTED_MAIN_BANKS:
        print(
            f"SAFETY ERROR: Refusing to run demo preparation against protected bank '{bank_id}'. "
            "Use an isolated bank such as 'opsmind-demo'."
        )
        return 2

    db_path = Path(args.db_path)
    if not db_path.is_absolute():
        db_path = ROOT / db_path

    if str(db_path.name) == "opsmind.db":
        print(
            "SAFETY ERROR: Refusing to overwrite default 'data/opsmind.db'. "
            "Use an isolated DB path such as 'data/opsmind_demo.db'."
        )
        return 2

    os.environ["SQLITE_DB_PATH"] = str(db_path)
    os.environ["HINDSIGHT_BANK_ID"] = bank_id

    _reset_caches()
    settings = get_settings()
    if not settings.groq_configured or not settings.hindsight_configured:
        print(
            "CONFIGURATION ERROR: GROQ_API_KEY and Hindsight settings must be configured in .env "
            "before preparing live demo data."
        )
        return 1

    if args.reset:
        print(f"0. Resetting isolated demo DB ({db_path.name}) and isolated bank ({bank_id})...")
        for f in glob.glob(f"{db_path}*"):
            try:
                os.remove(f)
            except OSError:
                pass
        hs = HindsightService(settings)
        client_hs = hs.build_client(timeout=20.0)
        try:
            client_hs.delete_bank(bank_id)
        except Exception:
            pass
        finally:
            try:
                client_hs.close()
            except Exception:
                pass

    _reset_caches()
    app = create_app()
    passcode = os.getenv("OPSMIND_SRE_PASSCODE", "").strip() or "sre-dev"

    with TestClient(app) as client:
        login = client.post(
            "/api/auth/login",
            json={"username": "demo-sre", "role": "sre", "passcode": passcode},
        )
        if login.status_code != 200:
            print(f"AUTH ERROR: Failed to authenticate SRE demo session (HTTP {login.status_code}).")
            return 1
        sre_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        # Check if demo incidents already exist in DB
        existing = client.get("/api/incidents").json()["items"]
        inc_a = next((i for i in existing if i["service"] == "payments-grpc-edge"), None)
        inc_b = next((i for i in existing if i["service"] == "fulfillment-rpc-dispatcher"), None)

        if inc_a is None:
            print("1. Submitting Demo Incident A (payments-grpc-edge)...")
            res_a = client.post(
                "/api/incidents",
                json={
                    "title": "Payments gRPC Edge HTTP 502 Spike After Headless Pod Rotation",
                    "service": "payments-grpc-edge",
                    "environment": "production",
                    "severity": "SEV-1",
                    "symptoms": (
                        "Edge gateway returns HTTP 502 Bad Gateway on 24% of US-East authorization calls "
                        "immediately following headless worker rolling deployment."
                    ),
                    "logs": (
                        "2026-12-17T08:12:03Z ERROR [payments-grpc-edge] upstream connect error: dial tcp 10.42.18.44:9090: connection refused\n"
                        "2026-12-17T08:12:05Z WARN  [envoy-edge] upstream_reset_before_response_headers grpc_status=14 UNAVAILABLE\n"
                        "2026-12-17T08:12:06Z ERROR [authz-client] Java 17 pod still dialing terminated endpoint 10.42.18.44"
                    ),
                    "reporter": "demo-sre",
                    "blast_radius": "24% of US-East payment authorizations failing with HTTP 502",
                    "tags": ["grpc", "kubernetes", "502", "jvm"],
                },
            )
            assert res_a.status_code == 201, res_a.text
            inc_a = res_a.json()
            print(f"   Created Incident A: {inc_a['id']}")

            print("2. Running cold-start AI analysis on Incident A...")
            cold_a = client.post(f"/api/incidents/{inc_a['id']}/analyze?use_memory=false")
            assert cold_a.status_code == 200, cold_a.text
            cold_a_data = cold_a.json()
            assert cold_a_data["groq_llm"]["status"] == "completed", cold_a_data["groq_llm"]
            print(
                f"   Cold-start A hypothesis ({cold_a_data['structured_analysis']['root_cause_hypotheses'][0]['confidence_pct']}%): "
                f"{cold_a_data['structured_analysis']['root_cause_hypotheses'][0]['hypothesis'][:100]}"
            )
        else:
            print(f"1-2. Demo Incident A already exists: {inc_a['id']} (stage={inc_a['lifecycle_stage']})")

        if inc_a["lifecycle_stage"] != "verified":
            print("3. Submitting engineer-verified root cause & retaining into Hindsight demo bank...")
            fb_res = client.post(
                f"/api/incidents/{inc_a['id']}/feedback",
                headers=sre_headers,
                json={
                    "hypothesis_decision": "corrected",
                    "engineer_verified_root_cause": (
                        "JVM InetAddress cached the terminated headless pod IP 10.42.18.44 indefinitely "
                        "because networkaddress.cache.ttl defaulted to -1 in Java 17 after Kubernetes pod replacement."
                    ),
                    "actual_remediation": (
                        "Configured JVM -Dsun.net.inetaddr.ttl=15 and updated gRPC client target to "
                        "dns:///payments-worker-headless:9090 with round_robin load balancing."
                    ),
                    "resolution_outcome": "successful",
                    "is_verified": True,
                    "supporting_evidence": [
                        "kubectl get endpoints showed 10.42.18.44 removed 8 minutes before 502 errors",
                        "JVM jcmd VM.system_properties showed networkaddress.cache.ttl=-1",
                    ],
                    "engineer_notes": "Verified zero 502s after rolling out TTL=15 and dns:/// resolver.",
                    "verified_by": "demo-sre",
                    "bank_id": bank_id,
                },
            )
            assert fb_res.status_code in (200, 201), fb_res.text
            fb_data = fb_res.json()
            assert fb_data["learning_applied"] is True, fb_data
            print(
                f"   Retained in '{bank_id}': status={fb_data['feedback']['hindsight_retention']['status']}, "
                f"doc={fb_data['feedback']['hindsight_retention']['document_id']}"
            )

    # Simulate backend restart persistence check
    print("4. Restarting FastAPI application instance against same demo SQLite DB...")
    get_sqlite_store().close()
    _reset_caches()
    restarted_app = create_app()

    with TestClient(restarted_app) as client2:
        login2 = client2.post(
            "/api/auth/login",
            json={"username": "demo-sre", "role": "sre", "passcode": passcode},
        )
        sre_headers2 = {"Authorization": f"Bearer {login2.json()['access_token']}"}
        assert client2.get(f"/api/incidents/{inc_a['id']}").json()["lifecycle_stage"] == "verified"

        if inc_b is None:
            print("5. Submitting differently worded Demo Incident B (fulfillment-rpc-dispatcher)...")
            res_b = client2.post(
                "/api/incidents",
                json={
                    "title": "Fulfillment Dispatcher Socket Timeouts After Kubernetes Replica Recycle",
                    "service": "fulfillment-rpc-dispatcher",
                    "environment": "production",
                    "severity": "SEV-1",
                    "symptoms": (
                        "Dispatch workers keep sending RPC frames to vanished endpoint addresses after replica scale-in, "
                        "triggering upstream connection refused errors."
                    ),
                    "logs": (
                        "2026-12-17T10:41:12Z ERROR [fulfillment-dispatcher] NettyChannelBuilder UNAVAILABLE: io exception to /10.42.31.72:9090\n"
                        "2026-12-17T10:41:14Z WARN  [rpc-pool] Name resolver returned cached IPv4 address for stateful-fulfillment-svc after pod eviction\n"
                        "2026-12-17T10:41:15Z ERROR [ingress-gw] 502 fallback triggered on fulfillment dispatch routes"
                    ),
                    "reporter": "demo-sre",
                    "blast_radius": "Order dispatch pipeline stalled in EU-West",
                    "tags": ["rpc", "kubernetes", "dns-cache", "502"],
                },
            )
            assert res_b.status_code == 201, res_b.text
            inc_b = res_b.json()
            print(f"   Created Incident B: {inc_b['id']} (ready for Cold-Start vs Memory-Enabled demo)")
        else:
            print(f"5. Demo Incident B already exists: {inc_b['id']}")

        if args.full:
            print("6. Running Incident B cold-start vs memory-enabled comparison (--full)...")
            time.sleep(25.0)
            cold_b = client2.post(f"/api/incidents/{inc_b['id']}/analyze?use_memory=false").json()
            assert cold_b["groq_llm"]["status"] == "completed", cold_b["groq_llm"]
            print(
                f"   Cold-Start B ({cold_b['structured_analysis']['root_cause_hypotheses'][0]['confidence_pct']}%): "
                f"{cold_b['structured_analysis']['root_cause_hypotheses'][0]['hypothesis'][:95]}"
            )

            time.sleep(25.0)
            mem_b = client2.post(
                f"/api/incidents/{inc_b['id']}/analyze?use_memory=true&bank_id={bank_id}"
            ).json()
            assert mem_b["groq_llm"]["status"] == "completed", mem_b["groq_llm"]
            mem_sa = mem_b["structured_analysis"]
            mem_telem = mem_b["analysis_telemetry"]
            print(
                f"   Memory-Enabled B ({mem_sa['root_cause_hypotheses'][0]['confidence_pct']}%, "
                f"retrieved={mem_telem['retrieved_memory_count']}, validated={mem_telem['validated_memory_count']}): "
                f"{mem_sa['root_cause_hypotheses'][0]['hypothesis'][:95]}"
            )

            print("7. Creating Advisory Runbook from verified Incident A...")
            rb = client2.post(
                "/api/runbooks",
                headers=sre_headers2,
                json={"incident_id": inc_a["id"]},
            )
            assert rb.status_code in (200, 201), rb.text
            rb_data = rb.json()
            print(f"   Advisory Runbook: {rb_data['runbook_id']} (advisory_only={rb_data['advisory_only']})")

            analytics = client2.get("/api/analytics").json()
            print(
                "8. Analytics snapshot: "
                f"total_incidents={analytics['total_incidents']}, "
                f"verified={analytics['verified_resolutions']}, "
                f"runbooks={analytics['total_runbooks']}, "
                f"retained={analytics['memory_utilization']['successful_memory_retentions']}, "
                f"hit_rate={analytics['memory_utilization']['memory_hit_rate']}, "
                f"avg_latency={analytics['latency_metrics']['avg_analysis_latency_ms']}ms"
            )

    get_sqlite_store().close()
    _reset_caches()
    print("\nDEMO_PREPARATION_COMPLETE")
    print(f"Start demo server with:\n  $env:SQLITE_DB_PATH='{db_path}'; $env:HINDSIGHT_BANK_ID='{bank_id}'; .\\.venv\\Scripts\\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
