# OpsMind AI — Hackathon Live Demonstration Guide

This guide provides exact commands, walkthrough steps, expected outputs, troubleshooting, and an offline fallback plan using the isolated demonstration SQLite database (`data/opsmind_demo.db`) and isolated Hindsight memory bank (`opsmind-demo`).

> **Safety Guarantee:** Both `scripts/prepare_demo.py` and this guide strictly target `opsmind-demo` and `data/opsmind_demo.db`. They never modify `.env`, `data/opsmind.db`, or the main `opsmind-incidents` bank.

---

## 1. Prerequisites & Environment Check

Ensure `.env` is configured locally with valid `GROQ_API_KEY`, `HINDSIGHT_BASE_URL`, and `HINDSIGHT_API_KEY`, and that `APP_ENV=development` (default for local demo mode).

Activate the virtual environment:

```powershell
.\.venv\Scripts\Activate.ps1
```

---

## 2. Prepare Isolated Demonstration Data

Choose one of two preparation modes:

- **Option A — Stage-Ready Live Comparison (`--reset`):**
  Seeds **Incident A** (`INC-2026-0413`, `payments-grpc-edge`, cold-start analyzed, engineer-verified correction retained in `opsmind-demo`), restarts the FastAPI app on `data/opsmind_demo.db`, and submits **Incident B** (`INC-2026-0414`, `fulfillment-rpc-dispatcher`) un-analyzed so you can run Cold-Start vs. Memory-Enabled analysis live in front of judges.
  ```powershell
  .\.venv\Scripts\python.exe scripts/prepare_demo.py --reset
  ```

- **Option B — Pre-Seeded Complete Demo (`--reset --full`):**
  Runs Option A **plus** Incident B cold-start vs. memory-enabled comparison, creates Advisory Runbook `RB-2026-001`, and populates Analytics. Ideal when you want pre-cached Investigation History and Analytics ready to inspect immediately.
  ```powershell
  .\.venv\Scripts\python.exe scripts/prepare_demo.py --reset --full
  ```

---

## 3. Exact Startup & Readiness Verification Commands

**Terminal 1 — Start the OpsMind AI demo server (isolated DB & Hindsight bank):**

```powershell
$env:SQLITE_DB_PATH = "data/opsmind_demo.db"
$env:HINDSIGHT_BANK_ID = "opsmind-demo"
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

**Terminal 2 — Run automated readiness checks:**

```powershell
.\.venv\Scripts\python.exe scripts/verify_demo.py --base-url http://127.0.0.1:8000 --expected-bank opsmind-demo
```

**Expected Verification Output:**
- `[PASS] Authentication Readiness (/api/auth/login + /api/auth/me -> sre)`
- `[PASS] Backend Availability (version=0.1.0, env=development)`
- `[PASS] Groq Connectivity (Connected to Groq API (active model 'openai/gpt-oss-20b' ...))`
- `[PASS] Hindsight Connectivity (bank=opsmind-demo, version=1.3.0, records=7)`
- `[PASS] SQLite Availability (total_incidents=8, verified=5, runbooks=1)`
- `[PASS] Demo Incident A verified & retained (INC-2026-0413)`
- `[PASS] Demo Incident B ready (INC-2026-0414, ...)`
- `ALL_DEMO_READINESS_CHECKS_PASSED`

Open the dashboard at: **http://127.0.0.1:8000/**

---

## 4. Step-by-Step Live Demonstration Flow (~3 Minutes)

1. **Operations Overview & Live Health (`Overview`):**
   - Point out `API Healthy · v0.1.0`, `FastAPI Core & SQLite · Online`, `Groq LLM · connected` (`openai/gpt-oss-20b`), and `Hindsight Memory · connected` (`1.3.0`, bank `opsmind-demo`).
   - Click **Sign In** in the sidebar -> Handle `demo-sre`, Role `sre`, Passcode `sre-dev`. Badge updates to `demo-sre (sre)`.
2. **Show Past Incident & Verified Learning (`Incident Analyzer` -> `INC-2026-0413`):**
   - Open `INC-2026-0413` (`Payments gRPC Edge HTTP 502 Spike After Headless Pod Rotation`).
   - Highlight the **Engineer Verification & Feedback** record: original AI hypothesis (`ai_hypothesis_unverified`) was corrected by an SRE (`JVM InetAddress cached the terminated headless pod IP 10.42.18.44 indefinitely...`), `Explicitly Verified` was checked, and Hindsight retained `incident-INC-2026-0413-*` cleanly.
3. **Live Cold-Start vs. Memory-Enabled Comparison (`Incident Analyzer` -> `INC-2026-0414`):**
   - Switch to `INC-2026-0414` (`Fulfillment Dispatcher Socket Timeouts After Kubernetes Replica Recycle`), noting **different service name, logs, and wording** (no literal mention of `Java`, `InetAddress`, or `10.42.18.44`).
   - Show **Cold-Start (`use_memory=false`)** vs. **Memory-Enabled (`use_memory=true`)** side-by-side (or click **Run Both & Compare**, waiting ~25s if running both live under Groq free tier).
   - **Expected Observable Result:**
     - **Cold-Start B:** Generic DNS/endpoint caching hypothesis without organizational history (`retrieved=0`).
     - **Memory-Enabled B:** Hindsight recalls Incident A (`retrieved=7`, `validated=2`), pinning the root cause specifically to **`JVM DNS cache / InetAddress retaining the terminated pod IP`** with validated `hindsight_memory` references and actionable `-Dsun.net.inetaddr.ttl=15` remediation.
4. **Strict Separation of AI Guesses vs. Engineer Truth (`Investigation History`):**
   - Open `INC-2026-0413` in **Investigation History**: show preserved original AI snapshot (`Original AI Snapshots`) side-by-side with `Engineer Corrections & Verification`. Emphasize: AI never overwrites engineer truth and never retains unverified guesses.
5. **Advisory Runbooks (`Runbooks`):**
   - Open `Runbooks`, show `RB-2026-001` (or create one live from `INC-2026-0413` if Option A was used). Show the `Advisory Only — No Auto-Execute` badge, diagnostic steps, risks, and rollback instructions.
6. **Live SQLite Metrics (`Analytics`):**
   - Open `Analytics`: inspect real counts (`Total Incidents: 8`, `Verified Resolutions: 5`, `Retained: 1`, `Total Runbooks: 1`, `Avg Analysis Latency`, `Memory Hit Rate: 100%`, `Total Tokens`, and daily trend rows).
7. **Memory Synthesis (`Memory Explorer`):**
   - Run a **Recall** query (`stale endpoint cache after pod rotation`) or **Reflect** query (`How should JVM services prevent stale pod IPs in Kubernetes?`) to inspect Hindsight retrieval and `based_on_count`.

---

## 5. Troubleshooting

| Issue | Likely Cause | Fix |
| :--- | :--- | :--- |
| `HTTP 401` on Feedback / Runbooks | Session not signed in or token expired | Click **Sign In** in sidebar -> Role `sre`, passcode `sre-dev`. |
| `HTTP 403` on Feedback / Runbooks | Signed in as `viewer` | Switch role to `sre` or `admin`. |
| `groq_llm.status = "rate_limited"` | Groq free tier (`8,000 TPM` / `10 RPM`) | Wait `25–30 seconds` before clicking `Analyze` again. |
| Wrong incidents shown (`opsmind.db` instead of `opsmind_demo.db`) | Uvicorn started without demo env vars | Stop Uvicorn, set `$env:SQLITE_DB_PATH` and `$env:HINDSIGHT_BANK_ID='opsmind-demo'`, restart. |
| Port `8000` already in use | Previous Uvicorn process still running | Stop existing Python/Uvicorn process or start on `--port 8001`. |

---

## 6. Offline / External API Outage Backup Plan

If internet connectivity, Groq, or Hindsight Cloud becomes unavailable during judging:

1. **Use `--full`-Prepared `data/opsmind_demo.db`:** All Investigation History snapshots (cold-start & memory-enabled for both incidents), Engineer Feedback records, Runbook `RB-2026-001`, and Analytics metrics are already persisted in local SQLite and render natively in **Investigation History**, **Runbooks**, and **Analytics**.
2. **Demonstrate Graceful Degradation Live:** Trigger **Analyze** while offline — the backend returns `200 OK` with deterministic multi-domain `Observed Evidence` (`kubernetes`, `networking`, `application`), log signals, and clean integration status rather than crashing with `500`.
3. **Run Offline Verification Suite:** Execute `.\.venv\Scripts\python.exe tests/test_phase8_deterministic.py` (`0` external API calls) to prove OpenAPI parity, RBAC, anti-bypass protection, and 6-thread SQLite concurrency in 10 seconds.
