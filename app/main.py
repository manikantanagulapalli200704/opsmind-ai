"""FastAPI entrypoint for OpsMind AI."""

from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.dependencies import get_sqlite_store
from app.api.routes.analytics import router as analytics_router
from app.api.routes.auth import router as auth_router
from app.api.routes.health import router as health_router
from app.api.routes.incidents import router as incidents_router
from app.api.routes.memory import router as memory_router
from app.api.routes.runbooks import router as runbooks_router
from app.core.config import get_settings
from app.core.rate_limit import SlidingWindowRateLimiter

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    """Ensure SQLite store is initialized once before handling concurrent requests."""
    store = get_sqlite_store()
    try:
        yield
    finally:
        try:
            store.close()
        except Exception:
            pass


def create_app() -> FastAPI:
    """Construct and configure the OpsMind AI FastAPI application."""
    settings = get_settings()

    application = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="OpsMind AI — The AI Incident Response Engineer That Never Forgets.",
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        lifespan=_lifespan,
    )

    rate_limiter = SlidingWindowRateLimiter(window_seconds=60.0)
    application.state.rate_limiter = rate_limiter

    application.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_allowed_origins),
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @application.middleware("http")
    async def security_and_rate_limit_middleware(request: Request, call_next):
        path = request.url.path
        if path.startswith("/api") and path != "/api/health":
            client_host = request.client.host if request.client else "unknown"
            is_analyze = path.endswith("/analyze") and request.method == "POST"
            bucket = "analyze" if is_analyze else "api"
            limit = settings.rate_limit_analyze_rpm if is_analyze else settings.rate_limit_rpm
            allowed, retry_after = rate_limiter.check_and_record(client_host, bucket, limit)
            if not allowed:
                return JSONResponse(
                    status_code=429,
                    content={
                        "detail": (
                            f"Rate limit exceeded for '{bucket}' requests. "
                            f"Retry after {retry_after}s."
                        )
                    },
                    headers={
                        "Retry-After": str(retry_after),
                        "X-Content-Type-Options": "nosniff",
                        "X-Frame-Options": "DENY",
                    },
                )

        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault(
            "Permissions-Policy",
            "geolocation=(), microphone=(), camera=()",
        )
        return response

    application.include_router(auth_router, prefix="/api")
    application.include_router(health_router, prefix="/api")
    application.include_router(incidents_router, prefix="/api")
    application.include_router(memory_router, prefix="/api")
    application.include_router(analytics_router, prefix="/api")
    application.include_router(runbooks_router, prefix="/api")

    if FRONTEND_DIR.exists():
        application.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")

    @application.get("/", include_in_schema=False)
    def serve_dashboard() -> FileResponse:
        return FileResponse(FRONTEND_DIR / "index.html")

    return application


app = create_app()
