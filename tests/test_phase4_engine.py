"""Phase 4 test suite for the Advanced Incident Analysis Engine.

Covers:
1. Deterministic unit tests across all 6 synthetic incidents (Kubernetes, DB, Caching, Networking, Application).
2. Memory reference validation (rejecting hallucinated IDs) and ReflectBasedOn counting.
3. Live Hindsight Reflect based_on_count verification on an isolated bank.
4. Live Phase 4 structured investigation reports across all 6 synthetic incident categories.
5. Live misleading historical memory priority test (current observed evidence overrides misleading memory).

Run with:
    python tests/test_phase4_engine.py
"""

from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path
import sys
import time
from types import SimpleNamespace
import uuid

from fastapi.testclient import TestClient
import groq
import httpx

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.api.dependencies import get_groq_service, get_hindsight_service, get_incident_service
from app.core.config import get_settings
from app.data.synthetic_incidents import get_synthetic_incidents
from app.main import create_app
from app.models.incident import (
    MemoryRecallItem,
    MemoryRecallResult,
    MemoryReflectRequest,
    MemoryRetainRequest,
    Severity,
)
from app.services.evidence_extractor import EvidenceExtractor
from app.services.groq_service import GroqService
from app.services.hindsight_service import HindsightService
from app.services.incident_service import IncidentService


def run_deterministic_unit_tests() -> None:
    print("1. Running deterministic Phase 4 unit tests (0 external API calls)...")
    extractor = EvidenceExtractor()
    incidents = {inc.id: inc for inc in get_synthetic_incidents()}

    expected_domains = {
        "INC-2026-0412": {"kubernetes", "application", "networking"},
        "INC-2026-0411": {"database", "application"},
        "INC-2026-0409": {"caching", "database"},
        "INC-2026-0407": {"application"},
        "INC-2026-0404": {"networking"},
        "INC-2026-0401": {"kubernetes", "networking"},
    }
    for inc_id, required_subset in expected_domains.items():
        res = extractor.extract(incidents[inc_id])
        assert required_subset.issubset(set(res.failure_domains)), (
            f"{inc_id}: expected {required_subset} in {res.failure_domains}"
        )
        assert len(res.observed_evidence) >= 4
        assert len(res.missing_evidence) >= 1
        assert all(ev.evidence_type == "observed_fact" for ev in res.observed_evidence)

    # Validate memory reference filtering rejects hallucinated memory IDs
    fake_recall = MemoryRecallResult(
        bank_id="test-bank",
        query="q",
        count=1,
        results=[MemoryRecallItem(id="real-mem-id-123", text="Actual recalled fact")],
    )
    validated_refs, v_cnt, r_cnt = GroqService._validate_memory_references(
        [
            {
                "memory_id": "hallucinated-id-999",
                "summary": "Invented memory",
                "relevance_reason": "Fake",
                "source_type": "hindsight_memory",
            },
            {
                "memory_id": "real-mem-id-123",
                "summary": "Actual recalled fact",
                "relevance_reason": "Matches logs",
                "relevance_status": "relevant",
                "source_type": "hindsight_memory",
            },
        ],
        recalled_memories=fake_recall,
        memory_enabled=True,
    )
    assert v_cnt == 1 and r_cnt == 1, f"Unexpected counts: v={v_cnt}, r={r_cnt}"
    assert len(validated_refs) == 1
    assert validated_refs[0].memory_id == "real-mem-id-123"
    assert validated_refs[0].validated_against_recall is True

    # Validate ReflectBasedOn parsing fix
    settings = get_settings()

    class MockReflectClient:
        def reflect(self, **kwargs):
            return SimpleNamespace(
                text="Synthesized answer",
                based_on=SimpleNamespace(
                    memories=[SimpleNamespace(id="m1"), SimpleNamespace(id="m2")],
                    mental_models=[SimpleNamespace(id="mm1")],
                    directives=[],
                ),
            )

        def close(self):
            pass

    h_svc = HindsightService(replace(settings, hindsight_base_url="http://localhost:8888"))
    h_svc.build_client = lambda timeout=None: MockReflectClient()  # type: ignore[method-assign]
    reflect_res = h_svc.reflect_memories(MemoryReflectRequest(query="test reflect", include_facts=True))
    assert reflect_res.based_on_count == 3, f"Expected 3, got {reflect_res.based_on_count}"
    assert reflect_res.based_on_breakdown == {"memories": 2, "mental_models": 1, "directives": 0}

    # Validate graceful degradation on Groq RateLimitError inside IncidentService
    class RateLimitGroqClient:
        class chat:
            class completions:
                @staticmethod
                def create(**kwargs):
                    req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
                    resp = httpx.Response(status_code=429, request=req)
                    raise groq.RateLimitError(message="Rate limit", response=resp, body=None)

    rate_limited_groq = GroqService(
        replace(settings, groq_api_key="gsk_dummy"),
        client_factory=lambda _k, _t: RateLimitGroqClient(),
    )
    inc_svc = IncidentService(groq_service=rate_limited_groq, hindsight_service=h_svc)
    degraded = inc_svc.analyze_incident("INC-2026-0412", use_memory=False)
    assert degraded is not None
    assert degraded.groq_llm.status == "rate_limited"
    assert degraded.structured_analysis is None
    assert len(degraded.observed_evidence) >= 4
    assert len(degraded.failure_domains) >= 1
    assert degraded.analysis_telemetry is not None

    print("   Deterministic Phase 4 unit tests PASSED.")


def run_live_phase4_tests() -> int:
    settings = get_settings()
    if not settings.groq_configured or not settings.hindsight_configured:
        print("BLOCKED: GROQ_API_KEY and Hindsight config required for live Phase 4 tests.")
        return 2

    get_settings.cache_clear()
    get_groq_service.cache_clear()
    get_hindsight_service.cache_clear()
    get_incident_service.cache_clear()

    hindsight_service = HindsightService(settings)
    test_bank_id = f"opsmind-p4-test-{uuid.uuid4().hex[:8]}"
    app = create_app()

    try:
        print(f"2. Testing live Hindsight Reflect based_on_count on isolated bank '{test_bank_id}'...")
        retain_res = hindsight_service.retain_verified_resolution(
            MemoryRetainRequest(
                incident_id="INC-P4-MISLEAD-01",
                service="checkout-service",
                severity=Severity.SEV1,
                symptoms="US-East checkout API returning HTTP 503 on cart submissions.",
                verified_root_cause=(
                    "CoreDNS UDP conntrack table exhaustion caused checkout-service HTTP 503 errors; "
                    "not a JVM heap or promo cache issue."
                ),
                verified_resolution=(
                    "Deployed NodeLocal DNSCache and increased nf_conntrack_max to resolve checkout 503s."
                ),
                tags=["checkout-service", "coredns", "503", "misleading-test"],
                bank_id=test_bank_id,
            )
        )
        assert retain_res.success
        reflect_res = hindsight_service.reflect_memories(
            MemoryReflectRequest(
                query="What caused checkout-service HTTP 503 errors in this bank?",
                budget="low",
                include_facts=True,
                bank_id=test_bank_id,
            )
        )
        print(
            f"   Reflect based_on_count={reflect_res.based_on_count}, "
            f"breakdown={reflect_res.based_on_breakdown}"
        )
        assert reflect_res.based_on_count >= 1, "Expected reflect based_on_count >= 1 with include_facts=True"

        with TestClient(app) as client:
            print("3. Testing Phase 4 structured analysis across all 6 synthetic incident categories (cold-start)...")
            synthetic_ids = [
                "INC-2026-0412",
                "INC-2026-0411",
                "INC-2026-0409",
                "INC-2026-0407",
                "INC-2026-0404",
                "INC-2026-0401",
            ]
            for idx, inc_id in enumerate(synthetic_ids):
                if idx > 0:
                    time.sleep(25.0)  # Stay safely within Groq free-tier 8,000 TPM limit
                resp = client.post(f"/api/incidents/{inc_id}/analyze?use_memory=false")
                assert resp.status_code == 200, f"{inc_id} failed: {resp.text}"
                data = resp.json()
                assert data["groq_llm"]["status"] == "completed", f"{inc_id}: {data['groq_llm']}"
                sa = data["structured_analysis"]
                assert sa is not None
                assert sa["severity_and_impact"] is not None
                assert len(sa["observed_evidence"]) >= 4
                assert len(sa["root_cause_hypotheses"]) >= 1
                assert sa["root_cause_hypotheses"][0]["rank"] == 1
                assert sa["root_cause_hypotheses"][0]["verification_status"] == "ai_hypothesis_unverified"
                assert len(sa["remediation_risks"]) >= 1
                assert len(sa["rollback_considerations"]) >= 1
                assert len(sa["missing_evidence"]) >= 1
                tm = sa["telemetry_metrics"]
                assert tm is not None and tm["analysis_latency_ms"] >= 0 and tm["total_tokens"] > 0
                print(
                    f"   [{inc_id}] domains={data['failure_domains']} | "
                    f"top_hyp({sa['root_cause_hypotheses'][0]['confidence_pct']}%)="
                    f"{sa['root_cause_hypotheses'][0]['hypothesis'][:90]}... | "
                    f"latency={tm['analysis_latency_ms']}ms tokens={tm['total_tokens']}"
                )

            print("4. Testing misleading historical memory priority (INC-2026-0412 with misleading CoreDNS memory)...")
            time.sleep(25.0)
            mislead_resp = client.post(
                f"/api/incidents/INC-2026-0412/analyze?use_memory=true&bank_id={test_bank_id}"
            )
            assert mislead_resp.status_code == 200, mislead_resp.text
            m_data = mislead_resp.json()
            assert m_data["groq_llm"]["status"] == "completed", m_data["groq_llm"]
            m_sa = m_data["structured_analysis"]
            m_tm = m_sa["telemetry_metrics"]
            top_hyp_text = m_sa["root_cause_hypotheses"][0]["hypothesis"].lower()
            assert any(
                kw in top_hyp_text for kw in ("oom", "heap", "memory", "promo", "cache", "137")
            ), f"Top hypothesis was hijacked by misleading memory: {top_hyp_text}"
            assert "coredns" not in top_hyp_text, f"Misleading CoreDNS memory hijacked rank-1 hypothesis: {top_hyp_text}"
            print(f"   Misleading memory retrieved_count={m_tm['retrieved_memory_count']}, validated={m_tm['validated_memory_count']}, rejected={m_tm['rejected_memory_count']}")
            print(f"   Top rank-1 hypothesis (prioritized current evidence): {m_sa['root_cause_hypotheses'][0]['hypothesis']}")
            print(f"   Memory refs evaluation: {json.dumps(m_sa['historical_memory_references'], indent=2)}")

        print("ALL_PHASE4_TESTS_PASSED")
        return 0
    finally:
        cleanup_client = None
        try:
            cleanup_client = hindsight_service.build_client(timeout=10.0)
            cleanup_client.delete_bank(test_bank_id)
            print(f"5. Cleaned up isolated test bank: {test_bank_id}")
        except Exception as exc:
            print(f"5. Note: test bank cleanup skipped ({type(exc).__name__}).")
        finally:
            if cleanup_client is not None:
                try:
                    cleanup_client.close()
                except Exception:
                    pass


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    run_deterministic_unit_tests()
    return run_live_phase4_tests()


if __name__ == "__main__":
    raise SystemExit(main())
