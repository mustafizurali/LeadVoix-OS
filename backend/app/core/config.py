from typing import FrozenSet, Optional

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def parse_internal_test_org_ids(raw: str) -> FrozenSet[int]:
    """Parses a comma-separated list of positive integer organization IDs.

    Returns an empty frozenset for blank input. Raises ValueError on any
    malformed, empty-segment, non-integer, or non-positive entry so invalid
    configuration fails loudly.
    """
    value = (raw or "").strip()
    if not value:
        return frozenset()

    ids = set()
    for part in value.split(","):
        token = part.strip()
        if not token or not token.isdigit():
            raise ValueError(
                f"Invalid INTERNAL_TEST_ORG_IDS entry: {token!r}. "
                "Expected comma-separated positive integer organization IDs."
            )
        org_id = int(token)
        if org_id <= 0:
            raise ValueError(
                f"Invalid INTERNAL_TEST_ORG_IDS entry: {org_id}. "
                "Organization IDs must be positive integers."
            )
        ids.add(org_id)
    return frozenset(ids)


class Settings(BaseSettings):
    DATABASE_URL: str
    SECRET_KEY: str
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    OPENAI_API_KEY: Optional[str] = None

    TWILIO_ACCOUNT_SID: Optional[str] = None
    TWILIO_AUTH_TOKEN: Optional[str] = None
    TWILIO_PHONE_NUMBER: Optional[str] = None

    BACKEND_BASE_URL: str = "https://leadvoix-backend.onrender.com"
    TRUST_PROXY_HEADERS: bool = True
    ALLOWED_HOSTS: str = ""
    INTERNAL_TEST_ORG_IDS: str = ""

    @field_validator("INTERNAL_TEST_ORG_IDS")
    @classmethod
    def _validate_internal_test_org_ids(cls, value: str) -> str:
        parse_internal_test_org_ids(value)
        return value

    def get_internal_test_org_ids(self) -> FrozenSet[int]:
        return parse_internal_test_org_ids(self.INTERNAL_TEST_ORG_IDS)

    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
    )


settings = Settings()
