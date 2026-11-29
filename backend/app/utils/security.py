from datetime import datetime, timedelta
import hashlib
import hmac
from typing import Optional, Tuple

from jose import JWTError, jwt
from passlib.context import CryptContext

from backend.app.core.config import settings

pwd_context = CryptContext(
    schemes=["bcrypt"],
    deprecated="auto"
)


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)


def create_access_token(data: dict):
    to_encode = data.copy()

    expire = datetime.utcnow() + timedelta(
        minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES
    )

    to_encode.setdefault("purpose", "access")
    to_encode.update({"exp": expire})

    encoded_jwt = jwt.encode(
        to_encode,
        settings.SECRET_KEY,
        algorithm=settings.ALGORITHM
    )

    return encoded_jwt


def _password_reset_signing_key() -> str:
    """Derives a domain-separated signing key for password reset JWTs."""
    return hmac.new(
        (settings.SECRET_KEY or "").encode("utf-8"),
        b"leadvoix:password_reset",
        hashlib.sha256,
    ).hexdigest()


def password_fingerprint(hashed_password: str) -> str:
    """Short non-reversible fingerprint of the current password hash for single-use reset tokens."""
    return hashlib.sha256((hashed_password or "").encode("utf-8")).hexdigest()[:16]


def create_password_reset_token(
    user_id: int,
    hashed_password: str,
    expires_minutes: int = 30,
) -> str:
    expire = datetime.utcnow() + timedelta(minutes=expires_minutes)
    payload = {
        "sub": str(user_id),
        "purpose": "password_reset",
        "pwd_fp": password_fingerprint(hashed_password),
        "exp": expire,
    }
    return jwt.encode(
        payload,
        _password_reset_signing_key(),
        algorithm=settings.ALGORITHM,
    )


def verify_password_reset_token(token: str) -> Optional[Tuple[int, str]]:
    try:
        payload = jwt.decode(
            token,
            _password_reset_signing_key(),
            algorithms=[settings.ALGORITHM],
        )
    except JWTError:
        return None

    if payload.get("purpose") != "password_reset":
        return None

    subject = payload.get("sub")
    pwd_fp = payload.get("pwd_fp")
    if (
        not isinstance(subject, str)
        or not subject.isdecimal()
        or not isinstance(pwd_fp, str)
        or len(pwd_fp) != 16
    ):
        return None

    user_id = int(subject)
    if str(user_id) != subject or user_id <= 0:
        return None

    return user_id, pwd_fp


def is_valid_password_fingerprint(hashed_password: str, token_fp: str) -> bool:
    return hmac.compare_digest(password_fingerprint(hashed_password), token_fp)