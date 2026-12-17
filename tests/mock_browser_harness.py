"""Reproducible deterministic strict-auth mocked browser test harness for OpsMind AI.

Launches the real FastAPI create_app() in strict public auth mode (OPSMIND_REQUIRE_AUTH=true)
with an isolated temporary SQLite database and deterministic Groq/Hindsight mocks (zero external
API calls, zero modifications to data/opsmind.db or opsmind-incidents).

Scenario triggers inside incident titles/symptoms/root-causes:
  - '[RATE_LIMIT_SECOND]' -> 1st /analyze succeeds, 2nd /analyze raises Groq 429 RateLimitError
  - '[HINDSIGHT_FAIL_FIRST]' -> 1st retention attempt raises 502 connection_failed; retry succeeds

Usage:
    python tests/mock_browser_harness.py
    python tests/mock_browser_harness.py --port 8000
"""

import argparse
import atexit
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace
import uuid

import groq
import httpx
import uvicorn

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
from app.models.incident import (
    MemoryRecallItem,
    MemoryRecallResult,
    MemoryReflectResult,
    MemoryRetainResult,
    MemoryStatusResponse,
)
from app.services.groq_service import GroqService
from app.services.hindsight_service import HindsightServiceError


def build_mocked_app():
    tmpdir = Path(tempfile.mkdtemp(prefix="opsmind_ui_mock_"))
    atexit.register(lambda: shutil.rmtree(tmpdir, ignore_errors=True))

    os.environ["SQLITE_DB_PATH"] = str(tmpdir / "mock_browser.db")
    os.environ["APP_ENV"] = "development"
    os.environ["OPSMIND_REQUIRE_AUTH"] = "true"
    os.environ["OPSMIND_RESTRICT_BANK_OVERRIDE"] = "true"
    os.environ["HINDSIGHT_BANK_ID"] = "opsmind-mock-browser"
    os.environ["OPSMIND_AUTH_SECRET"] = "mock-browser-signing-secret-32chars"

    for fn in (
        get_settings,
        get_sqlite_store,
        get_groq_service,
        get_hindsight_service,
        get_incident_service,
        get_runbook_service,
    ):
        fn.cache_clear()

    app = create_app()
    settings = get_settings()

    fail_retain_tracker = set()
    analyze_counter = {}

    class MockCompletions:
        @staticmethod
        def create(**kwargs):
            msgs = json.dumps(kwargs.get("messages", []))
            key = "rate_limit" if "[RATE_LIMIT_SECOND]" in msgs else "default"
            analyze_counter[key] = analyze_counter.get(key, 0) + 1
            if key == "rate_limit" and analyze_counter[key] == 2:
                req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
                raise groq.RateLimitError(
                    "Mock 429 TPM cooldown",
                    response=httpx.Response(429, request=req),
                    body=None,
                )

            payload = {
                "incident_summary": "Mock structured investigation report (<script>window.__xss=1</script> safely text).",
                "potential_impact": "Service latency degradation across edge nodes.",
                "root_cause_hypotheses": [
                    {
                        "rank": 1,
                        "hypothesis": "Connection pool exhaustion on worker nodes (<img src=x onerror='window.__xss=1'>)",
                        "confidence_pct": 84,
                        "uncertainty_notes": "Requires inspecting live pool exhaustion metrics.",
                        "supporting_evidence": ["Observed timeout errors in mock logs"],
                    }
                ],
                "supporting_evidence": ["Observed timeout errors in mock logs"],
                "recommended_diagnostic_steps": ["Inspect active connections before acting"],
                "recommended_remediation": ["Increase max pool connections cleanly (Advisory Only)"],
                "remediation_risks": ["Higher downstream DB memory consumption"],
                "rollback_considerations": ["Revert config if memory utilization > 85%"],
                "missing_evidence": ["Missing heap profile"],
                "historical_memory_references": [
                    {
                        "memory_id": "mem-mock-001",
                        "summary": "Prior similar pool saturation resolved via bounded pool cap.",
                        "relevance_reason": "Matches connection pool exhaustion signature.",
                        "relevance_status": "relevant",
                    }
                ],
            }
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload)))],
                usage=SimpleNamespace(prompt_tokens=420, completion_tokens=210, total_tokens=630),
            )

    mock_groq = GroqService(
        settings=settings.__class__(**{**settings.__dict__, "groq_api_key": "mock-key"}),
        client_factory=lambda _k, _t: SimpleNamespace(chat=SimpleNamespace(completions=MockCompletions())),
    )
    get_incident_service()._groq = mock_groq

    hs = get_hindsight_service()
    hs.get_memory_explorer_status = lambda: MemoryStatusResponse(
        provider="Hindsight Persistent Memory",
        status="connected",
        connectivity_state="connected",
        configured=True,
        bank_id="opsmind-mock-browser",
        api_version="1.3.0-mock",
        notice="Mocked Hindsight test server active (zero external API calls).",
        records_count=1,
        capabilities=[],
    )
    hs.recall_memories = lambda p: MemoryRecallResult(
        bank_id=p.bank_id or "opsmind-mock-browser",
        query=p.query,
        count=1,
        results=[
            MemoryRecallItem(
                id="mem-mock-001",
                text="Mock recalled memory <script>window.__xss=1</script> connection pool saturation",
                type="experience",
            )
        ],
    )
    hs.reflect_memories = lambda p: MemoryReflectResult(
        bank_id=p.bank_id or "opsmind-mock-browser",
        query=p.query,
        text="Mock synthesis: Check pool bounds before scaling workers.",
        based_on_count=1,
        based_on_breakdown={"memories": 1, "mental_models": 0, "directives": 0},
    )

    def fake_retain(payload):
        key = payload.incident_id
        if "[HINDSIGHT_FAIL_FIRST]" in (payload.symptoms or "") or "[HINDSIGHT_FAIL_FIRST]" in payload.verified_root_cause:
            if key not in fail_retain_tracker:
                fail_retain_tracker.add(key)
                raise HindsightServiceError("connection_failed", "Simulated transient Hindsight outage", status_code=502)
        return MemoryRetainResult(
            success=True,
            bank_id=payload.bank_id or "opsmind-mock-browser",
            items_count=1,
            operation_id="op-mock-1",
            document_id=payload.document_id or f"doc-mock-{uuid.uuid4().hex[:6]}",
        )

    hs.retain_verified_resolution = fake_retain

    @atexit.register
    def _close_store():
        try:
            get_sqlite_store().close()
        except Exception:
            pass

    return app


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run OpsMind AI deterministic mocked browser harness.")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    uvicorn.run(build_mocked_app(), host=args.host, port=args.port, log_level="warning")
