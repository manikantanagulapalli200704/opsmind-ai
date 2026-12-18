"""FastAPI dependency providers with thread-safe singleton initialization."""

from threading import RLock
from typing import Callable, TypeVar

from app.core.config import get_settings
from app.db.sqlite_store import SQLiteStore
from app.services.groq_service import GroqService
from app.services.hindsight_service import HindsightService
from app.services.incident_service import IncidentService
from app.services.runbook_service import RunbookService

T = TypeVar("T")
_DEPS_LOCK = RLock()
_SENTINEL = object()


def _thread_safe_singleton(factory: Callable[[], T]) -> Callable[[], T]:
    """Cache a zero-arg factory under an RLock while preserving .cache_clear()."""
    cached: list[object] = [_SENTINEL]

    def _provider() -> T:
        if cached[0] is not _SENTINEL:
            return cached[0]  # type: ignore[return-value]
        with _DEPS_LOCK:
            if cached[0] is _SENTINEL:
                cached[0] = factory()
            return cached[0]  # type: ignore[return-value]

    def _cache_clear() -> None:
        with _DEPS_LOCK:
            cached[0] = _SENTINEL

    _provider.cache_clear = _cache_clear  # type: ignore[attr-defined]
    return _provider


@_thread_safe_singleton
def get_sqlite_store() -> SQLiteStore:
    return SQLiteStore(get_settings().sqlite_db_path)


@_thread_safe_singleton
def get_groq_service() -> GroqService:
    return GroqService(get_settings())


@_thread_safe_singleton
def get_hindsight_service() -> HindsightService:
    return HindsightService(get_settings())


@_thread_safe_singleton
def get_incident_service() -> IncidentService:
    return IncidentService(
        groq_service=get_groq_service(),
        hindsight_service=get_hindsight_service(),
        store=get_sqlite_store(),
    )


@_thread_safe_singleton
def get_runbook_service() -> RunbookService:
    return RunbookService(store=get_sqlite_store())
