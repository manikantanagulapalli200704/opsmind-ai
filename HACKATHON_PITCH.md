# OpsMind AI — The AI Incident Response Engineer That Never Forgets

**Hackathon Pitch & Technical Brief**

---

## 1. Problem Statement

Modern engineering teams suffer from **institutional amnesia** during production outages:
- Critical root causes and workarounds remain buried in Slack threads, closed Jira tickets, or engineers' heads.
- Standard AI incident tools are **stateless** — every outage starts from cold zero, repeating generic guesses (`"check DNS"`, `"restart pods"`).
- Naive RAG bots poison themselves by indexing **unverified AI hallucinations**, failed fixes, or raw log prompt injections.
- Unsafe automation risks executing destructive commands in production without human oversight.

---

## 2. Proposed Solution

**OpsMind AI** is a human-in-the-loop AI incident response platform that combines **Groq LLM inference**, **Hindsight persistent semantic/graph memory**, **deterministic evidence extraction**, and **SQLite audit persistence**.

It turns every verified incident resolution into durable organizational engineering memory while enforcing strict safety gates:
1. Only **engineer-verified, successful** resolutions enter long-term memory.
2. AI hypotheses are always separated from engineer truth and never auto-execute remediation.

---

## 3. System Architecture

```mermaid
flowchart LR
    UI["SRE Dashboard (HTML/CSS/JS)"] -->|"Bearer Auth + REST"| API["FastAPI Backend + RBAC + Rate Limiter"]
    API -->|"Deterministic Parse"| EX["Multi-Domain Evidence Extractor"]
    API <-->|"Incidents, AI Snapshots, Feedback, Runbooks"| DB[("SQLite (WAL Mode)")]
    API <-->|"Recall / Retain / Reflect"| HS["Hindsight Persistent Memory"]
    EX --> LLM["Groq LLM (openai/gpt-oss-20b)"]
    HS -->|"Untrusted Historical Context"| LLM
    LLM -->|"Validated Hypotheses + Risks + Rollback"| API
```

---

## 4. Hindsight's Role

**Hindsight (`hindsight-client` `1.3.0`)** serves as OpsMind AI's persistent, cross-restart organizational memory engine:
- **Retain:** Stores verified incident root causes, symptoms, service tags, and remediations idempotently (keyed by content hash so duplicate clicks or concurrent retries never create duplicate records).
- **Recall:** Combines semantic, lexical, graph, and temporal retrieval so a **differently worded** outage on another service surfaces the right underlying root cause.
- **Reflect (`include_facts=True`):** Synthesizes recurring cross-incident reliability lessons with tracked `based_on_count` attribution.
- **Bank Isolation:** Keeps demonstration (`opsmind-demo`), test, and production (`opsmind-incidents`) knowledge strictly isolated.

---

## 5. Continuous Learning Workflow

1. **Triage & Evidence Extraction:** New outage (`INC-2026-0413`) is parsed deterministically across Kubernetes, database, caching, networking, and application signals.
2. **Cold-Start AI Analysis:** Groq generates ranked unverified hypotheses, diagnostic steps, remediation risks, rollback steps, and missing evidence.
3. **Human Verification Gate:** An authenticated `sre`/`admin` submits feedback. Rejected, unverified (`is_verified=false`), or failed resolutions update lifecycle (`under_investigation` / `resolved`) **without** touching Hindsight. Only explicitly verified `successful` fixes retain to Hindsight and mark lifecycle `verified`.
4. **Cross-Restart Recall:** After backend restarts, a differently worded failure (`INC-2026-0414`) recalls the verified memory, cross-checks memory IDs against real recall output (rejecting hallucinated citations), and prioritizes current telemetry if memories conflict.
5. **Advisory Runbooks & Analytics:** Verified fixes convert into human-only **Advisory Runbooks** (`RB-2026-001`, `advisory_only=True`) and live SQLite **Analytics**.

---

## 6. Unique Selling Points

- **Zero Hallucination Poisoning:** Direct `/api/memory/retain` rejects arbitrary text (`403`) unless it matches an engineer-verified successful record in SQLite.
- **Misleading-Memory Immunity:** Current observed log/metric evidence overrides irrelevant historical memories (verified with CoreDNS vs. OOMKill injection tests).
- **Preserved Audit Trail:** Original AI hypotheses remain untouched alongside engineer corrections in SQLite.
- **Human-in-the-Loop Guardrails:** Every AI recommendation and runbook carries `advisory_only=True` with explicit risks and rollback instructions — zero auto-execution.
- **Production-Minded Security:** HMAC-SHA256 Bearer RBAC (`viewer` / `sre` / `admin`), fail-closed `APP_ENV=production` mode protecting AI-consuming endpoints and restricting arbitrary bank overrides, CORS allowlisting, security headers, and sliding-window rate limits.

---

## 7. Verified Test Results

All suites passed (`exit code 0`) against our final Phase 9 codebase:

- **Live End-to-End Learning Workflow (`scripts/prepare_demo.py --reset --full` + `scripts/verify_demo.py`, bank `opsmind-demo`):**
  - Incident A (`INC-2026-0413`, `payments-grpc-edge`): cold-start `70%` hypothesis -> engineer correction retained (`status=retained`) -> backend restarted.
  - Differently worded Incident B (`INC-2026-0414`, `fulfillment-rpc-dispatcher`): Hindsight recalled **`7` memories (`2` validated)**, pinpointing the exact `JVM InetAddress` stale pod IP cache root cause (`85%` confidence).
  - Created Advisory Runbook `RB-2026-001` (`advisory_only=True`); Analytics tracked `total_incidents=8`, `verified=5`, `runbooks=1`, `hit_rate=1.0`, `avg_latency=4312.7 ms`.
- **Phase 8 Live E2E Benchmark (`tests/test_phase8_e2e_live.py`, bank `opsmind-p8-e2e-4b258e4b`):**
  - Cold-start A (`3765 ms`, `1931` tokens) & Cold-start B (`2670 ms`, `1651` tokens, `70%`) vs. Memory-Enabled B (`4933 ms`, `3005` tokens, `retrieved=6`, `validated=5`, `80%`).
- **Security, Concurrency & OpenAPI Deterministic Suites (`tests/test_phase8_deterministic.py`, `tests/test_phase9_public_security.py`, `tests/test_phase7_security_and_apis.py`):**
  - `20/20` OpenAPI route parity; `401`/`403` RBAC; expired tokens rejected; `APP_ENV=production` fail-closed verified; AI endpoints (`viewer` blocked `403`); arbitrary bank override blocked (`403`); `6`-thread concurrent feedback stress test produced `1` DB record + `1` retain call (`0` lock errors); `44` project files scanned with `0` leaked secret patterns.

---

## 8. Limitations & Future Scope

- **Current Limitations:** Single-process in-process `_feedback_lock` assumes single-worker Uvicorn (`--workers 1`) with SQLite; sliding-window rate limiter is in-memory; Docker build awaits execution on a host with Docker Engine installed; mobile Analytics table (`390px`) has a minor horizontal scrollbar.
- **Future Scope:** PostgreSQL + Redis distributed lock & rate limiter for multi-replica Kubernetes scale; PagerDuty / Slack webhook intake; automated Git/deploy diff correlation; human-approved dry-run (`kubectl` read-only) diagnostics.

---

## 9. Three-Minute Presentation Script

- **[0:00–0:35] Hook & Problem:**
  *"It's 3 AM. Payments are returning 502s. An AI copilot gives the same generic checklist it gave six months ago — because AI copilots forget yesterday's outages. Worse, if a chatbot saves every wrong guess, it poisons future triage. Meet **OpsMind AI**: an AI incident response engineer that remembers every verified fix — and refuses to learn unverified hallucinations."*
- **[0:35–1:15] Architecture & Safety:**
  *"We combine FastAPI, deterministic multi-domain signal extraction, Groq (`openai/gpt-oss-20b`), SQLite audit persistence, and **Hindsight** persistent memory. Notice three guardrails: AI hypotheses never overwrite engineer root causes, `/api/memory/retain` blocks unverified or fabricated claims, and every runbook is strictly advisory — zero auto-execution."*
- **[1:15–2:25] Live Demo (`INC-2026-0413` -> `INC-2026-0414`):**
  *"Here is an earlier outage on `payments-grpc-edge` (`INC-2026-0413`). An SRE corrected the AI and verified the true cause: Java's `InetAddress` cached a terminated Kubernetes pod IP (`TTL=-1`). Now look at `INC-2026-0414` on a completely different service (`fulfillment-rpc-dispatcher`), described with different logs and wording after a backend restart. Under Cold-Start, Groq has zero historical context. With Hindsight enabled, it recalls `7` memories (`2` validated), immediately recognizes the `JVM DNS cache` signature, cites verified history, and recommends `-Dsun.net.inetaddr.ttl=15`."*
- **[2:25–3:00] Runbooks, Analytics & Close:**
  *"That verified resolution becomes an advisory runbook (`RB-2026-001`) with explicit risks and rollback instructions, while our live Analytics page tracks latency, token cost, and memory hit rate from real SQLite data. OpsMind AI: fast triage today, institutional memory forever."*

---

## 10. Expected Judges' Q&A

- **Q1: How is this different from plugging Slack/PagerDuty logs into a standard vector database?**
  *A:* Standard vector RAG indexes noisy raw chats and unverified AI guesses. OpsMind AI enforces a strict **engineer verification gate** plus content-hash idempotency, separates AI snapshots from engineer truth, uses Hindsight's semantic + lexical + graph + temporal recall + `Reflect` synthesis, and actively validates cited memory IDs so LLMs cannot hallucinate references or let stale memories override conflicting live logs.
- **Q2: What prevents an LLM prompt injection inside application logs from executing commands or corrupting memory?**
  *A:* Logs and recalled memories are delimited as untrusted data in prompts, rendered with `escapeHtml()` on the frontend, and **never** automatically executed (`advisory_only=True`). Unverified data cannot enter Hindsight, and direct `/api/memory/retain` rejects arbitrary payloads with `403` unless verified in SQLite.
- **Q3: What happens if Groq or Hindsight goes down during an outage?**
  *A:* `/api/incidents/{id}/analyze` degrades gracefully with HTTP `200`, returning deterministic evidence signals (`kubernetes`, `database`, `caching`, `networking`, `application`) while recording exact integration status. Hindsight retention failures save engineer feedback safely in SQLite as `failed_retryable` with idempotent retry support.
- **Q4: Is it ready for multi-user public deployment?**
  *A:* Yes, via `APP_ENV=production` (`OPSMIND_REQUIRE_AUTH=true`, `OPSMIND_RESTRICT_BANK_OVERRIDE=true`): all incident/memory read endpoints require Bearer auth, AI-consuming endpoints restrict `viewer` roles (`403`), arbitrary `bank_id` switching is blocked (`403`), and ephemeral signing secrets fail closed.
