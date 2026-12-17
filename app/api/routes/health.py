"""Health-check endpoint."""

from datetime import datetime, timezone
from fastapi import APIRouter, Depends

from app.api.dependencies import get_groq_service, get_hindsight_service
from app.core.config import Settings, get_settings
from app.models.incident import HealthResponse
from app.services.groq_service import GroqService
from app.services.hindsight_service import HindsightService

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse, summary="Backend and integration health check")
def health_check(
    settings: Settings = Depends(get_settings),
    groq_service: GroqService = Depends(get_groq_service),
    hindsight_service: HindsightService = Depends(get_hindsight_service),
) -> HealthResponse:
    """Return service liveness and non-sensitive integration readiness."""
    return HealthResponse(
        status="ok",
        app_name=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        timestamp=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        integrations={
            "groq_llm": groq_service.get_integration_status(),
            "hindsight_memory": hindsight_service.get_integration_status(),
        },
    )
