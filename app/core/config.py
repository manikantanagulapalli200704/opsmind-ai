"""Application configuration loaded safely from environment variables."""

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import secrets
from typing import Tuple
from urllib.parse import urlparse
from dotenv import load_dotenv

# Load .env if present; environment variables already set in the shell take precedence.
BASE_DIR = Path(__file__).resolve().parents[2]
load_dotenv(BASE_DIR / ".env")
_EPHEMERAL_AUTH_SECRET = secrets.token_urlsafe(32)


@dataclass(frozen=True)
class Settings:
    """Immutable application settings without exposing secret values in API responses."""

    app_name: str
    app_version: str
    app_env: str
    app_host: str
    app_port: int
    log_level: str
    sqlite_db_path: str
    groq_api_key: str
    groq_model: str
    groq_timeout_seconds: float
    hindsight_base_url: str
    hindsight_api_key: str
    hindsight_bank_id: str
    hindsight_timeout_seconds: float
    cors_allowed_origins: Tuple[str, ...]
    auth_secret: str
    auth_secret_configured: bool
    viewer_passcode: str
    sre_passcode: str
    admin_passcode: str
    auth_token_ttl_seconds: int
    public_auth_required: bool
    restrict_bank_override: bool
    allowed_bank_ids: Tuple[str, ...]
    rate_limit_rpm: int
    rate_limit_analyze_rpm: int

    @property
    def groq_configured(self) -> bool:
        """Return whether a Groq API key is present in the environment."""
        return bool(self.groq_api_key.strip())

    @property
    def hindsight_is_local(self) -> bool:
        """Return whether HINDSIGHT_BASE_URL points to a local host."""
        url = self.hindsight_base_url.strip()
        if not url:
            return False
        parsed = urlparse(url)
        return (parsed.hostname or "").lower() in {"localhost", "127.0.0.1", "::1"}

    @property
    def hindsight_configured(self) -> bool:
        """Return whether Hindsight connection settings are sufficiently configured."""
        has_url = bool(self.hindsight_base_url.strip())
        has_key = bool(self.hindsight_api_key.strip())
        return has_url and (has_key or self.hindsight_is_local)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance loaded from environment variables."""
    raw_db_path = os.getenv("SQLITE_DB_PATH", "data/opsmind.db").strip() or "data/opsmind.db"
    db_path = Path(raw_db_path)
    if not db_path.is_absolute():
        db_path = BASE_DIR / db_path

    raw_origins = os.getenv(
        "CORS_ALLOWED_ORIGINS",
        "http://127.0.0.1:8000,http://localhost:8000,http://127.0.0.1:5173,http://localhost:5173,http://127.0.0.1:3000,http://localhost:3000",
    )
    origins = tuple(origin.strip().rstrip("/") for origin in raw_origins.split(",") if origin.strip())

    app_env = os.getenv("APP_ENV", "development")
    is_prod = app_env.strip().lower() == "production"

    def _bool_env(name: str, default: bool) -> bool:
        val = os.getenv(name)
        if val is None or not val.strip():
            return default
        return val.strip().lower() in {"1", "true", "yes", "on"}

    explicit_secret = os.getenv("OPSMIND_AUTH_SECRET", "").strip()
    raw_allowed_banks = os.getenv("OPSMIND_ALLOWED_BANK_IDS", "")
    allowed_banks = tuple(b.strip() for b in raw_allowed_banks.split(",") if b.strip())

    return Settings(
        app_name=os.getenv("APP_NAME", "OpsMind AI"),
        app_version="0.1.0",
        app_env=app_env,
        app_host=os.getenv("APP_HOST", "127.0.0.1"),
        app_port=int(os.getenv("APP_PORT", "8000")),
        log_level=os.getenv("LOG_LEVEL", "INFO"),
        sqlite_db_path=str(db_path),
        groq_api_key=os.getenv("GROQ_API_KEY", ""),
        groq_model=os.getenv("GROQ_MODEL", "openai/gpt-oss-20b") or "openai/gpt-oss-20b",
        groq_timeout_seconds=float(os.getenv("GROQ_TIMEOUT_SECONDS", "30")),
        hindsight_base_url=os.getenv("HINDSIGHT_BASE_URL", ""),
        hindsight_api_key=os.getenv("HINDSIGHT_API_KEY", ""),
        hindsight_bank_id=os.getenv("HINDSIGHT_BANK_ID", "opsmind-incidents") or "opsmind-incidents",
        hindsight_timeout_seconds=float(os.getenv("HINDSIGHT_TIMEOUT_SECONDS", "30")),
        cors_allowed_origins=origins,
        auth_secret=explicit_secret or _EPHEMERAL_AUTH_SECRET,
        auth_secret_configured=bool(explicit_secret),
        viewer_passcode=os.getenv("OPSMIND_VIEWER_PASSCODE", "").strip(),
        sre_passcode=os.getenv("OPSMIND_SRE_PASSCODE", "").strip(),
        admin_passcode=os.getenv("OPSMIND_ADMIN_PASSCODE", "").strip(),
        auth_token_ttl_seconds=int(os.getenv("OPSMIND_TOKEN_TTL_SECONDS", "28800")),
        public_auth_required=_bool_env("OPSMIND_REQUIRE_AUTH", is_prod),
        restrict_bank_override=_bool_env("OPSMIND_RESTRICT_BANK_OVERRIDE", is_prod),
        allowed_bank_ids=allowed_banks,
        rate_limit_rpm=int(os.getenv("RATE_LIMIT_REQUESTS_PER_MINUTE", "120")),
        rate_limit_analyze_rpm=int(os.getenv("RATE_LIMIT_ANALYZE_PER_MINUTE", "15")),
    )
