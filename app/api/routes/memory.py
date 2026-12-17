"""Memory Explorer and Hindsight persistent memory endpoints."""

from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, status

from app.api.dependencies import get_hindsight_service, get_sqlite_store
from app.core.config import Settings, get_settings
from app.core.security import (
    AuthenticatedUser,
    require_roles,
    require_roles_when_public,
    validate_requested_bank_id,
)
from app.db.sqlite_store import SQLiteStore
from app.models.incident import (
    LifecycleStage,
    MemoryRecallRequest,
    MemoryRecallResult,
    MemoryReflectRequest,
    MemoryReflectResult,
    MemoryRetainRequest,
    MemoryRetainResult,
    MemoryStatusResponse,
)
from app.services.hindsight_service import HindsightService, HindsightServiceError

router = APIRouter(prefix="/memory", tags=["memory"])


@router.get(
    "/status",
    response_model=MemoryStatusResponse,
    summary="Get live Hindsight persistent memory status and connectivity state",
)
def get_memory_status(
    _public_user: Optional[AuthenticatedUser] = Depends(require_roles_when_public("viewer", "sre", "admin")),
    hindsight_service: HindsightService = Depends(get_hindsight_service),
) -> MemoryStatusResponse:
    """Distinguish missing configuration, connection failure, and verified connectivity."""
    return hindsight_service.get_memory_explorer_status()


@router.post(
    "/retain",
    response_model=MemoryRetainResult,
    status_code=status.HTTP_201_CREATED,
    summary="Retain a verified incident resolution in Hindsight memory",
)
def retain_memory(
    payload: MemoryRetainRequest,
    _current_user: AuthenticatedUser = Depends(require_roles("sre", "admin")),
    settings: Settings = Depends(get_settings),
    store: SQLiteStore = Depends(get_sqlite_store),
    hindsight_service: HindsightService = Depends(get_hindsight_service),
) -> MemoryRetainResult:
    """Persist an engineer-verified root cause and resolution into the configured Hindsight bank."""
    if payload.bank_id is not None:
        validate_requested_bank_id(settings, payload.bank_id)
    incident = store.get_incident(payload.incident_id)
    verified_records = (
        [
            fb
            for fb in store.list_feedback(payload.incident_id)
            if fb.is_verified and fb.resolution_outcome.value == "successful"
        ]
        if incident is not None
        else []
    )
    if (
        incident is None
        or incident.lifecycle_stage != LifecycleStage.VERIFIED
        or not verified_records
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Direct memory retention rejected: incident must have verified successful "
                "engineer feedback and 'verified' lifecycle status via /api/incidents/{id}/feedback."
            ),
        )
    req_rc = payload.verified_root_cause.strip()
    req_res = payload.verified_resolution.strip()
    if not any(
        fb.engineer_verified_root_cause.strip() == req_rc and fb.actual_remediation.strip() == req_res
        for fb in verified_records
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Direct memory retention rejected: verified_root_cause and verified_resolution "
                "must match an engineer-verified feedback record in SQLite."
            ),
        )
    try:
        return hindsight_service.retain_verified_resolution(payload)
    except HindsightServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post(
    "/recall",
    response_model=MemoryRecallResult,
    summary="Recall similar past incidents from Hindsight memory",
)
def recall_memory(
    payload: MemoryRecallRequest,
    _public_user: Optional[AuthenticatedUser] = Depends(require_roles_when_public("viewer", "sre", "admin")),
    settings: Settings = Depends(get_settings),
    hindsight_service: HindsightService = Depends(get_hindsight_service),
) -> MemoryRecallResult:
    """Query Hindsight memory using semantic, lexical, graph, and temporal retrieval."""
    if payload.bank_id is not None:
        validate_requested_bank_id(settings, payload.bank_id)
    try:
        return hindsight_service.recall_memories(payload)
    except HindsightServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post(
    "/reflect",
    response_model=MemoryReflectResult,
    summary="Reflect across retained Hindsight incident memories",
)
def reflect_memory(
    payload: MemoryReflectRequest,
    _public_user: Optional[AuthenticatedUser] = Depends(require_roles_when_public("sre", "admin")),
    settings: Settings = Depends(get_settings),
    hindsight_service: HindsightService = Depends(get_hindsight_service),
) -> MemoryReflectResult:
    """Reason across accumulated incident memories to synthesize recurring patterns."""
    if payload.bank_id is not None:
        validate_requested_bank_id(settings, payload.bank_id)
    try:
        return hindsight_service.reflect_memories(payload)
    except HindsightServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
