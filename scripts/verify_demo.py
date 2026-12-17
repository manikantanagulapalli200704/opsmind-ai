"""Verify OpsMind AI readiness for live hackathon demonstration.

Checks a running OpsMind AI backend via HTTP for:
  1. Backend health (/api/health)
  2. Groq connectivity
  3. Hindsight connectivity & isolated demo bank readiness
  4. SQLite analytics availability
  5. Authentication readiness (POST /api/auth/login + GET /api/auth/me)
  6. Required Demo Incident A (verified) and Demo Incident B presence

Usage:
    python scripts/verify_demo.py
    python scripts/verify_demo.py --base-url http://127.0.0.1:8000 --expected-bank opsmind-demo
"""

import argparse
import os
import sys

import httpx


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Verify OpsMind AI demo readiness.")
    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8000",
        help="Running OpsMind AI base URL (default: http://127.0.0.1:8000).",
    )
    parser.add_argument(
        "--expected-bank",
        default="opsmind-demo",
        help="Expected isolated demo Hindsight bank ID (default: opsmind-demo).",
    )
    parser.add_argument(
        "--passcode",
        default="",
        help="Optional SRE passcode override (defaults to OPSMIND_SRE_PASSCODE or sre-dev).",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    base = args.base_url.rstrip("/")
    passcode = args.passcode.strip() or os.getenv("OPSMIND_SRE_PASSCODE", "").strip() or "sre-dev"
    failures = []

    print(f"=== OpsMind AI Demo Readiness Check ({base}) ===")
    try:
        with httpx.Client(base_url=base, timeout=15.0) as client:
            # 1. Auth login first (works in both local guest mode and strict public auth mode)
            auth_res = client.post(
                "/api/auth/login",
                json={"username": "demo-verifier", "role": "sre", "passcode": passcode},
            )
            if auth_res.status_code != 200:
                failures.append(f"Authentication failed (HTTP {auth_res.status_code})")
                headers = {}
                print("[FAIL] Authentication Readiness (/api/auth/login)")
            else:
                token = auth_res.json().get("access_token", "")
                headers = {"Authorization": f"Bearer {token}"}
                me_res = client.get("/api/auth/me", headers=headers)
                if me_res.status_code == 200 and me_res.json().get("role") == "sre":
                    print("[PASS] Authentication Readiness (/api/auth/login + /api/auth/me -> sre)")
                else:
                    failures.append(f"/api/auth/me returned {me_res.status_code}")
                    print("[FAIL] Authentication Readiness (/api/auth/me)")

            # 2. Backend & Groq connectivity via /api/health
            health_res = client.get("/api/health")
            if health_res.status_code != 200:
                failures.append(f"Backend health check failed ({health_res.status_code})")
                print("[FAIL] Backend Availability (/api/health)")
            else:
                health = health_res.json()
                integrations = health.get("integrations", {})
                groq_status = (integrations.get("groq_llm") or {}).get("status")
                hs_status = (integrations.get("hindsight_memory") or {}).get("status")
                print(f"[PASS] Backend Availability (version={health.get('version')}, env={health.get('environment')})")
                if groq_status == "connected":
                    print(f"[PASS] Groq Connectivity ({(integrations.get('groq_llm') or {}).get('detail')})")
                else:
                    failures.append(f"Groq status is '{groq_status}'")
                    print(f"[FAIL] Groq Connectivity (status={groq_status})")
                if hs_status != "connected":
                    print(f"[WARN] Hindsight status on /api/health is '{hs_status}'; checking /api/memory/status...")

            # 3. Hindsight bank readiness
            mem_res = client.get("/api/memory/status", headers=headers)
            if mem_res.status_code != 200:
                failures.append(f"/api/memory/status returned {mem_res.status_code}")
                print("[FAIL] Hindsight Connectivity (/api/memory/status)")
            else:
                mem = mem_res.json()
                bank_ok = mem.get("bank_id") == args.expected_bank
                if mem.get("connectivity_state") == "connected" and bank_ok:
                    print(
                        f"[PASS] Hindsight Connectivity (bank={mem.get('bank_id')}, "
                        f"version={mem.get('api_version')}, records={mem.get('records_count')})"
                    )
                else:
                    failures.append(
                        f"Hindsight state={mem.get('connectivity_state')}, bank={mem.get('bank_id')} "
                        f"(expected '{args.expected_bank}')"
                    )
                    print(
                        f"[FAIL] Hindsight Connectivity (state={mem.get('connectivity_state')}, "
                        f"bank={mem.get('bank_id')})"
                    )

            # 4. SQLite availability via /api/analytics
            ana_res = client.get("/api/analytics", headers=headers)
            if ana_res.status_code != 200:
                failures.append(f"/api/analytics returned {ana_res.status_code}")
                print("[FAIL] SQLite Analytics Availability")
            else:
                ana = ana_res.json()
                print(
                    f"[PASS] SQLite Availability (total_incidents={ana.get('total_incidents')}, "
                    f"verified={ana.get('verified_resolutions')}, runbooks={ana.get('total_runbooks')})"
                )

            # 5. Demo Incident A & Demo Incident B verification
            inc_res = client.get("/api/incidents", headers=headers)
            if inc_res.status_code != 200:
                failures.append(f"/api/incidents returned {inc_res.status_code}")
                print("[FAIL] Demonstration Incidents")
            else:
                items = inc_res.json().get("items", [])
                inc_a = next((i for i in items if i["service"] == "payments-grpc-edge"), None)
                inc_b = next((i for i in items if i["service"] == "fulfillment-rpc-dispatcher"), None)

                if inc_a and inc_a.get("lifecycle_stage") == "verified":
                    fb_res = client.get(f"/api/incidents/{inc_a['id']}/feedback", headers=headers).json()
                    retained_ok = any(
                        fb.get("hindsight_retention", {}).get("retained")
                        for fb in fb_res.get("items", [])
                    )
                    if retained_ok:
                        print(f"[PASS] Demo Incident A verified & retained ({inc_a['id']})")
                    else:
                        failures.append(f"Incident A ({inc_a['id']}) lacks retained Hindsight feedback")
                        print(f"[FAIL] Demo Incident A missing retained feedback ({inc_a['id']})")
                else:
                    failures.append("Demo Incident A (payments-grpc-edge, verified) not found")
                    print("[FAIL] Demo Incident A missing or not verified")

                if inc_b:
                    print(f"[PASS] Demo Incident B ready ({inc_b['id']}, stage={inc_b.get('lifecycle_stage')})")
                else:
                    failures.append("Demo Incident B (fulfillment-rpc-dispatcher) not found")
                    print("[FAIL] Demo Incident B missing")

    except httpx.ConnectError as exc:
        print(f"[FAIL] Could not connect to {base}: {exc}")
        return 1

    if failures:
        print(f"\nDEMO_VERIFICATION_FAILED ({len(failures)} issue(s)): {failures}")
        return 1

    print("\nALL_DEMO_READINESS_CHECKS_PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
