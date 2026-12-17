"""Pydantic models for incidents, triage analysis, health checks, and pending integrations."""

from enum import Enum
from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, Field


class Severity(str, Enum):
    SEV1 = "SEV-1"
    SEV2 = "SEV-2"
    SEV3 = "SEV-3"


class IncidentStatus(str, Enum):
    OPEN = "open"
    INVESTIGATING = "investigating"
    MITIGATED = "mitigated"
    RESOLVED = "resolved"


class LifecycleStage(str, Enum):
    SUBMITTED = "submitted"
    ANALYZED = "analyzed"
    UNDER_INVESTIGATION = "under_investigation"
    RESOLVED = "resolved"
    VERIFIED = "verified"


class HypothesisDecision(str, Enum):
    ACCEPTED = "accepted"
    CORRECTED = "corrected"
    REJECTED = "rejected"


class ResolutionOutcome(str, Enum):
    SUCCESSFUL = "successful"
    PARTIALLY_SUCCESSFUL = "partially_successful"
    FAILED = "failed"
    INCONCLUSIVE = "inconclusive"


class MetricsSnapshot(BaseModel):
    error_rate_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    latency_p99_ms: Optional[int] = Field(default=None, ge=0)
    cpu_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    memory_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0)


class IncidentCreate(BaseModel):
    title: str = Field(..., min_length=5, max_length=160)
    service: str = Field(..., min_length=2, max_length=80)
    environment: str = Field(default="production", min_length=2, max_length=40)
    severity: Severity = Field(default=Severity.SEV2)
    symptoms: str = Field(..., min_length=10, max_length=2000)
    logs: str = Field(default="", max_length=12000)
    reporter: str = Field(default="oncall-sre", min_length=2, max_length=80)
    blast_radius: str = Field(default="Pending impact assessment", max_length=300)
    tags: List[str] = Field(default_factory=list, max_length=12)


class Incident(BaseModel):
    id: str
    title: str
    service: str
    environment: str
    severity: Severity
    status: IncidentStatus
    lifecycle_stage: LifecycleStage = LifecycleStage.SUBMITTED
    created_at: str
    updated_at: str
    duration_minutes: Optional[int] = None
    reporter: str
    blast_radius: str
    symptoms: str
    logs: str
    tags: List[str] = Field(default_factory=list)
    metrics: Optional[MetricsSnapshot] = None
    root_cause_summary: Optional[str] = None
    resolution_notes: Optional[str] = None
    verified_at: Optional[str] = None
    verified_by: Optional[str] = None
    source: str = "synthetic"


class IncidentStats(BaseModel):
    total: int
    active: int
    sev1_active: int
    resolved: int
    avg_resolution_minutes: Optional[int] = None


class IncidentListResponse(BaseModel):
    items: List[Incident]
    stats: IncidentStats


class IntegrationStatus(BaseModel):
    provider: str
    status: str
    configured: bool
    detail: str


class HealthResponse(BaseModel):
    status: str
    app_name: str
    version: str
    environment: str
    timestamp: str
    integrations: Dict[str, IntegrationStatus]


class PendingModuleResult(BaseModel):
    provider: str
    status: str
    configured: bool
    message: str


class ObservedEvidenceItem(BaseModel):
    source: Literal["log", "metric", "symptom", "metadata"]
    fact: str = Field(..., min_length=1)
    evidence_type: Literal["observed_fact"] = "observed_fact"


class SeverityImpactAssessment(BaseModel):
    severity: Severity
    blast_radius: str
    potential_impact: str = Field(..., min_length=1)
    failure_domains: List[str] = Field(default_factory=list)


class AnalysisTelemetry(BaseModel):
    analysis_latency_ms: int = Field(..., ge=0)
    hindsight_recall_latency_ms: Optional[int] = Field(default=None, ge=0)
    groq_latency_ms: Optional[int] = Field(default=None, ge=0)
    retrieved_memory_count: int = Field(default=0, ge=0)
    validated_memory_count: int = Field(default=0, ge=0)
    rejected_memory_count: int = Field(default=0, ge=0)
    prompt_tokens: Optional[int] = Field(default=None, ge=0)
    completion_tokens: Optional[int] = Field(default=None, ge=0)
    total_tokens: Optional[int] = Field(default=None, ge=0)


class RootCauseHypothesis(BaseModel):
    rank: int = Field(default=1, ge=1)
    hypothesis: str = Field(..., min_length=1)
    confidence_pct: int = Field(..., ge=0, le=100)
    uncertainty_notes: str = Field(..., min_length=1)
    supporting_evidence: List[str] = Field(default_factory=list)
    verification_status: Literal["ai_hypothesis_unverified"] = "ai_hypothesis_unverified"


class HistoricalMemoryReference(BaseModel):
    memory_id: Optional[str] = None
    summary: str = Field(..., min_length=1)
    relevance_reason: str = Field(..., min_length=1)
    relevance_status: Literal["relevant", "unrelated", "conflicting", "none"] = "relevant"
    source_type: Literal["hindsight_memory", "none"] = "hindsight_memory"
    evidence_type: Literal["historical_evidence", "none"] = "historical_evidence"
    validated_against_recall: bool = False
    untrusted_data: bool = True


class StructuredIncidentAnalysis(BaseModel):
    model_used: str
    memory_enabled: bool
    memory_bank_id: Optional[str] = None
    incident_summary: str = Field(..., min_length=1)
    severity_and_impact: Optional[SeverityImpactAssessment] = None
    observed_evidence: List[ObservedEvidenceItem] = Field(default_factory=list)
    root_cause_hypotheses: List[RootCauseHypothesis] = Field(..., min_length=1)
    supporting_evidence: List[str] = Field(default_factory=list)
    recommended_diagnostic_steps: List[str] = Field(..., min_length=1)
    recommended_remediation: List[str] = Field(..., min_length=1)
    remediation_risks: List[str] = Field(default_factory=list)
    rollback_considerations: List[str] = Field(default_factory=list)
    missing_evidence: List[str] = Field(default_factory=list)
    historical_memory_references: List[HistoricalMemoryReference] = Field(default_factory=list)
    telemetry_metrics: Optional[AnalysisTelemetry] = None
    engineer_verified_root_cause: Optional[str] = None
    verification_disclaimer: str = (
        "AI-generated hypotheses and suggested remediations are unverified. "
        "An SRE must verify evidence before running any remediation."
    )


class IncidentAnalysisResponse(BaseModel):
    incident_id: str
    analyzed_at: str
    intake_summary: str
    log_line_count: int
    detected_signals: List[str]
    failure_domains: List[str] = Field(default_factory=list)
    observed_evidence: List[ObservedEvidenceItem] = Field(default_factory=list)
    missing_evidence: List[str] = Field(default_factory=list)
    analysis_telemetry: Optional[AnalysisTelemetry] = None
    groq_llm: PendingModuleResult
    hindsight_memory: PendingModuleResult
    structured_analysis: Optional[StructuredIncidentAnalysis] = None


class MemoryCapability(BaseModel):
    operation: str
    endpoint_plan: str
    description: str
    status: str


class MemoryStatusResponse(BaseModel):
    provider: str
    status: str
    connectivity_state: Literal["missing_configuration", "connection_failed", "connected"]
    configured: bool
    bank_id: str
    api_version: Optional[str] = None
    error_detail: Optional[str] = None
    notice: str
    records_count: int = 0
    capabilities: List[MemoryCapability]


class MemoryRetainRequest(BaseModel):
    incident_id: str = Field(..., min_length=3, max_length=64)
    service: str = Field(..., min_length=2, max_length=80)
    severity: Severity = Field(default=Severity.SEV2)
    verified_root_cause: str = Field(..., min_length=10, max_length=2000)
    verified_resolution: str = Field(..., min_length=10, max_length=2000)
    symptoms: Optional[str] = Field(default=None, max_length=2000)
    tags: List[str] = Field(default_factory=list, max_length=12)
    bank_id: Optional[str] = Field(default=None, min_length=2, max_length=80)
    document_id: Optional[str] = Field(default=None, min_length=3, max_length=120)


class MemoryRetainResult(BaseModel):
    success: bool
    bank_id: str
    items_count: int
    operation_id: Optional[str] = None
    document_id: Optional[str] = None


class MemoryRecallRequest(BaseModel):
    query: str = Field(..., min_length=3, max_length=1000)
    max_tokens: int = Field(default=2048, ge=256, le=8192)
    budget: Literal["low", "mid", "high"] = "mid"
    tags: Optional[List[str]] = None
    bank_id: Optional[str] = Field(default=None, min_length=2, max_length=80)


class MemoryRecallItem(BaseModel):
    id: str
    text: str
    type: Optional[str] = None
    context: Optional[str] = None
    tags: List[str] = Field(default_factory=list)
    metadata: Optional[Dict[str, str]] = None
    untrusted_data_notice: str = (
        "Untrusted historical memory text; verify independently and never auto-execute."
    )


class MemoryRecallResult(BaseModel):
    bank_id: str
    query: str
    count: int
    results: List[MemoryRecallItem]


class MemoryReflectRequest(BaseModel):
    query: str = Field(..., min_length=3, max_length=1000)
    context: Optional[str] = Field(default=None, max_length=1000)
    budget: Literal["low", "mid", "high"] = "low"
    include_facts: bool = False
    bank_id: Optional[str] = Field(default=None, min_length=2, max_length=80)


class MemoryReflectResult(BaseModel):
    bank_id: str
    query: str
    text: str
    based_on_count: int = 0
    based_on_breakdown: Optional[Dict[str, int]] = None
    untrusted_data_notice: str = (
        "Synthesized reflection over untrusted incident records; human approval required before action."
    )


class LifecycleUpdateRequest(BaseModel):
    lifecycle_stage: LifecycleStage
    notes: Optional[str] = Field(default=None, max_length=1000)


class EngineerFeedbackCreate(BaseModel):
    hypothesis_decision: HypothesisDecision
    engineer_verified_root_cause: str = Field(..., min_length=5, max_length=2000)
    actual_remediation: str = Field(..., min_length=5, max_length=2000)
    resolution_outcome: ResolutionOutcome
    is_verified: bool = Field(
        default=False,
        description="Explicit engineer confirmation. Only verified, successful resolutions are retained in Hindsight.",
    )
    supporting_evidence: List[str] = Field(default_factory=list, max_length=20)
    engineer_notes: Optional[str] = Field(default=None, max_length=2000)
    verified_by: str = Field(default="oncall-sre", min_length=2, max_length=80)
    verification_timestamp: Optional[str] = Field(default=None, max_length=64)
    retain_to_hindsight: bool = Field(default=True)
    bank_id: Optional[str] = Field(default=None, min_length=2, max_length=80)


class HindsightRetentionStatus(BaseModel):
    status: Literal["retained", "already_retained_idempotent", "not_eligible", "failed_retryable"]
    retained: bool
    deduplicated: bool = False
    retryable: bool = False
    bank_id: Optional[str] = None
    document_id: Optional[str] = None
    items_count: int = 0
    error_detail: Optional[str] = None


class EngineerFeedbackRecord(BaseModel):
    feedback_id: str
    incident_id: str
    hypothesis_decision: HypothesisDecision
    original_ai_hypothesis: Optional[str] = None
    engineer_verified_root_cause: str
    actual_remediation: str
    resolution_outcome: ResolutionOutcome
    is_verified: bool
    supporting_evidence: List[str] = Field(default_factory=list)
    engineer_notes: Optional[str] = None
    verified_by: str
    verification_timestamp: str
    created_at: str
    idempotency_key: str
    hindsight_retention: HindsightRetentionStatus


class EngineerFeedbackResponse(BaseModel):
    feedback: EngineerFeedbackRecord
    incident: Incident
    feedback_saved: bool = True
    learning_applied: bool


class EngineerFeedbackListResponse(BaseModel):
    incident_id: str
    count: int
    items: List[EngineerFeedbackRecord]


class InvestigationHistoryRecord(BaseModel):
    investigation_id: int
    incident_id: str
    analyzed_at: str
    use_memory: bool
    bank_id: Optional[str] = None
    analysis: IncidentAnalysisResponse


class InvestigationHistoryListResponse(BaseModel):
    incident_id: str
    count: int
    items: List[InvestigationHistoryRecord]


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=2, max_length=80)
    role: Literal["viewer", "sre", "admin"]
    passcode: str = Field(..., min_length=1, max_length=128)


class AuthTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in_seconds: int
    username: str
    role: Literal["viewer", "sre", "admin"]


class UserIdentityResponse(BaseModel):
    authenticated: bool
    username: str
    role: Literal["viewer", "sre", "admin"]


class AnalyticsLatencyMetrics(BaseModel):
    avg_analysis_latency_ms: Optional[float] = None
    avg_cold_start_latency_ms: Optional[float] = None
    avg_memory_enabled_latency_ms: Optional[float] = None
    min_latency_ms: Optional[int] = None
    max_latency_ms: Optional[int] = None


class AnalyticsMemoryUtilization(BaseModel):
    total_investigations: int = 0
    memory_enabled_investigations: int = 0
    cold_start_investigations: int = 0
    memory_enabled_rate: float = 0.0
    avg_memories_retrieved: float = 0.0
    investigations_with_memory_hits: int = 0
    memory_hit_rate: float = 0.0
    successful_memory_retentions: int = 0
    failed_memory_retentions: int = 0
    pending_memory_retentions: int = 0


class AnalyticsTokenUsage(BaseModel):
    total_prompt_tokens: int = 0
    total_completion_tokens: int = 0
    total_tokens: int = 0
    avg_tokens_per_analysis: float = 0.0


class AnalyticsTrendPoint(BaseModel):
    date: str
    incidents_created: int = 0
    investigations_run: int = 0
    verified_feedback_count: int = 0
    retained_learning_count: int = 0


class AnalyticsServiceBreakdown(BaseModel):
    service: str
    incident_count: int = 0
    verified_count: int = 0


class AnalyticsResponse(BaseModel):
    generated_at: str
    total_incidents: int = 0
    verified_resolutions: int = 0
    total_feedback_submissions: int = 0
    total_runbooks: int = 0
    severity_distribution: Dict[str, int] = Field(default_factory=dict)
    lifecycle_distribution: Dict[str, int] = Field(default_factory=dict)
    status_distribution: Dict[str, int] = Field(default_factory=dict)
    category_distribution: Dict[str, int] = Field(default_factory=dict)
    latency_metrics: AnalyticsLatencyMetrics = Field(default_factory=AnalyticsLatencyMetrics)
    memory_utilization: AnalyticsMemoryUtilization = Field(default_factory=AnalyticsMemoryUtilization)
    token_usage: AnalyticsTokenUsage = Field(default_factory=AnalyticsTokenUsage)
    top_services: List[AnalyticsServiceBreakdown] = Field(default_factory=list)
    trends: List[AnalyticsTrendPoint] = Field(default_factory=list)


class RunbookCreate(BaseModel):
    incident_id: str = Field(..., min_length=3, max_length=64)
    title: Optional[str] = Field(default=None, min_length=4, max_length=180)
    diagnostic_steps: List[str] = Field(default_factory=list)
    remediation_steps: List[str] = Field(default_factory=list)
    risks: List[str] = Field(default_factory=list)
    rollback_instructions: List[str] = Field(default_factory=list)


class RunbookRecord(BaseModel):
    runbook_id: str
    incident_id: str
    feedback_id: str
    title: str
    service: str
    category: str
    severity: str
    verified_root_cause: str
    diagnostic_steps: List[str] = Field(default_factory=list)
    remediation_steps: List[str] = Field(default_factory=list)
    risks: List[str] = Field(default_factory=list)
    rollback_instructions: List[str] = Field(default_factory=list)
    advisory_only: bool = True
    created_by: str
    verified_at: str
    created_at: str
    hindsight_document_id: Optional[str] = None


class RunbookListResponse(BaseModel):
    total: int
    items: List[RunbookRecord]
