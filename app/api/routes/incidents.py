"""Incident management, analysis, lifecycle, and engineer feedback endpoints."""

from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from app.api.dependencies import get_incident_service
from app.core.config import Settings, get_settings
from app.core.security import (
    AuthenticatedUser,
    get_optional_current_user,
    require_roles,
    require_roles_when_public,
    validate_requested_bank_id,
)
from app.models.incident import (
    EngineerFeedbackCreate,
    EngineerFeedbackListResponse,
    EngineerFeedbackResponse,
    Incident,
    IncidentAnalysisResponse,
    IncidentCreate,
    IncidentListResponse,
    IncidentStatus,
    InvestigationHistoryListResponse,
    LifecycleStage,
    LifecycleUpdateRequest,
    Severity,
)
from app.services.incident_service import IncidentService

router = APIRouter(prefix="/incidents", tags=["incidents"])


@router.get("", response_model=IncidentListResponse, summary="List incidents and summary metrics")
def list_incidents(
    incident_status: Optional[IncidentStatus] = Query(default=None, alias="status"),
    lifecycle_stage: Optional[LifecycleStage] = Query(default=None),
    severity: Optional[Severity] = Query(default=None),
    search: Optional[str] = Query(default=None, max_length=100),
    _public_user: Optional[AuthenticatedUser] = Depends(require_roles_when_public("viewer", "sre", "admin")),
    service: IncidentService = Depends(get_incident_service),
) -> IncidentListResponse:
    """List incidents with optional filtering by status, lifecycle stage, severity, or search text."""
    return service.list_incidents(
        status=incident_status,
        severity=severity,
        search=search,
        lifecycle_stage=lifecycle_stage,
    )


@router.post(
    "",
    response_model=Incident,
    status_code=status.HTTP_201_CREATED,
    summary="Submit a new incident",
)
def create_incident(
    payload: IncidentCreate,
    public_user: Optional[AuthenticatedUser] = Depends(require_roles_when_public("sre", "admin")),
    optional_user: Optional[AuthenticatedUser] = Depends(get_optional_current_user),
    service: IncidentService = Depends(get_incident_service),
) -> Incident:
    """Create and persist a new incident record from the submission interface."""
    effective_user = public_user or optional_user
    if effective_user is not None:
        payload = payload.model_copy(update={"reporter": effective_user.username})
    return service.create_incident(payload)


@router.get("/{incident_id}", response_model=Incident, summary="Get incident details")
def get_incident(
    incident_id: str,
    _public_user: Optional[AuthenticatedUser] = Depends(require_roles_when_public("viewer", "sre", "admin")),
    service: IncidentService = Depends(get_incident_service),
) -> Incident:
    """Retrieve a single incident by ID."""
    incident = service.get_incident(incident_id)
    if incident is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Incident '{incident_id}' not found.",
        )
    return incident


@router.patch(
    "/{incident_id}/lifecycle",
    response_model=Incident,
    summary="Update incident lifecycle stage",
)
def update_incident_lifecycle(
    incident_id: str,
    payload: LifecycleUpdateRequest,
    _current_user: AuthenticatedUser = Depends(require_roles("sre", "admin")),
    service: IncidentService = Depends(get_incident_service),
) -> Incident:
    """Transition incident lifecycle stage with verification safety checks."""
    updated, error_msg = service.update_lifecycle(incident_id, payload)
    if error_msg is not None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=error_msg)
    if updated is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Incident '{incident_id}' not found.",
        )
    return updated


@router.post(
    "/{incident_id}/analyze",
    response_model=IncidentAnalysisResponse,
    summary="Run diagnostic intake, memory recall, and Groq LLM analysis for an incident",
)
def analyze_incident(
    incident_id: str,
    use_memory: bool = Query(default=True, description="Whether to query Hindsight memory"),
    bank_id: Optional[str] = Query(default=None, description="Optional Hindsight bank ID override"),
    _public_user: Optional[AuthenticatedUser] = Depends(require_roles_when_public("sre", "admin")),
    settings: Settings = Depends(get_settings),
    service: IncidentService = Depends(get_incident_service),
) -> IncidentAnalysisResponse:
    """Run deterministic intake, optional Hindsight recall, and structured Groq LLM analysis."""
    validated_bank = validate_requested_bank_id(settings, bank_id) if bank_id is not None else None
    result = service.analyze_incident(incident_id, use_memory=use_memory, bank_id=validated_bank)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Incident '{incident_id}' not found.",
        )
    return result


@router.get(
    "/{incident_id}/investigations",
    response_model=InvestigationHistoryListResponse,
    summary="List persisted AI investigation snapshots for an incident",
)
def list_investigations(
    incident_id: str,
    _public_user: Optional[AuthenticatedUser] = Depends(require_roles_when_public("viewer", "sre", "admin")),
    service: IncidentService = Depends(get_incident_service),
) -> InvestigationHistoryListResponse:
    """Return preserved AI investigation analyses separately from engineer corrections."""
    history = service.list_investigations(incident_id)
    if history is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Incident '{incident_id}' not found.",
        )
    return history


@router.post(
    "/{incident_id}/feedback",
    response_model=EngineerFeedbackResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Submit engineer feedback and retain verified successful resolutions in Hindsight",
)
def submit_feedback(
    incident_id: str,
    payload: EngineerFeedbackCreate,
    response: Response,
    current_user: AuthenticatedUser = Depends(require_roles("sre", "admin")),
    settings: Settings = Depends(get_settings),
    service: IncidentService = Depends(get_incident_service),
) -> EngineerFeedbackResponse:
    """Persist engineer verification feedback and idempotently retain verified fixes in Hindsight."""
    if payload.bank_id is not None:
        validate_requested_bank_id(settings, payload.bank_id)
    bound_payload = payload.model_copy(update={"verified_by": current_user.username})
    result = service.submit_feedback(incident_id, bound_payload)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Incident '{incident_id}' not found.",
        )
    if result.feedback.hindsight_retention.deduplicated:
        response.status_code = status.HTTP_200_OK
    return result


@router.get(
    "/{incident_id}/feedback",
    response_model=EngineerFeedbackListResponse,
    summary="List engineer feedback records for an incident",
)
def list_feedback(
    incident_id: str,
    _public_user: Optional[AuthenticatedUser] = Depends(require_roles_when_public("viewer", "sre", "admin")),
    service: IncidentService = Depends(get_incident_service),
) -> EngineerFeedbackListResponse:
    """Return all engineer feedback submissions and retention statuses for an incident."""
    result = service.list_feedback(incident_id)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Incident '{incident_id}' not found.",
        )
    return result


@router.post(
    "/{incident_id}/feedback/{feedback_id}/retry-retention",
    response_model=EngineerFeedbackResponse,
    summary="Retry failed Hindsight memory retention for a verified feedback record",
)
def retry_feedback_retention(
    incident_id: str,
    feedback_id: str,
    _current_user: AuthenticatedUser = Depends(require_roles("sre", "admin")),
    service: IncidentService = Depends(get_incident_service),
) -> EngineerFeedbackResponse:
    """Safely retry Hindsight retention without duplicating feedback records."""
    result = service.retry_feedback_retention(incident_id, feedback_id)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Feedback '{feedback_id}' for incident '{incident_id}' not found.",
        )
    return result
