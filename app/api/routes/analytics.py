"""Operational analytics endpoint backed by SQLite persistence."""

from typing import Optional
from fastapi import APIRouter, Depends

from app.api.dependencies import get_runbook_service
from app.core.security import AuthenticatedUser, require_roles_when_public
from app.models.incident import AnalyticsResponse
from app.services.runbook_service import RunbookService

router = APIRouter(tags=["Analytics"])


@router.get("/analytics", response_model=AnalyticsResponse)
def get_analytics(
    _public_user: Optional[AuthenticatedUser] = Depends(require_roles_when_public("viewer", "sre", "admin")),
    service: RunbookService = Depends(get_runbook_service),
) -> AnalyticsResponse:
    """Return real operational, memory utilization, latency, and token metrics from SQLite."""
    return service.get_analytics()
