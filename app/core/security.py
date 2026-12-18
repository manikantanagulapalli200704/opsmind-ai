"""Lightweight HMAC-signed Bearer token authentication and role-based authorization."""

import base64
from dataclasses import dataclass
import hashlib
import hmac
import json
import re
import time
from typing import Callable, Optional, Tuple

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import Settings, get_settings

VALID_ROLES = ("viewer", "sre", "admin")
_DEV_FALLBACK_PASSCODES = {
    "viewer": "viewer-dev",
    "sre": "sre-dev",
    "admin": "admin-dev",
}

_bearer_scheme = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class AuthenticatedUser:
    username: str
    role: str
    exp: int


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64url_decode(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


def verify_passcode(settings: Settings, role: str, passcode: str) -> bool:
    """Verify role passcode using constant-time comparison; fail closed in production."""
    if role not in VALID_ROLES:
        return False

    is_prod = settings.app_env.strip().lower() == "production"
    if is_prod and not settings.auth_secret_configured:
        return False

    configured_map = {
        "viewer": settings.viewer_passcode,
        "sre": settings.sre_passcode,
        "admin": settings.admin_passcode,
    }
    expected = configured_map.get(role, "")
    if not expected:
        if is_prod:
            return False
        expected = _DEV_FALLBACK_PASSCODES[role]

    return hmac.compare_digest(passcode.encode("utf-8"), expected.encode("utf-8"))


def create_access_token(
    settings: Settings,
    username: str,
    role: str,
) -> Tuple[str, int]:
    """Issue an HMAC-SHA256 signed session token and expiration timestamp."""
    if role not in VALID_ROLES:
        raise ValueError(f"Invalid role '{role}'.")
    now = int(time.time())
    exp = now + max(60, settings.auth_token_ttl_seconds)
    payload = {"sub": username.strip(), "role": role, "iat": now, "exp": exp}
    payload_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = hmac.new(
        settings.auth_secret.encode("utf-8"),
        payload_b64.encode("ascii"),
        hashlib.sha256,
    ).digest()
    return f"{payload_b64}.{_b64url_encode(sig)}", exp


def decode_access_token(settings: Settings, token: str) -> AuthenticatedUser:
    """Validate token signature, expiry, and role."""
    parts = token.split(".")
    if len(parts) != 2:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token format.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    payload_b64, sig_b64 = parts
    expected_sig = hmac.new(
        settings.auth_secret.encode("utf-8"),
        payload_b64.encode("ascii"),
        hashlib.sha256,
    ).digest()
    try:
        provided_sig = _b64url_decode(sig_b64)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Malformed authentication token signature.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    if not hmac.compare_digest(provided_sig, expected_sig):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or tampered authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Malformed authentication token payload.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    exp = int(payload.get("exp", 0))
    if exp <= int(time.time()):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token has expired.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    role = str(payload.get("role", ""))
    sub = str(payload.get("sub", ""))
    if role not in VALID_ROLES or not sub:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token missing valid identity or role.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return AuthenticatedUser(username=sub, role=role, exp=exp)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    settings: Settings = Depends(get_settings),
) -> AuthenticatedUser:
    """FastAPI dependency requiring a valid Bearer token."""
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Sign in via POST /api/auth/login and provide a Bearer token.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return decode_access_token(settings, credentials.credentials)


def get_optional_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    settings: Settings = Depends(get_settings),
) -> Optional[AuthenticatedUser]:
    """Validate and return AuthenticatedUser if an Authorization credential is supplied, else None."""
    if credentials is None:
        return None
    if credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication header. Provide a valid Bearer token.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return decode_access_token(settings, credentials.credentials)


def require_roles(*allowed_roles: str) -> Callable[[AuthenticatedUser], AuthenticatedUser]:
    """FastAPI dependency enforcing role-based authorization."""

    def _dependency(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
        if user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"Insufficient permissions for role '{user.role}'. "
                    f"Required role: {', '.join(allowed_roles)}."
                ),
            )
        return user

    return _dependency


def require_roles_when_public(
    *allowed_roles: str,
) -> Callable[..., Optional[AuthenticatedUser]]:
    """Require Bearer role auth when public_auth_required is enabled (e.g. production); allow Guest in local dev."""

    def _dependency(
        credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
        settings: Settings = Depends(get_settings),
    ) -> Optional[AuthenticatedUser]:
        if not settings.public_auth_required:
            return None
        user = get_current_user(credentials=credentials, settings=settings)
        if user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"Insufficient permissions for role '{user.role}'. "
                    f"Required role: {', '.join(allowed_roles)}."
                ),
            )
        return user

    return _dependency


_BANK_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{1,79}$")


def validate_requested_bank_id(
    settings: Settings,
    requested_bank_id: Optional[str],
) -> str:
    """Validate Hindsight bank ID format and enforce allowlist when bank override is restricted."""
    if requested_bank_id is None or not requested_bank_id.strip():
        return settings.hindsight_bank_id

    candidate = requested_bank_id.strip()
    if not _BANK_ID_RE.match(candidate):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid Hindsight bank_id format. Use 2-80 alphanumeric, '-' or '_' characters.",
        )

    if settings.restrict_bank_override:
        allowed = {settings.hindsight_bank_id, *settings.allowed_bank_ids}
        if candidate not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"Arbitrary Hindsight bank selection ('{candidate}') is restricted in this environment."
                ),
            )

    return candidate
