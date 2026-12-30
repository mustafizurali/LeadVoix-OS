import errno
import logging
import os
import socket
import ssl

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.app.db.database import get_db

from backend.app.api.auth import router as auth_router
from backend.app.api.organization import router as organization_router
from backend.app.api.contact import router as contact_router
from backend.app.api.lead import router as lead_router
from backend.app.api.company import router as company_router
from backend.app.api.pipeline import router as pipeline_router
from backend.app.api.deal import router as deal_router
from backend.app.api.task import router as task_router
from backend.app.api.dashboard import router as dashboard_router
from backend.app.api.subscription import router as subscription_router
from backend.app.api import agent
from backend.app.api import agent_knowledge
from backend.app.api import agent_call
from backend.app.api import agent_call_transcript
from backend.app.api import agent_call_summary
from backend.app.api import agent_call_analysis
from backend.app.api import agent_call_intelligence
from backend.app.api import follow_up_task
from backend.app.api import demo_request
from backend.app.api import voice



logger = logging.getLogger("leadvoix.health")


def _classify_db_health_error(exc: Exception) -> str:
    """Maps a database health exception to a safe fixed-enum category.

    Never returns exception text, hostnames, credentials, or URLs.
    Returns 'other' whenever the cause cannot be distinguished cleanly.
    """
    orig = getattr(exc, "orig", None)
    pgcode = getattr(orig, "pgcode", None)

    # 1. Deterministic SQLSTATE codes
    if pgcode in ("28P01", "28000"):
        return "auth_failed"
    if pgcode in ("3D000", "XX000"):
        return "tenant_or_database_error"

    # 2. Structured exception types / errno
    if isinstance(orig, socket.gaierror):
        return "dns_error"
    if isinstance(orig, (TimeoutError, socket.timeout)):
        return "timeout"
    if isinstance(orig, ssl.SSLError):
        return "ssl_error"
    if isinstance(
        orig,
        (
            ConnectionRefusedError,
            ConnectionResetError,
            ConnectionAbortedError,
            BrokenPipeError,
        ),
    ):
        return "network_error"
    if isinstance(orig, OSError) and getattr(orig, "errno", None) in (
        errno.ENETUNREACH,
        errno.EHOSTUNREACH,
        errno.ECONNREFUSED,
        errno.ECONNRESET,
        errno.ECONNABORTED,
    ):
        return "network_error"

    # 3. In-memory fixed-phrase match for libpq OperationalError (pgcode=None).
    # Only fixed literal categories are ever returned; exception text is never logged.
    msg = (str(orig) if orig is not None else "").lower()
    if not msg:
        return "other"

    if "password authentication failed" in msg or "no password supplied" in msg:
        return "auth_failed"
    if "tenant or user not found" in msg or 'database "' in msg and "does not exist" in msg:
        return "tenant_or_database_error"
    if "could not translate host name" in msg or "name or service not known" in msg:
        return "dns_error"
    if "timeout expired" in msg or "timed out" in msg:
        return "timeout"
    if "ssl" in msg and any(
        token in msg
        for token in ("certificate", "handshake", "ssl error", "closed unexpectedly", "required")
    ):
        return "ssl_error"
    if any(
        token in msg
        for token in (
            "connection refused",
            "network is unreachable",
            "no route to host",
            "server closed the connection unexpectedly",
        )
    ):
        return "network_error"

    return "other"


DEFAULT_CORS_ORIGINS = [
    "http://localhost:3000",
    "https://leadvoix.com",
    "https://www.leadvoix.com",
    "http://127.0.0.1:3000",
    "https://lead-voix-frontend.vercel.app",
    "https://lead-voix-frontend-9gwhbub1k-sk-mustafizur-alis-projects.vercel.app",
]

VERCEL_PREVIEW_ORIGIN_REGEX = (
    r"^https://lead-voix-frontend-[a-z0-9-]+-sk-mustafizur-alis-projects\.vercel\.app$"
)


def get_cors_allowed_origins() -> list[str]:
    """Return safe CORS origins combining defaults with CORS_ALLOWED_ORIGINS (never wildcard)."""
    origins = list(DEFAULT_CORS_ORIGINS)
    extra = os.getenv("CORS_ALLOWED_ORIGINS", "")
    for raw_origin in extra.split(","):
        cleaned = raw_origin.strip().rstrip("/")
        if not cleaned or cleaned == "*":
            continue
        if cleaned not in origins:
            origins.append(cleaned)
    return origins


def create_app() -> FastAPI:
    application = FastAPI(title="LeadVoix OS API")

    # CORS
    application.add_middleware(
        CORSMiddleware,
        allow_origins=get_cors_allowed_origins(),
        allow_origin_regex=VERCEL_PREVIEW_ORIGIN_REGEX,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)

        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = (
            "camera=(), microphone=(), geolocation=()"
        )

        return response

    # Core API routers
    application.include_router(auth_router)
    application.include_router(task_router)
    application.include_router(pipeline_router)
    application.include_router(organization_router)
    application.include_router(contact_router)
    application.include_router(lead_router)
    application.include_router(company_router)
    application.include_router(deal_router)
    application.include_router(dashboard_router)
    application.include_router(subscription_router)

    # AI Voice Agent routers
    application.include_router(agent.router)
    application.include_router(agent_knowledge.router)
    application.include_router(agent_call.router)
    application.include_router(agent_call_transcript.router)
    application.include_router(agent_call_summary.router)
    application.include_router(agent_call_analysis.router)
    application.include_router(agent_call_intelligence.router)
    application.include_router(follow_up_task.router)
    application.include_router(voice.router)

    # Demo Request
    application.include_router(demo_request.router)

    # JARVIS decoupled to backend/app/jarvis_main.py

    @application.get("/")
    def root():
        return {"message": "LeadVoix OS API is running"}

    @application.get("/health")
    def health(db: Session = Depends(get_db)):
        try:
            db.execute(text("SELECT 1"))
            return {"status": "healthy", "database": "connected"}
        except Exception as exc:
            orig = getattr(exc, "orig", None)
            category = _classify_db_health_error(exc)
            logger.error(
                "Health check database error [category=%s, exc_type=%s, orig_type=%s, pgcode=%s]",
                category,
                type(exc).__name__,
                type(orig).__name__,
                getattr(orig, "pgcode", None),
            )
            return JSONResponse(
                status_code=503,
                content={"status": "unhealthy", "database": "unavailable"},
            )

    return application


app = create_app()