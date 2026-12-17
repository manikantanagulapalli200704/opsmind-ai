"""Incident management, diagnostic analysis, lifecycle, and engineer feedback service."""

from datetime import datetime, timezone
import hashlib
from threading import RLock
from typing import List, Optional, Tuple
import time
import uuid

from app.db.sqlite_store import SQLiteStore
from app.models.incident import (
    AnalysisTelemetry,
    EngineerFeedbackCreate,
    EngineerFeedbackListResponse,
    EngineerFeedbackRecord,
    EngineerFeedbackResponse,
    HindsightRetentionStatus,
    HypothesisDecision,
    Incident,
    IncidentAnalysisResponse,
    IncidentCreate,
    IncidentListResponse,
    IncidentStats,
    IncidentStatus,
    InvestigationHistoryListResponse,
    LifecycleStage,
    LifecycleUpdateRequest,
    MemoryRetainRequest,
    PendingModuleResult,
    ResolutionOutcome,
    Severity,
    StructuredIncidentAnalysis,
)
from app.services.evidence_extractor import EvidenceExtractor
from app.services.groq_service import GroqService, GroqServiceError
from app.services.hindsight_service import HindsightService, HindsightServiceError

_LIFECYCLE_TO_STATUS = {
    LifecycleStage.SUBMITTED: IncidentStatus.OPEN,
    LifecycleStage.ANALYZED: IncidentStatus.INVESTIGATING,
    LifecycleStage.UNDER_INVESTIGATION: IncidentStatus.INVESTIGATING,
    LifecycleStage.RESOLVED: IncidentStatus.RESOLVED,
    LifecycleStage.VERIFIED: IncidentStatus.RESOLVED,
}


class IncidentService:
    """SQLite-backed incident repository with AI analysis and engineer-verified learning."""

    def __init__(
        self,
        groq_service: GroqService,
        hindsight_service: HindsightService,
        store: Optional[SQLiteStore] = None,
    ) -> None:
        self._groq = groq_service
        self._hindsight = hindsight_service
        self._store = store if store is not None else SQLiteStore(":memory:")
        self._extractor = EvidenceExtractor()
        self._feedback_lock = RLock()

    def list_incidents(
        self,
        status: Optional[IncidentStatus] = None,
        severity: Optional[Severity] = None,
        search: Optional[str] = None,
        lifecycle_stage: Optional[LifecycleStage] = None,
    ) -> IncidentListResponse:
        """Return filtered incidents sorted newest-first along with portfolio stats."""
        all_items = self._store.list_incidents()

        filtered = all_items
        if status is not None:
            filtered = [item for item in filtered if item.status == status]
        if lifecycle_stage is not None:
            filtered = [item for item in filtered if item.lifecycle_stage == lifecycle_stage]
        if severity is not None:
            filtered = [item for item in filtered if item.severity == severity]
        if search and search.strip():
            needle = search.strip().lower()
            filtered = [
                item
                for item in filtered
                if needle in item.id.lower()
                or needle in item.title.lower()
                or needle in item.service.lower()
                or needle in item.symptoms.lower()
                or any(needle in tag.lower() for tag in item.tags)
            ]

        filtered.sort(key=lambda item: item.created_at, reverse=True)
        return IncidentListResponse(items=filtered, stats=self._compute_stats(all_items))

    def get_incident(self, incident_id: str) -> Optional[Incident]:
        """Return a single incident by ID, or None if not found."""
        return self._store.get_incident(incident_id)

    def create_incident(self, payload: IncidentCreate) -> Incident:
        """Create and persist a new user-submitted incident."""
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        incident_id = self._store.next_incident_id()
        tags = [tag.strip().lower() for tag in payload.tags if tag.strip()]
        incident = Incident(
            id=incident_id,
            title=payload.title.strip(),
            service=payload.service.strip(),
            environment=payload.environment.strip().lower(),
            severity=payload.severity,
            status=IncidentStatus.OPEN,
            lifecycle_stage=LifecycleStage.SUBMITTED,
            created_at=now_iso,
            updated_at=now_iso,
            duration_minutes=0,
            reporter=payload.reporter.strip(),
            blast_radius=payload.blast_radius.strip() or "Pending impact assessment",
            symptoms=payload.symptoms.strip(),
            logs=payload.logs.strip(),
            tags=tags,
            metrics=None,
            root_cause_summary=None,
            resolution_notes=None,
            verified_at=None,
            verified_by=None,
            source="user_submitted",
        )
        return self._store.create_incident(incident)

    def update_lifecycle(
        self, incident_id: str, payload: LifecycleUpdateRequest
    ) -> Tuple[Optional[Incident], Optional[str]]:
        """Update incident lifecycle stage with verification safety checks."""
        incident = self._store.get_incident(incident_id)
        if incident is None:
            return None, None

        if payload.lifecycle_stage == LifecycleStage.VERIFIED:
            has_verified = self._store.has_verified_feedback(incident_id) or (
                incident.verified_at is not None and bool(incident.root_cause_summary)
            )
            if not has_verified:
                return (
                    None,
                    "Cannot transition to 'verified' without verified successful engineer feedback.",
                )

        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        mapped_status = _LIFECYCLE_TO_STATUS[payload.lifecycle_stage]
        updated = self._store.update_incident_state(
            incident_id=incident_id,
            status=mapped_status,
            lifecycle_stage=payload.lifecycle_stage,
            updated_at=now_iso,
            resolution_notes=payload.notes.strip() if payload.notes else None,
        )
        return updated, None

    def analyze_incident(
        self,
        incident_id: str,
        use_memory: bool = True,
        bank_id: Optional[str] = None,
    ) -> Optional[IncidentAnalysisResponse]:
        """Run deterministic evidence extraction, optional Hindsight recall, and Groq structured analysis."""
        incident = self._store.get_incident(incident_id)
        if incident is None:
            return None

        t_total_start = time.perf_counter()
        extraction = self._extractor.extract(incident)
        log_lines = [line for line in incident.logs.splitlines() if line.strip()]
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        intake_summary = (
            f"Captured {incident.severity.value} incident for '{incident.service}' "
            f"({incident.environment}) across domain(s) {', '.join(extraction.failure_domains)} "
            f"with {len(log_lines)} log line(s), {len(extraction.observed_evidence)} observed fact(s), "
            f"and {len(extraction.detected_signals)} deterministic keyword signal(s)."
        )

        hindsight_latency_ms: Optional[int] = None
        if use_memory:
            t_recall_start = time.perf_counter()
            hindsight_status, recalled_memories = self._hindsight.recall_with_status_for_incident(
                incident,
                bank_id=bank_id,
            )
            hindsight_latency_ms = max(0, round((time.perf_counter() - t_recall_start) * 1000))
            effective_bank_id = recalled_memories.bank_id if recalled_memories else bank_id
        else:
            hindsight_status = PendingModuleResult(
                provider="Hindsight Persistent Memory",
                status="disabled_for_cold_start",
                configured=True,
                message="Hindsight memory recall skipped for cold-start analysis.",
            )
            recalled_memories = None
            effective_bank_id = None

        retrieved_count = (
            recalled_memories.count if use_memory and recalled_memories is not None else 0
        )

        structured_analysis: Optional[StructuredIncidentAnalysis] = None
        try:
            structured_analysis = self._groq.analyze_incident(
                incident=incident,
                detected_signals=extraction.detected_signals,
                recalled_memories=recalled_memories,
                memory_enabled=use_memory,
                memory_bank_id=effective_bank_id,
                extraction=extraction,
                hindsight_recall_latency_ms=hindsight_latency_ms,
            )
            total_latency_ms = max(0, round((time.perf_counter() - t_total_start) * 1000))
            if structured_analysis.telemetry_metrics is not None:
                structured_analysis.telemetry_metrics.analysis_latency_ms = total_latency_ms

            top_hyp = structured_analysis.root_cause_hypotheses[0]
            top_rem = structured_analysis.recommended_remediation[0]
            groq_status = PendingModuleResult(
                provider="Groq LLM",
                status="completed",
                configured=True,
                message=(
                    f"[{structured_analysis.model_used} | AI Hypothesis (Unverified, {top_hyp.confidence_pct}% confidence)] "
                    f"{top_hyp.hypothesis} | Suggested Remediation (human approval required): {top_rem}"
                ),
            )
            analysis_telemetry = structured_analysis.telemetry_metrics
            effective_missing = structured_analysis.missing_evidence
        except GroqServiceError as exc:
            total_latency_ms = max(0, round((time.perf_counter() - t_total_start) * 1000))
            groq_status = PendingModuleResult(
                provider="Groq LLM",
                status=exc.code,
                configured=exc.code != "missing_configuration",
                message=exc.message,
            )
            analysis_telemetry = AnalysisTelemetry(
                analysis_latency_ms=total_latency_ms,
                hindsight_recall_latency_ms=hindsight_latency_ms,
                groq_latency_ms=None,
                retrieved_memory_count=retrieved_count,
                validated_memory_count=0,
                rejected_memory_count=0,
            )
            effective_missing = extraction.missing_evidence

        response = IncidentAnalysisResponse(
            incident_id=incident.id,
            analyzed_at=now_iso,
            intake_summary=intake_summary,
            log_line_count=len(log_lines),
            detected_signals=extraction.detected_signals,
            failure_domains=extraction.failure_domains,
            observed_evidence=extraction.observed_evidence,
            missing_evidence=effective_missing,
            analysis_telemetry=analysis_telemetry,
            groq_llm=groq_status,
            hindsight_memory=hindsight_status,
            structured_analysis=structured_analysis,
        )

        # Persist immutable AI analysis snapshot separately from any future engineer corrections.
        self._store.save_investigation(
            incident_id=incident.id,
            use_memory=use_memory,
            bank_id=effective_bank_id,
            analysis=response,
        )

        # Advance lifecycle from submitted -> analyzed without overriding resolved/verified state.
        if incident.lifecycle_stage == LifecycleStage.SUBMITTED:
            self._store.update_incident_state(
                incident_id=incident.id,
                status=IncidentStatus.INVESTIGATING,
                lifecycle_stage=LifecycleStage.ANALYZED,
                updated_at=now_iso,
            )

        return response

    def list_investigations(self, incident_id: str) -> Optional[InvestigationHistoryListResponse]:
        """Return stored AI investigation snapshots for an incident."""
        if self._store.get_incident(incident_id) is None:
            return None
        items = self._store.list_investigations(incident_id)
        return InvestigationHistoryListResponse(
            incident_id=incident_id,
            count=len(items),
            items=items,
        )

    def _compute_feedback_idempotency_key(
        self,
        incident_id: str,
        payload: EngineerFeedbackCreate,
        target_bank: str,
    ) -> str:
        normalized = "|".join(
            [
                incident_id,
                payload.hypothesis_decision.value,
                " ".join(payload.engineer_verified_root_cause.strip().lower().split()),
                " ".join(payload.actual_remediation.strip().lower().split()),
                payload.resolution_outcome.value,
                "1" if payload.is_verified else "0",
                target_bank,
            ]
        )
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:32]

    def _attempt_hindsight_retain(
        self,
        incident: Incident,
        root_cause: str,
        remediation: str,
        supporting_evidence: List[str],
        idempotency_key: str,
        target_bank: str,
    ) -> HindsightRetentionStatus:
        """Retain verified successful resolution into Hindsight with idempotency ledger check."""
        existing = self._store.get_retained_memory_ledger(idempotency_key, target_bank)
        if existing is not None:
            doc_id, items_count = existing
            return HindsightRetentionStatus(
                status="already_retained_idempotent",
                retained=True,
                deduplicated=True,
                retryable=False,
                bank_id=target_bank,
                document_id=doc_id,
                items_count=items_count,
                error_detail=None,
            )

        doc_id = f"incident-{incident.id}-{idempotency_key[:12]}"
        evidence_note = (
            f" Supporting evidence: {'; '.join(supporting_evidence[:5])}."
            if supporting_evidence
            else ""
        )
        try:
            retain_res = self._hindsight.retain_verified_resolution(
                MemoryRetainRequest(
                    incident_id=incident.id,
                    service=incident.service,
                    severity=incident.severity,
                    symptoms=incident.symptoms,
                    verified_root_cause=root_cause.strip(),
                    verified_resolution=f"{remediation.strip()}{evidence_note}",
                    tags=list(incident.tags),
                    bank_id=target_bank,
                    document_id=doc_id,
                )
            )
            now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            self._store.record_retained_memory(
                idempotency_key=idempotency_key,
                bank_id=retain_res.bank_id,
                incident_id=incident.id,
                document_id=retain_res.document_id or doc_id,
                items_count=retain_res.items_count,
                retained_at=now_iso,
            )
            return HindsightRetentionStatus(
                status="retained",
                retained=True,
                deduplicated=False,
                retryable=False,
                bank_id=retain_res.bank_id,
                document_id=retain_res.document_id or doc_id,
                items_count=retain_res.items_count,
                error_detail=None,
            )
        except HindsightServiceError as exc:
            return HindsightRetentionStatus(
                status="failed_retryable",
                retained=False,
                deduplicated=False,
                retryable=True,
                bank_id=target_bank,
                document_id=doc_id,
                items_count=0,
                error_detail=exc.message,
            )

    def submit_feedback(
        self,
        incident_id: str,
        payload: EngineerFeedbackCreate,
    ) -> Optional[EngineerFeedbackResponse]:
        """Record engineer feedback, advance lifecycle, and retain only verified successful resolutions."""
        with self._feedback_lock:
            return self._submit_feedback_locked(incident_id, payload)

    def _submit_feedback_locked(
        self,
        incident_id: str,
        payload: EngineerFeedbackCreate,
    ) -> Optional[EngineerFeedbackResponse]:
        incident = self._store.get_incident(incident_id)
        if incident is None:
            return None

        target_bank = (
            payload.bank_id.strip()
            if payload.bank_id and payload.bank_id.strip()
            else self._hindsight._settings.hindsight_bank_id
        )
        idem_key = self._compute_feedback_idempotency_key(incident_id, payload, target_bank)

        # Idempotent replay check: never create duplicate Hindsight memories for identical feedback.
        existing = self._store.get_feedback_by_idempotency_key(idem_key)
        if existing is not None:
            if existing.hindsight_retention.status == "failed_retryable" and payload.retain_to_hindsight:
                retried = self.retry_feedback_retention(incident_id, existing.feedback_id)
                if retried is not None:
                    return retried
            replayed_retention = existing.hindsight_retention.model_copy(
                update={
                    "deduplicated": True,
                    "status": (
                        "already_retained_idempotent"
                        if existing.hindsight_retention.retained
                        else existing.hindsight_retention.status
                    ),
                }
            )
            replayed_record = existing.model_copy(update={"hindsight_retention": replayed_retention})
            return EngineerFeedbackResponse(
                feedback=replayed_record,
                incident=incident,
                feedback_saved=True,
                learning_applied=replayed_record.hindsight_retention.retained,
            )

        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        verification_ts = (
            payload.verification_timestamp.strip()
            if payload.verification_timestamp and payload.verification_timestamp.strip()
            else now_iso
        )
        original_ai_hypothesis = self._store.get_latest_ai_hypothesis(incident_id)

        eligible_for_hindsight = (
            payload.is_verified is True
            and payload.resolution_outcome == ResolutionOutcome.SUCCESSFUL
            and payload.retain_to_hindsight is True
        )

        if eligible_for_hindsight:
            retention_status = self._attempt_hindsight_retain(
                incident=incident,
                root_cause=payload.engineer_verified_root_cause,
                remediation=payload.actual_remediation,
                supporting_evidence=payload.supporting_evidence,
                idempotency_key=idem_key,
                target_bank=target_bank,
            )
        else:
            reasons: List[str] = []
            if not payload.is_verified:
                reasons.append("feedback is not explicitly verified (is_verified=false)")
            if payload.resolution_outcome != ResolutionOutcome.SUCCESSFUL:
                reasons.append(f"resolution outcome is '{payload.resolution_outcome.value}' (must be 'successful')")
            if not payload.retain_to_hindsight:
                reasons.append("retain_to_hindsight=false")
            retention_status = HindsightRetentionStatus(
                status="not_eligible",
                retained=False,
                deduplicated=False,
                retryable=False,
                bank_id=target_bank,
                document_id=None,
                items_count=0,
                error_detail=f"Not retained in Hindsight: {'; '.join(reasons)}.",
            )

        feedback_id = f"FB-{uuid.uuid4().hex[:10].upper()}"
        record = EngineerFeedbackRecord(
            feedback_id=feedback_id,
            incident_id=incident_id,
            hypothesis_decision=payload.hypothesis_decision,
            original_ai_hypothesis=original_ai_hypothesis,
            engineer_verified_root_cause=payload.engineer_verified_root_cause.strip(),
            actual_remediation=payload.actual_remediation.strip(),
            resolution_outcome=payload.resolution_outcome,
            is_verified=payload.is_verified,
            supporting_evidence=[ev.strip() for ev in payload.supporting_evidence if ev.strip()],
            engineer_notes=payload.engineer_notes.strip() if payload.engineer_notes else None,
            verified_by=payload.verified_by.strip(),
            verification_timestamp=verification_ts,
            created_at=now_iso,
            idempotency_key=idem_key,
            hindsight_retention=retention_status,
        )
        self._store.save_feedback(record)

        # Update incident lifecycle stage without altering preserved AI investigations.
        if payload.is_verified and payload.resolution_outcome == ResolutionOutcome.SUCCESSFUL:
            next_status = IncidentStatus.RESOLVED
            next_stage = LifecycleStage.VERIFIED
            updated_inc = self._store.update_incident_state(
                incident_id=incident_id,
                status=next_status,
                lifecycle_stage=next_stage,
                updated_at=now_iso,
                root_cause_summary=payload.engineer_verified_root_cause.strip(),
                resolution_notes=payload.actual_remediation.strip(),
                verified_at=verification_ts,
                verified_by=payload.verified_by.strip(),
            )
        elif payload.resolution_outcome in {
            ResolutionOutcome.SUCCESSFUL,
            ResolutionOutcome.PARTIALLY_SUCCESSFUL,
        }:
            updated_inc = self._store.update_incident_state(
                incident_id=incident_id,
                status=IncidentStatus.RESOLVED,
                lifecycle_stage=LifecycleStage.RESOLVED,
                updated_at=now_iso,
                resolution_notes=payload.actual_remediation.strip(),
            )
        else:
            updated_inc = self._store.update_incident_state(
                incident_id=incident_id,
                status=IncidentStatus.INVESTIGATING,
                lifecycle_stage=LifecycleStage.UNDER_INVESTIGATION,
                updated_at=now_iso,
            )

        assert updated_inc is not None
        return EngineerFeedbackResponse(
            feedback=record,
            incident=updated_inc,
            feedback_saved=True,
            learning_applied=retention_status.retained,
        )

    def retry_feedback_retention(
        self,
        incident_id: str,
        feedback_id: str,
    ) -> Optional[EngineerFeedbackResponse]:
        """Safely retry Hindsight retention for a verified successful feedback record."""
        with self._feedback_lock:
            return self._retry_feedback_retention_locked(incident_id, feedback_id)

    def _retry_feedback_retention_locked(
        self,
        incident_id: str,
        feedback_id: str,
    ) -> Optional[EngineerFeedbackResponse]:
        incident = self._store.get_incident(incident_id)
        if incident is None:
            return None
        record = self._store.get_feedback(feedback_id)
        if record is None or record.incident_id != incident_id:
            return None

        if not (record.is_verified and record.resolution_outcome == ResolutionOutcome.SUCCESSFUL):
            return EngineerFeedbackResponse(
                feedback=record,
                incident=incident,
                feedback_saved=True,
                learning_applied=False,
            )

        target_bank = record.hindsight_retention.bank_id or self._hindsight._settings.hindsight_bank_id
        retention_status = self._attempt_hindsight_retain(
            incident=incident,
            root_cause=record.engineer_verified_root_cause,
            remediation=record.actual_remediation,
            supporting_evidence=record.supporting_evidence,
            idempotency_key=record.idempotency_key,
            target_bank=target_bank,
        )
        updated_record = self._store.update_feedback_retention(feedback_id, retention_status)
        assert updated_record is not None
        return EngineerFeedbackResponse(
            feedback=updated_record,
            incident=incident,
            feedback_saved=True,
            learning_applied=retention_status.retained,
        )

    def list_feedback(self, incident_id: str) -> Optional[EngineerFeedbackListResponse]:
        """Return all engineer feedback records for an incident."""
        if self._store.get_incident(incident_id) is None:
            return None
        items = self._store.list_feedback(incident_id)
        return EngineerFeedbackListResponse(
            incident_id=incident_id,
            count=len(items),
            items=items,
        )

    @staticmethod
    def _compute_stats(items: List[Incident]) -> IncidentStats:
        active_statuses = {IncidentStatus.OPEN, IncidentStatus.INVESTIGATING}
        active = sum(1 for item in items if item.status in active_statuses)
        sev1_active = sum(
            1 for item in items if item.status in active_statuses and item.severity == Severity.SEV1
        )
        resolved_items = [item for item in items if item.status == IncidentStatus.RESOLVED]
        durations = [
            item.duration_minutes for item in resolved_items if item.duration_minutes is not None
        ]
        avg_resolution = round(sum(durations) / len(durations)) if durations else None
        return IncidentStats(
            total=len(items),
            active=active,
            sev1_active=sev1_active,
            resolved=len(resolved_items),
            avg_resolution_minutes=avg_resolution,
        )
