# OpsMind AI — Phase 8 Final Test Report

**Report Date:** 2026-12-17
**Application Version:** `0.1.0`
**Target Workspace:** OpsMind AI Unified Repository Root
**Scope:** End-to-end backend API, security/RBAC, OpenAPI parity, live Hindsight + Groq learning workflow, SQLite concurrency/restart persistence, Docker readiness, and frontend coordination audit.

---

## 1. Execution Summary (Post-Final Code Edit)

All deterministic and Phase 8 live end-to-end tests below ran **after** the final backend code edits ([app/api/routes/memory.py](app/api/routes/memory.py), [app/db/sqlite_store.py](app/db/sqlite_store.py), [app/services/incident_service.py](app/services/incident_service.py)).

| Suite / Check | Command | Scope & Isolation | Exit Code | Status |
| :--- | :--- | :--- | :---: | :--- |
| **Phase 8 Deterministic Verification** | `.venv\Scripts\python.exe tests/test_phase8_deterministic.py` | Live `app.openapi()` vs `openapi.json` (20 ops), auth/RBAC, expired tokens, `APP_ENV=production` fail-closed, `/api/memory/retain` anti-bypass, 6-thread concurrent duplicate feedback, `/analyze` rate limits, Groq/Hindsight degradation, Dockerfile/secret hygiene (`43` files) | `0` | **PASSED** |
| **Phase 7 Security, Analytics & Runbooks** | `.venv\Scripts\python.exe tests/test_phase7_security_and_apis.py` | Temp SQLite DB + mocks: RBAC `401`/`403`, unverified runbook `400`, SQLite restart persistence, Analytics aggregation, CORS allow/deny, `429` general rate limit, secret scan (`43` files) | `0` | **PASSED** |
| **Phase 4 & 5 Deterministic Regressions** | `.venv\Scripts\python.exe -c "from tests.test_phase4_engine import run_deterministic_unit_tests; from tests.test_phase5_learning import run_deterministic_phase5_tests; run_deterministic_unit_tests(); run_deterministic_phase5_tests()"` | Multi-domain extraction across all 6 synthetic categories, hallucinated memory ref rejection, lifecycle gate, rejected/unverified/failed remediation gates, retryable retention failure, idempotent replay | `0` | **PASSED** |
| **Phase 8 Live E2E Learning Workflow** | `.venv\Scripts\python.exe tests/test_phase8_e2e_live.py` | Isolated temp SQLite DB + isolated Hindsight bank `opsmind-p8-e2e-4b258e4b` + live Groq `openai/gpt-oss-20b` (`BypassSandbox: true`; bank deleted on completion) | `0` | **PASSED** |
| **Production Bank Cleanliness Check** | `.venv\Scripts\python.exe -c "...get_memory_explorer_status()"` | Live read-only check on configured `HINDSIGHT_BANK_ID=opsmind-incidents` | `0` | **PASSED** (`connected`, `0` records) |
| **Frontend JS Syntax Check** | `node --check frontend/js/app.js` | ES syntax validation across frontend bundle (`frontend/` unmodified in Phase 8) | `0` | **PASSED** |
| **Docker CLI & Container Verification** | `Get-Command docker; docker --version; docker info` | Attempted local Docker image build & container verification | `1` | **BLOCKED** (Docker CLI/Engine not installed on host) |

> **Prior Phase 7 Runs (Pre-Final 3-File Concurrency/Anti-Bypass Edit):**
> Live Hindsight suite (`tests/test_hindsight_integration.py`, exit `0`), full live Phase 5 learning suite (`tests/test_phase5_learning.py`, exit `0`), full live Phase 4 suite across all 6 synthetic incidents (`tests/test_phase4_engine.py`, exit `0`), and live Playwright/webview browser verification (`http://127.0.0.1:8000` via browser subagent) passed during Phase 7 before the final concurrency lock and `/api/memory/retain` payload-matching hardening edits.

---

## 2. Detailed Test Cases

### A. Phase 8 Deterministic Backend & Security (`tests/test_phase8_deterministic.py`)

| ID | Test Case | Expected Result | Actual Result | Status |
| :--- | :--- | :--- | :--- | :--- |
| `P8-API-01` | Live FastAPI `app.openapi()` vs `openapi.json` parity | Exact match across all HTTP method + path pairs (`20` operations) | Exact match across all `20` operations | **PASS** |
| `P8-API-02` | Valid & invalid request payloads across `/incidents`, `/runbooks`, `/memory/*`, `/analytics` | `422` on invalid `IncidentCreate`; `404` on unknown `INC-*` / `RB-*`; `200`/`201` on valid payloads | `422` / `404` / `200` / `201` observed as expected | **PASS** |
| `P8-SEC-01` | Missing Bearer token, malformed token, tampered HMAC signature, expired token (`exp < now`) | HTTP `401 Unauthorized` on `/api/auth/me` and protected endpoints | HTTP `401` returned on all 4 failure modes | **PASS** |
| `P8-SEC-02` | Insufficient role (`viewer` token) on mutations (`PATCH /lifecycle`, `POST /feedback`, `POST /retry-retention`, `POST /memory/retain`, `POST /runbooks`) | HTTP `403 Forbidden` | All 5 mutation endpoints returned `403` for `viewer` | **PASS** |
| `P8-SEC-03` | Production mode fail-closed (`APP_ENV=production` with role passcodes unset) | `POST /api/auth/login` rejects dev fallback passcodes (`viewer-dev`, `sre-dev`, `admin-dev`) with `401`; succeeds only with configured `OPSMIND_SRE_PASSCODE` | All 3 dev fallback passcodes returned `401` in production mode; configured secret returned `200` | **PASS** |
| `P8-SEC-04` | Direct `/api/memory/retain` anti-bypass enforcement | Blocks unverified incidents (`403`) AND blocks arbitrary root-cause/remediation text even when targeting an already `verified` incident (`403`); permits only exact match against SQLite verified feedback (`201`) | Arbitrary payload rejected with `403`; SQLite-matched payload returned `201` | **PASS** |
| `P8-CONC-01` | 6-thread concurrent duplicate feedback submission (`ThreadPoolExecutor(max_workers=6)`) | Zero SQLite lock/Integrity errors; strictly `1` persisted row and `1` Hindsight retain call | `1` response `201`, `5` idempotent replays `200`, `retain_calls=1`, DB row `count=1` | **PASS** |
| `P8-RES-01` | Graceful AI/Memory failure handling (`missing_configuration`, `invalid_api_key`, `rate_limited`, `timeout`, `connection_failed`) | `POST /api/incidents/{id}/analyze` returns `200` with deterministic `observed_evidence` and explicit integration error status | All 5 failure modes returned `200` with exact `groq_llm.status` / `hindsight_memory.status` and observed evidence | **PASS** |
| `P8-RL-01` | Sliding-window rate limit on `/api/incidents/{id}/analyze` (`RATE_LIMIT_ANALYZE_PER_MINUTE=2`) & `/api/health` exemption | 3rd `/analyze` call within 60s returns `429` + `Retry-After`; `/api/health` remains `200` | 3rd `/analyze` returned `429` with `Retry-After`; `/api/health` returned `200` | **PASS** |
| `P8-HYG-01` | Static Docker/Git hygiene & secret scan across `Dockerfile`, `.dockerignore`, `.gitignore`, `app/`, `frontend/`, `tests/`, docs | Non-root user, persistent `/app/data/opsmind.db`, secret files excluded, `0` leaked API key patterns | Verified `USER opsmind`, `HEALTHCHECK`, exclusions present; `43` files scanned with `0` secret matches | **PASS** |

---

### B. Complete Live End-to-End Learning, Runbooks & Analytics (`tests/test_phase8_e2e_live.py`)

Isolated bank: `opsmind-p8-e2e-4b258e4b` (deleted during cleanup). Model used: `openai/gpt-oss-20b`.

| Step | Action | Actual Observed Result | Status |
| :--- | :--- | :--- | :--- |
| `E2E-01` | Submit Incident A (`billing-queue-worker`, `SEV-1` RabbitMQ channel exhaustion) | Created `INC-2026-0413` (`201`) | **PASS** |
| `E2E-02` | Cold-start analysis on Incident A (`use_memory=false`) | Completed (`200`); `latency=3765 ms`, `total_tokens=1931` | **PASS** |
| `E2E-03` | Submit SRE-verified correction + Hindsight retention (`hypothesis_decision="corrected"`, `is_verified=True`, `resolution_outcome="successful"`) | Retained (`status="retained"`, `doc=incident-INC-2026-0413-753b7fd62997`); lifecycle -> `verified` | **PASS** |
| `E2E-04` | Restart FastAPI backend on same SQLite DB file | `INC-2026-0413` persisted as `verified` | **PASS** |
| `E2E-05` | Submit differently worded Incident B (`notification-dispatcher`, `SEV-1` AMQP `channel_max` during retry storms) | Created `INC-2026-0414` (`201`) | **PASS** |
| `E2E-06` | Cold-start analysis on Incident B (`use_memory=false`) | `latency=2670 ms`, `total_tokens=1651`; top hypothesis (`70%`): general channel leak inference | **PASS** |
| `E2E-07` | Memory-enabled analysis on Incident B (`use_memory=true&bank_id=opsmind-p8-e2e-4b258e4b`) | `latency=4933 ms`, `total_tokens=3005`, `retrieved_memory_count=6`, `validated_memory_count=5`; top hypothesis confidence rose to `80%` identifying unclosed retry-loop AMQP channel root cause with validated `hindsight_memory` reference | **PASS** |
| `E2E-08` | Create Advisory Runbook from verified Incident A (`POST /api/runbooks`) | Created `RB-2026-001` (`201 Created`, `advisory_only=True`, `category=application`) | **PASS** |
| `E2E-09` | Verify `GET /api/analytics` against actual SQLite records | `total_incidents=8`, `verified_resolutions=5`, `total_runbooks=1`, `successful_memory_retentions=1`, `avg_analysis_latency_ms=3789.3`, `avg_cold_start_latency_ms=3217.5`, `avg_memory_enabled_latency_ms=4933.0`, `memory_hit_rate=1.0`, `total_tokens=6587` | **PASS** |
| `E2E-10` | Clean up isolated Hindsight bank | Deleted `opsmind-p8-e2e-4b258e4b`; production bank `opsmind-incidents` verified still at `0` records | **PASS** |

---

## 3. Performance Measurements

From `tests/test_phase8_e2e_live.py` (Groq `openai/gpt-oss-20b` + Hindsight Cloud):

- **Cold-start AI Analysis (Incident A):** `3765 ms`, `1931` total tokens
- **Cold-start AI Analysis (Incident B):** `2670 ms`, `1651` total tokens (mean cold-start: `3217.5 ms`)
- **Memory-enabled AI Analysis (Incident B, 6 recalled / 5 validated):** `4933 ms`, `3005` total tokens
- **Overall Average Analysis Latency (3 runs):** `3789.3 ms`
- **Combined Session Token Usage (3 analyses):** `6587` total tokens (~`2196` tokens/analysis average)
- **Quota Respect:** Live multi-call analyses paced with `25s` cooldowns cleanly stayed within Groq free-tier limits (`8,000 TPM` / `10 RPM`) with zero `429` errors.
- **SQLite Concurrency:** WAL mode (`PRAGMA journal_mode = WAL`), `PRAGMA busy_timeout = 10000`, `30.0s` connection timeout, and `IncidentService._feedback_lock` handled 6 concurrent identical submissions with zero locking errors and zero duplicate retentions.

---

## 4. Access Posture & Security Limitations

1. **Public Read / Analysis Endpoints vs. RBAC-Protected Writes (Intentional MVP Trade-off):**
   - `GET /api/incidents*`, `POST /api/incidents`, `POST /api/incidents/{id}/analyze`, `POST /api/memory/recall`, `POST /api/memory/reflect`, `GET /api/analytics`, and `GET /api/runbooks*` do **not** require a Bearer token so the Guest dashboard works out-of-the-box and incident logs/recall remain accessible to triage operators.
   - All verification/persistence/learning state transitions (`PATCH /lifecycle`, `POST /feedback`, `POST /retry-retention`, `POST /memory/retain`, `POST /runbooks`) strictly require an `sre` or `admin` Bearer token (`401`/`403` enforced).
   - **Limitation:** In multi-tenant or public production deployments where incident logs contain PII/secrets or anonymous LLM usage could exhaust Groq quotas, read/analyze routes should additionally require at least `viewer` Bearer authentication.
2. **In-Memory Rate Limiter:**
   - `SlidingWindowRateLimiter` tracks requests per process memory; limits reset on container restart and are not shared across multiple horizontal workers/replicas.
3. **Development Fallback Passcodes:**
   - When `APP_ENV != "production"` and `OPSMIND_*_PASSCODE` env vars are unset, dev passcodes (`viewer-dev`, `sre-dev`, `admin-dev`) apply. Production deployments **must** set `APP_ENV=production`, a persistent `OPSMIND_AUTH_SECRET`, and strong passcodes (verified fail-closed in `P8-SEC-03`).
4. **Incident Logs & Memory Treated as Untrusted Data:**
   - System prompts delimit untrusted log/memory text, frontend renders dynamic fields via `escapeHtml()`, SQLite uses parameterized queries (`?`), and runbooks carry `advisory_only=True` without command execution.

---

## 5. Deployment & Coordination Blockers

1. **Docker Build & Runtime Not Executed (Host Blocker):**
   - Docker CLI/Desktop is not installed on the current Windows host (`docker` command not found; `C:\Program Files\Docker\Docker\Docker Desktop.exe` absent). Container build, non-root `USER opsmind` runtime verification, `/app/data` volume persistence across container replacement, and image-secret checks could not be executed locally and must run on a machine/CI runner with Docker Engine installed.
2. **Local Git Repository Not Initialized:**
   - Workspace root has no `.git` directory yet, preventing direct branch inspection/diffing against remote teammate branches.
3. **Frontend Mobile Viewport Note (`390x844`):**
   - Per Phase 7 live browser testing, `#section-analytics` exhibited a horizontal scrollbar at `390px` width (while `#section-overview` stacked without overflow). Left unmodified in Phase 8 per frontend-coordination constraint.
