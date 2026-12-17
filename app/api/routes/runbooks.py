"""Advisory runbook endpoints derived strictly from verified resolutions."""

from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.dependencies import get_runbook_service
from app.core.security import AuthenticatedUser, require_roles, require_roles_when_public
from app.models.incident import RunbookCreate, RunbookListResponse, RunbookRecord
from app.services.runbook_service import RunbookService

router = APIRouter(prefix="/runbooks", tags=["Runbooks"])


@router.get("", response_model=RunbookListResponse)
def list_runbooks(
    service_name: Optional[str] = Query(default=None, alias="service"),
    category: Optional[str] = Query(default=None),
    _public_user: Optional[AuthenticatedUser] = Depends(require_roles_when_public("viewer", "sre", "admin")),
    runbook_service: RunbookService = Depends(get_runbook_service),
) -> RunbookListResponse:
    """List advisory runbooks created from engineer-verified incident resolutions."""
    return runbook_service.list_runbooks(service=service_name, category=category)


@router.get("/{runbook_id}", response_model=RunbookRecord)
def get_runbook(
    runbook_id: str,
    _public_user: Optional[AuthenticatedUser] = Depends(require_roles_when_public("viewer", "sre", "admin")),
    runbook_service: RunbookService = Depends(get_runbook_service),
) -> RunbookRecord:
    """Retrieve a single advisory runbook by ID."""
    record = runbook_service.get_runbook(runbook_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Runbook '{runbook_id}' not found.",
        )
    return record


@router.post("", response_model=RunbookRecord, status_code=status.HTTP_201_CREATED)
def create_runbook(
    payload: RunbookCreate,
    current_user: AuthenticatedUser = Depends(require_roles("sre", "admin")),
    runbook_service: RunbookService = Depends(get_runbook_service),
) -> RunbookRecord:
    """Create an advisory runbook strictly from an engineer-verified incident resolution."""
    record, err, code = runbook_service.create_runbook_from_verified_incident(
        payload=payload,
        created_by=f"{current_user.username} ({current_user.role})",
    )
    if err or record is None:
        raise HTTPException(status_code=code, detail=err or "Failed to create runbook.")
    return record
