# OpsMind AI — Frontend API Integration Contract

**Source of Truth:** Current FastAPI backend (`app/main.py`, `app/core/config.py`, `app/models/incident.py`, `app/api/routes/*.py`, `app/services/*.py`)
**OpenAPI Specification:** [`openapi.json`](./openapi.json)
**API Version:** `0.1.0`

---

## 1. Backend Base URL & Server Startup

- **Default Base URL:** `http://127.0.0.1:8000`
- **API Route Prefix:** `/api`
- **Interactive API Docs:**
  - Swagger UI: `http://127.0.0.1:8000/api/docs`
  - ReDoc: `http://127.0.0.1:8000/api/redoc`
  - OpenAPI JSON (live): `http://127.0.0.1:8000/openapi.json` (also exported to [`openapi.json`](./openapi.json))

### Startup Instructions

```powershell
# 1. Activate virtual environment (Windows PowerShell)
.\.venv\Scripts\Activate.ps1

# 2. Ensure .env is configured locally (never commit .env)
#    Required for full AI + Memory features:
#    GROQ_API_KEY, HINDSIGHT_BASE_URL, HINDSIGHT_API_KEY, HINDSIGHT_BANK_ID

# 3. Start FastAPI server
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

> **Note:** On macOS/Linux, activate the virtual environment with `source .venv/bin/activate`. The host/port defaults come from `APP_HOST` (`127.0.0.1`) and `APP_PORT` (`8000`) in `app/core/config.py`.

---

## 2. Implemented FastAPI Endpoints

| Method | Path | Summary | Auth / Status Code |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/auth/login` | Authenticate role (`viewer` / `sre` / `admin`) and issue Bearer token | Public (`200 OK` / `401`) |
| `GET` | `/api/auth/me` | Return current authenticated user identity and role | Bearer (`200 OK` / `401`) |
| `GET` | `/api/health` | Backend liveness and live Groq / Hindsight connectivity status | Public (`200 OK`) |
| `GET` | `/api/incidents` | List incidents with optional `status`, `lifecycle_stage`, `severity`, `search` filters + portfolio KPI stats | Public (`200 OK`) |
| `POST` | `/api/incidents` | Submit/create a new incident record (persisted in SQLite) | Public (`201 Created`) |
| `GET` | `/api/incidents/{incident_id}` | Fetch details for a single incident by ID | Public (`200 OK`) |
| `PATCH` | `/api/incidents/{incident_id}/lifecycle` | Transition incident lifecycle stage (`submitted` → `verified`) | **SRE / Admin** (`200 OK`) |
| `POST` | `/api/incidents/{incident_id}/analyze` | Multi-domain extraction + Hindsight recall + Groq analysis (saves AI snapshot) | Public (`200 OK`) |
| `GET` | `/api/incidents/{incident_id}/investigations` | List preserved original AI investigation snapshots for an incident | Public (`200 OK`) |
| `POST` | `/api/incidents/{incident_id}/feedback` | Submit engineer feedback & idempotently retain verified fixes in Hindsight | **SRE / Admin** (`201` / `200`) |
| `GET` | `/api/incidents/{incident_id}/feedback` | List engineer feedback submissions & retention statuses for an incident | Public (`200 OK`) |
| `POST` | `/api/incidents/{incident_id}/feedback/{feedback_id}/retry-retention` | Retry failed Hindsight retention safely without duplicating feedback | **SRE / Admin** (`200 OK`) |
| `GET` | `/api/memory/status` | Hindsight connectivity state (`missing_configuration`, `connection_failed`, `connected`) + bank record count | Public (`200 OK`) |
| `POST` | `/api/memory/retain` | Persist verified root cause & resolution (blocked unless SQLite has verified feedback & `verified` lifecycle) | **SRE / Admin** (`201` / `403`) |
| `POST` | `/api/memory/recall` | Retrieve semantically/lexically matching memories from Hindsight | Public (`200 OK`) |
| `POST` | `/api/memory/reflect` | Reason across retained Hindsight memories to synthesize failure patterns | Public (`200 OK`) |
| `GET` | `/api/analytics` | Operational analytics computed strictly from SQLite records | Public (`200 OK`) |
| `GET` | `/api/runbooks` | List persisted advisory runbooks (optional `service`, `category` filters) | Public (`200 OK`) |
| `GET` | `/api/runbooks/{runbook_id}` | Retrieve a single advisory runbook by ID | Public (`200 OK`) |
| `POST` | `/api/runbooks` | Create advisory runbook strictly from engineer-verified successful incident | **SRE / Admin** (`201` / `200` / `400`) |

*(Additionally, `GET /` serves `frontend/index.html` and `/static/*` serves `frontend/` static assets when present.)*

---

## 3. Exact Pydantic Request & Response Schemas

All schemas below match `app/models/incident.py` verbatim.

### Enums
- `Severity`: `"SEV-1" | "SEV-2" | "SEV-3"`
- `IncidentStatus`: `"open" | "investigating" | "mitigated" | "resolved"`
- `LifecycleStage`: `"submitted" | "analyzed" | "under_investigation" | "resolved" | "verified"`
- `HypothesisDecision`: `"accepted" | "corrected" | "rejected"`
- `ResolutionOutcome`: `"successful" | "partially_successful" | "failed" | "inconclusive"`

### Incident Models

#### `MetricsSnapshot`
```json
{
  "error_rate_pct": "number | null (0.0 .. 100.0)",
  "latency_p99_ms": "integer | null (>= 0)",
  "cpu_pct": "number | null (0.0 .. 100.0)",
  "memory_pct": "number | null (0.0 .. 100.0)"
}
```

#### `IncidentCreate` (Request for `POST /api/incidents`)
| Field | Type | Required | Constraints / Default |
| :--- | :--- | :--- | :--- |
| `title` | `string` | Yes | `min_length=5`, `max_length=160` |
| `service` | `string` | Yes | `min_length=2`, `max_length=80` |
| `environment` | `string` | No | `min_length=2`, `max_length=40`, default `"production"` |
| `severity` | `Severity` | No | Default `"SEV-2"` |
| `symptoms` | `string` | Yes | `min_length=10`, `max_length=2000` |
| `logs` | `string` | No | `max_length=12000`, default `""` |
| `reporter` | `string` | No | `min_length=2`, `max_length=80`, default `"oncall-sre"` |
| `blast_radius` | `string` | No | `max_length=300`, default `"Pending impact assessment"` |
| `tags` | `string[]` | No | `max_length=12`, default `[]` |

#### `Incident` (Response for `POST /api/incidents`, `GET /api/incidents/{id}`, and items in `GET /api/incidents`)
| Field | Type | Nullable | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `string` | No | Generated as `INC-2026-XXXX` (e.g. `INC-2026-0413`) |
| `title` | `string` | No | |
| `service` | `string` | No | |
| `environment` | `string` | No | Lowercased |
| `severity` | `Severity` | No | `"SEV-1" \| "SEV-2" \| "SEV-3"` |
| `status` | `IncidentStatus` | No | Newly submitted incidents start as `"open"` |
| `lifecycle_stage` | `LifecycleStage` | No | `"submitted"` → `"analyzed"` → `"under_investigation"` → `"resolved"` → `"verified"` |
| `created_at` | `string` | No | UTC ISO-8601 (`YYYY-MM-DDTHH:MM:SSZ`) |
| `updated_at` | `string` | No | UTC ISO-8601 |
| `duration_minutes` | `integer` | Yes | `0` on new submissions |
| `reporter` | `string` | No | |
| `blast_radius` | `string` | No | |
| `symptoms` | `string` | No | |
| `logs` | `string` | No | |
| `tags` | `string[]` | No | Lowercased |
| `metrics` | `MetricsSnapshot` | Yes | `null` on new submissions; populated on synthetic records |
| `root_cause_summary` | `string` | Yes | Engineer-verified summary if resolved/verified; `null` otherwise |
| `resolution_notes` | `string` | Yes | Engineer-verified notes if resolved/verified; `null` otherwise |
| `verified_at` | `string` | Yes | UTC ISO-8601 verification timestamp if `lifecycle_stage == "verified"` |
| `verified_by` | `string` | Yes | Engineer identifier if `lifecycle_stage == "verified"` |
| `source` | `string` | No | `"synthetic"` or `"user_submitted"` |

#### `IncidentStats` & `IncidentListResponse` (Response for `GET /api/incidents`)
```json
{
  "items": ["Incident"],
  "stats": {
    "total": "integer",
    "active": "integer (open + investigating)",
    "sev1_active": "integer (active & SEV-1)",
    "resolved": "integer",
    "avg_resolution_minutes": "integer | null"
  }
}
```
> **Note on `stats`:** `stats` is always computed across **all** incidents in the store, even when `status`, `severity`, or `search` filters are applied to `items`.

### Health Models

#### `IntegrationStatus` & `HealthResponse` (Response for `GET /api/health`)
```json
{
  "status": "ok",
  "app_name": "string",
  "version": "string",
  "environment": "string",
  "timestamp": "string (UTC ISO-8601)",
  "integrations": {
    "groq_llm": {
      "provider": "Groq LLM",
      "status": "connected | missing_configuration | invalid_api_key | rate_limited | timeout | connection_failed",
      "configured": "boolean",
      "detail": "string"
    },
    "hindsight_memory": {
      "provider": "Hindsight Memory",
      "status": "connected | missing_configuration | connection_failed",
      "configured": "boolean",
      "detail": "string"
    }
  }
}
```

### Analysis Models

#### `PendingModuleResult`, `RootCauseHypothesis`, `HistoricalMemoryReference`, `StructuredIncidentAnalysis`, `IncidentAnalysisResponse`
See Sections 6 & 7 below for complete field-level schemas and verification semantics.

### Hindsight Memory Models

#### `MemoryStatusResponse`, `MemoryRetainRequest`, `MemoryRetainResult`, `MemoryRecallRequest`, `MemoryRecallResult`, `MemoryReflectRequest`, `MemoryReflectResult`
See Section 5 below for complete field-level schemas and constraints.

---

## 4. Actual Sanitized Example JSON Responses

### `GET /api/health`
```json
{
  "status": "ok",
  "app_name": "OpsMind AI",
  "version": "0.1.0",
  "environment": "development",
  "timestamp": "2026-12-16T17:22:36Z",
  "integrations": {
    "groq_llm": {
      "provider": "Groq LLM",
      "status": "connected",
      "configured": true,
      "detail": "Connected to Groq API (active model 'openai/gpt-oss-20b' (fallback from 'llama-3.3-70b-versatile'); 11 model(s) visible)."
    },
    "hindsight_memory": {
      "provider": "Hindsight Memory",
      "status": "connected",
      "configured": true,
      "detail": "Connected to Hindsight API 1.3.0 (bank 'opsmind-incidents', 0 record(s))."
    }
  }
}
```

### `GET /api/incidents` (abbreviated `items` array; 6 seeded synthetic incidents)
```json
{
  "items": [
    {
      "id": "INC-2026-0412",
      "title": "Checkout Pod OOMKill Cascade After v2.18.4 Release",
      "service": "checkout-service",
      "environment": "production",
      "severity": "SEV-1",
      "status": "investigating",
      "created_at": "2026-12-16T14:18:00Z",
      "updated_at": "2026-12-16T14:42:00Z",
      "duration_minutes": 24,
      "reporter": "pagerduty-alert-bot",
      "blast_radius": "US-East checkout API returning HTTP 503 on 18.4% of cart submissions",
      "symptoms": "Kubernetes HPA scaled checkout-service to max 24 replicas, yet pods continuously restart with exit code 137 (OOMKilled) within 90 seconds of receiving traffic.",
      "logs": "2026-12-16T14:17:41Z WARN  [checkout-7d9f8c-k2p9] jvm.gc Pause Full (Allocation Failure) 1842ms\n2026-12-16T14:17:49Z ERROR [checkout-7d9f8c-k2p9] PricingEngine - Unbounded promo cache map grew to 1.92GiB",
      "tags": ["kubernetes", "oomkill", "release-regression", "memory-leak"],
      "metrics": {
        "error_rate_pct": 18.4,
        "latency_p99_ms": 4280,
        "cpu_pct": 84.2,
        "memory_pct": 98.7
      },
      "root_cause_summary": null,
      "resolution_notes": null,
      "source": "synthetic"
    }
  ],
  "stats": {
    "total": 6,
    "active": 1,
    "sev1_active": 1,
    "resolved": 4,
    "avg_resolution_minutes": 46
  }
}
```

---

## 5. Hindsight Memory Endpoints & Formats

### A. `GET /api/memory/status` (`MemoryStatusResponse`)
Distinguishes `missing_configuration`, `connection_failed`, and `connected`:

```json
{
  "provider": "Hindsight Persistent Memory",
  "status": "connected",
  "connectivity_state": "connected",
  "configured": true,
  "bank_id": "opsmind-incidents",
  "api_version": "1.3.0",
  "error_detail": null,
  "notice": "Connected to Hindsight API 1.3.0. Memory bank 'opsmind-incidents' currently contains 0 memory unit(s).",
  "records_count": 0,
  "capabilities": [
    {
      "operation": "Retain",
      "endpoint_plan": "POST /api/memory/retain -> Hindsight.retain()",
      "description": "Persist verified post-incident root causes and remediations.",
      "status": "active"
    },
    {
      "operation": "Recall",
      "endpoint_plan": "POST /api/memory/recall -> Hindsight.recall()",
      "description": "Retrieve semantically similar past incidents and proven mitigations.",
      "status": "active"
    },
    {
      "operation": "Reflect",
      "endpoint_plan": "POST /api/memory/reflect -> Hindsight.reflect()",
      "description": "Synthesize recurring failure patterns across services and releases.",
      "status": "active"
    }
  ]
}
```
- `capabilities[].status` values: `"active"` (`connected`), `"unavailable"` (`connection_failed`), `"missing_configuration"` (`missing_configuration`).

### B. `POST /api/memory/retain` (`201 Created`)
Only retain **engineer-verified** root causes and resolutions (never unverified AI hypotheses).

**Request (`MemoryRetainRequest`):**
- `incident_id` (`string`, 3–64 chars, required)
- `service` (`string`, 2–80 chars, required)
- `severity` (`Severity`, default `"SEV-2"`)
- `verified_root_cause` (`string`, 10–2000 chars, required)
- `verified_resolution` (`string`, 10–2000 chars, required)
- `symptoms` (`string | null`, max 2000 chars)
- `tags` (`string[]`, max 12)
- `bank_id` (`string | null`, 2–80 chars; defaults to configured `HINDSIGHT_BANK_ID`, i.e., `"opsmind-incidents"`)

**Response (`MemoryRetainResult`):**
```json
{
  "success": true,
  "bank_id": "opsmind-incidents",
  "items_count": 1,
  "operation_id": null,
  "document_id": "incident-INC-2026-0409"
}
```

### C. `POST /api/memory/recall` (`200 OK`)

**Request (`MemoryRecallRequest`):**
- `query` (`string`, 3–1000 chars, required)
- `max_tokens` (`integer`, 256–8192, default `2048`)
- `budget` (`"low" | "mid" | "high"`, default `"mid"`)
- `tags` (`string[] | null`)
- `bank_id` (`string | null`, 2–80 chars)

**Response (`MemoryRecallResult`):**
```json
{
  "bank_id": "opsmind-incidents",
  "query": "Java container OOMKilled exit code 137 after release",
  "count": 1,
  "results": [
    {
      "id": "e1208508-3d72-4411-8690-b68cb4b8ce0b",
      "text": "Unbounded promoDiscountMap HashMap in PromoEngine leaked heap memory across requests.",
      "type": "experience",
      "context": "SRE verified postmortem for service checkout-pricing-worker",
      "tags": ["kubernetes", "oomkill", "verified-resolution"],
      "metadata": {
        "incident_id": "INC-HIST-9001",
        "service": "checkout-pricing-worker",
        "severity": "SEV-1",
        "verified": "true",
        "source": "opsmind-ai"
      },
      "untrusted_data_notice": "Untrusted historical memory text; verify independently and never auto-execute."
    }
  ]
}
```

### D. `POST /api/memory/reflect` (`200 OK`)

**Request (`MemoryReflectRequest`):**
- `query` (`string`, 3–1000 chars, required)
- `context` (`string | null`, max 1000 chars)
- `budget` (`"low" | "mid" | "high"`, default `"low"`)
- `include_facts` (`boolean`, default `false`)
- `bank_id` (`string | null`, 2–80 chars)

**Response (`MemoryReflectResult`):**
```json
{
  "bank_id": "opsmind-incidents",
  "query": "What caused container memory crashes in checkout-pricing-worker?",
  "text": "The memory crashes in checkout-pricing-worker were caused by an unbounded in-memory promotional discount map leading to JVM heap exhaustion...",
  "based_on_count": 3,
  "based_on_breakdown": {
    "memories": 3,
    "mental_models": 0,
    "directives": 0
  },
  "untrusted_data_notice": "Synthesized reflection over untrusted incident records; human approval required before action."
}
```
> **Note:** `based_on_count` and `based_on_breakdown` are populated when `include_facts: true` is passed in the request; when `include_facts: false`, Hindsight omits `based_on` so `based_on_count` is `0` and `based_on_breakdown` is `null`.

---

## 6. Groq Structured Incident Analysis Format (Phase 4 Investigation Report)

**Endpoint:** `POST /api/incidents/{incident_id}/analyze`

All Phase 4 additions are **backwards-compatible additive fields** on `IncidentAnalysisResponse` and `StructuredIncidentAnalysis`.

### Response Schema (`IncidentAnalysisResponse`)
```json
{
  "incident_id": "INC-2026-0412",
  "analyzed_at": "2026-12-16T17:55:00Z",
  "intake_summary": "Captured SEV-1 incident for 'checkout-service' (production) across domain(s) kubernetes, networking, application with 5 log line(s), 11 observed fact(s), and 2 deterministic keyword signal(s).",
  "log_line_count": 5,
  "detected_signals": [
    "OOMKilled / Memory Pressure",
    "DNS / Network Drop"
  ],
  "failure_domains": ["kubernetes", "networking", "application"],
  "observed_evidence": [
    {
      "source": "metadata",
      "fact": "Service 'checkout-service' in 'production' flagged at SEV-1 (investigating).",
      "evidence_type": "observed_fact"
    },
    {
      "source": "metric",
      "fact": "Observed critical memory utilization at 98.7%.",
      "evidence_type": "observed_fact"
    },
    {
      "source": "log",
      "fact": "2026-12-16T14:17:49Z ERROR [checkout-7d9f8c-k2p9] PricingEngine - Unbounded promo cache map grew to 1.92GiB",
      "evidence_type": "observed_fact"
    }
  ],
  "missing_evidence": [
    "Missing `kubectl describe pod` events, container resource limits/requests, and HPA scaling timeline.",
    "Missing heap/thread dump or consumer partition offset lag breakdown across instances."
  ],
  "analysis_telemetry": {
    "analysis_latency_ms": 2979,
    "hindsight_recall_latency_ms": 180,
    "groq_latency_ms": 2795,
    "retrieved_memory_count": 0,
    "validated_memory_count": 0,
    "rejected_memory_count": 0,
    "prompt_tokens": 1180,
    "completion_tokens": 1677,
    "total_tokens": 2857
  },
  "groq_llm": {
    "provider": "Groq LLM",
    "status": "completed",
    "configured": true,
    "message": "[openai/gpt-oss-20b | AI Hypothesis (Unverified, 80% confidence)] ... | Suggested Remediation (human approval required): ..."
  },
  "hindsight_memory": {
    "provider": "Hindsight Persistent Memory",
    "status": "connected",
    "configured": true,
    "message": "Connected to Hindsight bank 'opsmind-incidents'. 0 matching prior incident resolutions found."
  },
  "structured_analysis": {
    "model_used": "openai/gpt-oss-20b",
    "memory_enabled": true,
    "memory_bank_id": "opsmind-incidents",
    "incident_summary": "Checkout service pods are continuously OOMKilled (exit 137) shortly after startup during v2.18.4 traffic, causing 18.4% HTTP 503 cart errors.",
    "severity_and_impact": {
      "severity": "SEV-1",
      "blast_radius": "US-East checkout API returning HTTP 503 on 18.4% of cart submissions",
      "potential_impact": "Severe customer checkout disruption across US-East cart submissions.",
      "failure_domains": ["kubernetes", "networking", "application"]
    },
    "observed_evidence": [
      {
        "source": "log",
        "fact": "2026-12-16T14:17:49Z ERROR [checkout-7d9f8c-k2p9] PricingEngine - Unbounded promo cache map grew to 1.92GiB",
        "evidence_type": "observed_fact"
      }
    ],
    "root_cause_hypotheses": [
      {
        "rank": 1,
        "hypothesis": "Unbounded promo cache map grows to ~1.92GiB, exceeding pod memory limit and triggering OOMKill (exit 137).",
        "confidence_pct": 80,
        "uncertainty_notes": "Requires heap dump and container memory limit inspection to confirm allocation origin.",
        "supporting_evidence": [
          "PricingEngine - Unbounded promo cache map grew to 1.92GiB",
          "Memory cgroup out of memory: Killed process 18422 (java)"
        ],
        "verification_status": "ai_hypothesis_unverified"
      }
    ],
    "supporting_evidence": [
      "Observed critical memory utilization at 98.7%.",
      "2026-12-16T14:17:49Z ERROR [checkout-7d9f8c-k2p9] PricingEngine - Unbounded promo cache map grew to 1.92GiB"
    ],
    "recommended_diagnostic_steps": [
      "Inspect `kubectl describe pod` and container memory limits/requests for v2.18.4",
      "Capture JVM heap histogram prior to pod termination"
    ],
    "recommended_remediation": [
      "Evaluate rolling back v2.18.4 or enforcing bounded cache eviction pending SRE approval"
    ],
    "remediation_risks": [
      "Rolling back may revert promotional pricing logic introduced in v2.18.4"
    ],
    "rollback_considerations": [
      "Verify HTTP 503 error rate drops below 1% and pod restarts cease after rollback"
    ],
    "missing_evidence": [
      "Missing `kubectl describe pod` events, container resource limits/requests, and HPA scaling timeline."
    ],
    "historical_memory_references": [
      {
        "memory_id": "e1208508-3d72-4411-8690-b68cb4b8ce0b",
        "summary": "Unbounded promoDiscountMap HashMap leaked heap memory across requests.",
        "relevance_reason": "Matches current JVM heap exhaustion symptoms.",
        "relevance_status": "relevant",
        "source_type": "hindsight_memory",
        "evidence_type": "historical_evidence",
        "validated_against_recall": true,
        "untrusted_data": true
      }
    ],
    "telemetry_metrics": {
      "analysis_latency_ms": 2979,
      "hindsight_recall_latency_ms": 180,
      "groq_latency_ms": 2795,
      "retrieved_memory_count": 1,
      "validated_memory_count": 1,
      "rejected_memory_count": 0,
      "prompt_tokens": 1180,
      "completion_tokens": 1677,
      "total_tokens": 2857
    },
    "engineer_verified_root_cause": null,
    "verification_disclaimer": "AI-generated hypotheses and suggested remediations are unverified. An SRE must verify evidence before running any remediation."
  }
}
```

---

## 7. Observed Facts vs. Historical Evidence vs. AI Hypotheses

The frontend **must visually separate** all three evidence tiers:

1. **Observed Facts (`observed_evidence[]`):**
   - `evidence_type: "observed_fact"`, `source: "log" | "metric" | "symptom" | "metadata"`.
   - Deterministically extracted directly from current incident telemetry (available even if Groq is unavailable).
2. **Historical Evidence (`historical_memory_references[]`):**
   - `evidence_type: "historical_evidence" | "none"`, `validated_against_recall: boolean` (backend strictly rejects any `memory_id` not returned by Hindsight `recall()`).
   - `relevance_status`: `"relevant" | "unrelated" | "conflicting" | "none"`. Current observed evidence always takes priority over conflicting/unrelated historical memories.
   - Always flagged `untrusted_data: true`.
3. **AI-Generated Hypotheses (`structured_analysis.root_cause_hypotheses[]`):**
   - Ranked `1..N` descending by `confidence_pct` (`0–100`) with `uncertainty_notes`.
   - `verification_status` is hard-enforced by Pydantic as `"ai_hypothesis_unverified"`.
   - Separate from `engineer_verified_root_cause` (`null` unless verified on the incident record). Display `verification_disclaimer` whenever `structured_analysis` is shown.

---

## 8. Cold-Start vs. Memory-Enabled Analysis Query Parameters

`POST /api/incidents/{incident_id}/analyze` accepts two optional query parameters:

| Parameter | Type | Default | Behavior |
| :--- | :--- | :--- | :--- |
| `use_memory` | `boolean` | `true` | `true`: queries Hindsight `recall()` and passes results to Groq.<br>`false`: skips Hindsight (`hindsight_memory.status = "disabled_for_cold_start"`) and runs Groq using incident telemetry only. |
| `bank_id` | `string \| null` | `null` | Overrides `HINDSIGHT_BANK_ID` (defaults to `"opsmind-incidents"` when omitted). Useful for isolated demo/test banks. |

Example:
- Memory-enabled (default): `POST /api/incidents/INC-2026-0412/analyze`
- Cold-start: `POST /api/incidents/INC-2026-0412/analyze?use_memory=false`
- Custom bank: `POST /api/incidents/INC-2026-0412/analyze?use_memory=true&bank_id=opsmind-incidents`

---

## 8B. Engineer Feedback, Lifecycle & Investigation History (Phase 5)

### A. `POST /api/incidents/{incident_id}/feedback` (`201 Created`, or `200 OK` on idempotent replay)

Records engineer verification feedback in SQLite and retains it in Hindsight **only when `is_verified === true` AND `resolution_outcome === "successful"` AND `retain_to_hindsight === true`**. Original AI investigation snapshots in `/investigations` remain untouched.

**Request (`EngineerFeedbackCreate`):**
- `hypothesis_decision` (`"accepted" | "corrected" | "rejected"`, required)
- `engineer_verified_root_cause` (`string`, 5–2000 chars, required)
- `actual_remediation` (`string`, 5–2000 chars, required)
- `resolution_outcome` (`"successful" | "partially_successful" | "failed" | "inconclusive"`, required)
- `is_verified` (`boolean`, default `false`)
- `supporting_evidence` (`string[]`, max 20, default `[]`)
- `engineer_notes` (`string | null`, max 2000 chars)
- `verified_by` (`string`, 2–80 chars, default `"oncall-sre"`)
- `verification_timestamp` (`string | null`, UTC ISO-8601; defaults to server UTC timestamp)
- `retain_to_hindsight` (`boolean`, default `true`)
- `bank_id` (`string | null`, 2–80 chars; optional Hindsight bank override)

**Response (`EngineerFeedbackResponse`):**
```json
{
  "feedback": {
    "feedback_id": "FB-2A2316A0A7",
    "incident_id": "INC-2026-0413",
    "hypothesis_decision": "corrected",
    "original_ai_hypothesis": "Initial AI hypothesis preserved separately...",
    "engineer_verified_root_cause": "JVM InetAddress cached terminated pod IP indefinitely.",
    "actual_remediation": "Set -Dsun.net.inetaddr.ttl=15 and enabled dns:/// round_robin.",
    "resolution_outcome": "successful",
    "is_verified": true,
    "supporting_evidence": ["jcmd VM.system_properties showed networkaddress.cache.ttl=-1"],
    "engineer_notes": "502 rate dropped to 0% immediately.",
    "verified_by": "principal-sre",
    "verification_timestamp": "2026-12-17T12:53:00Z",
    "created_at": "2026-12-17T12:53:00Z",
    "idempotency_key": "9119313e4563...",
    "hindsight_retention": {
      "status": "retained",
      "retained": true,
      "deduplicated": false,
      "retryable": false,
      "bank_id": "opsmind-incidents",
      "document_id": "incident-INC-2026-0413-9119313e4563",
      "items_count": 1,
      "error_detail": null
    }
  },
  "incident": { "id": "INC-2026-0413", "lifecycle_stage": "verified", "status": "resolved" },
  "feedback_saved": true,
  "learning_applied": true
}
```
> **Retryable Hindsight Failure:** If Hindsight fails during retention, `feedback_saved` is `true`, `learning_applied` is `false`, `hindsight_retention.status` is `"failed_retryable"`, and `retryable` is `true`. Call `POST /api/incidents/{incident_id}/feedback/{feedback_id}/retry-retention` to retry safely without duplicating feedback.

### B. `GET /api/incidents/{incident_id}/feedback` (`200 OK`)
Returns `{"incident_id": "...", "count": N, "items": [EngineerFeedbackRecord]}`.

### C. `GET /api/incidents/{incident_id}/investigations` (`200 OK`)
Returns `{"incident_id": "...", "count": N, "items": [InvestigationHistoryRecord]}` preserving original AI `IncidentAnalysisResponse` snapshots separately from engineer corrections.

### D. `PATCH /api/incidents/{incident_id}/lifecycle` (`200 OK`)
Body: `{"lifecycle_stage": "submitted | analyzed | under_investigation | resolved | verified", "notes": "optional string"}`. Transitioning to `"verified"` returns `400 Bad Request` unless verified successful feedback exists.

---

## 9. CORS, Security Headers & Rate Limiting Configuration

### Current Configuration (`app/main.py` & `app/core/config.py`)
- Wildcard `*` CORS is disabled. `CORSMiddleware` reads `CORS_ALLOWED_ORIGINS` (defaulting to local Vite/React/FastAPI dev origins `http://127.0.0.1:8000`, `http://localhost:8000`, `http://localhost:5173`, `http://127.0.0.1:5173`, `http://localhost:3000`, `http://127.0.0.1:3000`) with `allow_credentials=True`, `allow_methods=["GET", "POST", "PATCH", "OPTIONS"]`, `allow_headers=["Authorization", "Content-Type"]`.
- Every HTTP response sets `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, and `Permissions-Policy`.
- Sliding-window rate limiting enforces `RATE_LIMIT_REQUESTS_PER_MINUTE` (`120` default) across `/api/*` and `RATE_LIMIT_ANALYZE_PER_MINUTE` (`15` default) on `POST /api/incidents/{id}/analyze`. `/api/health` is exempt.
- **Phase 9 Public / Production Deployment Security (`APP_ENV=production` or `OPSMIND_REQUIRE_AUTH=true`):**
  - Read endpoints (`GET /api/incidents*`, `GET /api/analytics`, `GET /api/runbooks*`, `GET /api/memory/status`, `POST /api/memory/recall`) require Bearer authentication (`viewer`, `sre`, or `admin`), while local development (`APP_ENV=development`) keeps Guest demo mode active.
  - AI-consuming & incident-creation endpoints (`POST /api/incidents`, `POST /api/incidents/{id}/analyze`, `POST /api/memory/reflect`) require `sre` or `admin` in public/production mode.
  - When `APP_ENV=production` or `OPSMIND_RESTRICT_BANK_OVERRIDE=true`, arbitrary `bank_id` overrides outside `HINDSIGHT_BANK_ID` / `OPSMIND_ALLOWED_BANK_IDS` are rejected (`403`). Production mode also fails closed (`401`) if `OPSMIND_AUTH_SECRET` is unset.

### Phase 7 Auth, Analytics & Runbooks Schemas
- **`LoginRequest`**: `{"username": "oncall-sre", "role": "viewer | sre | admin", "passcode": "..."}` -> returns **`AuthTokenResponse`** (`access_token`, `token_type: "bearer"`, `expires_in_seconds`, `username`, `role`).
- **`AnalyticsResponse`** (`GET /api/analytics`): `generated_at`, `total_incidents`, `verified_resolutions`, `total_feedback_submissions`, `total_runbooks`, `severity_distribution`, `lifecycle_distribution`, `status_distribution`, `category_distribution`, `latency_metrics` (`avg_analysis_latency_ms`, `avg_cold_start_latency_ms`, `avg_memory_enabled_latency_ms`, `min_latency_ms`, `max_latency_ms`), `memory_utilization` (`total_investigations`, `memory_enabled_investigations`, `cold_start_investigations`, `memory_enabled_rate`, `avg_memories_retrieved`, `investigations_with_memory_hits`, `memory_hit_rate`, `successful_memory_retentions`, `failed_memory_retentions`, `pending_memory_retentions`), `token_usage` (`total_prompt_tokens`, `total_completion_tokens`, `total_tokens`, `avg_tokens_per_analysis`), `top_services`, `trends`.
- **`RunbookCreate`** (`POST /api/runbooks`): `{"incident_id": "INC-...", "title": "optional", "diagnostic_steps": [], "remediation_steps": [], "risks": [], "rollback_instructions": []}` -> returns **`RunbookRecord`** with `advisory_only: true`.

---

## 10. HTTP Error Codes & Error Response Formats

### Standard HTTP Error Format (`400`, `401`, `404`, `429`, `502`, `503`, `504`)
```json
{
  "detail": "Incident 'DOES-NOT-EXIST' not found."
}
```

### Pydantic Validation Error Format (`422 Unprocessable Entity`)
```json
{
  "detail": [
    {
      "type": "string_too_short",
      "loc": ["body", "title"],
      "msg": "String should have at least 5 characters",
      "input": "bad",
      "ctx": { "min_length": 5 }
    }
  ]
}
```

### Status Code Reference
| Code | Endpoint(s) | Cause |
| :--- | :--- | :--- |
| `400` | `/api/memory/*`, `/api/incidents/{id}/lifecycle`, `/api/runbooks` | Invalid `HINDSIGHT_BASE_URL`, jump to `verified` without verified feedback, or creating a runbook from an unverified incident |
| `401` | Protected endpoints & `/api/auth/login` | Missing/expired/invalid Bearer token or invalid role passcode |
| `403` | Protected write endpoints & `POST /api/memory/retain` | Insufficient role (`viewer` denied) or attempted bypass of verified feedback on `/api/memory/retain` |
| `404` | `/api/incidents/{id}*`, `/api/runbooks/{id}` | Incident, feedback, or runbook ID not found |
| `422` | `POST` & filtered `GET` endpoints | Request body or query parameter validation failure |
| `429` | `/api/*` | Sliding-window rate limit exceeded (includes `Retry-After` header) |
| `502` | `/api/memory/*` | Upstream Hindsight SDK operation failure |
| `503` | `/api/memory/*` | Hindsight not configured (`missing_configuration`) |

> **Important Graceful Degradation on `POST /api/incidents/{id}/analyze`:**
> Unlike `/api/memory/*`, `POST /api/incidents/{id}/analyze` **returns `200 OK` even if Groq or Hindsight fails or is unconfigured** (as long as the `incident_id` exists). In that case:
> - `structured_analysis` is `null`
> - `groq_llm.status` reports `"missing_configuration"`, `"invalid_api_key"`, `"timeout"`, `"rate_limited"`, `"connection_failed"`, or `"invalid_response"`
> - `hindsight_memory.status` reports `"missing_configuration"` or `"connection_failed"`
> - Deterministic `intake_summary` and `detected_signals` are still returned.

---

## 11. Loading, Empty-Memory & Service-Unavailable States

1. **Loading States:**
   - `POST /api/incidents/{id}/analyze` performs a live Hindsight recall + Groq LLM inference call (typically 1–5s; timeout `GROQ_TIMEOUT_SECONDS=30`). Show a non-blocking spinner and disable duplicate submit clicks while pending.
   - `POST /api/memory/reflect` triggers LLM reasoning inside Hindsight (can take several seconds).
2. **Empty-Memory States:**
   - `GET /api/memory/status` -> `connectivity_state: "connected"`, `records_count: 0`.
   - `POST /api/memory/recall` -> `count: 0`, `results: []`.
   - `POST /api/memory/reflect` -> returns explanatory message `"Memory bank '...' has no retained records yet..."` with `based_on_count: 0`.
   - `POST /api/incidents/{id}/analyze` -> `hindsight_memory.message` indicates `0 matching prior incident resolutions found` and `historical_memory_references[].source_type` is `"none"`.
3. **Service-Unavailable / Degraded States:**
   - Check `GET /api/health` (`integrations.groq_llm.status` and `integrations.hindsight_memory.status`) and `GET /api/memory/status` (`connectivity_state`):
     - `"missing_configuration"` -> prompt user to set `.env` variables.
     - `"invalid_api_key"` -> prompt user to verify `GROQ_API_KEY`.
     - `"rate_limited"` -> show cooldown/retry notice (Groq free tier: 10 RPM / 100 RPD / 8,000 TPM).
     - `"timeout"` / `"connection_failed"` -> show retry button and fallback deterministic triage signals.

---

## 12. Mapping of Frontend Pages to Backend Endpoints

| Frontend Page | Available Backend Endpoints | Status |
| :--- | :--- | :--- |
| **1. Overview** | `GET /api/health`, `GET /api/incidents` (`items` + `stats`) | **Fully Supported** |
| **2. Incident Analyzer** | `GET /api/incidents`, `GET /api/incidents/{id}`, `POST /api/incidents`, `POST /api/incidents/{id}/analyze` | **Fully Supported** |
| **3. Investigation History** | `GET /api/incidents?status=...&lifecycle_stage=...&severity=...&search=...`, `GET /api/incidents/{id}`, `GET /api/incidents/{id}/investigations`, `PATCH /api/incidents/{id}/lifecycle` | **Supported** (persisted in SQLite across restarts; CSV export & pagination pending) |
| **4. Memory Explorer** | `GET /api/memory/status`, `POST /api/memory/recall`, `POST /api/memory/reflect`, `POST /api/memory/retain` | **Fully Supported** |
| **5. Analytics** | `GET /api/analytics` | **Fully Supported** (SQLite-backed counts, latency, retention, memory utilization, tokens, trends) |
| **6. Runbooks** | `GET /api/runbooks`, `GET /api/runbooks/{runbook_id}`, `POST /api/runbooks` | **Fully Supported** (advisory-only runbooks created strictly from verified resolutions) |
| **7. Engineer Feedback & Learning** | `POST /api/auth/login`, `POST /api/incidents/{id}/feedback`, `GET /api/incidents/{id}/feedback`, `POST /api/incidents/{id}/feedback/{feedback_id}/retry-retention` | **Fully Supported** (SRE/Admin RBAC + idempotent retention to Hindsight on verified successful resolutions) |

---

## 13. Pending / Remaining Optional Capabilities

1. **Automated Runbook Execution:** Intentionally omitted by design (`advisory_only=true`); OpsMind AI never automatically executes remediation commands.
2. **Investigation History Pagination / Export:** Incidents, investigation snapshots, feedback, and runbooks persist across restarts in local SQLite (`SQLITE_DB_PATH`, default `data/opsmind.db`). Pagination (`limit`/`offset`) and CSV/JSON export endpoints remain optional future enhancements.
3. **Memory Listing / Deletion API:** `HindsightService` calls `list_memories()` internally for `records_count`, while `GET /api/memory/records` or `DELETE /api/memory/{id}` HTTP routes are omitted.

---

## 14. Exported OpenAPI Specification

The complete FastAPI OpenAPI 3.1 schema has been exported directly from `app.openapi()` to:
- [`openapi.json`](./openapi.json)

---

## 15. Example JavaScript `fetch` Requests

```javascript
const API_BASE = "http://127.0.0.1:8000/api";

async function apiRequest(path, options = {}) {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const msg = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail || res.status);
    throw new Error(`HTTP ${res.status}: ${msg}`);
  }
  return data;
}

// 1. Health Check
const health = await apiRequest("/health");

// 2. List & Filter Incidents
const incidents = await apiRequest("/incidents?severity=SEV-1&status=investigating");

// 3. Submit a New Incident
const created = await apiRequest("/incidents", {
  method: "POST",
  body: JSON.stringify({
    title: "Payments Worker Redis Timeout Spike",
    service: "payments-worker",
    environment: "production",
    severity: "SEV-1",
    symptoms: "Workers failing health checks due to Redis socket timeouts.",
    logs: "ERROR redis.TimeoutError: waiting_clients=94",
    reporter: "oncall-sre",
    blast_radius: "Delayed payment webhooks",
    tags: ["redis", "timeout"],
  }),
});

// 4. Analyze Incident (Memory-Enabled)
const analysisWithMemory = await apiRequest(`/incidents/${encodeURIComponent(created.id)}/analyze`, {
  method: "POST",
});

// 5. Analyze Incident (Cold-Start, Memory Disabled)
const coldStartAnalysis = await apiRequest(
  `/incidents/${encodeURIComponent(created.id)}/analyze?use_memory=false`,
  { method: "POST" }
);

// 6. Memory Status, Recall, Reflect, and Verified Retain
const memStatus = await apiRequest("/memory/status");

const recalled = await apiRequest("/memory/recall", {
  method: "POST",
  body: JSON.stringify({ query: "Redis timeout spike in worker pods", budget: "mid" }),
});

const reflection = await apiRequest("/memory/reflect", {
  method: "POST",
  body: JSON.stringify({ query: "Recurring timeout causes across worker services", budget: "low" }),
});

const retained = await apiRequest("/memory/retain", {
  method: "POST",
  body: JSON.stringify({
    incident_id: created.id,
    service: "payments-worker",
    severity: "SEV-1",
    symptoms: "Workers failing health checks due to Redis socket timeouts.",
    verified_root_cause: "Connection pool max_connections was exhausted after deploy.",
    verified_resolution: "Increased pool max_connections and added connection timeout jitter.",
    tags: ["redis", "timeout"],
  }),
});

// 7. Phase 5: Submit Engineer Feedback (Idempotent Retention to Hindsight when is_verified=true & outcome=successful)
const feedbackRes = await apiRequest(`/incidents/${encodeURIComponent(created.id)}/feedback`, {
  method: "POST",
  body: JSON.stringify({
    hypothesis_decision: "corrected",
    engineer_verified_root_cause: "Connection pool max_connections was exhausted after deploy.",
    actual_remediation: "Increased pool max_connections and added connection timeout jitter.",
    resolution_outcome: "successful",
    is_verified: true,
    supporting_evidence: ["Waiting clients surged to 128 in PgBouncer"],
    engineer_notes: "Verified stable for 30m post-deploy.",
    verified_by: "oncall-sre",
  }),
});

// 8. Phase 5: List Preserved AI Investigation Snapshots & Feedback History
const investigations = await apiRequest(`/incidents/${encodeURIComponent(created.id)}/investigations`);
const feedbackHistory = await apiRequest(`/incidents/${encodeURIComponent(created.id)}/feedback`);

// 9. Phase 7: Role Authentication, Analytics & Advisory Runbooks
const auth = await apiRequest("/auth/login", {
  method: "POST",
  body: JSON.stringify({ username: "oncall-sre", role: "sre", passcode: "sre-dev" }),
});
const authHeaders = { Authorization: `Bearer ${auth.access_token}` };

const analytics = await apiRequest("/analytics");
const runbook = await apiRequest("/runbooks", {
  method: "POST",
  headers: authHeaders,
  body: JSON.stringify({ incident_id: created.id }),
});
const runbooks = await apiRequest("/runbooks");
```
