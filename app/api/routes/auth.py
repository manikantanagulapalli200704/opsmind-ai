"""Authentication endpoints for role-based session tokens."""

from fastapi import APIRouter, Depends, HTTPException, status

from app.core.config import Settings, get_settings
from app.core.security import (
    AuthenticatedUser,
    create_access_token,
    get_current_user,
    verify_passcode,
)
from app.models.incident import (
    AuthTokenResponse,
    LoginRequest,
    UserIdentityResponse,
)

router = APIRouter(prefix="/auth", tags=["Auth"])


@router.post("/login", response_model=AuthTokenResponse)
def login(
    payload: LoginRequest,
    settings: Settings = Depends(get_settings),
) -> AuthTokenResponse:
    """Authenticate a viewer, SRE, or admin user and issue a signed Bearer token."""
    if not verify_passcode(settings, payload.role, payload.passcode):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid role passcode or authentication disabled for this role.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token, _ = create_access_token(
        settings=settings,
        username=payload.username.strip(),
        role=payload.role,
    )
    return AuthTokenResponse(
        access_token=token,
        token_type="bearer",
        expires_in_seconds=max(60, settings.auth_token_ttl_seconds),
        username=payload.username.strip(),
        role=payload.role,
    )


@router.get("/me", response_model=UserIdentityResponse)
def whoami(
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> UserIdentityResponse:
    """Verify current Bearer token and return authenticated identity and role."""
    return UserIdentityResponse(
        authenticated=True,
        username=current_user.username,
        role=current_user.role,  # type: ignore[arg-type]
    )
