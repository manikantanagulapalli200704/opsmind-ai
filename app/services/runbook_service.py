"""Runbook generation (from engineer-verified incidents only) and analytics service."""

from datetime import datetime, timezone
from typing import List, Optional, Tuple

from app.db.sqlite_store import SQLiteStore, _infer_category
from app.models.incident import (
    AnalyticsResponse,
    LifecycleStage,
    RunbookCreate,
    RunbookListResponse,
    RunbookRecord,
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clean_steps(items: List[str], fallback: List[str]) -> List[str]:
    cleaned = [str(item).strip() for item in items if str(item).strip()]
    return cleaned if cleaned else list(fallback)


class RunbookService:
    """Manages advisory runbooks derived strictly from engineer-verified resolutions."""

    def __init__(self, store: SQLiteStore) -> None:
        self._store = store

    def get_analytics(self) -> AnalyticsResponse:
        return self._store.get_analytics()

    def list_runbooks(
        self,
        service: Optional[str] = None,
        category: Optional[str] = None,
    ) -> RunbookListResponse:
        items = self._store.list_runbooks(service=service, category=category)
        return RunbookListResponse(total=len(items), items=items)

    def get_runbook(self, runbook_id: str) -> Optional[RunbookRecord]:
        return self._store.get_runbook(runbook_id)

    def create_runbook_from_verified_incident(
        self,
        payload: RunbookCreate,
        created_by: str,
    ) -> Tuple[Optional[RunbookRecord], Optional[str], int]:
        """Create an advisory runbook from a verified, successful incident resolution."""
        incident = self._store.get_incident(payload.incident_id)
        if incident is None:
            return None, f"Incident '{payload.incident_id}' not found.", 404

        verified_feedback = self._store.get_latest_verified_feedback(incident.id)
        if verified_feedback is None or incident.lifecycle_stage != LifecycleStage.VERIFIED:
            return (
                None,
                (
                    "Runbooks can only be created from engineer-verified incidents with a "
                    "successful resolution outcome."
                ),
                400,
            )

        existing = self._store.get_runbook_by_source(incident.id, verified_feedback.feedback_id)
        if existing is not None:
            return existing, None, 200

        investigations = self._store.list_investigations(incident.id)
        latest_sa = None
        for inv in investigations:
            if inv.analysis.structured_analysis is not None:
                latest_sa = inv.analysis.structured_analysis
                break

        default_diag = (
            list(latest_sa.recommended_diagnostic_steps)
            if latest_sa and latest_sa.recommended_diagnostic_steps
            else [
                f"Inspect telemetry, logs, and resource saturation for {incident.service}.",
                "Confirm observed symptoms match historical failure signature before acting.",
            ]
        )
        default_risks = (
            list(latest_sa.remediation_risks)
            if latest_sa and latest_sa.remediation_risks
            else [
                "Manual SRE verification required before applying production changes.",
                "Verify blast radius in target environment before scaling or restarting.",
            ]
        )
        default_rollback = (
            list(latest_sa.rollback_considerations)
            if latest_sa and latest_sa.rollback_considerations
            else [
                "Revert configuration or deployment artifact to previous stable revision.",
                "Monitor error rate and p99 latency for 10 minutes post-rollback.",
            ]
        )

        title = (
            payload.title.strip()
            if payload.title and payload.title.strip()
            else f"{incident.service}: {incident.title}"
        )[:180]

        record = RunbookRecord(
            runbook_id=self._store.next_runbook_id(),
            incident_id=incident.id,
            feedback_id=verified_feedback.feedback_id,
            title=title,
            service=incident.service,
            category=_infer_category(incident.tags, incident.service, incident.title),
            severity=incident.severity.value,
            verified_root_cause=verified_feedback.engineer_verified_root_cause,
            diagnostic_steps=_clean_steps(payload.diagnostic_steps, default_diag),
            remediation_steps=_clean_steps(
                payload.remediation_steps,
                [verified_feedback.actual_remediation],
            ),
            risks=_clean_steps(payload.risks, default_risks),
            rollback_instructions=_clean_steps(payload.rollback_instructions, default_rollback),
            advisory_only=True,
            created_by=created_by,
            verified_at=verified_feedback.verification_timestamp,
            created_at=_utc_now_iso(),
            hindsight_document_id=verified_feedback.hindsight_retention.document_id,
        )
        saved = self._store.create_runbook(record)
        return saved, None, 201
