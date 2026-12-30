import logging
import os
import time

from fastapi import APIRouter, Depends, HTTPException, Request
import resend
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.app.db.database import get_db
from backend.app.models.user import User
from backend.app.schemas.user import (
    UserCreate,
    UserLogin,
    UserResponse,
    UserProfileUpdate,
    ChangePasswordRequest,
    Token,
    ForgotPasswordRequest,
    ResetPasswordRequest,
)
from backend.app.services.user import (
    create_user,
    authenticate_user,
    canonicalize_email,
    get_users_by_canonical_email,
)
from backend.app.utils.dependencies import get_current_user
from backend.app.utils.security import (
    create_access_token,
    create_password_reset_token,
    hash_password,
    is_valid_password_fingerprint,
    verify_password,
    verify_password_reset_token,
)


router = APIRouter(
    prefix="/auth",
    tags=["Authentication"],
)

logger = logging.getLogger("leadvoix.auth")


# Basic login rate limiting
_login_attempts = {}

MAX_LOGIN_ATTEMPTS = 5
LOGIN_WINDOW_SECONDS = 300


@router.post(
    "/register",
    response_model=UserResponse,
)
def register(
    user: UserCreate,
    db: Session = Depends(get_db),
):
    return create_user(db, user)


@router.post(
    "/login",
    response_model=Token,
)
def login(
    request: Request,
    user: UserLogin,
    db: Session = Depends(get_db),
):
    client_ip = request.client.host if request.client else "unknown"
    canonical_email = canonicalize_email(user.email)
    rate_limit_key = f"{client_ip}:{canonical_email}"

    current_time = time.time()

    attempts = _login_attempts.get(rate_limit_key, [])

    attempts = [
        attempt
        for attempt in attempts
        if current_time - attempt < LOGIN_WINDOW_SECONDS
    ]

    if len(attempts) >= MAX_LOGIN_ATTEMPTS:
        raise HTTPException(
            status_code=429,
            detail="Too many login attempts. Please try again later.",
        )

    try:
        db_user = authenticate_user(
            db,
            canonical_email,
            user.password,
        )
    except HTTPException:
        raise
    except SQLAlchemyError as exc:
        logger.error("Authentication database connectivity error for %s: %s", canonical_email, exc)
        raise HTTPException(
            status_code=503,
            detail="Authentication service temporarily unavailable. Please try again shortly.",
        )

    if not db_user:
        attempts.append(current_time)
        _login_attempts[rate_limit_key] = attempts

        raise HTTPException(
            status_code=401,
            detail="Invalid email or password",
        )

    _login_attempts.pop(rate_limit_key, None)

    token = create_access_token(
        {
            "sub": str(db_user.id),
            "role": db_user.role,
        }
    )

    return {
        "access_token": token,
        "token_type": "bearer",
    }


_reset_request_attempts: dict[str, list[float]] = {}
_reset_confirm_attempts: dict[str, list[float]] = {}
RESET_WINDOW_SECONDS = 900
MAX_RESET_REQUESTS = 5
MAX_RESET_CONFIRMS = 10


def _check_rate_limit(
    bucket: dict[str, list[float]],
    key: str,
    max_attempts: int,
    window_seconds: int,
) -> None:
    now = time.time()
    recent = [ts for ts in bucket.get(key, []) if now - ts < window_seconds]
    if len(recent) >= max_attempts:
        bucket[key] = recent
        raise HTTPException(
            status_code=429,
            detail="Too many password reset requests. Please try again later.",
        )
    recent.append(now)
    bucket[key] = recent


def send_password_reset_email(to_email: str, reset_url: str) -> None:
    resend_api_key = os.getenv("RESEND_API_KEY", "").strip()
    if resend_api_key.lower().startswith("bearer "):
        resend_api_key = resend_api_key[7:].strip()

    if not resend_api_key:
        logger.warning("Password reset email skipped: RESEND_API_KEY is not configured.")
        return

    resend.api_key = resend_api_key
    from_email = os.getenv("RESEND_FROM_EMAIL", "hello@leadvoix.com").strip()

    resend.Emails.send(
        {
            "from": from_email,
            "to": [to_email],
            "subject": "Reset your LeadVoix password",
            "html": (
                "<h2>LeadVoix Password Reset</h2>"
                "<p>We received a request to reset your LeadVoix OS password. "
                "This link expires in 30 minutes and can only be used once.</p>"
                f'<p><a href="{reset_url}">Reset Password</a></p>'
                "<p>If you did not request this, you can safely ignore this email.</p>"
            ),
        }
    )


@router.post("/forgot-password")
def forgot_password(
    request: Request,
    payload: ForgotPasswordRequest,
    db: Session = Depends(get_db),
):
    client_ip = request.client.host if request.client else "unknown"
    canonical_email = canonicalize_email(payload.email)
    _check_rate_limit(
        _reset_request_attempts,
        f"{client_ip}:{canonical_email}",
        MAX_RESET_REQUESTS,
        RESET_WINDOW_SECONDS,
    )

    generic_response = {
        "message": "If an account exists for that email, a password reset link has been sent."
    }

    try:
        users = get_users_by_canonical_email(db, canonical_email)
    except SQLAlchemyError as exc:
        logger.error("Forgot-password DB lookup error: %s", type(exc).__name__)
        return generic_response

    if len(users) != 1:
        return generic_response

    db_user = users[0]
    token = create_password_reset_token(db_user.id, db_user.hashed_password)
    frontend_base = os.getenv("FRONTEND_BASE_URL", "https://leadvoix.com").rstrip("/")
    reset_url = f"{frontend_base}/reset-password?token={token}"

    try:
        send_password_reset_email(db_user.email, reset_url)
    except Exception as exc:
        logger.error("Failed to dispatch password reset email: %s", type(exc).__name__)

    return generic_response


@router.post("/reset-password")
def reset_password(
    request: Request,
    payload: ResetPasswordRequest,
    db: Session = Depends(get_db),
):
    client_ip = request.client.host if request.client else "unknown"
    _check_rate_limit(
        _reset_confirm_attempts,
        client_ip,
        MAX_RESET_CONFIRMS,
        RESET_WINDOW_SECONDS,
    )

    verified = verify_password_reset_token(payload.token)
    if not verified:
        raise HTTPException(
            status_code=400,
            detail="Invalid or expired password reset token",
        )

    user_id, token_fp = verified
    try:
        db_user = db.query(User).filter(User.id == user_id).first()
    except SQLAlchemyError as exc:
        logger.error("Reset-password DB lookup error: %s", type(exc).__name__)
        raise HTTPException(
            status_code=503,
            detail="Authentication service temporarily unavailable. Please try again shortly.",
        )

    if not db_user or not is_valid_password_fingerprint(db_user.hashed_password, token_fp):
        raise HTTPException(
            status_code=400,
            detail="Invalid or expired password reset token",
        )

    try:
        db_user.hashed_password = hash_password(payload.new_password)
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        logger.error("Reset-password DB commit error: %s", type(exc).__name__)
        raise HTTPException(
            status_code=503,
            detail="Authentication service temporarily unavailable. Please try again shortly.",
        )

    return {"message": "Password has been reset successfully. You can now sign in."}


@router.get("/me", response_model=UserResponse)
def get_me(current_user: User = Depends(get_current_user)):
    return current_user


@router.put("/me", response_model=UserResponse)
def update_me(
    payload: UserProfileUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    cleaned_name = payload.name.strip()
    if not cleaned_name:
        raise HTTPException(status_code=400, detail="Name cannot be blank")
    current_user.name = cleaned_name
    db.commit()
    db.refresh(current_user)
    return current_user


@router.post("/change-password")
def change_password(
    payload: ChangePasswordRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if not verify_password(payload.current_password, current_user.hashed_password):
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    current_user.hashed_password = hash_password(payload.new_password)
    db.commit()
    return {"message": "Password updated successfully"}
