# OpsMind AI — Release Readiness & Pre-Submission Checklist

Use this checklist before finalizing the hackathon Git repository, merging teammate branches, or deploying OpsMind AI.

---

## 1. Frontend Coordination & API Contract Package

Backend API contracts are frozen for Phase 8 and validated against `app.openapi()` (`20` operations):
- **Primary Contract Document:** [FRONTEND_API_CONTRACT.md](FRONTEND_API_CONTRACT.md)
- **Exported OpenAPI Schema:** [openapi.json](openapi.json)
- **Interactive Local Docs:** `http://127.0.0.1:8000/api/docs`

### Frontend Teammate Notes & Conflict Surface
- **Do Not Overwrite Blindly:** During Phase 7 integration, updates were made to [frontend/index.html](frontend/index.html), [frontend/js/app.js](frontend/js/app.js), and [frontend/css/styles.css](frontend/css/styles.css) (Role Sign-In modal + `sessionStorage` Bearer auth, live `GET /api/analytics` rendering, and `GET`/`POST /api/runbooks` library/creation). If the frontend teammate edited these same 3 files independently on their branch, merge carefully section-by-section using a 3-way diff rather than force-overwriting either side.
- **Known Responsive Issue to Coordinate Fix:** Live browser verification at `390x844` on the **Analytics** tab (`#section-analytics`) observed a bottom horizontal scrollbar (while **Overview** stacked cleanly with zero overflow). Coordinate adding `min-width: 0` on `.panel` inside `.history-split-grid` and verifying `.table-wrap` handles narrow viewports with `overflow-x: auto` / `max-width: 100%`.

---

## 2. Safe Git Initialization & Teammate Integration Plan

> **Status:** No `.git` repository exists in this workspace yet. Run these commands **only after review/approval**; never commit `.env` or `*.db`.

- [ ] **Step 1 — Initialize repo & verify exclusions BEFORE staging anything:**
  ```powershell
  git init
  git branch -M main
  git status --ignored
  ```
  Confirm `.env`, `.venv/`, `data/*.db`, `*.db`, `__pycache__/` appear under ignored files and are **never** listed under untracked files.
- [ ] **Step 2 — Run secret pattern check & create baseline commit on a dedicated backend/integration branch:**
  ```powershell
  .\.venv\Scripts\python.exe tests/test_phase8_deterministic.py
  git add app tests Dockerfile .dockerignore .env.example .gitignore requirements.txt README.md FRONTEND_API_CONTRACT.md openapi.json TEST_REPORT.md RELEASE_CHECKLIST.md
  # Review frontend files carefully before staging if teammate also has unmerged edits:
  git add frontend
  git commit -m "OpsMind AI Phases 1-8 backend, security, analytics, runbooks, and docs"
  ```
- [ ] **Step 3 — Integrate teammate remote safely (no force-push / no destructive reset):**
  ```powershell
  git remote add origin <YOUR_GITHUB_REPO_URL>
  git fetch origin
  # Compare teammate branch against local work before merging:
  git diff --stat main..origin/<teammate-branch>
  git checkout -b integrate/teammate-frontend
  git merge --no-ff origin/<teammate-branch>
  ```
  Resolve any conflicts in `frontend/index.html`, `frontend/js/app.js`, or `frontend/css/styles.css` by preserving auth headers (`Authorization: Bearer ...` on `/feedback`, `/lifecycle`, `/retry-retention`, `/runbooks`), `GET /api/analytics`, and `GET`/`POST /api/runbooks`.

---

## 3. Docker Verification Checklist (Run on Host / CI with Docker Engine)

Because Docker CLI/Engine is absent on the current Windows machine, run these checks on a Docker-enabled host before container deployment:

- [ ] **Build image & verify `.env` is excluded via `.dockerignore`:**
  ```bash
  docker build -t opsmind-ai:phase8 .
  docker run --rm opsmind-ai:phase8 ls -la /app
  # Confirm .env and local *.db files do NOT exist inside /app
  ```
- [ ] **Verify non-root user execution (`opsmind`):**
  ```bash
  docker run --rm opsmind-ai:phase8 id
  # Expected: uid != 0 (opsmind)
  ```
- [ ] **Verify `/api/health` + persistent SQLite storage across container replacement:**
  ```bash
  docker volume create opsmind-sqlite-data
  docker run -d --name opsmind-test -p 8000:8000 --env-file .env -v opsmind-sqlite-data:/app/data opsmind-ai:phase8
  curl -sf http://127.0.0.1:8000/api/health
  # Submit a test incident via POST /api/incidents, then replace the container:
  docker rm -f opsmind-test
  docker run -d --name opsmind-test -p 8000:8000 --env-file .env -v opsmind-sqlite-data:/app/data opsmind-ai:phase8
  curl -sf http://127.0.0.1:8000/api/incidents
  # Confirm submitted incident still exists in /app/data/opsmind.db
  docker rm -f opsmind-test
  ```

---

## 4. Pre-Deployment Security & Environment Checklist

- [ ] Set `APP_ENV=production` in deployment environment secrets.
- [ ] Generate and configure a strong random `OPSMIND_AUTH_SECRET` (>= 32 chars) so tokens survive restarts and dev defaults are disabled.
- [ ] Set strong unique `OPSMIND_VIEWER_PASSCODE`, `OPSMIND_SRE_PASSCODE`, and `OPSMIND_ADMIN_PASSCODE` values in platform secrets (remember: production mode fails closed if unset).
- [ ] Restrict `CORS_ALLOWED_ORIGINS` strictly to your deployed frontend origin(s) (never `*`).
- [ ] Set `GROQ_API_KEY`, `HINDSIGHT_API_KEY`, `HINDSIGHT_BASE_URL`, and `HINDSIGHT_BANK_ID=opsmind-incidents` strictly via secret manager / environment variables (never in image layers or Git).
- [ ] Mount persistent storage at `/app/data` (`SQLITE_DB_PATH=/app/data/opsmind.db`), or note ephemeral-disk reset behavior if running on Render Free / Hugging Face CPU Basic Free tier.
- [ ] Keep `opsmind-incidents` unseeded with synthetic data prior to live demo (`0` records currently verified); seed only curated/approved demo incidents if desired via the UI feedback flow.

---

## 5. Final Pre-Demo Smoke Check

- [ ] Start server: `.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000`
- [ ] Check `/api/health` shows Groq `connected` and Hindsight `connected`.
- [ ] Sign in via **Sign In** (`sre` role) and run one Incident A -> Feedback -> Incident B demo against a clean demo bank or fresh `opsmind-incidents` bank.
- [ ] Confirm `Analytics` and `Runbooks` load cleanly with `Advisory Only — No Auto-Execute` guardrails active.
