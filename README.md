# OpsMind AI — The AI Incident Response Engineer That Never Forgets

OpsMind AI is a human-in-the-loop SRE/DevOps incident response platform built with **Python**, **FastAPI**, **SQLite**, **HTML/CSS/JavaScript**, **Groq LLM** (`groq`), and **Hindsight** (`hindsight-client`) persistent operational memory.

---

## 1. Problem Statement & Solution

### Problem
- **Institutional Amnesia:** Root causes and verified fixes disappear into Slack threads and closed tickets, forcing engineers and stateless AI bots to repeat generic troubleshooting steps on recurring incidents.
- **Knowledge Poisoning Risk:** Naive RAG systems ingest raw chats and unverified LLM guesses, amplifying hallucinations across future outages.
- **Unsafe Automation:** Auto-executing AI-suggested commands without human sign-off risks amplifying production downtime.

### Solution
OpsMind AI turns **engineer-verified, successful** incident resolutions into durable organizational memory while keeping AI hypotheses strictly separated from verified engineering truth:
1. Extracts deterministic multi-domain facts (`kubernetes`, `database`, `caching`, `networking`, `application`) before calling the LLM.
2. Recalls relevant verified incidents via Hindsight and prioritizes live observed telemetry whenever historical memories conflict.
3. Gates Hindsight retention strictly behind explicit engineer verification (`is_verified=true` + `resolution_outcome="successful"`) with content-hash idempotency.
4. Converts verified resolutions into human-reviewed **Advisory Runbooks** (`advisory_only=true` — zero auto-execution) and tracks live **Analytics** in SQLite.

---

## 2. System Architecture

```mermaid
flowchart LR
    UI["SRE Dashboard (HTML, CSS, Vanilla JS)"] -->|"Bearer Auth + REST"| API["FastAPI Backend (RBAC + Rate Limiter + CORS)"]
    API -->|"Deterministic Parse"| EX["Multi-Domain Evidence Extractor"]
    API <-->|"Incidents, AI Snapshots, Feedback, Runbooks"| DB[("SQLite WAL Storage (Single Worker)")]
    API <-->|"Recall / Retain / Reflect"| HS["Hindsight Persistent Memory (1.3.0)"]
    EX -->|"Observed Facts + Missing Evidence"| LLM["Groq LLM (openai/gpt-oss-20b)"]
    HS -->|"Untrusted Historical Evidence"| LLM
    LLM -->|"Validated Hypotheses, Risks & Rollback"| API
```

---

## 3. Technology Stack

| Layer | Technology |
| :--- | :--- |
| **Backend API** | Python 3.11+, FastAPI (`>=0.115.0`), Uvicorn (`>=0.32.0`), Pydantic v2 (`>=2.9.0`) |
| **Persistent Memory** | Official `hindsight-client` (`>=1.3.2`) — semantic, lexical, graph, temporal Recall & Reflect |
| **LLM Inference** | Official `groq` Python SDK (`>=1.7.0`), configurable `GROQ_MODEL` (default `openai/gpt-oss-20b`) |
| **Relational Persistence** | Local SQLite in WAL mode (`SQLITE_DB_PATH`, single application worker `--workers 1`) |
| **Security & Auth** | HMAC-SHA256 Bearer tokens, RBAC (`viewer`, `sre`, `admin`), sliding-window rate limiter, CORS allowlist |
| **Frontend UI** | Responsive dark SRE dashboard (`frontend/index.html`, `styles.css`, `app.js`) |
| **Container & CI** | Non-root `Dockerfile`, `.dockerignore`, GitHub Actions workflow ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) |

---

## 4. Hindsight Integration & Continuous Learning Workflow

```mermaid
flowchart TD
    S["1. Incident Submitted (submitted)"] --> C["2. Cold-Start Analysis (analyzed)"]
    C --> V{"3. SRE Verification Gate (POST /feedback)"}
    V -->|"Unverified, Rejected, or Failed"| N["Updated Lifecycle Only (NOT Retained)"]
    V -->|"is_verified=true AND outcome=successful"| R["4. Idempotent Hindsight Retain (verified)"]
    R --> RS["5. Cross-Restart Recall on Similar Incident B"]
    RS -->|"Validated Memory IDs + Live Evidence Priority"| M["6. Grounded Analysis + Advisory Runbook (RB-*)"]
```

- **Hindsight Operations Used:** `retain` (idempotent verified resolution storage), `recall` (semantic + lexical + graph retrieval with hallucinated-ID validation), and `reflect` (`include_facts=True` with tracked `based_on_count`).
- **Bank Isolation:** Production bank (`opsmind-incidents`), demo bank (`opsmind-demo`), and test banks (`opsmind-*-test-*`) remain strictly isolated; production `opsmind-incidents` is never auto-seeded.

---

## 5. Complete API Reference (All 20 OpenAPI Operations)

Contract source of truth: [`openapi.json`](openapi.json) and [`FRONTEND_API_CONTRACT.md`](FRONTEND_API_CONTRACT.md). Interactive docs: `/api/docs` and `/api/redoc`.

| Method | Path | Purpose | Local Dev Access | Public Mode Access (`OPSMIND_REQUIRE_AUTH=true`) |
| :--- | :--- | :--- | :--- | :--- |
| `POST` | `/api/auth/login` | Issue HMAC-SHA256 Bearer token for `viewer`, `sre`, `admin` | Public | Public (Passcode Verified) |
| `GET` | `/api/auth/me` | Return authenticated user identity & role | Bearer Auth | Bearer Auth |
| `GET` | `/api/health` | Backend liveness & Groq / Hindsight status | Public | Public (Probe Exempt) |
| `GET` | `/api/incidents` | List/filter incidents + portfolio KPI stats | Guest / Bearer | `viewer`, `sre`, `admin` |
| `POST` | `/api/incidents` | Submit new incident to SQLite | Guest / Bearer | `sre`, `admin` |
| `GET` | `/api/incidents/{incident_id}` | Fetch single incident details | Guest / Bearer | `viewer`, `sre`, `admin` |
| `PATCH` | `/api/incidents/{incident_id}/lifecycle` | Transition lifecycle stage (`verified` gated) | `sre`, `admin` | `sre`, `admin` |
| `POST` | `/api/incidents/{incident_id}/analyze` | Evidence extraction + optional Recall + Groq analysis | Guest / Bearer | `sre`, `admin` |
| `GET` | `/api/incidents/{incident_id}/investigations` | List preserved original AI snapshots | Guest / Bearer | `viewer`, `sre`, `admin` |
| `POST` | `/api/incidents/{incident_id}/feedback` | Save feedback & idempotently retain verified fixes | `sre`, `admin` | `sre`, `admin` |
| `GET` | `/api/incidents/{incident_id}/feedback` | List engineer feedback records & retention state | Guest / Bearer | `viewer`, `sre`, `admin` |
| `POST` | `/api/incidents/{incident_id}/feedback/{feedback_id}/retry-retention` | Safely retry failed Hindsight retention | `sre`, `admin` | `sre`, `admin` |
| `GET` | `/api/memory/status` | Live Hindsight connectivity & bank record count | Guest / Bearer | `viewer`, `sre`, `admin` |
| `POST` | `/api/memory/retain` | Retain verified resolution (blocked unless verified in SQLite) | `sre`, `admin` | `sre`, `admin` |
| `POST` | `/api/memory/recall` | Semantic/lexical/graph memory retrieval | Guest / Bearer | `viewer`, `sre`, `admin` |
| `POST` | `/api/memory/reflect` | Synthesize cross-incident lessons | Guest / Bearer | `sre`, `admin` |
| `GET` | `/api/analytics` | SQLite operational, retention, latency & token metrics | Guest / Bearer | `viewer`, `sre`, `admin` |
| `GET` | `/api/runbooks` | List persisted advisory runbooks | Guest / Bearer | `viewer`, `sre`, `admin` |
| `GET` | `/api/runbooks/{runbook_id}` | Fetch single advisory runbook | Guest / Bearer | `viewer`, `sre`, `admin` |
| `POST` | `/api/runbooks` | Create advisory runbook from verified incident | `sre`, `admin` | `sre`, `admin` |

*(Additionally, `GET /` serves the dashboard HTML and `/static/*` serves frontend assets.)*

---

## 6. Installation & Startup Instructions

1. **Create & activate virtual environment:**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   # macOS / Linux: source .venv/bin/activate
   ```
2. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```
3. **Create `.env` from `.env.example` (never commit `.env`):**
   ```bash
   cp .env.example .env
   ```
4. **Configure Groq & Hindsight:**
   - **Groq Free Tier:** Generate `gsk_...` at [https://console.groq.com/keys](https://console.groq.com/keys).
   - **Hindsight Cloud:** Generate `hs_...` at [https://ui.hindsight.ai](https://ui.hindsight.ai) (`HINDSIGHT_BASE_URL=https://api.hindsight.ai`), **or** run Hindsight locally via Docker (`http://localhost:8888`).
5. **Run locally (single worker for SQLite):**
   ```bash
   uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
   ```
   - Dashboard: [http://127.0.0.1:8000](http://127.0.0.1:8000)
   - Swagger UI: [http://127.0.0.1:8000/api/docs](http://127.0.0.1:8000/api/docs)

---

## 7. Environment Variable Reference

| Variable | Default | Description |
| :--- | :--- | :--- |
| `APP_NAME` / `APP_ENV` | `OpsMind AI` / `development` | Application label and runtime environment (`development` or `production`) |
| `APP_HOST` / `APP_PORT` / `LOG_LEVEL` | `127.0.0.1` / `8000` / `INFO` | Uvicorn bind configuration and logging level |
| `SQLITE_DB_PATH` | `data/opsmind.db` | Local SQLite database file path (`/app/data/opsmind.db` in Docker) |
| `GROQ_API_KEY` / `GROQ_MODEL` / `GROQ_TIMEOUT_SECONDS` | *(required)* / `openai/gpt-oss-20b` / `30` | Groq credentials, model selection (with automatic fallback), and HTTP timeout |
| `HINDSIGHT_BASE_URL` / `HINDSIGHT_API_KEY` | *(required)* | Hindsight Cloud or local endpoint (`api_key` optional only for local hosts) |
| `HINDSIGHT_BANK_ID` / `HINDSIGHT_TIMEOUT_SECONDS` | `opsmind-incidents` / `30` | Persistent Hindsight bank ID and SDK timeout |
| `CORS_ALLOWED_ORIGINS` | Local `8000/5173/3000` origins | Comma-separated allowlisted CORS origins (wildcard `*` disabled) |
| `OPSMIND_AUTH_SECRET` | *(ephemeral in dev; required in prod)* | HMAC-SHA256 signing secret; production fails closed if unset |
| `OPSMIND_VIEWER_PASSCODE` / `OPSMIND_SRE_PASSCODE` / `OPSMIND_ADMIN_PASSCODE` | Dev fallbacks (`*-dev`); *(required in prod)* | Role passcodes; production mode disables dev fallbacks and fails closed |
| `OPSMIND_TOKEN_TTL_SECONDS` | `28800` | Bearer token lifetime in seconds (8 hours default) |
| `OPSMIND_REQUIRE_AUTH` | `false` (`true` in `production`) | Enforces Bearer auth on reads, recall, and AI endpoints |
| `OPSMIND_RESTRICT_BANK_OVERRIDE` / `OPSMIND_ALLOWED_BANK_IDS` | `false` (`true` in `production`) / `""` | Restricts `?bank_id=` / `bank_id` overrides (`403` outside allowlist) |
| `RATE_LIMIT_REQUESTS_PER_MINUTE` / `RATE_LIMIT_ANALYZE_PER_MINUTE` | `120` / `15` | Sliding-window RPM limits (`/api/health` exempt) |

---

## 8. Authentication Roles

- **Guest (Local Development Only when `OPSMIND_REQUIRE_AUTH=false`):** Read dashboards, run local demo analyses/recall, and view analytics/runbooks. Blocked from verification mutations (`401`). Disabled automatically when `APP_ENV=production`.
- **`viewer`:** Read-only Bearer session (`GET /incidents*`, `GET /analytics`, `GET /runbooks*`, `GET /memory/status`, `POST /memory/recall`). Denied (`403`) on AI-consuming endpoints (`/analyze`, `/reflect` in public mode) and all mutations.
- **`sre` & `admin`:** Authorized to submit verification feedback, transition lifecycle stages, trigger AI analyses/reflection, create advisory runbooks, and retain SQLite-verified fixes.

---

## 9. Demonstration Instructions

See [`DEMO_GUIDE.md`](DEMO_GUIDE.md) and [`HACKATHON_PITCH.md`](HACKATHON_PITCH.md) for the complete stage guide and 3-minute script.

```powershell
# 1. Prepare isolated demo DB (data/opsmind_demo.db) & isolated bank (opsmind-demo)
.\.venv\Scripts\python.exe scripts/prepare_demo.py --reset --full

# 2. Start isolated demo server (single worker)
$env:SQLITE_DB_PATH = "data/opsmind_demo.db"
$env:HINDSIGHT_BANK_ID = "opsmind-demo"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1

# 3. Verify backend, Groq, Hindsight, SQLite, auth, and demo incidents
.\.venv\Scripts\python.exe scripts/verify_demo.py --base-url http://127.0.0.1:8000 --expected-bank opsmind-demo
```

---

## 10. Verified Test Results

Full details are documented in [`TEST_REPORT.md`](TEST_REPORT.md). Verified results against our latest codebase (all exit codes `0`):

- **Phase 9 Public Security & Demo Guards (`tests/test_phase9_public_security.py`):** Passed — verified `APP_ENV=production` fails closed without `OPSMIND_AUTH_SECRET`, blocks unauthenticated reads/AI (`401`), blocks `viewer` on `/analyze` and `/reflect` (`403`), blocks rogue `bank_id` overrides (`403`), and blocks `prepare_demo.py` from targeting `opsmind-incidents` / `opsmind.db`.
- **Phase 8 Deterministic Suite (`tests/test_phase8_deterministic.py`):** Passed — `20/20` OpenAPI parity against `openapi.json`, expired/tampered JWT rejection (`401`), direct `/api/memory/retain` arbitrary-text anti-bypass (`403`), `6`-thread concurrent duplicate feedback producing `1` DB record + `1` retain call (`0` lock errors), graceful degradation across AI/memory failures, `/analyze` `429` rate limit, and `0` secret patterns across `44` non-`.env` files.
- **Phase 7 Security, Analytics & Runbooks (`tests/test_phase7_security_and_apis.py`):** Passed — RBAC, Analytics SQLite aggregation, Advisory Runbooks persistence across restart, CORS allow/deny, `429` rate limiting.
- **Phase 8 Live End-to-End Learning (`tests/test_phase8_e2e_live.py`, bank `opsmind-p8-e2e-4b258e4b`):** Passed — Incident A (`3765 ms`, `1931` tokens) verified & retained -> restart -> differently worded Incident B Cold-Start (`2670 ms`, `1651` tokens, `70%`) vs. Memory-Enabled (`4933 ms`, `3005` tokens, `retrieved=6`, `validated=5`, `80%`) -> `RB-2026-001` (`advisory_only=True`) -> Analytics (`total_incidents=8`, `hit_rate=1.0`).
- **Live Demo Prep & Readiness (`scripts/prepare_demo.py --reset --full` + `scripts/verify_demo.py`):** Passed (`ALL_DEMO_READINESS_CHECKS_PASSED`) on `opsmind-demo` (`records=7`), while `opsmind-incidents` remains verified clean at `0` records.
- **Frontend JS Check (`node --check frontend/js/app.js`):** Passed (`0` syntax errors).

---

## 11. Deployment Readiness, Free-Tier Comparison & Docker CI

Container config enforces `--workers 1`, non-root execution (`USER opsmind`), `/app/data/opsmind.db` volume mount, and `/api/health` `HEALTHCHECK`.

| Platform | Free Tier Fit | SQLite Persistence Behavior | Single-Worker Compatibility |
| :--- | :--- | :--- | :--- |
| **Render (Free Web Service)** | Good for live UI/API demos; sleeps after inactivity | **Ephemeral disk** on free tier (resets SQLite on redeploy; upgrade to disk or external Postgres for durability) | Supported (`--workers 1`) |
| **Hugging Face Spaces (Docker CPU Basic)** | Free 16 GB RAM CPU Basic; set `PORT=7860` | **Ephemeral local storage** unless paid persistent storage is enabled | Supported (`--workers 1`) |
| **Fly.io (Micro-VM + Volume)** | Small VM + persistent `/app/data` volume possible (trial/credit-card verification required) | **Persistent volume supported** for `/app/data/opsmind.db` across container restarts | Supported (`--workers 1`) |

- **Local Docker Blocker & CI Verification Plan:** Docker CLI/Desktop is not installed on this Windows host, so container build/runtime verification is scheduled via GitHub Actions in [`.github/workflows/ci.yml`](.github/workflows/ci.yml) (`deterministic-backend-and-security` + `docker-container-verification` building `Dockerfile`, asserting non-root `uid != 0`, verifying `/app/.env` absence, and testing SQLite volume persistence across container replacement).

---

## 12. Security & Deployment Limitations

1. **Single-Worker SQLite Architecture:** `IncidentService._feedback_lock` (`RLock`) and SQLite WAL mode assume a single Uvicorn worker (`--workers 1`); multi-worker/multi-replica deployments require external PostgreSQL + distributed locks.
2. **In-Memory Rate Limiter:** `SlidingWindowRateLimiter` resets on container restart and does not share counters across replicas.
3. **Production Secret Requirements:** `APP_ENV=production` fails closed on auth unless `OPSMIND_AUTH_SECRET`, `OPSMIND_VIEWER_PASSCODE`, `OPSMIND_SRE_PASSCODE`, and `OPSMIND_ADMIN_PASSCODE` are explicitly provisioned.
4. **Mobile Analytics Layout Note:** A minor horizontal scrollbar was observed on the Analytics view at `390x844` mobile width; documented for frontend teammate coordination in [`RELEASE_CHECKLIST.md`](RELEASE_CHECKLIST.md).

---

## 13. Team Contributions

| Team Member | Ownership Area | Key Contributions |
| :--- | :--- | :--- |
| **[Backend, AI & Memory Engineer — Name Placeholder]** | FastAPI Backend, Hindsight & Groq Integrations, Security, Persistence & DevOps | Implemented Phases 1–10.1 backend architecture, SQLite store, multi-domain evidence extraction, Groq structured triage, Hindsight persistent learning + anti-bypass verification, RBAC auth, Analytics & Runbooks APIs, rate limiting, `Dockerfile`, CI workflow, demo automation, and test suites (`tests/test_*`) |
| **[Frontend & UX Engineer — Name Placeholder]** | Dashboard UI & Client Workflow Design | Built responsive 6-section dark SRE/DevOps dashboard layout and UI components (`frontend/index.html`, `frontend/css/styles.css`, `frontend/js/app.js`), integrated against `FRONTEND_API_CONTRACT.md` and `openapi.json` |
