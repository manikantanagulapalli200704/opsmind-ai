(() => {
  const SECTION_META = {
    overview: {
      title: "Operations Overview",
      subtitle: "Real-time SRE incident command, readiness & diagnostic triage console",
    },
    analyzer: {
      title: "Incident Analyzer",
      subtitle: "Evidence extraction, cold-start vs. memory-enabled analysis & engineer feedback",
    },
    history: {
      title: "Investigation History",
      subtitle: "SQLite-persisted AI investigation snapshots vs. engineer-verified corrections",
    },
    memory: {
      title: "Memory Explorer",
      subtitle: "Hindsight persistent memory connectivity, live Recall & Reflect",
    },
    analytics: {
      title: "Operations Analytics",
      subtitle: "Live SQLite operational, retention, latency, and token metrics (GET /api/analytics)",
    },
    runbooks: {
      title: "Advisory Runbooks",
      subtitle: "SQLite-persisted advisory runbooks created from verified resolutions (human review required)",
    },
  };

  const STORAGE_API_KEY = "opsmind_api_base_url";
  const STORAGE_AUTH_KEY = "opsmind_auth_session";

  function resolveInitialAuthSession() {
    try {
      const raw = window.sessionStorage.getItem(STORAGE_AUTH_KEY);
      if (!raw) return null;
      const parsed = JSON.parse(raw);
      return parsed && parsed.token ? parsed : null;
    } catch (_) {
      return null;
    }
  }

  const LIFECYCLE_STAGES = [
    { key: "submitted", label: "Submitted" },
    { key: "analyzed", label: "Analyzed" },
    { key: "under_investigation", label: "Under Investigation" },
    { key: "resolved", label: "Resolved" },
    { key: "verified", label: "Verified" },
  ];

  const state = {
    apiBaseUrl: resolveInitialApiBaseUrl(),
    authSession: resolveInitialAuthSession(),
    sessionVersion: 0,
    activeSection: "overview",
    incidents: [],
    historyIncidents: [],
    historyFiltersActive: false,
    stats: null,
    analytics: null,
    runbooks: [],
    selectedRunbookId: null,
    selectedIncidentId: null,
    analysisModesByIncidentId: {}, // { [id]: { memory?: IncidentAnalysisResponse, cold?: IncidentAnalysisResponse, latestMode?: "memory" | "cold" } }
    investigationsByIncidentId: {},
    feedbackByIncidentId: {},
    inspectedHistoryIncidentId: null,
    health: null,
    memoryStatus: null,
    analyzing: false,
    submittingIncident: false,
    submittingFeedback: false,
    creatingRunbook: false,
    updatingLifecycle: false,
    retainingMemory: false,
    retryingFeedbackIds: {},
  };

  const els = {
    sidebar: document.getElementById("sidebar"),
    sidebarBackdrop: document.getElementById("sidebar-backdrop"),
    mobileMenuBtn: document.getElementById("mobile-menu-btn"),
    navItems: document.querySelectorAll(".nav-item"),
    sections: document.querySelectorAll(".view-section"),
    pageTitle: document.getElementById("page-title"),
    pageSubtitle: document.getElementById("page-subtitle"),
    healthPill: document.getElementById("health-pill"),
    healthText: document.getElementById("health-text"),
    refreshAllBtn: document.getElementById("refresh-all-btn"),
    sidebarGroqBadge: document.getElementById("sidebar-groq-badge"),
    sidebarHindsightBadge: document.getElementById("sidebar-hindsight-badge"),
    sidebarMemoryNavPill: document.getElementById("sidebar-memory-nav-pill"),
    apiBaseInput: document.getElementById("api-base-input"),
    saveApiBaseBtn: document.getElementById("save-api-base-btn"),
    globalErrorBanner: document.getElementById("global-error-banner"),
    globalErrorText: document.getElementById("global-error-text"),
    retryConnectionBtn: document.getElementById("retry-connection-btn"),

    // Overview
    kpiActive: document.getElementById("kpi-active"),
    kpiSev1: document.getElementById("kpi-sev1"),
    kpiResolved: document.getElementById("kpi-resolved"),
    kpiMttr: document.getElementById("kpi-mttr"),
    overviewIncidentList: document.getElementById("overview-incident-list"),
    integrationList: document.getElementById("integration-list"),
    overviewPipelineSteps: document.getElementById("overview-pipeline-steps"),

    // Analyzer
    analyzerSelect: document.getElementById("analyzer-select"),
    runMemoryAnalysisBtn: document.getElementById("run-memory-analysis-btn"),
    runColdAnalysisBtn: document.getElementById("run-cold-analysis-btn"),
    runCompareBtn: document.getElementById("run-compare-btn"),
    analyzerNewBtn: document.getElementById("analyzer-new-btn"),
    analyzerErrorBanner: document.getElementById("analyzer-error-banner"),
    analyzerErrorText: document.getElementById("analyzer-error-text"),
    analyzerBadges: document.getElementById("analyzer-badges"),
    analyzerTitle: document.getElementById("analyzer-title"),
    analyzerMeta: document.getElementById("analyzer-meta"),
    analyzerSymptoms: document.getElementById("analyzer-symptoms"),
    analyzerBlast: document.getElementById("analyzer-blast"),
    analyzerMetricsWrap: document.getElementById("analyzer-metrics-wrap"),
    analyzerMetrics: document.getElementById("analyzer-metrics"),
    analyzerLogs: document.getElementById("analyzer-logs"),
    analyzerObservedWrap: document.getElementById("analyzer-observed-wrap"),
    analyzerObservedList: document.getElementById("analyzer-observed-list"),
    analyzerLifecycleStepper: document.getElementById("analyzer-lifecycle-stepper"),
    analyzerLifecycleSelect: document.getElementById("analyzer-lifecycle-select"),
    analyzerLifecycleNotes: document.getElementById("analyzer-lifecycle-notes"),
    analyzerUpdateLifecycleBtn: document.getElementById("analyzer-update-lifecycle-btn"),
    analysisModeSubtitle: document.getElementById("analysis-mode-subtitle"),
    analysisStatusBadge: document.getElementById("analysis-status-badge"),
    analysisLoading: document.getElementById("analysis-loading"),
    analysisLoadingText: document.getElementById("analysis-loading-text"),
    analysisReportBody: document.getElementById("analysis-report-body"),
    comparisonBody: document.getElementById("comparison-body"),
    aiEngineerDiffBadge: document.getElementById("ai-engineer-diff-badge"),
    aiEngineerComparisonBody: document.getElementById("ai-engineer-comparison-body"),

    // Feedback
    feedbackIncidentStageBadge: document.getElementById("feedback-incident-stage-badge"),
    feedbackRbacBanner: document.getElementById("feedback-rbac-banner"),
    feedbackRbacText: document.getElementById("feedback-rbac-text"),
    feedbackForm: document.getElementById("feedback-form"),
    fbOutcome: document.getElementById("fb-outcome"),
    fbVerifiedBy: document.getElementById("fb-verified-by"),
    fbIdentityBadge: document.getElementById("fb-identity-badge"),
    fbIsVerified: document.getElementById("fb-is-verified"),
    fbRetainToHindsight: document.getElementById("fb-retain-to-hindsight"),
    fbRetentionPreview: document.getElementById("fb-retention-preview"),
    feedbackFormError: document.getElementById("feedback-form-error"),
    submitFeedbackBtn: document.getElementById("submit-feedback-btn"),
    analyzerFeedbackHistory: document.getElementById("analyzer-feedback-history"),

    // History
    historySearch: document.getElementById("history-search"),
    historySeverity: document.getElementById("history-severity"),
    historyStatus: document.getElementById("history-status"),
    historyLifecycle: document.getElementById("history-lifecycle"),
    historyClearFiltersBtn: document.getElementById("history-clear-filters-btn"),
    historyCount: document.getElementById("history-count"),
    historyTableBody: document.getElementById("history-table-body"),
    historyInspectorPanel: document.getElementById("history-inspector-panel"),
    historyInspectorTitle: document.getElementById("history-inspector-title"),
    historyInspectorSubtitle: document.getElementById("history-inspector-subtitle"),
    historyLifecycleSelect: document.getElementById("history-lifecycle-select"),
    historyLifecycleNotes: document.getElementById("history-lifecycle-notes"),
    historyUpdateLifecycleBtn: document.getElementById("history-update-lifecycle-btn"),
    historyOpenAnalyzerBtn: document.getElementById("history-open-analyzer-btn"),
    historyLifecycleStepper: document.getElementById("history-lifecycle-stepper"),
    historyAiVsEngineerDiff: document.getElementById("history-ai-vs-engineer-diff"),
    historyAiSnapshots: document.getElementById("history-ai-snapshots"),
    historyEngineerRecords: document.getElementById("history-engineer-records"),

    // Memory Explorer
    memoryStatusBadge: document.getElementById("memory-status-badge"),
    memoryNotice: document.getElementById("memory-notice"),
    memoryProvider: document.getElementById("memory-provider"),
    memoryBankId: document.getElementById("memory-bank-id"),
    memoryConfigured: document.getElementById("memory-configured"),
    memoryRecordsCount: document.getElementById("memory-records-count"),
    memoryCapabilitiesGrid: document.getElementById("memory-capabilities-grid"),
    refreshMemoryBtn: document.getElementById("refresh-memory-btn"),
    memoryRecallForm: document.getElementById("memory-recall-form"),
    recallQueryInput: document.getElementById("recall-query-input"),
    recallBudget: document.getElementById("recall-budget"),
    recallSubmitBtn: document.getElementById("recall-submit-btn"),
    memoryRecallResults: document.getElementById("memory-recall-results"),
    memoryReflectForm: document.getElementById("memory-reflect-form"),
    reflectQueryInput: document.getElementById("reflect-query-input"),
    reflectBudget: document.getElementById("reflect-budget"),
    reflectSubmitBtn: document.getElementById("reflect-submit-btn"),
    memoryReflectResults: document.getElementById("memory-reflect-results"),
    retainRbacBanner: document.getElementById("retain-rbac-banner"),
    memoryRetainForm: document.getElementById("memory-retain-form"),
    retainIncidentSelect: document.getElementById("retain-incident-select"),
    retainSubmitBtn: document.getElementById("retain-submit-btn"),
    retainPreviewBox: document.getElementById("retain-preview-box"),
    retainFormResult: document.getElementById("retain-form-result"),

    // Auth
    sidebarAuthBadge: document.getElementById("sidebar-auth-badge"),
    authOpenBtn: document.getElementById("auth-open-btn"),
    authLogoutBtn: document.getElementById("auth-logout-btn"),
    authModal: document.getElementById("auth-modal"),
    authModalHint: document.getElementById("auth-modal-hint"),
    authForm: document.getElementById("auth-form"),
    authUsername: document.getElementById("auth-username"),
    authRole: document.getElementById("auth-role"),
    authPasscode: document.getElementById("auth-passcode"),
    authFormError: document.getElementById("auth-form-error"),
    authSubmitBtn: document.getElementById("auth-submit-btn"),

    // Analytics & Runbooks
    anTotal: document.getElementById("an-total"),
    anVerified: document.getElementById("an-verified"),
    anRetentionsMeta: document.getElementById("an-retentions-meta"),
    anLatency: document.getElementById("an-latency"),
    anLatencyMeta: document.getElementById("an-latency-meta"),
    anMemoryHit: document.getElementById("an-memory-hit"),
    anTokenMeta: document.getElementById("an-token-meta"),
    analyticsGeneratedMeta: document.getElementById("analytics-generated-meta"),
    analyticsErrorBanner: document.getElementById("analytics-error-banner"),
    analyticsErrorText: document.getElementById("analytics-error-text"),
    analyticsSeverityBars: document.getElementById("analytics-severity-bars"),
    analyticsLifecycleBars: document.getElementById("analytics-lifecycle-bars"),
    analyticsServicesList: document.getElementById("analytics-services-list"),
    analyticsTrendsBody: document.getElementById("analytics-trends-body"),
    refreshAnalyticsBtn: document.getElementById("refresh-analytics-btn"),
    runbookCreateForm: document.getElementById("runbook-create-form"),
    runbookIncidentSelect: document.getElementById("runbook-incident-select"),
    runbookTitleInput: document.getElementById("runbook-title-input"),
    runbookDiagInput: document.getElementById("runbook-diag-input"),
    runbookRisksInput: document.getElementById("runbook-risks-input"),
    runbookRollbackInput: document.getElementById("runbook-rollback-input"),
    runbookFormError: document.getElementById("runbook-form-error"),
    createRunbookBtn: document.getElementById("create-runbook-btn"),
    runbooksList: document.getElementById("runbooks-list"),
    runbooksCountSubtitle: document.getElementById("runbooks-count-subtitle"),
    refreshRunbooksBtn: document.getElementById("refresh-runbooks-btn"),
    runbookRbacBanner: document.getElementById("runbook-rbac-banner"),
    runbooksFilterService: document.getElementById("runbooks-filter-service"),
    runbooksFilterCategory: document.getElementById("runbooks-filter-category"),
    runbooksClearFiltersBtn: document.getElementById("runbooks-clear-filters-btn"),
    runbookDetailPanel: document.getElementById("runbook-detail-panel"),
    runbookDetailTitle: document.getElementById("runbook-detail-title"),
    runbookDetailMeta: document.getElementById("runbook-detail-meta"),
    runbookDetailBody: document.getElementById("runbook-detail-body"),

    // Modal & Form
    submitModal: document.getElementById("submit-modal"),
    openSubmitBtn: document.getElementById("open-submit-btn"),
    incidentForm: document.getElementById("incident-form"),
    incReporter: document.getElementById("inc-reporter"),
    incReporterBadge: document.getElementById("inc-reporter-badge"),
    fillSampleLogBtn: document.getElementById("fill-sample-log-btn"),
    submitIncidentBtn: document.getElementById("submit-incident-btn"),
    formError: document.getElementById("form-error"),
    toast: document.getElementById("toast"),
  };

  function resolveInitialApiBaseUrl() {
    try {
      const saved = window.localStorage.getItem(STORAGE_API_KEY);
      if (saved !== null) return saved.trim().replace(/\/+$/, "");
    } catch (_) {
      // Ignore storage access errors
    }
    if (window.OPSMIND_CONFIG && typeof window.OPSMIND_CONFIG.API_BASE_URL === "string") {
      return window.OPSMIND_CONFIG.API_BASE_URL.trim().replace(/\/+$/, "");
    }
    const meta = document.querySelector("meta[name='opsmind-api-base']");
    if (meta && meta.content && meta.content.trim()) {
      return meta.content.trim().replace(/\/+$/, "");
    }
    if (window.location.protocol === "file:") {
      return "http://127.0.0.1:8000";
    }
    return "";
  }

  function buildApiUrl(path) {
    const normalizedPath = path.startsWith("/") ? path : `/${path}`;
    return `${state.apiBaseUrl}${normalizedPath}`;
  }

  function escapeHtml(value) {
    return String(value ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function severityBadgeClass(sev) {
    if (sev === "SEV-1") return "badge-sev1";
    if (sev === "SEV-2") return "badge-sev2";
    return "badge-sev3";
  }

  function statusBadgeClass(status) {
    if (status === "resolved") return "badge-resolved";
    if (status === "mitigated") return "badge-mitigated";
    return "badge-open";
  }

  function lifecycleBadgeClass(stage) {
    if (stage === "verified") return "badge-verified";
    if (stage === "resolved") return "badge-resolved";
    if (stage === "analyzed" || stage === "under_investigation") return "badge-analyzed";
    return "badge-submitted";
  }

  function integrationBadgeClass(status) {
    if (status === "connected" || status === "active" || status === "completed") return "badge-ok";
    if (
      status === "missing_configuration" ||
      status === "pending" ||
      status === "disabled_for_cold_start"
    ) {
      return "badge-pending";
    }
    return "badge-error";
  }

  function formatUtcShort(isoString) {
    if (!isoString) return "—";
    return isoString.replace("T", " ").replace("Z", " UTC");
  }

  let toastTimer = null;
  function showToast(message) {
    els.toast.textContent = message;
    els.toast.hidden = false;
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      els.toast.hidden = true;
    }, 3800);
  }

  function showGlobalError(message) {
    els.globalErrorText.textContent = message;
    els.globalErrorBanner.hidden = false;
  }

  function clearGlobalError() {
    els.globalErrorBanner.hidden = true;
  }

  function clearSensitiveUiState() {
    state.incidents = [];
    state.historyIncidents = [];
    state.historyFiltersActive = false;
    state.stats = null;
    state.analytics = null;
    state.runbooks = [];
    state.selectedRunbookId = null;
    state.selectedIncidentId = null;
    state.inspectedHistoryIncidentId = null;
    state.analysisModesByIncidentId = {};
    state.investigationsByIncidentId = {};
    state.feedbackByIncidentId = {};
    state.memoryStatus = null;
    state.retryingFeedbackIds = {};

    if (els.kpiActive) els.kpiActive.textContent = "—";
    if (els.kpiSev1) els.kpiSev1.textContent = "—";
    if (els.kpiResolved) els.kpiResolved.textContent = "—";
    if (els.kpiMttr) els.kpiMttr.textContent = "—";
    if (els.historyInspectorPanel) els.historyInspectorPanel.hidden = true;
    if (els.runbookDetailPanel) els.runbookDetailPanel.hidden = true;
    if (els.retainPreviewBox) els.retainPreviewBox.hidden = true;
    if (els.retainFormResult) els.retainFormResult.innerHTML = "";
    if (els.memoryRecallResults) {
      els.memoryRecallResults.innerHTML = `<p class="muted">Enter a symptom or failure query to search Hindsight memory.</p>`;
    }
    if (els.memoryReflectResults) {
      els.memoryReflectResults.innerHTML = `<p class="muted">Ask Hindsight to synthesize patterns across retained incidents.</p>`;
    }
    if (els.feedbackForm) els.feedbackForm.reset();
    if (els.fbRetainToHindsight) els.fbRetainToHindsight.checked = true;
    if (els.feedbackFormError) els.feedbackFormError.hidden = true;
    if (els.runbookFormError) els.runbookFormError.hidden = true;
    if (els.analyzerErrorBanner) els.analyzerErrorBanner.hidden = true;
    syncAuthenticatedIdentityFields();
    updateRetentionPreview();

    renderOverview();
    renderAnalyzer();
    renderHistory();
    renderAnalytics();
    renderRunbooks();
    renderRetainSelector();
  }

  function isSessionStale(capturedVersion) {
    return capturedVersion !== state.sessionVersion;
  }

  function getAuthenticatedHandle() {
    if (state.authSession && state.authSession.username) {
      return state.authSession.username;
    }
    return "oncall-sre";
  }

  function hasOperatorRole() {
    return Boolean(
      state.authSession &&
        state.authSession.token &&
        (state.authSession.role === "sre" || state.authSession.role === "admin")
    );
  }

  function syncAuthenticatedIdentityFields() {
    const handle = getAuthenticatedHandle();
    const isAuthed = Boolean(state.authSession && state.authSession.token);
    const badgeLabel = isAuthed ? `Authenticated (${state.authSession.role})` : "Guest default";

    if (els.fbVerifiedBy) {
      els.fbVerifiedBy.value = handle;
      els.fbVerifiedBy.readOnly = isAuthed;
      els.fbVerifiedBy.title = isAuthed
        ? "Bound to your authenticated session identity"
        : "";
    }
    if (els.fbIdentityBadge) {
      els.fbIdentityBadge.textContent = badgeLabel;
      els.fbIdentityBadge.className = `badge ${isAuthed ? "badge-ok" : "badge-tag"}`;
    }
    if (els.incReporter) {
      els.incReporter.value = handle;
      els.incReporter.readOnly = isAuthed;
      els.incReporter.title = isAuthed
        ? "Bound to your authenticated session identity"
        : "";
    }
    if (els.incReporterBadge) {
      els.incReporterBadge.textContent = badgeLabel;
      els.incReporterBadge.className = `badge ${isAuthed ? "badge-ok" : "badge-tag"}`;
    }
  }

  function renderRbacBanners() {
    const isOperator = hasOperatorRole();
    const roleName = state.authSession?.role || "guest";
    const msg = state.authSession
      ? `Signed in as '${state.authSession.username}' (${roleName}) — SRE or Admin role is required for this action.`
      : "Currently browsing as Guest (Read) — SRE or Admin sign-in is required for verification, Hindsight retention, lifecycle updates, and runbook creation.";

    if (els.feedbackRbacBanner) {
      els.feedbackRbacBanner.hidden = isOperator;
      if (els.feedbackRbacText) els.feedbackRbacText.textContent = msg;
    }
    if (els.retainRbacBanner) {
      els.retainRbacBanner.hidden = isOperator;
    }
    if (els.runbookRbacBanner) {
      els.runbookRbacBanner.hidden = isOperator;
    }
  }

  async function apiFetch(path, options = {}) {
    const reqSessionVersion = state.sessionVersion;
    const {
      timeoutMs = 45000,
      silentAuthCheck = false,
      headers: customHeaders = {},
      ...fetchOptions
    } = options;

    const authHeaders =
      state.authSession && state.authSession.token
        ? { Authorization: `Bearer ${state.authSession.token}` }
        : {};

    const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
    let timerId = null;
    let timedOut = false;
    if (controller && !fetchOptions.signal && timeoutMs > 0) {
      timerId = setTimeout(() => {
        timedOut = true;
        controller.abort();
      }, timeoutMs);
    }

    let response;
    try {
      response = await fetch(buildApiUrl(path), {
        ...fetchOptions,
        signal: fetchOptions.signal || (controller ? controller.signal : undefined),
        headers: {
          "Content-Type": "application/json",
          ...authHeaders,
          ...customHeaders,
        },
      });
    } catch (networkErr) {
      if (timedOut) {
        const timeoutErr = new Error(`Request timed out after ${Math.round(timeoutMs / 1000)}s.`);
        timeoutErr.isTimeout = true;
        timeoutErr.staleSession = isSessionStale(reqSessionVersion);
        throw timeoutErr;
      }
      const err = new Error(
        `Network connection error reaching backend (${networkErr.message || "server unreachable"}).`
      );
      err.staleSession = isSessionStale(reqSessionVersion);
      throw err;
    } finally {
      if (timerId) clearTimeout(timerId);
    }

    if (!response.ok) {
      let detail = `HTTP ${response.status}`;
      try {
        const body = await response.json();
        if (Array.isArray(body.detail)) {
          detail = body.detail
            .map((d) => `${(d.loc || []).join(".")}: ${d.msg}`)
            .join("; ");
        } else if (typeof body.detail === "string") {
          detail = body.detail;
        } else if (body.detail) {
          detail = JSON.stringify(body.detail);
        }
      } catch (_) {
        // Keep HTTP fallback
      }

      if (response.status === 401 && !path.startsWith("/api/auth/login")) {
        // Only invalidate session if the request belongs to the active session epoch
        if (!isSessionStale(reqSessionVersion)) {
          persistAuthSession(null);
          if (!silentAuthCheck && els.authModal && els.authModal.hidden) {
            openAuthModal("Authentication required or session expired. Sign in to continue.");
          }
        }
      }

      const err = new Error(detail);
      err.status = response.status;
      err.isForbidden = response.status === 403;
      err.staleSession = isSessionStale(reqSessionVersion);
      throw err;
    }

    const jsonBody = await response.json();
    if (!path.startsWith("/api/auth/login") && isSessionStale(reqSessionVersion)) {
      const staleErr = new Error("Session changed while request was in flight; stale response discarded.");
      staleErr.staleSession = true;
      throw staleErr;
    }
    return jsonBody;
  }

  function switchSection(sectionKey) {
    state.activeSection = sectionKey;
    els.navItems.forEach((item) => {
      item.classList.toggle("active", item.dataset.section === sectionKey);
    });
    els.sections.forEach((section) => {
      section.classList.toggle("active", section.id === `section-${sectionKey}`);
    });
    const meta = SECTION_META[sectionKey];
    if (meta) {
      els.pageTitle.textContent = meta.title;
      els.pageSubtitle.textContent = meta.subtitle;
    }
    if (sectionKey === "analytics") loadAnalytics();
    if (sectionKey === "runbooks") loadRunbooks();
    closeMobileSidebar();
  }

  function openMobileSidebar() {
    els.sidebar.classList.add("open");
    els.sidebarBackdrop.classList.add("visible");
  }

  function closeMobileSidebar() {
    els.sidebar.classList.remove("open");
    els.sidebarBackdrop.classList.remove("visible");
  }

  function openModal() {
    els.formError.hidden = true;
    syncAuthenticatedIdentityFields();
    els.submitModal.hidden = false;
  }

  function closeModal() {
    els.submitModal.hidden = true;
  }

  async function selectIncidentInAnalyzer(incidentId, autoAnalyzeMode = null) {
    if (!incidentId) return;
    const reqSessionVersion = state.sessionVersion;
    state.selectedIncidentId = incidentId;
    els.analyzerErrorBanner.hidden = true;
    if (els.analyzerLifecycleNotes) els.analyzerLifecycleNotes.value = "";
    renderAnalyzer();
    switchSection("analyzer");

    await Promise.all([
      loadIncidentDetail(incidentId),
      loadIncidentInvestigations(incidentId),
      loadIncidentFeedback(incidentId),
    ]);
    if (isSessionStale(reqSessionVersion)) return;

    renderAnalyzer();
    if (autoAnalyzeMode === "memory") {
      await runIncidentAnalysis(incidentId, true);
    } else if (autoAnalyzeMode === "cold") {
      await runIncidentAnalysis(incidentId, false);
    }
  }

  async function loadHealth() {
    const reqSessionVersion = state.sessionVersion;
    try {
      const data = await apiFetch("/api/health");
      if (isSessionStale(reqSessionVersion)) return;
      state.health = data;
      clearGlobalError();
      els.healthPill.className = "health-pill health-ok";
      els.healthText.textContent = `API Healthy · v${data.version}`;
      renderHealthIntegrations();
    } catch (err) {
      if (err.staleSession || isSessionStale(reqSessionVersion)) return;
      state.health = null;
      els.healthPill.className = "health-pill health-error";
      els.healthText.textContent = "API Unreachable";
      showGlobalError(err.message);
      els.integrationList.innerHTML = `<div class="integration-item"><p class="integration-detail">Health check failed: ${escapeHtml(
        err.message
      )}</p></div>`;
    }
  }

  function renderHealthIntegrations() {
    if (!state.health) return;
    const integrations = state.health.integrations || {};
    const groq = integrations.groq_llm;
    const hindsight = integrations.hindsight_memory;

    if (groq) {
      els.sidebarGroqBadge.className = `badge ${integrationBadgeClass(groq.status)}`;
      els.sidebarGroqBadge.textContent = groq.status;
    }
    if (hindsight) {
      els.sidebarHindsightBadge.className = `badge ${integrationBadgeClass(hindsight.status)}`;
      els.sidebarHindsightBadge.textContent = hindsight.status;
      els.sidebarMemoryNavPill.className = `nav-pill ${
        hindsight.status === "connected" ? "badge-ok" : ""
      }`;
      els.sidebarMemoryNavPill.textContent =
        hindsight.status === "connected" ? "Live" : hindsight.status;
    }

    const backendCard = `
      <div class="integration-item">
        <div class="integration-item-head">
          <strong>FastAPI Core &amp; SQLite</strong>
          <span class="badge badge-ok">Online</span>
        </div>
        <p class="integration-detail">Environment: ${escapeHtml(
          state.health.environment
        )} · Checked ${escapeHtml(formatUtcShort(state.health.timestamp))}</p>
      </div>
    `;

    const integrationCards = Object.values(integrations)
      .map(
        (item) => `
        <div class="integration-item">
          <div class="integration-item-head">
            <strong>${escapeHtml(item.provider)}</strong>
            <span class="badge ${integrationBadgeClass(item.status)}">${escapeHtml(item.status)}</span>
          </div>
          <p class="integration-detail">${escapeHtml(item.detail)}</p>
        </div>
      `
      )
      .join("");

    els.integrationList.innerHTML = backendCard + integrationCards;

    const hindsightOk = hindsight && hindsight.status === "connected";
    const groqOk = groq && groq.status === "connected";

    els.overviewPipelineSteps.innerHTML = `
      <li class="pipeline-step done">
        <span class="step-dot"></span>
        <div>
          <strong>1. Multi-Domain Evidence Extraction &amp; SQLite Persistence</strong>
          <p>Active — Extracts observed facts &amp; gaps across Kubernetes, DB, caching, networking &amp; apps.</p>
        </div>
      </li>
      <li class="pipeline-step ${hindsightOk ? "done" : "pending"}">
        <span class="step-dot"></span>
        <div>
          <strong>2. Hindsight Persistent Memory (${escapeHtml(hindsight ? hindsight.status : "unknown")})</strong>
          <p>${escapeHtml(hindsight ? hindsight.detail : "Status unavailable")}</p>
        </div>
      </li>
      <li class="pipeline-step ${groqOk ? "done" : "pending"}">
        <span class="step-dot"></span>
        <div>
          <strong>3. Groq LLM Structured Investigation (${escapeHtml(groq ? groq.status : "unknown")})</strong>
          <p>${escapeHtml(groq ? groq.detail : "Status unavailable")}</p>
        </div>
      </li>
      <li class="pipeline-step done">
        <span class="step-dot"></span>
        <div>
          <strong>4. Engineer Verification &amp; Idempotent Learning</strong>
          <p>Active — Only verified successful resolutions are retained in Hindsight.</p>
        </div>
      </li>
    `;
  }

  function upsertIncidentInCache(incident) {
    if (!incident || !incident.id) return;
    const patchList = (list) => {
      const idx = list.findIndex((item) => item.id === incident.id);
      if (idx >= 0) {
        list[idx] = incident;
      }
    };
    patchList(state.incidents);
    if (!state.incidents.some((item) => item.id === incident.id)) {
      state.incidents.unshift(incident);
    }
    patchList(state.historyIncidents);
  }

  async function loadIncidentDetail(incidentId) {
    if (!incidentId) return null;
    const reqSessionVersion = state.sessionVersion;
    try {
      const detail = await apiFetch(`/api/incidents/${encodeURIComponent(incidentId)}`);
      if (isSessionStale(reqSessionVersion)) return null;
      upsertIncidentInCache(detail);
      return detail;
    } catch (err) {
      if (err.staleSession || isSessionStale(reqSessionVersion)) return null;
      showToast(`Could not load incident ${incidentId}: ${err.message}`);
      return null;
    }
  }

  async function loadIncidents() {
    const reqSessionVersion = state.sessionVersion;
    try {
      const data = await apiFetch("/api/incidents");
      if (isSessionStale(reqSessionVersion)) return;
      state.incidents = data.items || [];
      state.stats = data.stats || null;
      if (!state.historyFiltersActive) {
        state.historyIncidents = [...state.incidents];
      }

      if (
        !state.selectedIncidentId ||
        !state.incidents.some((inc) => inc.id === state.selectedIncidentId)
      ) {
        state.selectedIncidentId = state.incidents.length > 0 ? state.incidents[0].id : null;
      }

      renderOverview();
      renderAnalyzer();
      renderHistory();
      renderAnalytics();
      renderRunbooks();
      renderRetainSelector();
    } catch (err) {
      if (err.staleSession || isSessionStale(reqSessionVersion)) return;
      showGlobalError(`Unable to load incidents: ${err.message}`);
      els.overviewIncidentList.innerHTML = `<p class="muted">Failed to load incidents: ${escapeHtml(
        err.message
      )}</p>`;
    }
  }

  async function loadHistoryIncidents() {
    const reqSessionVersion = state.sessionVersion;
    const query = (els.historySearch.value || "").trim();
    const sevFilter = els.historySeverity.value;
    const statusFilter = els.historyStatus.value;
    const stageFilter = els.historyLifecycle.value;

    const params = new URLSearchParams();
    if (query) params.set("search", query);
    if (sevFilter) params.set("severity", sevFilter);
    if (statusFilter) params.set("status", statusFilter);
    if (stageFilter) params.set("lifecycle_stage", stageFilter);

    const qs = params.toString();
    state.historyFiltersActive = Boolean(qs);
    const url = qs ? `/api/incidents?${qs}` : "/api/incidents";

    try {
      const data = await apiFetch(url);
      if (isSessionStale(reqSessionVersion)) return;
      state.historyIncidents = data.items || [];
      if (data.stats) state.stats = data.stats;
      if (!qs) {
        state.incidents = [...state.historyIncidents];
      }
      renderHistory();
    } catch (err) {
      if (err.staleSession || isSessionStale(reqSessionVersion)) return;
      showToast(`Unable to filter incidents: ${err.message}`);
    }
  }

  function renderOverview() {
    if (state.stats) {
      els.kpiActive.textContent = String(state.stats.active);
      els.kpiSev1.textContent = String(state.stats.sev1_active);
      els.kpiResolved.textContent = String(state.stats.resolved);
      els.kpiMttr.textContent =
        state.stats.avg_resolution_minutes != null ? `${state.stats.avg_resolution_minutes}m` : "—";
    }

    const recent = state.incidents.slice(0, 6);
    if (recent.length === 0) {
      els.overviewIncidentList.innerHTML = `<p class="muted">No incidents recorded yet.</p>`;
      return;
    }

    els.overviewIncidentList.innerHTML = recent
      .map(
        (inc) => `
        <article class="incident-card" data-open-incident="${escapeHtml(inc.id)}">
          <div class="incident-card-top">
            <div class="badge-row">
              <span class="incident-id">${escapeHtml(inc.id)}</span>
              <span class="badge ${severityBadgeClass(inc.severity)}">${escapeHtml(inc.severity)}</span>
              <span class="badge ${statusBadgeClass(inc.status)}">${escapeHtml(inc.status)}</span>
              <span class="badge ${lifecycleBadgeClass(inc.lifecycle_stage)}">${escapeHtml(
          inc.lifecycle_stage
        )}</span>
            </div>
            <span class="badge badge-tag">${escapeHtml(inc.service)}</span>
          </div>
          <h3 class="incident-card-title">${escapeHtml(inc.title)}</h3>
          <div class="incident-card-meta">
            <span>Env: ${escapeHtml(inc.environment)}</span>
            <span>Reporter: ${escapeHtml(inc.reporter)}</span>
            <span>${escapeHtml(formatUtcShort(inc.created_at))}</span>
          </div>
        </article>
      `
      )
      .join("");
  }

  async function loadIncidentInvestigations(incidentId) {
    if (!incidentId) return;
    const reqSessionVersion = state.sessionVersion;
    try {
      const data = await apiFetch(`/api/incidents/${encodeURIComponent(incidentId)}/investigations`);
      if (isSessionStale(reqSessionVersion)) return;
      state.investigationsByIncidentId[incidentId] = data.items || [];

      // Hydrate latest memory-enabled & cold-start snapshots from persisted SQLite investigations
      const bucket = state.analysisModesByIncidentId[incidentId] || {};
      for (const item of data.items || []) {
        if (item.use_memory && !bucket.memory) {
          bucket.memory = item.analysis;
          if (!bucket.latestMode) bucket.latestMode = "memory";
        } else if (!item.use_memory && !bucket.cold) {
          bucket.cold = item.analysis;
          if (!bucket.latestMode) bucket.latestMode = "cold";
        }
      }
      state.analysisModesByIncidentId[incidentId] = bucket;
    } catch (err) {
      if (err.staleSession || isSessionStale(reqSessionVersion)) return;
      showToast(`Could not load persisted investigations: ${err.message}`);
    }
  }

  async function loadIncidentFeedback(incidentId) {
    if (!incidentId) return;
    const reqSessionVersion = state.sessionVersion;
    try {
      const data = await apiFetch(`/api/incidents/${encodeURIComponent(incidentId)}/feedback`);
      if (isSessionStale(reqSessionVersion)) return;
      state.feedbackByIncidentId[incidentId] = data.items || [];
    } catch (err) {
      if (err.staleSession || isSessionStale(reqSessionVersion)) return;
      showToast(`Could not load feedback history: ${err.message}`);
    }
  }

  function renderLifecycleStepper(container, incident) {
    if (!container) return;
    if (!incident) {
      container.innerHTML = "";
      container.hidden = true;
      return;
    }
    container.hidden = false;
    const currentIdx = LIFECYCLE_STAGES.findIndex((s) => s.key === incident.lifecycle_stage);
    const stepsHtml = LIFECYCLE_STAGES.map((stage, idx) => {
      let stateClass = "upcoming";
      let icon = String(idx + 1);
      if (idx < currentIdx || (stage.key === "verified" && currentIdx === idx)) {
        stateClass = "completed";
        icon = "✓";
      } else if (idx === currentIdx) {
        stateClass = "current";
      }
      return `
        <div class="lifecycle-step ${stateClass}">
          <span class="lifecycle-step-node" aria-hidden="true">${icon}</span>
          <span class="lifecycle-step-label">${escapeHtml(stage.label)}</span>
        </div>
      `;
    }).join("");

    const verifiedMeta =
      incident.lifecycle_stage === "verified" && (incident.verified_by || incident.verified_at)
        ? `<div class="lifecycle-verified-meta">Verified by <strong>${escapeHtml(
            incident.verified_by || "oncall-sre"
          )}</strong> · ${escapeHtml(formatUtcShort(incident.verified_at))}</div>`
        : "";

    container.innerHTML = `
      <div class="lifecycle-track">${stepsHtml}</div>
      ${verifiedMeta}
    `;
  }

  function renderAiVsEngineerComparisonHtml(incident, investigations, feedbacks, activeAnalysis = null) {
    if (!incident) {
      return {
        badgeText: "Idle",
        badgeClass: "badge-pending",
        html: `<p class="muted">Select an incident to compare AI hypotheses with engineer verification.</p>`,
      };
    }

    const latestInv = investigations && investigations.length > 0 ? investigations[0] : null;
    const analysis = activeAnalysis || latestInv?.analysis || null;
    const sa = analysis?.structured_analysis || null;
    const topHyp = sa?.root_cause_hypotheses?.[0] || null;
    const latestVerifiedFb = (feedbacks || []).find((fb) => fb.is_verified) || null;
    const latestFb = latestVerifiedFb || (feedbacks && feedbacks.length > 0 ? feedbacks[0] : null);

    const aiHypothesisText =
      topHyp?.hypothesis || latestFb?.original_ai_hypothesis || null;
    const aiRemediationText = sa?.recommended_remediation?.[0] || null;
    const aiModeLabel = analysis
      ? sa?.memory_enabled ?? analysis.hindsight_memory?.status !== "disabled_for_cold_start"
        ? "Memory-Enabled"
        : "Cold-Start"
      : latestInv
      ? latestInv.use_memory
        ? "Memory-Enabled"
        : "Cold-Start"
      : null;

    let badgeText = "Pending Verification";
    let badgeClass = "badge-pending";
    let summaryNote = "AI investigation hypotheses remain unverified until an engineer submits feedback.";

    if (latestFb) {
      if (latestFb.hypothesis_decision === "accepted") {
        badgeText = latestFb.is_verified ? "Accepted & Verified" : "Accepted (Unverified)";
        badgeClass = latestFb.is_verified ? "badge-ok" : "badge-pending";
        summaryNote = "Engineer confirmed the AI hypothesis aligned with observed production behavior.";
      } else if (latestFb.hypothesis_decision === "corrected") {
        badgeText = latestFb.is_verified ? "Corrected & Verified" : "Corrected (Unverified)";
        badgeClass = "badge-sev2";
        summaryNote =
          "Engineer refined/corrected the AI hypothesis; original AI snapshot remains preserved separately.";
      } else {
        badgeText = latestFb.is_verified ? "Rejected & Verified" : "Rejected (Unverified)";
        badgeClass = "badge-error";
        summaryNote =
          "Engineer rejected the AI hypothesis and recorded the verified root cause for Hindsight learning.";
      }
    } else if (!aiHypothesisText) {
      badgeText = "No Data Yet";
      badgeClass = "badge-submitted";
      summaryNote = "Run an AI analysis or submit engineer verification feedback to compare findings.";
    }

    const aiColumnHtml = aiHypothesisText
      ? `
        <div class="diff-card diff-card-ai">
          <div class="incident-card-top">
            <span class="badge badge-pending">AI Hypothesis (Unverified)</span>
            ${
              topHyp
                ? `<span class="badge badge-tag">${topHyp.confidence_pct}% conf</span>`
                : ""
            }
          </div>
          <p class="mt-xs"><strong>Hypothesis:</strong> ${escapeHtml(aiHypothesisText)}</p>
          ${
            aiRemediationText
              ? `<p class="panel-subtitle mt-xs"><strong>Suggested Remediation:</strong> ${escapeHtml(
                  aiRemediationText
                )}</p>`
              : ""
          }
          <p class="panel-subtitle mt-xs">
            ${sa?.model_used ? `Model: ${escapeHtml(sa.model_used)} · ` : ""}
            ${aiModeLabel ? `Mode: ${escapeHtml(aiModeLabel)}` : "Snapshot preserved"}
          </p>
        </div>
      `
      : `
        <div class="diff-card diff-card-ai">
          <span class="badge badge-submitted">AI Hypothesis</span>
          <p class="muted mt-xs">No AI investigation hypothesis recorded yet for this incident.</p>
        </div>
      `;

    const engineerColumnHtml = latestFb
      ? `
        <div class="diff-card diff-card-human">
          <div class="incident-card-top">
            <span class="badge ${latestFb.is_verified ? "badge-verified" : "badge-submitted"}">${
              latestFb.is_verified ? "Engineer Verified" : "Engineer Draft"
            }</span>
            <span class="badge badge-tag">${escapeHtml(latestFb.hypothesis_decision)} · ${escapeHtml(
              latestFb.resolution_outcome
            )}</span>
          </div>
          <p class="mt-xs"><strong>Verified Root Cause:</strong> ${escapeHtml(
            latestFb.engineer_verified_root_cause
          )}</p>
          <p class="panel-subtitle mt-xs"><strong>Actual Remediation:</strong> ${escapeHtml(
            latestFb.actual_remediation
          )}</p>
          <p class="panel-subtitle mt-xs">By ${escapeHtml(latestFb.verified_by)} · ${escapeHtml(
            formatUtcShort(latestFb.verification_timestamp)
          )}</p>
        </div>
      `
      : incident.root_cause_summary
      ? `
        <div class="diff-card diff-card-human">
          <span class="badge badge-verified">Incident Root Cause Record</span>
          <p class="mt-xs">${escapeHtml(incident.root_cause_summary)}</p>
          ${
            incident.resolution_notes
              ? `<p class="panel-subtitle mt-xs">${escapeHtml(incident.resolution_notes)}</p>`
              : ""
          }
        </div>
      `
      : `
        <div class="diff-card diff-card-human">
          <span class="badge badge-pending">Engineer Verification</span>
          <p class="muted mt-xs">Awaiting engineer feedback &amp; verification in the Feedback panel.</p>
        </div>
      `;

    return {
      badgeText,
      badgeClass,
      html: `
        <p class="panel-subtitle">${escapeHtml(summaryNote)}</p>
        <div class="comparison-grid mt-xs">
          ${aiColumnHtml}
          ${engineerColumnHtml}
        </div>
      `,
    };
  }

  function renderAnalyzer() {
    els.analyzerSelect.innerHTML = state.incidents
      .map(
        (inc) =>
          `<option value="${escapeHtml(inc.id)}" ${
            inc.id === state.selectedIncidentId ? "selected" : ""
          }>${escapeHtml(`${inc.id} · [${inc.severity}] ${inc.title}`)}</option>`
      )
      .join("");

    const incident = state.incidents.find((item) => item.id === state.selectedIncidentId);
    if (!incident) {
      els.analyzerBadges.innerHTML = "";
      els.analyzerTitle.textContent = "No incidents available";
      els.analyzerMeta.textContent = state.authSession ? "Select or submit an incident." : "Sign in if authentication is required.";
      els.analyzerSymptoms.textContent = "—";
      els.analyzerBlast.textContent = "—";
      els.analyzerLogs.textContent = "No incident selected.";
      els.analyzerMetricsWrap.hidden = true;
      els.feedbackIncidentStageBadge.className = "badge badge-submitted";
      els.feedbackIncidentStageBadge.textContent = "none";
      renderLifecycleStepper(els.analyzerLifecycleStepper, null);
      if (els.analyzerUpdateLifecycleBtn) els.analyzerUpdateLifecycleBtn.disabled = true;
      renderInvestigationReport(null, null);
      renderComparisonView(null);
      if (els.aiEngineerDiffBadge) {
        els.aiEngineerDiffBadge.className = "badge badge-pending";
        els.aiEngineerDiffBadge.textContent = "Idle";
      }
      if (els.aiEngineerComparisonBody) {
        els.aiEngineerComparisonBody.innerHTML = `<p class="muted">No incident selected.</p>`;
      }
      renderFeedbackHistory(null);
      return;
    }

    const tagsHtml = (incident.tags || [])
      .map((tag) => `<span class="badge badge-tag">#${escapeHtml(tag)}</span>`)
      .join("");

    els.analyzerBadges.innerHTML = `
      <span class="incident-id">${escapeHtml(incident.id)}</span>
      <span class="badge ${severityBadgeClass(incident.severity)}">${escapeHtml(incident.severity)}</span>
      <span class="badge ${statusBadgeClass(incident.status)}">${escapeHtml(incident.status)}</span>
      <span class="badge ${lifecycleBadgeClass(incident.lifecycle_stage)}">${escapeHtml(
      incident.lifecycle_stage
    )}</span>
      <span class="badge badge-tag">${escapeHtml(incident.environment)}</span>
      ${tagsHtml}
    `;

    els.analyzerTitle.textContent = incident.title;
    els.analyzerMeta.textContent = `Service: ${incident.service} · Reporter: ${
      incident.reporter
    } · Created ${formatUtcShort(incident.created_at)}`;
    els.analyzerSymptoms.textContent = incident.symptoms;
    els.analyzerBlast.textContent = incident.blast_radius;
    els.analyzerLogs.textContent = incident.logs || "No raw logs attached to this incident.";

    renderLifecycleStepper(els.analyzerLifecycleStepper, incident);
    if (els.analyzerLifecycleSelect) {
      els.analyzerLifecycleSelect.value = incident.lifecycle_stage;
    }
    if (els.analyzerUpdateLifecycleBtn) {
      els.analyzerUpdateLifecycleBtn.disabled = state.updatingLifecycle;
    }

    els.feedbackIncidentStageBadge.className = `badge ${lifecycleBadgeClass(incident.lifecycle_stage)}`;
    els.feedbackIncidentStageBadge.textContent = incident.lifecycle_stage;

    if (incident.metrics) {
      els.analyzerMetricsWrap.hidden = false;
      const m = incident.metrics;
      els.analyzerMetrics.innerHTML = `
        <div class="metric-chip"><span>Error Rate</span><strong>${m.error_rate_pct ?? "—"}%</strong></div>
        <div class="metric-chip"><span>p99 Latency</span><strong>${m.latency_p99_ms ?? "—"} ms</strong></div>
        <div class="metric-chip"><span>CPU Usage</span><strong>${m.cpu_pct ?? "—"}%</strong></div>
        <div class="metric-chip"><span>Memory</span><strong>${m.memory_pct ?? "—"}%</strong></div>
      `;
    } else {
      els.analyzerMetricsWrap.hidden = true;
    }

    const modeBucket = state.analysisModesByIncidentId[incident.id] || {};
    const activeResult =
      modeBucket.latestMode === "cold"
        ? modeBucket.cold || modeBucket.memory
        : modeBucket.memory || modeBucket.cold;

    renderInvestigationReport(incident, activeResult);
    renderComparisonView(modeBucket);

    const diffView = renderAiVsEngineerComparisonHtml(
      incident,
      state.investigationsByIncidentId[incident.id] || [],
      state.feedbackByIncidentId[incident.id] || [],
      activeResult
    );
    if (els.aiEngineerDiffBadge) {
      els.aiEngineerDiffBadge.className = `badge ${diffView.badgeClass}`;
      els.aiEngineerDiffBadge.textContent = diffView.badgeText;
    }
    if (els.aiEngineerComparisonBody) {
      els.aiEngineerComparisonBody.innerHTML = diffView.html;
    }

    renderFeedbackHistory(incident.id);
  }

  function renderInvestigationReport(incident, result) {
    if (!incident || !result) {
      els.analyzerObservedWrap.hidden = true;
      els.analysisStatusBadge.className = "badge badge-pending";
      els.analysisStatusBadge.textContent = "Not Analyzed";
      els.analysisModeSubtitle.textContent =
        "Run Memory-Enabled or Cold-Start analysis to inspect hypotheses & memory references";
      els.analysisReportBody.innerHTML = `
        <p class="muted">
          ${
            incident
              ? `No analysis cached for <strong>${escapeHtml(incident.id)}</strong>. Click <strong>Analyze (Memory-Enabled)</strong> or <strong>Analyze (Cold-Start)</strong> above.`
              : "No incident selected."
          }
        </p>
      `;
      return;
    }

    // Observed Facts extracted deterministically
    if (result.observed_evidence && result.observed_evidence.length > 0) {
      els.analyzerObservedWrap.hidden = false;
      els.analyzerObservedList.innerHTML = result.observed_evidence
        .map(
          (ev) => `
          <li class="evidence-item">
            <div class="badge-row">
              <span class="badge badge-ok">Observed Fact</span>
              <span class="badge badge-tag">${escapeHtml(ev.source)}</span>
            </div>
            <span>${escapeHtml(ev.fact)}</span>
          </li>
        `
        )
        .join("");
    } else {
      els.analyzerObservedWrap.hidden = true;
    }

    const groqStatus = result.groq_llm ? result.groq_llm.status : "unknown";
    const hindsightStatus = result.hindsight_memory ? result.hindsight_memory.status : "unknown";
    const isMemoryMode =
      result.structured_analysis?.memory_enabled ??
      hindsightStatus !== "disabled_for_cold_start";

    els.analysisStatusBadge.className = `badge ${integrationBadgeClass(groqStatus)}`;
    els.analysisStatusBadge.textContent = groqStatus;
    els.analysisModeSubtitle.textContent = `${
      isMemoryMode ? "Memory-Enabled" : "Cold-Start"
    } · Analyzed ${formatUtcShort(result.analyzed_at)}`;

    const tm = result.analysis_telemetry || result.structured_analysis?.telemetry_metrics;
    const telemetryHtml = tm
      ? `
      <div class="metrics-strip">
        <div class="metric-chip"><span>Total Latency</span><strong>${tm.analysis_latency_ms} ms</strong></div>
        <div class="metric-chip"><span>Recalled</span><strong>${tm.retrieved_memory_count}</strong></div>
        <div class="metric-chip"><span>Validated Refs</span><strong>${tm.validated_memory_count}</strong></div>
        <div class="metric-chip"><span>Tokens</span><strong>${tm.total_tokens ?? "—"}</strong></div>
      </div>
    `
      : "";

    const domainBadges = (result.failure_domains || [])
      .map((d) => `<span class="badge badge-tag">${escapeHtml(d)}</span>`)
      .join("");
    const signalBadges = (result.detected_signals || [])
      .map((s) => `<span class="badge badge-sev2">${escapeHtml(s)}</span>`)
      .join("");

    const sa = result.structured_analysis;
    if (!sa) {
      const missingHtml = (result.missing_evidence || [])
        .map((m) => `<li>${escapeHtml(m)}</li>`)
        .join("");
      const retryMode = isMemoryMode ? "memory" : "cold";
      const rateLimitHint =
        groqStatus === "rate_limited"
          ? `<p class="panel-subtitle mt-xs">Groq free-tier rate/token limit reached; wait ~25 seconds before retrying.</p>`
          : "";
      els.analysisReportBody.innerHTML = `
        <div class="alert-banner alert-error">
          <div>
            <strong>Groq Analysis Unavailable (${escapeHtml(groqStatus)}):</strong>
            ${escapeHtml(result.groq_llm?.message || "Unknown Groq error.")}
            ${rateLimitHint}
          </div>
          <button class="btn btn-secondary btn-xs" type="button" data-retry-analyze="${retryMode}">
            Retry Analysis
          </button>
        </div>
        ${telemetryHtml}
        <div class="report-section">
          <h3>Deterministic Intake &amp; Domains</h3>
          <p>${escapeHtml(result.intake_summary)}</p>
          <div class="badge-row">${domainBadges}${signalBadges}</div>
        </div>
        <div class="report-section">
          <h3>Hindsight Memory Stage (${escapeHtml(hindsightStatus)})</h3>
          <p>${escapeHtml(result.hindsight_memory?.message || "")}</p>
        </div>
        ${
          missingHtml
            ? `<div class="report-section"><h3>Missing Evidence</h3><ul class="report-list">${missingHtml}</ul></div>`
            : ""
        }
      `;
      return;
    }

    const verifiedHtml = sa.engineer_verified_root_cause
      ? `
      <div class="verified-box">
        <strong>Engineer-Verified Root Cause:</strong>
        <p class="mt-xs">${escapeHtml(sa.engineer_verified_root_cause)}</p>
      </div>
    `
      : `
      <div class="disclaimer-box">
        <strong>Engineer Verification Status:</strong> Not yet verified by an engineer.
        ${escapeHtml(sa.verification_disclaimer)}
      </div>
    `;

    const hypothesesHtml = (sa.root_cause_hypotheses || [])
      .map(
        (h) => `
        <div class="hypothesis-card">
          <div class="incident-card-top">
            <div class="badge-row">
              <span class="badge badge-tag">Rank #${h.rank ?? 1}</span>
              <span class="badge badge-pending">AI Hypothesis (Unverified)</span>
            </div>
            <strong>${h.confidence_pct}% confidence</strong>
          </div>
          <div class="confidence-bar">
            <div class="confidence-fill" style="width: ${Math.max(0, Math.min(100, h.confidence_pct))}%"></div>
          </div>
          <p><strong>${escapeHtml(h.hypothesis)}</strong></p>
          <p class="panel-subtitle"><strong>Uncertainty:</strong> ${escapeHtml(h.uncertainty_notes)}</p>
          ${
            h.supporting_evidence && h.supporting_evidence.length
              ? `<ul class="report-list">${h.supporting_evidence
                  .map((e) => `<li>${escapeHtml(e)}</li>`)
                  .join("")}</ul>`
              : ""
          }
        </div>
      `
      )
      .join("");

    const impactHtml = sa.severity_and_impact
      ? `
      <div class="report-section">
        <h3>Severity &amp; Potential Impact</h3>
        <div class="badge-row">
          <span class="badge ${severityBadgeClass(sa.severity_and_impact.severity)}">${escapeHtml(
          sa.severity_and_impact.severity
        )}</span>
          ${domainBadges}
          ${signalBadges}
        </div>
        <p><strong>Blast Radius:</strong> ${escapeHtml(sa.severity_and_impact.blast_radius)}</p>
        <p><strong>Potential Impact:</strong> ${escapeHtml(sa.severity_and_impact.potential_impact)}</p>
      </div>
    `
      : "";

    const memRefsHtml = (sa.historical_memory_references || [])
      .map((ref) => {
        const relClass =
          ref.relevance_status === "relevant"
            ? "badge-ok"
            : ref.relevance_status === "conflicting"
            ? "badge-sev1"
            : ref.relevance_status === "unrelated"
            ? "badge-sev2"
            : "badge-tag";
        return `
        <div class="memory-ref-card">
          <div class="incident-card-top">
            <div class="badge-row">
              <span class="badge ${relClass}">${escapeHtml(ref.relevance_status)}</span>
              <span class="badge badge-tag">${escapeHtml(ref.source_type)}</span>
              ${
                ref.validated_against_recall
                  ? `<span class="badge badge-ok">Validated Recall</span>`
                  : ""
              }
            </div>
            ${ref.memory_id ? `<span class="mono muted">${escapeHtml(ref.memory_id)}</span>` : ""}
          </div>
          <p>${escapeHtml(ref.summary)}</p>
          <p class="panel-subtitle">${escapeHtml(ref.relevance_reason)}</p>
        </div>
      `;
      })
      .join("");

    const renderListSection = (title, items, extraBadge = "") =>
      items && items.length
        ? `
        <div class="report-section">
          <h3>${escapeHtml(title)} ${extraBadge}</h3>
          <ul class="report-list">${items.map((x) => `<li>${escapeHtml(x)}</li>`).join("")}</ul>
        </div>
      `
        : "";

    els.analysisReportBody.innerHTML = `
      ${telemetryHtml}
      ${verifiedHtml}
      <div class="report-section">
        <h3>Incident Summary <span class="badge badge-tag">${escapeHtml(sa.model_used)}</span></h3>
        <p>${escapeHtml(sa.incident_summary)}</p>
      </div>
      ${impactHtml}
      <div class="report-section">
        <h3>Ranked Root-Cause Hypotheses</h3>
        <div class="stack-list">${hypothesesHtml}</div>
      </div>
      <div class="report-section">
        <h3>Historical Memory References <span class="badge badge-tag">Untrusted Context</span></h3>
        <p class="panel-subtitle">${escapeHtml(result.hindsight_memory?.message || "")}</p>
        <div class="stack-list">${memRefsHtml}</div>
      </div>
      ${renderListSection("Diagnostic Steps", sa.recommended_diagnostic_steps, '<span class="badge badge-tag">Read-Only</span>')}
      ${renderListSection("Recommended Remediation", sa.recommended_remediation, '<span class="badge badge-sev2">Advisory — Human Approval</span>')}
      ${renderListSection("Remediation Risks", sa.remediation_risks)}
      ${renderListSection("Rollback Considerations", sa.rollback_considerations)}
      ${renderListSection("Missing Evidence", sa.missing_evidence)}
    `;
  }

  function renderComparisonView(modeBucket) {
    const cold = modeBucket?.cold;
    const memory = modeBucket?.memory;
    if (!cold && !memory) {
      els.comparisonBody.innerHTML = `
        <p class="muted">
          Run both <strong>Analyze (Cold-Start)</strong> and <strong>Analyze (Memory-Enabled)</strong>,
          or click <strong>Compare Modes</strong> to inspect them side by side.
        </p>
      `;
      return;
    }

    const renderSide = (label, res, retryMode) => {
      if (!res) {
        return `
          <div class="report-section">
            <h3>${escapeHtml(label)}</h3>
            <p class="muted">Not run yet for this incident.</p>
          </div>
        `;
      }
      const sa = res.structured_analysis;
      if (!sa) {
        return `
          <div class="report-section">
            <div class="incident-card-top">
              <h3>${escapeHtml(label)}</h3>
              <span class="badge badge-error">${escapeHtml(res.groq_llm?.status || "failed")}</span>
            </div>
            <p class="panel-subtitle">${escapeHtml(res.groq_llm?.message || "")}</p>
            <div>
              <button class="btn btn-secondary btn-xs" type="button" data-retry-analyze="${retryMode}">
                Retry ${escapeHtml(label)}
              </button>
            </div>
          </div>
        `;
      }
      const hyp = sa.root_cause_hypotheses?.[0];
      const tm = sa.telemetry_metrics;
      return `
        <div class="report-section">
          <div class="incident-card-top">
            <h3>${escapeHtml(label)}</h3>
            <span class="badge badge-tag">${hyp ? `${hyp.confidence_pct}% conf` : "—"}</span>
          </div>
          <p><strong>Top Hypothesis:</strong> ${escapeHtml(hyp?.hypothesis || "No hypothesis generated.")}</p>
          <p class="panel-subtitle"><strong>Top Remediation:</strong> ${escapeHtml(
            sa.recommended_remediation?.[0] || "—"
          )}</p>
          <div class="badge-row">
            <span class="badge badge-tag">Latency: ${tm?.analysis_latency_ms ?? "—"}ms</span>
            <span class="badge badge-tag">Tokens: ${tm?.total_tokens ?? "—"}</span>
            <span class="badge badge-tag">Validated Refs: ${tm?.validated_memory_count ?? 0}</span>
          </div>
        </div>
      `;
    };

    els.comparisonBody.innerHTML = `
      <div class="comparison-grid">
        ${renderSide("Cold-Start (use_memory=false)", cold, "cold")}
        ${renderSide("Memory-Enabled (use_memory=true)", memory, "memory")}
      </div>
    `;
  }

  async function runIncidentAnalysis(incidentId, useMemory) {
    if (!incidentId || state.analyzing) return false;
    const reqSessionVersion = state.sessionVersion;
    state.analyzing = true;
    els.analyzerErrorBanner.hidden = true;
    els.runMemoryAnalysisBtn.disabled = true;
    els.runColdAnalysisBtn.disabled = true;
    els.runCompareBtn.disabled = true;
    els.analysisLoading.hidden = false;
    els.analysisLoadingText.textContent = useMemory
      ? "Running evidence extraction, Hindsight memory recall, and Groq synthesis..."
      : "Running cold-start evidence extraction and Groq synthesis (memory skipped)...";

    try {
      const result = await apiFetch(
        `/api/incidents/${encodeURIComponent(incidentId)}/analyze?use_memory=${useMemory ? "true" : "false"}`,
        { method: "POST" }
      );
      if (isSessionStale(reqSessionVersion)) return false;

      const bucket = state.analysisModesByIncidentId[incidentId] || {};
      if (useMemory) {
        bucket.memory = result;
        bucket.latestMode = "memory";
      } else {
        bucket.cold = result;
        bucket.latestMode = "cold";
      }
      state.analysisModesByIncidentId[incidentId] = bucket;

      await Promise.all([loadIncidents(), loadIncidentInvestigations(incidentId), loadAnalytics()]);
      if (isSessionStale(reqSessionVersion)) return false;

      renderAnalyzer();
      renderRunbooks();
      const succeeded = Boolean(result.structured_analysis);
      showToast(
        succeeded
          ? `${useMemory ? "Memory-enabled" : "Cold-start"} analysis finished for ${incidentId}`
          : `${useMemory ? "Memory-enabled" : "Cold-start"} partial result (${result.groq_llm?.status || "degraded"})`
      );
      return succeeded;
    } catch (err) {
      if (err.staleSession || isSessionStale(reqSessionVersion)) return false;
      const roleInfo = state.authSession ? ` (signed in as ${state.authSession.role})` : "";
      els.analyzerErrorText.textContent = err.isForbidden
        ? `Permission restricted${roleInfo}: ${err.message}`
        : `Analysis request failed: ${err.message}`;
      els.analyzerErrorBanner.hidden = false;
      showToast(`Analysis failed: ${err.message}`);
      return false;
    } finally {
      state.analyzing = false;
      els.runMemoryAnalysisBtn.disabled = false;
      els.runColdAnalysisBtn.disabled = false;
      els.runCompareBtn.disabled = false;
      els.analysisLoading.hidden = true;
    }
  }

  async function runComparison(incidentId) {
    if (!incidentId || state.analyzing) return;
    const bucket = state.analysisModesByIncidentId[incidentId] || {};
    let coldOk = Boolean(bucket.cold?.structured_analysis);
    if (!coldOk) {
      coldOk = await runIncidentAnalysis(incidentId, false);
      renderComparisonView(state.analysisModesByIncidentId[incidentId] || {});
    }
    const updatedBucket = state.analysisModesByIncidentId[incidentId] || {};
    if (!updatedBucket.memory?.structured_analysis) {
      await runIncidentAnalysis(incidentId, true);
    }
    // Preserve whichever side succeeded (even if the second request hit 429, timeout, or 403)
    renderComparisonView(state.analysisModesByIncidentId[incidentId] || {});
  }

  function formatRetentionStatusMeta(ret) {
    const status = ret?.status || "not_eligible";
    if (status === "retained") {
      return { label: "retained (Learned)", badgeClass: "badge-ok" };
    }
    if (status === "already_retained_idempotent") {
      return { label: "already_retained_idempotent", badgeClass: "badge-ok" };
    }
    if (status === "failed_retryable") {
      return { label: "failed_retryable", badgeClass: "badge-error" };
    }
    return { label: "not_eligible (SQLite Only)", badgeClass: "badge-pending" };
  }

  function updateRetentionPreview() {
    if (!els.fbRetentionPreview) return;
    const isVerified = Boolean(els.fbIsVerified?.checked);
    const outcome = els.fbOutcome?.value || "successful";
    const retainToggle = els.fbRetainToHindsight ? Boolean(els.fbRetainToHindsight.checked) : true;
    const bankName = state.memoryStatus?.bank_id || "configured Hindsight bank";

    if (!retainToggle) {
      els.fbRetentionPreview.className = "retention-preview preview-muted";
      els.fbRetentionPreview.innerHTML =
        "Hindsight retention disabled — feedback will be persisted in SQLite only (<code>not_eligible</code>).";
      return;
    }
    if (isVerified && outcome === "successful") {
      els.fbRetentionPreview.className = "retention-preview preview-eligible";
      els.fbRetentionPreview.innerHTML = `Eligible for Hindsight retention — verified successful resolution will be retained in <span class="mono">${escapeHtml(
        bankName
      )}</span>.`;
      return;
    }
    els.fbRetentionPreview.className = "retention-preview preview-muted";
    els.fbRetentionPreview.innerHTML =
      "SQLite only — Hindsight retains only when <strong>Explicitly Verified</strong> is checked AND <strong>Resolution Outcome</strong> is <strong>Successful</strong>.";
  }

  function renderFeedbackCard(fb) {
    const ret = fb.hindsight_retention || {};
    const retMeta = formatRetentionStatusMeta(ret);
    const isRetrying = Boolean(state.retryingFeedbackIds[fb.feedback_id]);
    const evidenceList =
      fb.supporting_evidence && fb.supporting_evidence.length
        ? `<ul class="report-list mt-xs">${fb.supporting_evidence
            .map((e) => `<li>${escapeHtml(e)}</li>`)
            .join("")}</ul>`
        : "";

    return `
      <article class="feedback-card">
        <div class="incident-card-top">
          <div class="badge-row">
            <span class="mono">${escapeHtml(fb.feedback_id)}</span>
            <span class="badge badge-tag">${escapeHtml(fb.hypothesis_decision)}</span>
            <span class="badge ${fb.is_verified ? "badge-verified" : "badge-submitted"}">${
      fb.is_verified ? "Verified" : "Unverified"
    }</span>
            <span class="badge badge-tag">${escapeHtml(fb.resolution_outcome)}</span>
          </div>
          <div class="badge-row">
            ${
              ret.deduplicated
                ? `<span class="badge badge-tag">Idempotent Replay</span>`
                : ""
            }
            <span class="badge ${retMeta.badgeClass}">Hindsight: ${escapeHtml(retMeta.label)}</span>
          </div>
        </div>
        <p><strong>Verified Root Cause:</strong> ${escapeHtml(fb.engineer_verified_root_cause)}</p>
        <p><strong>Actual Remediation:</strong> ${escapeHtml(fb.actual_remediation)}</p>
        ${
          fb.original_ai_hypothesis
            ? `<p class="panel-subtitle"><strong>Original AI Hypothesis (Preserved):</strong> ${escapeHtml(
                fb.original_ai_hypothesis
              )}</p>`
            : ""
        }
        ${
          fb.engineer_notes
            ? `<p class="panel-subtitle"><strong>Engineer Notes:</strong> ${escapeHtml(fb.engineer_notes)}</p>`
            : ""
        }
        ${evidenceList}
        <p class="panel-subtitle">
          Learning Applied: <strong>${ret.retained ? "Yes" : "No"}</strong> ·
          Items: <span class="mono">${ret.items_count ?? 0}</span> ·
          Bank: <span class="mono">${escapeHtml(ret.bank_id || "—")}</span> ·
          Doc: <span class="mono">${escapeHtml(ret.document_id || "—")}</span> ·
          By ${escapeHtml(fb.verified_by)} at ${escapeHtml(formatUtcShort(fb.verification_timestamp))}
        </p>
        ${
          ret.error_detail
            ? `<p class="panel-subtitle text-error">${escapeHtml(ret.error_detail)}</p>`
            : ""
        }
        ${
          ret.retryable
            ? `<div><button class="btn btn-secondary btn-xs" data-retry-feedback="${escapeHtml(
                fb.feedback_id
              )}" data-retry-incident="${escapeHtml(fb.incident_id)}" type="button" ${
                isRetrying ? "disabled" : ""
              }>${isRetrying ? "Retrying..." : "Retry Hindsight Retention"}</button></div>`
            : ""
        }
      </article>
    `;
  }

  function renderFeedbackHistory(incidentId) {
    if (!incidentId) {
      els.analyzerFeedbackHistory.innerHTML = `<p class="muted">No incident selected.</p>`;
      return;
    }
    const items = state.feedbackByIncidentId[incidentId] || [];
    if (items.length === 0) {
      els.analyzerFeedbackHistory.innerHTML = `<p class="muted">No engineer feedback submitted for ${escapeHtml(
        incidentId
      )} yet.</p>`;
      return;
    }

    els.analyzerFeedbackHistory.innerHTML = items.map((fb) => renderFeedbackCard(fb)).join("");
  }

  async function handleSubmitFeedback(event) {
    event.preventDefault();
    const incidentId = state.selectedIncidentId;
    if (!incidentId || state.submittingFeedback) return;

    const reqSessionVersion = state.sessionVersion;
    state.submittingFeedback = true;
    els.feedbackFormError.hidden = true;
    els.submitFeedbackBtn.disabled = true;
    els.submitFeedbackBtn.textContent = "Submitting Feedback...";

    const formData = new FormData(els.feedbackForm);
    const rawEvidence = String(formData.get("supporting_evidence") || "");
    const payload = {
      hypothesis_decision: String(formData.get("hypothesis_decision") || "corrected"),
      engineer_verified_root_cause: String(
        formData.get("engineer_verified_root_cause") || ""
      ).trim(),
      actual_remediation: String(formData.get("actual_remediation") || "").trim(),
      resolution_outcome: String(formData.get("resolution_outcome") || "successful"),
      supporting_evidence: rawEvidence
        .split(/\r?\n/)
        .map((line) => line.trim())
        .filter(Boolean),
      engineer_notes: String(formData.get("engineer_notes") || "").trim() || null,
      verified_by:
        state.authSession && state.authSession.token && state.authSession.username
          ? state.authSession.username
          : String(formData.get("verified_by") || getAuthenticatedHandle()).trim() ||
            getAuthenticatedHandle(),
      is_verified: Boolean(els.fbIsVerified?.checked),
      retain_to_hindsight: els.fbRetainToHindsight ? Boolean(els.fbRetainToHindsight.checked) : true,
    };

    try {
      const resp = await apiFetch(`/api/incidents/${encodeURIComponent(incidentId)}/feedback`, {
        method: "POST",
        body: JSON.stringify(payload),
      });
      if (isSessionStale(reqSessionVersion)) return;

      els.feedbackForm.reset();
      if (els.fbRetainToHindsight) els.fbRetainToHindsight.checked = true;
      syncAuthenticatedIdentityFields();
      updateRetentionPreview();
      await Promise.all([
        loadIncidents(),
        loadIncidentDetail(incidentId),
        loadIncidentFeedback(incidentId),
        loadMemoryStatus(),
        loadAnalytics(),
        loadRunbooks(),
      ]);
      if (isSessionStale(reqSessionVersion)) return;

      renderAnalyzer();
      if (state.inspectedHistoryIncidentId === incidentId) {
        inspectIncidentHistory(incidentId);
      }
      const retStatus = resp.feedback?.hindsight_retention?.status;
      if (resp.feedback?.hindsight_retention?.deduplicated) {
        showToast(`Feedback already retained (${retStatus})`);
      } else {
        showToast(
          resp.learning_applied
            ? `Feedback saved & learned in Hindsight (${retStatus})`
            : `Feedback saved (${retStatus})`
        );
      }
    } catch (err) {
      if (err.staleSession || isSessionStale(reqSessionVersion)) return;
      if (err.isForbidden) {
        els.feedbackFormError.textContent = `Permission restricted (role '${state.authSession?.role || "unknown"}'): ${err.message}`;
      } else if (err.status === 401) {
        els.feedbackFormError.textContent = `Authentication required: ${err.message}`;
      } else {
        els.feedbackFormError.textContent = `Feedback submission failed: ${err.message}`;
      }
      els.feedbackFormError.hidden = false;
    } finally {
      state.submittingFeedback = false;
      els.submitFeedbackBtn.disabled = false;
      els.submitFeedbackBtn.textContent = "Submit Engineer Feedback";
    }
  }

  async function handleRetryRetention(incidentId, feedbackId) {
    if (!incidentId || !feedbackId || state.retryingFeedbackIds[feedbackId]) return;
    const reqSessionVersion = state.sessionVersion;
    state.retryingFeedbackIds[feedbackId] = true;
    document.querySelectorAll(`[data-retry-feedback="${CSS.escape(feedbackId)}"]`).forEach((btn) => {
      btn.disabled = true;
      btn.textContent = "Retrying...";
    });
    try {
      const resp = await apiFetch(
        `/api/incidents/${encodeURIComponent(incidentId)}/feedback/${encodeURIComponent(
          feedbackId
        )}/retry-retention`,
        { method: "POST" }
      );
      if (isSessionStale(reqSessionVersion)) return;
      await Promise.all([loadIncidentFeedback(incidentId), loadMemoryStatus(), loadAnalytics()]);
      if (isSessionStale(reqSessionVersion)) return;
      showToast(
        resp.learning_applied
          ? "Hindsight retention retry succeeded!"
          : `Retry did not retain: ${resp.feedback?.hindsight_retention?.error_detail || ""}`
      );
    } catch (err) {
      if (err.staleSession || isSessionStale(reqSessionVersion)) return;
      showToast(
        err.isForbidden
          ? `Permission restricted: ${err.message}`
          : `Retry failed: ${err.message}`
      );
    } finally {
      delete state.retryingFeedbackIds[feedbackId];
      if (!isSessionStale(reqSessionVersion)) {
        if (state.selectedIncidentId === incidentId) {
          renderAnalyzer();
        }
        if (state.inspectedHistoryIncidentId === incidentId) {
          renderHistoryInspectorDetails(incidentId);
        }
      }
    }
  }

  function renderHistory() {
    const records = state.historyFiltersActive ? state.historyIncidents : state.incidents;
    const totalCount = state.stats?.total ?? state.incidents.length;

    els.historyCount.textContent = `Showing ${records.length} of ${totalCount} persisted incident record(s)${
      state.historyFiltersActive ? " (filtered via backend)" : ""
    }`;

    if (records.length === 0) {
      els.historyTableBody.innerHTML = `
        <tr>
          <td colspan="7" class="muted">No incidents match the current filters.</td>
        </tr>
      `;
      return;
    }

    els.historyTableBody.innerHTML = records
      .map(
        (inc) => `
        <tr>
          <td class="mono">${escapeHtml(inc.id)}</td>
          <td><span class="badge ${severityBadgeClass(inc.severity)}">${escapeHtml(inc.severity)}</span></td>
          <td>
            <strong>${escapeHtml(inc.title)}</strong>
            <div class="panel-subtitle">${escapeHtml(inc.service)} · ${escapeHtml(inc.environment)}</div>
          </td>
          <td><span class="badge ${statusBadgeClass(inc.status)}">${escapeHtml(inc.status)}</span></td>
          <td><span class="badge ${lifecycleBadgeClass(inc.lifecycle_stage)}">${escapeHtml(
          inc.lifecycle_stage
        )}</span></td>
          <td class="mono">${escapeHtml(formatUtcShort(inc.created_at))}</td>
          <td>
            <div class="badge-row">
              <button class="btn btn-secondary btn-xs" data-inspect-history="${escapeHtml(
                inc.id
              )}" type="button">
                History
              </button>
              <button class="btn btn-ghost btn-xs" data-open-incident="${escapeHtml(
                inc.id
              )}" type="button">
                Analyze
              </button>
            </div>
          </td>
        </tr>
      `
      )
      .join("");
  }

  function renderHistoryInspectorDetails(incidentId) {
    const inc =
      state.incidents.find((item) => item.id === incidentId) ||
      state.historyIncidents.find((item) => item.id === incidentId);
    if (!inc) return;

    els.historyInspectorPanel.hidden = false;
    els.historyInspectorTitle.textContent = `${inc.id} — ${inc.title}`;
    els.historyInspectorSubtitle.textContent = `Service: ${inc.service} · Status: ${inc.status} · Lifecycle: ${inc.lifecycle_stage}`;
    els.historyLifecycleSelect.value = inc.lifecycle_stage;
    renderLifecycleStepper(els.historyLifecycleStepper, inc);

    const invs = state.investigationsByIncidentId[incidentId] || [];
    const feedbacks = state.feedbackByIncidentId[incidentId] || [];
    if (els.historyAiVsEngineerDiff) {
      const diffView = renderAiVsEngineerComparisonHtml(inc, invs, feedbacks, null);
      els.historyAiVsEngineerDiff.innerHTML = `
        <div class="report-section">
          <div class="incident-card-top">
            <h3>AI Hypothesis vs. Engineer Verification Comparison</h3>
            <span class="badge ${diffView.badgeClass}">${escapeHtml(diffView.badgeText)}</span>
          </div>
          ${diffView.html}
        </div>
      `;
    }

    if (invs.length === 0) {
      els.historyAiSnapshots.innerHTML = `<p class="muted">No AI investigations persisted for this incident yet.</p>`;
    } else {
      els.historyAiSnapshots.innerHTML = invs
        .map((rec) => {
          const sa = rec.analysis.structured_analysis;
          const hyp = sa?.root_cause_hypotheses?.[0];
          return `
          <div class="report-section">
            <div class="incident-card-top">
              <div class="badge-row">
                <span class="badge badge-tag">#${rec.investigation_id}</span>
                <span class="badge badge-tag">${rec.use_memory ? "Memory-Enabled" : "Cold-Start"}</span>
                <span class="badge ${integrationBadgeClass(
                  rec.analysis.groq_llm?.status
                )}">${escapeHtml(rec.analysis.groq_llm?.status || "unknown")}</span>
              </div>
              <span class="mono muted">${escapeHtml(formatUtcShort(rec.analyzed_at))}</span>
            </div>
            ${
              hyp
                ? `<p><strong>AI Hypothesis (${hyp.confidence_pct}%, Unverified):</strong> ${escapeHtml(
                    hyp.hypothesis
                  )}</p>`
                : `<p class="muted">${escapeHtml(rec.analysis.groq_llm?.message || "")}</p>`
            }
          </div>
        `;
        })
        .join("");
    }

    if (feedbacks.length === 0) {
      els.historyEngineerRecords.innerHTML = inc.root_cause_summary
        ? `<div class="verified-box"><strong>Root Cause Summary:</strong><p class="mt-xs">${escapeHtml(
            inc.root_cause_summary
          )}</p><p class="panel-subtitle mt-xs">${escapeHtml(inc.resolution_notes || "")}</p></div>`
        : `<p class="muted">No engineer corrections submitted yet.</p>`;
    } else {
      els.historyEngineerRecords.innerHTML = feedbacks.map((fb) => renderFeedbackCard(fb)).join("");
    }
  }

  async function inspectIncidentHistory(incidentId) {
    if (!incidentId) return;
    const reqSessionVersion = state.sessionVersion;
    state.inspectedHistoryIncidentId = incidentId;
    if (els.historyLifecycleNotes) els.historyLifecycleNotes.value = "";
    renderHistoryInspectorDetails(incidentId);
    els.historyAiSnapshots.innerHTML = `<p class="muted">Loading persisted AI snapshots...</p>`;
    els.historyEngineerRecords.innerHTML = `<p class="muted">Loading engineer feedback records...</p>`;

    await Promise.all([
      loadIncidentDetail(incidentId),
      loadIncidentInvestigations(incidentId),
      loadIncidentFeedback(incidentId),
    ]);
    if (isSessionStale(reqSessionVersion)) return;

    renderHistoryInspectorDetails(incidentId);
  }

  async function handleUpdateLifecycle(incidentId, nextStage, notesInputEl = null, buttonEl = null) {
    if (!incidentId || !nextStage || state.updatingLifecycle) return;
    const reqSessionVersion = state.sessionVersion;
    state.updatingLifecycle = true;
    const origText = buttonEl ? buttonEl.textContent : "Update Stage";
    if (buttonEl) {
      buttonEl.disabled = true;
      buttonEl.textContent = "Updating...";
    }
    const notesVal = notesInputEl ? notesInputEl.value.trim() : "";
    try {
      const payload = { lifecycle_stage: nextStage };
      if (notesVal) payload.notes = notesVal;
      await apiFetch(`/api/incidents/${encodeURIComponent(incidentId)}/lifecycle`, {
        method: "PATCH",
        body: JSON.stringify(payload),
      });
      if (isSessionStale(reqSessionVersion)) return;
      if (notesInputEl) notesInputEl.value = "";
      await Promise.all([
        loadIncidents(),
        loadIncidentDetail(incidentId),
        loadAnalytics(),
        state.historyFiltersActive ? loadHistoryIncidents() : Promise.resolve(),
      ]);
      if (isSessionStale(reqSessionVersion)) return;
      if (state.inspectedHistoryIncidentId === incidentId) {
        renderHistoryInspectorDetails(incidentId);
      }
      renderAnalyzer();
      showToast(`Lifecycle updated to '${nextStage}'`);
    } catch (err) {
      if (err.staleSession || isSessionStale(reqSessionVersion)) return;
      showToast(
        err.isForbidden
          ? `Permission restricted: ${err.message}`
          : `Lifecycle update rejected: ${err.message}`
      );
    } finally {
      state.updatingLifecycle = false;
      if (buttonEl) {
        buttonEl.disabled = false;
        buttonEl.textContent = origText;
      }
    }
  }

  async function loadMemoryStatus() {
    const reqSessionVersion = state.sessionVersion;
    try {
      const data = await apiFetch("/api/memory/status");
      if (isSessionStale(reqSessionVersion)) return;
      state.memoryStatus = data;
      els.memoryStatusBadge.className = `badge ${integrationBadgeClass(data.connectivity_state)}`;
      els.memoryStatusBadge.textContent = data.connectivity_state;
      els.memoryNotice.textContent = data.notice;
      els.memoryProvider.textContent = data.provider;
      els.memoryBankId.textContent = data.bank_id;
      els.memoryConfigured.textContent =
        data.connectivity_state === "connected"
          ? `Connected (v${data.api_version || "?"})`
          : data.connectivity_state;
      els.memoryRecordsCount.textContent = String(data.records_count);

      els.memoryCapabilitiesGrid.innerHTML = (data.capabilities || [])
        .map(
          (cap) => `
          <article class="capability-card">
            <div class="integration-item-head">
              <h3>${escapeHtml(cap.operation)}</h3>
              <span class="badge ${integrationBadgeClass(
                cap.status === "active" ? "connected" : cap.status
              )}">${escapeHtml(cap.status)}</span>
            </div>
            <p class="detail-text muted">${escapeHtml(cap.description)}</p>
            <div class="capability-endpoint">${escapeHtml(cap.endpoint_plan)}</div>
          </article>
        `
        )
        .join("");
      updateRetentionPreview();
    } catch (err) {
      if (err.staleSession || isSessionStale(reqSessionVersion)) return;
      els.memoryStatusBadge.className = "badge badge-error";
      els.memoryStatusBadge.textContent = "unreachable";
      els.memoryNotice.textContent = `Unable to fetch memory status: ${err.message}`;
    }
  }

  function renderRetainSelector() {
    if (!els.retainIncidentSelect) return;
    const verifiedIncidents = state.incidents.filter((inc) => inc.lifecycle_stage === "verified");
    const currentVal = els.retainIncidentSelect.value;
    els.retainIncidentSelect.innerHTML =
      `<option value="">Select a verified incident...</option>` +
      verifiedIncidents
        .map(
          (inc) =>
            `<option value="${escapeHtml(inc.id)}">${escapeHtml(inc.id)} · ${escapeHtml(
              inc.service
            )} — ${escapeHtml(inc.title)}</option>`
        )
        .join("");
    if (currentVal && verifiedIncidents.some((inc) => inc.id === currentVal)) {
      els.retainIncidentSelect.value = currentVal;
    }
    updateRetainPreview();
  }

  async function updateRetainPreview() {
    if (!els.retainPreviewBox || !els.retainIncidentSelect) return;
    const incidentId = els.retainIncidentSelect.value;
    if (!incidentId) {
      els.retainPreviewBox.hidden = true;
      els.retainPreviewBox.innerHTML = "";
      return;
    }
    const reqSessionVersion = state.sessionVersion;
    if (!state.feedbackByIncidentId[incidentId]) {
      await loadIncidentFeedback(incidentId);
      if (isSessionStale(reqSessionVersion)) return;
    }
    const inc = state.incidents.find((item) => item.id === incidentId);
    const verifiedFb = (state.feedbackByIncidentId[incidentId] || []).find(
      (fb) => fb.is_verified && fb.resolution_outcome === "successful"
    );
    if (!inc || !verifiedFb) {
      els.retainPreviewBox.hidden = false;
      els.retainPreviewBox.className = "retention-preview preview-muted";
      els.retainPreviewBox.innerHTML =
        "No matching verified successful feedback record found in SQLite for this incident yet.";
      return;
    }
    els.retainPreviewBox.hidden = false;
    els.retainPreviewBox.className = "retention-preview preview-eligible";
    els.retainPreviewBox.innerHTML = `
      <div><strong>Verified Root Cause:</strong> ${escapeHtml(verifiedFb.engineer_verified_root_cause)}</div>
      <div class="mt-xs"><strong>Verified Resolution:</strong> ${escapeHtml(verifiedFb.actual_remediation)}</div>
      <div class="panel-subtitle mt-xs">Current Hindsight status: <span class="mono">${escapeHtml(
        verifiedFb.hindsight_retention?.status || "unknown"
      )}</span></div>
    `;
  }

  async function handleRetainVerifiedMemory(event) {
    event.preventDefault();
    if (state.retainingMemory || !els.retainIncidentSelect) return;
    const incidentId = els.retainIncidentSelect.value;
    if (!incidentId) return;

    const reqSessionVersion = state.sessionVersion;
    state.retainingMemory = true;
    els.retainSubmitBtn.disabled = true;
    els.retainSubmitBtn.textContent = "Retaining...";
    els.retainFormResult.innerHTML = "";

    try {
      if (!state.feedbackByIncidentId[incidentId]) {
        await loadIncidentFeedback(incidentId);
        if (isSessionStale(reqSessionVersion)) return;
      }
      const inc = state.incidents.find((item) => item.id === incidentId);
      const verifiedFb = (state.feedbackByIncidentId[incidentId] || []).find(
        (fb) => fb.is_verified && fb.resolution_outcome === "successful"
      );
      if (!inc || !verifiedFb) {
        throw new Error(
          "Selected incident requires verified successful engineer feedback in SQLite before retaining."
        );
      }

      const res = await apiFetch("/api/memory/retain", {
        method: "POST",
        body: JSON.stringify({
          incident_id: inc.id,
          service: inc.service,
          severity: inc.severity,
          verified_root_cause: verifiedFb.engineer_verified_root_cause,
          verified_resolution: verifiedFb.actual_remediation,
          symptoms: inc.symptoms,
          tags: inc.tags || [],
        }),
      });
      if (isSessionStale(reqSessionVersion)) return;

      await loadMemoryStatus();
      if (isSessionStale(reqSessionVersion)) return;

      els.retainFormResult.innerHTML = `
        <div class="verified-box">
          <strong>Retained in Hindsight Bank <span class="mono">${escapeHtml(res.bank_id)}</span></strong>
          <p class="panel-subtitle mt-xs">Document: <span class="mono">${escapeHtml(
            res.document_id || "—"
          )}</span> · Items: ${res.items_count}</p>
        </div>
      `;
      showToast(`Retained verified resolution for ${inc.id}`);
    } catch (err) {
      if (err.staleSession || isSessionStale(reqSessionVersion)) return;
      els.retainFormResult.innerHTML = `<div class="alert-banner alert-error"><span>Retain failed: ${escapeHtml(
        err.message
      )}</span></div>`;
    } finally {
      state.retainingMemory = false;
      els.retainSubmitBtn.disabled = false;
      els.retainSubmitBtn.textContent = "Retain Verified Resolution";
    }
  }

  async function handleMemoryRecall(event) {
    event.preventDefault();
    const reqSessionVersion = state.sessionVersion;
    els.recallSubmitBtn.disabled = true;
    els.recallSubmitBtn.textContent = "Recalling...";
    els.memoryRecallResults.innerHTML = `<div class="loading-box"><span class="spinner"></span><span>Querying Hindsight...</span></div>`;

    try {
      const res = await apiFetch("/api/memory/recall", {
        method: "POST",
        body: JSON.stringify({
          query: els.recallQueryInput.value.trim(),
          budget: els.recallBudget.value,
          max_tokens: 2048,
        }),
      });
      if (isSessionStale(reqSessionVersion)) return;
      if (!res.results || res.results.length === 0) {
        els.memoryRecallResults.innerHTML = `<p class="muted">0 memory units recalled from bank <span class="mono">${escapeHtml(
          res.bank_id
        )}</span>.</p>`;
        return;
      }
      els.memoryRecallResults.innerHTML = res.results
        .map(
          (item) => `
          <div class="memory-ref-card">
            <div class="incident-card-top">
              <span class="badge badge-tag">${escapeHtml(item.type || "memory")}</span>
              <span class="mono muted">${escapeHtml(item.id)}</span>
            </div>
            <p>${escapeHtml(item.text)}</p>
            <p class="panel-subtitle">${escapeHtml(item.untrusted_data_notice)}</p>
          </div>
        `
        )
        .join("");
    } catch (err) {
      if (err.staleSession || isSessionStale(reqSessionVersion)) return;
      els.memoryRecallResults.innerHTML = `<div class="alert-banner alert-error"><span>Recall failed: ${escapeHtml(
        err.message
      )}</span></div>`;
    } finally {
      els.recallSubmitBtn.disabled = false;
      els.recallSubmitBtn.textContent = "Run Recall";
    }
  }

  async function handleMemoryReflect(event) {
    event.preventDefault();
    const reqSessionVersion = state.sessionVersion;
    els.reflectSubmitBtn.disabled = true;
    els.reflectSubmitBtn.textContent = "Reflecting...";
    els.memoryReflectResults.innerHTML = `<div class="loading-box"><span class="spinner"></span><span>Reflecting over retained memories...</span></div>`;

    try {
      const res = await apiFetch("/api/memory/reflect", {
        method: "POST",
        body: JSON.stringify({
          query: els.reflectQueryInput.value.trim(),
          budget: els.reflectBudget.value,
          include_facts: true,
        }),
      });
      if (isSessionStale(reqSessionVersion)) return;
      const breakdown = res.based_on_breakdown
        ? `memories=${res.based_on_breakdown.memories ?? 0}, mental_models=${
            res.based_on_breakdown.mental_models ?? 0
          }`
        : "";
      els.memoryReflectResults.innerHTML = `
        <div class="report-section">
          <div class="badge-row">
            <span class="badge badge-ok">based_on_count: ${res.based_on_count}</span>
            ${breakdown ? `<span class="badge badge-tag">${escapeHtml(breakdown)}</span>` : ""}
          </div>
          <p>${escapeHtml(res.text)}</p>
          <p class="panel-subtitle">${escapeHtml(res.untrusted_data_notice)}</p>
        </div>
      `;
    } catch (err) {
      if (err.staleSession || isSessionStale(reqSessionVersion)) return;
      els.memoryReflectResults.innerHTML = `<div class="alert-banner alert-error"><span>Reflect failed: ${escapeHtml(
        err.message
      )}</span></div>`;
    } finally {
      els.reflectSubmitBtn.disabled = false;
      els.reflectSubmitBtn.textContent = "Run Reflect";
    }
  }

  function persistAuthSession(session, { clearOnNull = true } = {}) {
    const currentVersion = Number.isInteger(state.sessionVersion) ? state.sessionVersion : 0;
    state.sessionVersion = currentVersion + 1;
    state.authSession = session;
    try {
      if (session && session.token) {
        window.sessionStorage.setItem(STORAGE_AUTH_KEY, JSON.stringify(session));
      } else {
        window.sessionStorage.removeItem(STORAGE_AUTH_KEY);
      }
    } catch (_) {
      // Ignore storage error
    }
    renderAuthUi();
    if (!session && clearOnNull) {
      clearSensitiveUiState();
    }
  }

  function renderAuthUi() {
    if (state.authSession && state.authSession.token) {
      const role = state.authSession.role || "viewer";
      els.sidebarAuthBadge.className = `badge ${role === "viewer" ? "badge-pending" : "badge-ok"}`;
      els.sidebarAuthBadge.textContent = `${state.authSession.username} (${role})`;
      els.authOpenBtn.textContent = "Switch Role";
      els.authLogoutBtn.hidden = false;
    } else {
      els.sidebarAuthBadge.className = "badge badge-tag";
      els.sidebarAuthBadge.textContent = "Guest (Read)";
      els.authOpenBtn.textContent = "Sign In";
      els.authLogoutBtn.hidden = true;
    }
    syncAuthenticatedIdentityFields();
    renderRbacBanners();
  }

  function openAuthModal(hintText = null, preferredRole = null) {
    els.authFormError.hidden = true;
    if (els.authModalHint) {
      els.authModalHint.textContent =
        typeof hintText === "string" && hintText
          ? hintText
          : "SRE or Admin authentication is required for verification, Hindsight retention, and runbook creation";
    }
    if (els.authUsername && state.authSession?.username) {
      els.authUsername.value = state.authSession.username;
    }
    if (els.authRole && preferredRole) {
      els.authRole.value = preferredRole;
    }
    els.authPasscode.value = "";
    els.authModal.hidden = false;
    els.authPasscode.focus();
  }

  function closeAuthModal() {
    els.authModal.hidden = true;
  }

  async function verifyAuthSession() {
    renderAuthUi();
    if (!state.authSession || !state.authSession.token) return;
    const reqSessionVersion = state.sessionVersion;
    try {
      const me = await apiFetch("/api/auth/me", { silentAuthCheck: true });
      if (isSessionStale(reqSessionVersion)) return;
      state.authSession = {
        ...state.authSession,
        username: me.username,
        role: me.role,
      };
      try {
        window.sessionStorage.setItem(STORAGE_AUTH_KEY, JSON.stringify(state.authSession));
      } catch (_) {
        // Ignore storage error
      }
      renderAuthUi();
    } catch (err) {
      if (err.staleSession || isSessionStale(reqSessionVersion)) return;
      if (err.status === 401) {
        persistAuthSession(null);
      }
    }
  }

  async function handleLoginSubmit(event) {
    event.preventDefault();
    els.authFormError.hidden = true;
    els.authSubmitBtn.disabled = true;
    els.authSubmitBtn.textContent = "Signing in...";
    try {
      const data = await apiFetch("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({
          username: (els.authUsername.value || "").trim(),
          role: els.authRole.value,
          passcode: els.authPasscode.value,
        }),
      });
      persistAuthSession({
        token: data.access_token,
        username: data.username,
        role: data.role,
      });
      clearGlobalError();
      closeAuthModal();
      showToast(`Signed in as ${data.username} (${data.role})`);
      await refreshAll();
    } catch (err) {
      els.authFormError.textContent = err.message;
      els.authFormError.hidden = false;
    } finally {
      els.authSubmitBtn.disabled = false;
      els.authSubmitBtn.textContent = "Authenticate Session";
    }
  }

  async function handleLogout() {
    persistAuthSession(null, { clearOnNull: true });
    showToast("Signed out; cached session data cleared");
    await refreshAll();
  }

  async function loadAnalytics() {
    const reqSessionVersion = state.sessionVersion;
    els.analyticsErrorBanner.hidden = true;
    try {
      const analyticsData = await apiFetch("/api/analytics");
      if (isSessionStale(reqSessionVersion)) return;
      state.analytics = analyticsData;
      renderAnalytics();
    } catch (err) {
      if (err.staleSession || isSessionStale(reqSessionVersion)) return;
      els.analyticsErrorText.textContent = `Unable to load analytics: ${err.message}`;
      els.analyticsErrorBanner.hidden = false;
    }
  }

  function renderAnalytics() {
    const a = state.analytics;
    if (!a) {
      els.analyticsGeneratedMeta.textContent = "Awaiting analytics from GET /api/analytics";
      els.anTotal.textContent = "—";
      els.anVerified.textContent = "—";
      els.anRetentionsMeta.textContent = "Retained: — · Failed: —";
      els.anLatency.textContent = "—";
      els.anLatencyMeta.textContent = "Cold vs. Memory";
      els.anMemoryHit.textContent = "—";
      els.anTokenMeta.textContent = "Tokens: —";
      els.analyticsSeverityBars.innerHTML = `<p class="muted">No analytics loaded.</p>`;
      els.analyticsLifecycleBars.innerHTML = `<p class="muted">No analytics loaded.</p>`;
      els.analyticsServicesList.innerHTML = `<p class="muted">No service records loaded.</p>`;
      els.analyticsTrendsBody.innerHTML = `<tr><td colspan="5" class="muted">No trend data loaded.</td></tr>`;
      return;
    }

    els.analyticsGeneratedMeta.textContent = `Computed from SQLite at ${formatUtcShort(
      a.generated_at
    )} · Total Runbooks: ${a.total_runbooks}`;
    els.anTotal.textContent = String(a.total_incidents);
    els.anVerified.textContent = String(a.verified_resolutions);
    els.anRetentionsMeta.textContent = `Retained: ${a.memory_utilization.successful_memory_retentions} · Failed: ${a.memory_utilization.failed_memory_retentions}`;

    const lat = a.latency_metrics;
    els.anLatency.textContent =
      lat.avg_analysis_latency_ms != null ? `${lat.avg_analysis_latency_ms}ms` : "—";
    const coldPart =
      lat.avg_cold_start_latency_ms != null ? `${lat.avg_cold_start_latency_ms}ms cold` : "— cold";
    const memPart =
      lat.avg_memory_enabled_latency_ms != null
        ? `${lat.avg_memory_enabled_latency_ms}ms mem`
        : "— mem";
    els.anLatencyMeta.textContent = `${coldPart} · ${memPart}`;

    const memHitPct = Math.round((a.memory_utilization.memory_hit_rate || 0) * 100);
    els.anMemoryHit.textContent = `${memHitPct}%`;
    els.anTokenMeta.textContent = `${a.token_usage.total_tokens.toLocaleString()} total tokens (${a.token_usage.avg_tokens_per_analysis} avg)`;

    const total = a.total_incidents || 1;
    const renderBars = (container, countsMap) => {
      const entries = Object.entries(countsMap || {});
      if (entries.length === 0) {
        container.innerHTML = `<p class="muted">No SQLite records available.</p>`;
        return;
      }
      container.innerHTML = entries
        .map(([label, count]) => {
          const pct = Math.round((count / total) * 100);
          return `
          <div class="bar-row">
            <div class="bar-label-row">
              <span>${escapeHtml(label)}</span>
              <span class="mono">${count} (${pct}%)</span>
            </div>
            <div class="bar-track">
              <div class="bar-fill" style="width: ${pct}%"></div>
            </div>
          </div>
        `;
        })
        .join("");
    };

    renderBars(els.analyticsSeverityBars, a.severity_distribution);
    renderBars(els.analyticsLifecycleBars, a.lifecycle_distribution);

    if (!a.top_services || a.top_services.length === 0) {
      els.analyticsServicesList.innerHTML = `<p class="muted">No service records found.</p>`;
    } else {
      const categoriesHtml = Object.entries(a.category_distribution || {})
        .map(
          ([cat, cnt]) =>
            `<span class="badge badge-tag">${escapeHtml(cat)}: ${cnt}</span>`
        )
        .join("");
      const servicesHtml = a.top_services
        .slice(0, 8)
        .map(
          (svc) => `
          <div class="bar-row">
            <div class="bar-label-row">
              <span>${escapeHtml(svc.service)}</span>
              <span class="mono">${svc.incident_count} total · ${svc.verified_count} verified</span>
            </div>
          </div>`
        )
        .join("");
      els.analyticsServicesList.innerHTML = `<div class="badge-row">${categoriesHtml}</div>${servicesHtml}`;
    }

    if (!a.trends || a.trends.length === 0) {
      els.analyticsTrendsBody.innerHTML = `<tr><td colspan="5" class="muted">No trend data yet.</td></tr>`;
    } else {
      els.analyticsTrendsBody.innerHTML = a.trends
        .slice(-14)
        .reverse()
        .map(
          (pt) => `
          <tr>
            <td class="mono">${escapeHtml(pt.date)}</td>
            <td class="mono">${pt.incidents_created}</td>
            <td class="mono">${pt.investigations_run}</td>
            <td class="mono">${pt.verified_feedback_count}</td>
            <td class="mono">${pt.retained_learning_count}</td>
          </tr>`
        )
        .join("");
    }
  }

  async function loadRunbooks() {
    const reqSessionVersion = state.sessionVersion;
    const params = new URLSearchParams();
    const serviceFilter = (els.runbooksFilterService?.value || "").trim();
    const categoryFilter = els.runbooksFilterCategory?.value || "";
    if (serviceFilter) params.set("service", serviceFilter);
    if (categoryFilter) params.set("category", categoryFilter);
    const qs = params.toString();
    try {
      const resp = await apiFetch(qs ? `/api/runbooks?${qs}` : "/api/runbooks");
      if (isSessionStale(reqSessionVersion)) return;
      state.runbooks = resp.items || [];
      renderRunbooks();
    } catch (err) {
      if (err.staleSession || isSessionStale(reqSessionVersion)) return;
      els.runbooksCountSubtitle.textContent = `Unable to load runbooks: ${err.message}`;
    }
  }

  function renderRunbooks() {
    const verifiedIncidents = state.incidents.filter((inc) => inc.lifecycle_stage === "verified");
    const currentVal = els.runbookIncidentSelect.value;
    els.runbookIncidentSelect.innerHTML =
      `<option value="">Select a verified incident...</option>` +
      verifiedIncidents
        .map(
          (inc) =>
            `<option value="${escapeHtml(inc.id)}">${escapeHtml(inc.id)} · ${escapeHtml(
              inc.service
            )} — ${escapeHtml(inc.title)}</option>`
        )
        .join("");
    if (currentVal && verifiedIncidents.some((inc) => inc.id === currentVal)) {
      els.runbookIncidentSelect.value = currentVal;
    }

    els.runbooksCountSubtitle.textContent = `${state.runbooks.length} persisted advisory runbook(s)`;

    if (state.runbooks.length === 0) {
      els.runbooksList.innerHTML = `
        <p class="muted">
          No advisory runbooks persisted yet. Verify an incident resolution via Engineer Feedback, then create a runbook here.
        </p>
      `;
      els.runbookDetailPanel.hidden = true;
      return;
    }

    els.runbooksList.innerHTML = state.runbooks
      .map(
        (rb) => `
        <article class="incident-card" data-open-runbook="${escapeHtml(rb.runbook_id)}">
          <div class="incident-card-top">
            <div class="badge-row">
              <span class="incident-id">${escapeHtml(rb.runbook_id)}</span>
              <span class="badge ${severityBadgeClass(rb.severity)}">${escapeHtml(rb.severity)}</span>
              <span class="badge badge-tag">${escapeHtml(rb.category)}</span>
            </div>
            <span class="badge badge-sev2">Advisory Only</span>
          </div>
          <h3 class="incident-card-title">${escapeHtml(rb.title)}</h3>
          <div class="incident-card-meta">
            <span>Incident: ${escapeHtml(rb.incident_id)}</span>
            <span>Service: ${escapeHtml(rb.service)}</span>
            <span>By: ${escapeHtml(rb.created_by)}</span>
          </div>
        </article>`
      )
      .join("");

    if (state.selectedRunbookId) {
      const match = state.runbooks.find((r) => r.runbook_id === state.selectedRunbookId);
      if (match) {
        renderRunbookDetail(match);
      } else {
        els.runbookDetailPanel.hidden = true;
      }
    }
  }

  function renderRunbookDetail(rb) {
    state.selectedRunbookId = rb.runbook_id;
    els.runbookDetailTitle.textContent = `${rb.runbook_id} — ${rb.title}`;
    els.runbookDetailMeta.textContent = `Incident ${rb.incident_id} · Service ${rb.service} · Verified ${formatUtcShort(
      rb.verified_at
    )} · Created by ${rb.created_by}`;
    els.runbookDetailBody.innerHTML = `
      <div class="report-section">
        <h3>Engineer-Verified Root Cause</h3>
        <p>${escapeHtml(rb.verified_root_cause)}</p>
      </div>
      <div class="report-section">
        <h3>Diagnostic Steps</h3>
        <ul class="report-list">${rb.diagnostic_steps
          .map((s) => `<li>${escapeHtml(s)}</li>`)
          .join("")}</ul>
      </div>
      <div class="report-section">
        <h3>Recommended Remediation (Human Execution Only)</h3>
        <ul class="report-list">${rb.remediation_steps
          .map((s) => `<li>${escapeHtml(s)}</li>`)
          .join("")}</ul>
      </div>
      <div class="report-section">
        <h3>Risks &amp; Guardrails</h3>
        <ul class="report-list">${rb.risks.map((s) => `<li>${escapeHtml(s)}</li>`).join("")}</ul>
      </div>
      <div class="report-section">
        <h3>Rollback Instructions</h3>
        <ul class="report-list">${rb.rollback_instructions
          .map((s) => `<li>${escapeHtml(s)}</li>`)
          .join("")}</ul>
      </div>
    `;
    els.runbookDetailPanel.hidden = false;
  }

  async function selectRunbook(runbookId) {
    const reqSessionVersion = state.sessionVersion;
    try {
      const rb = await apiFetch(`/api/runbooks/${encodeURIComponent(runbookId)}`);
      if (isSessionStale(reqSessionVersion)) return;
      renderRunbookDetail(rb);
    } catch (err) {
      if (err.staleSession || isSessionStale(reqSessionVersion)) return;
      showToast(`Failed to load runbook: ${err.message}`);
    }
  }

  async function handleCreateRunbook(event) {
    event.preventDefault();
    if (state.creatingRunbook) return;
    const reqSessionVersion = state.sessionVersion;
    els.runbookFormError.hidden = true;
    const incidentId = els.runbookIncidentSelect.value;
    if (!incidentId) {
      els.runbookFormError.textContent = "Select a verified incident first.";
      els.runbookFormError.hidden = false;
      return;
    }

    const toLines = (val) =>
      (val || "")
        .split("\n")
        .map((line) => line.trim())
        .filter(Boolean);

    state.creatingRunbook = true;
    els.createRunbookBtn.disabled = true;
    els.createRunbookBtn.textContent = "Creating...";
    try {
      const payload = {
        incident_id: incidentId,
        diagnostic_steps: toLines(els.runbookDiagInput.value),
        risks: toLines(els.runbookRisksInput.value),
        rollback_instructions: toLines(els.runbookRollbackInput.value),
      };
      const titleVal = (els.runbookTitleInput.value || "").trim();
      if (titleVal) payload.title = titleVal;

      const created = await apiFetch("/api/runbooks", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      if (isSessionStale(reqSessionVersion)) return;

      els.runbookTitleInput.value = "";
      els.runbookDiagInput.value = "";
      els.runbookRisksInput.value = "";
      els.runbookRollbackInput.value = "";
      await Promise.all([loadRunbooks(), loadAnalytics()]);
      if (isSessionStale(reqSessionVersion)) return;

      renderRunbookDetail(created);
      showToast(`Created advisory runbook ${created.runbook_id}`);
    } catch (err) {
      if (err.staleSession || isSessionStale(reqSessionVersion)) return;
      if (err.isForbidden) {
        els.runbookFormError.textContent = `Permission restricted (role '${state.authSession?.role || "unknown"}'): ${err.message}`;
      } else if (err.status === 401) {
        els.runbookFormError.textContent = `Authentication required: ${err.message}`;
      } else {
        els.runbookFormError.textContent = err.message;
      }
      els.runbookFormError.hidden = false;
    } finally {
      state.creatingRunbook = false;
      els.createRunbookBtn.disabled = false;
      els.createRunbookBtn.textContent = "Create Advisory Runbook";
    }
  }

  function fillSampleIncident() {
    document.getElementById("inc-title").value =
      "Orders Worker Queue Timeout & Redis Connection Reset";
    document.getElementById("inc-service").value = "orders-worker";
    document.getElementById("inc-env").value = "production";
    document.getElementById("inc-severity").value = "SEV-1";
    document.getElementById("inc-tags").value = "redis, timeout, kubernetes";
    document.getElementById("inc-blast").value =
      "Order fulfillment webhooks delayed >90s across EU-West";
    document.getElementById("inc-symptoms").value =
      "After deploying orders-worker v4.9.1, worker pods logged connection pool timeouts against Redis and dropped health probes.";
    document.getElementById("inc-logs").value =
      "2026-12-16T15:02:11Z ERROR [orders-worker-8c4d] redis.exceptions.TimeoutError: Timeout reading from socket\n" +
      "2026-12-16T15:02:14Z WARN  [orders-worker-8c4d] QueuePool limit reached; waiting_clients=128\n" +
      "2026-12-16T15:02:19Z EVENT kubelet Liveness probe failed: HTTP probe failed with statuscode: 503";
  }

  async function handleSubmitIncident(event) {
    event.preventDefault();
    if (state.submittingIncident) return;
    const reqSessionVersion = state.sessionVersion;

    const formData = new FormData(els.incidentForm);
    const titleInput = String(formData.get("title") || "").trim();
    const serviceInput = String(formData.get("service") || "").trim();
    const envInput = String(formData.get("environment") || "production").trim();
    const symptomsInput = String(formData.get("symptoms") || "").trim();

    // Prevent accidental duplicate incident submission matching an open/recent identical title+service
    const duplicate = state.incidents.find(
      (item) =>
        item.title.trim().toLowerCase() === titleInput.toLowerCase() &&
        item.service.trim().toLowerCase() === serviceInput.toLowerCase() &&
        item.environment.trim().toLowerCase() === envInput.toLowerCase() &&
        item.status !== "resolved"
    );
    if (duplicate) {
      els.formError.textContent = `Duplicate active incident detected (${duplicate.id} for '${duplicate.service}' is already ${duplicate.status}). Open it in Analyzer instead.`;
      els.formError.hidden = false;
      return;
    }

    state.submittingIncident = true;
    els.formError.hidden = true;
    els.submitIncidentBtn.disabled = true;
    els.submitIncidentBtn.textContent = "Submitting...";

    const rawTags = String(formData.get("tags") || "");
    const payload = {
      title: titleInput,
      service: serviceInput,
      environment: envInput,
      severity: String(formData.get("severity") || "SEV-2"),
      reporter:
        state.authSession && state.authSession.token && state.authSession.username
          ? state.authSession.username
          : String(formData.get("reporter") || getAuthenticatedHandle()).trim() ||
            getAuthenticatedHandle(),
      blast_radius:
        String(formData.get("blast_radius") || "").trim() || "Pending impact assessment",
      symptoms: symptomsInput,
      logs: String(formData.get("logs") || "").trim(),
      tags: rawTags
        .split(",")
        .map((t) => t.trim())
        .filter(Boolean),
    };

    try {
      const created = await apiFetch("/api/incidents", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      if (isSessionStale(reqSessionVersion)) return;
      els.incidentForm.reset();
      syncAuthenticatedIdentityFields();
      closeModal();
      await loadIncidents();
      if (isSessionStale(reqSessionVersion)) return;
      showToast(`Incident ${created.id} submitted`);
      await selectIncidentInAnalyzer(created.id, "memory");
    } catch (err) {
      if (err.staleSession || isSessionStale(reqSessionVersion)) return;
      els.formError.textContent = err.isForbidden
        ? `Permission restricted (role '${state.authSession?.role || "unknown"}'): ${err.message}`
        : `Submission failed: ${err.message}`;
      els.formError.hidden = false;
    } finally {
      state.submittingIncident = false;
      els.submitIncidentBtn.disabled = false;
      els.submitIncidentBtn.textContent = "Submit & Open in Analyzer";
    }
  }

  async function refreshAll() {
    await verifyAuthSession();
    const reqSessionVersion = state.sessionVersion;
    await Promise.all([
      loadHealth(),
      loadIncidents(),
      loadMemoryStatus(),
      loadAnalytics(),
      loadRunbooks(),
      state.historyFiltersActive ? loadHistoryIncidents() : Promise.resolve(),
    ]);
    if (isSessionStale(reqSessionVersion)) return;
    if (state.selectedIncidentId) {
      await Promise.all([
        loadIncidentDetail(state.selectedIncidentId),
        loadIncidentInvestigations(state.selectedIncidentId),
        loadIncidentFeedback(state.selectedIncidentId),
      ]);
      if (!isSessionStale(reqSessionVersion)) {
        renderAnalyzer();
      }
    }
  }

  function debounce(fn, delayMs) {
    let timer = null;
    return (...args) => {
      if (timer) clearTimeout(timer);
      timer = setTimeout(() => fn(...args), delayMs);
    };
  }

  function bindEvents() {
    els.navItems.forEach((btn) => {
      btn.addEventListener("click", () => switchSection(btn.dataset.section));
    });

    document.querySelectorAll("[data-nav-jump]").forEach((btn) => {
      btn.addEventListener("click", () => switchSection(btn.dataset.navJump));
    });

    els.mobileMenuBtn.addEventListener("click", openMobileSidebar);
    els.sidebarBackdrop.addEventListener("click", closeMobileSidebar);

    els.openSubmitBtn.addEventListener("click", openModal);
    els.analyzerNewBtn.addEventListener("click", openModal);
    els.refreshAllBtn.addEventListener("click", async () => {
      await refreshAll();
      showToast("Dashboard refreshed");
    });
    els.retryConnectionBtn.addEventListener("click", refreshAll);

    els.saveApiBaseBtn.addEventListener("click", async () => {
      const raw = (els.apiBaseInput.value || "").trim().replace(/\/+$/, "");
      state.apiBaseUrl = raw;
      try {
        if (raw) {
          window.localStorage.setItem(STORAGE_API_KEY, raw);
        } else {
          window.localStorage.removeItem(STORAGE_API_KEY);
        }
      } catch (_) {
        // Ignore storage error
      }
      await refreshAll();
      showToast(`API Base URL set to ${raw || "same-origin"}`);
    });

    document.querySelectorAll("[data-close-modal='true']").forEach((el) => {
      el.addEventListener("click", closeModal);
    });
    document.querySelectorAll("[data-close-auth-modal='true']").forEach((el) => {
      el.addEventListener("click", closeAuthModal);
    });

    els.authOpenBtn.addEventListener("click", () => openAuthModal());
    els.authLogoutBtn.addEventListener("click", handleLogout);
    els.authForm.addEventListener("submit", handleLoginSubmit);

    els.refreshAnalyticsBtn.addEventListener("click", loadAnalytics);
    els.refreshRunbooksBtn.addEventListener("click", loadRunbooks);
    els.runbookCreateForm.addEventListener("submit", handleCreateRunbook);

    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && !els.submitModal.hidden) {
        closeModal();
      }
      if (event.key === "Escape" && !els.authModal.hidden) {
        closeAuthModal();
      }
    });

    document.addEventListener("click", (event) => {
      const openBtn = event.target.closest("[data-open-incident]");
      if (openBtn) {
        selectIncidentInAnalyzer(openBtn.dataset.openIncident, null);
        return;
      }
      const historyBtn = event.target.closest("[data-inspect-history]");
      if (historyBtn) {
        inspectIncidentHistory(historyBtn.dataset.inspectHistory);
        return;
      }
      const runbookBtn = event.target.closest("[data-open-runbook]");
      if (runbookBtn) {
        selectRunbook(runbookBtn.dataset.openRunbook);
        return;
      }
      const retryAnalyzeBtn = event.target.closest("[data-retry-analyze]");
      if (retryAnalyzeBtn && state.selectedIncidentId) {
        runIncidentAnalysis(state.selectedIncidentId, retryAnalyzeBtn.dataset.retryAnalyze === "memory");
        return;
      }
      const openAuthBtn = event.target.closest("[data-open-auth-modal]");
      if (openAuthBtn) {
        openAuthModal(null, openAuthBtn.dataset.openAuthModal || "sre");
        return;
      }
      const retryBtn = event.target.closest("[data-retry-feedback]");
      if (retryBtn) {
        const incId = retryBtn.dataset.retryIncident || state.selectedIncidentId;
        if (incId) {
          handleRetryRetention(incId, retryBtn.dataset.retryFeedback);
        }
      }
    });

    els.analyzerSelect.addEventListener("change", (event) => {
      selectIncidentInAnalyzer(event.target.value, null);
    });
    if (els.analyzerUpdateLifecycleBtn) {
      els.analyzerUpdateLifecycleBtn.addEventListener("click", () => {
        if (state.selectedIncidentId && els.analyzerLifecycleSelect) {
          handleUpdateLifecycle(
            state.selectedIncidentId,
            els.analyzerLifecycleSelect.value,
            els.analyzerLifecycleNotes,
            els.analyzerUpdateLifecycleBtn
          );
        }
      });
    }

    els.runMemoryAnalysisBtn.addEventListener("click", () => {
      runIncidentAnalysis(state.selectedIncidentId, true);
    });
    els.runColdAnalysisBtn.addEventListener("click", () => {
      runIncidentAnalysis(state.selectedIncidentId, false);
    });
    els.runCompareBtn.addEventListener("click", () => {
      runComparison(state.selectedIncidentId);
    });

    els.feedbackForm.addEventListener("submit", handleSubmitFeedback);
    if (els.fbIsVerified) els.fbIsVerified.addEventListener("change", updateRetentionPreview);
    if (els.fbOutcome) els.fbOutcome.addEventListener("change", updateRetentionPreview);
    if (els.fbRetainToHindsight) {
      els.fbRetainToHindsight.addEventListener("change", updateRetentionPreview);
    }

    const debouncedHistoryFilter = debounce(loadHistoryIncidents, 250);
    els.historySearch.addEventListener("input", debouncedHistoryFilter);
    els.historySeverity.addEventListener("change", loadHistoryIncidents);
    els.historyStatus.addEventListener("change", loadHistoryIncidents);
    els.historyLifecycle.addEventListener("change", loadHistoryIncidents);
    if (els.historyClearFiltersBtn) {
      els.historyClearFiltersBtn.addEventListener("click", () => {
        els.historySearch.value = "";
        els.historySeverity.value = "";
        els.historyStatus.value = "";
        els.historyLifecycle.value = "";
        loadHistoryIncidents();
      });
    }
    els.historyUpdateLifecycleBtn.addEventListener("click", () => {
      if (state.inspectedHistoryIncidentId) {
        handleUpdateLifecycle(
          state.inspectedHistoryIncidentId,
          els.historyLifecycleSelect.value,
          els.historyLifecycleNotes,
          els.historyUpdateLifecycleBtn
        );
      }
    });
    els.historyOpenAnalyzerBtn.addEventListener("click", () => {
      if (state.inspectedHistoryIncidentId) {
        selectIncidentInAnalyzer(state.inspectedHistoryIncidentId, null);
      }
    });

    els.refreshMemoryBtn.addEventListener("click", async () => {
      await loadMemoryStatus();
      showToast("Memory integration status refreshed");
    });
    els.memoryRecallForm.addEventListener("submit", handleMemoryRecall);
    els.memoryReflectForm.addEventListener("submit", handleMemoryReflect);
    if (els.retainIncidentSelect) {
      els.retainIncidentSelect.addEventListener("change", updateRetainPreview);
    }
    if (els.memoryRetainForm) {
      els.memoryRetainForm.addEventListener("submit", handleRetainVerifiedMemory);
    }

    const debouncedRunbookFilter = debounce(loadRunbooks, 250);
    if (els.runbooksFilterService) {
      els.runbooksFilterService.addEventListener("input", debouncedRunbookFilter);
    }
    if (els.runbooksFilterCategory) {
      els.runbooksFilterCategory.addEventListener("change", loadRunbooks);
    }
    if (els.runbooksClearFiltersBtn) {
      els.runbooksClearFiltersBtn.addEventListener("click", () => {
        if (els.runbooksFilterService) els.runbooksFilterService.value = "";
        if (els.runbooksFilterCategory) els.runbooksFilterCategory.value = "";
        loadRunbooks();
      });
    }

    els.fillSampleLogBtn.addEventListener("click", fillSampleIncident);
    els.incidentForm.addEventListener("submit", handleSubmitIncident);
  }

  async function init() {
    els.apiBaseInput.value = state.apiBaseUrl;
    updateRetentionPreview();
    bindEvents();
    await refreshAll();
  }

  init();
})();
