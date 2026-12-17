"""FastAPI dependency providers."""

from functools import lru_cache

from app.core.config import get_settings
from app.db.sqlite_store import SQLiteStore
from app.services.groq_service import GroqService
from app.services.hindsight_service import HindsightService
from app.services.incident_service import IncidentService
from app.services.runbook_service import RunbookService


@lru_cache(maxsize=1)
def get_sqlite_store() -> SQLiteStore:
    return SQLiteStore(get_settings().sqlite_db_path)


@lru_cache(maxsize=1)
def get_groq_service() -> GroqService:
    return GroqService(get_settings())


@lru_cache(maxsize=1)
def get_hindsight_service() -> HindsightService:
    return HindsightService(get_settings())


@lru_cache(maxsize=1)
def get_incident_service() -> IncidentService:
    return IncidentService(
        groq_service=get_groq_service(),
        hindsight_service=get_hindsight_service(),
        store=get_sqlite_store(),
    )


@lru_cache(maxsize=1)
def get_runbook_service() -> RunbookService:
    return RunbookService(store=get_sqlite_store())
