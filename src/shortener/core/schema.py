import re
from datetime import datetime, timezone
from urllib.parse import urlparse

from pydantic import BaseModel, field_validator

ALIAS_RE = re.compile(r"^[a-z0-9_-]{3,50}$")
RESERVED = {"shorten", "analytics", "healthz", "docs", "openapi.json", "api", "admin"}


class ShortenRequest(BaseModel):
    url: str
    alias: str | None = None
    expires_at: datetime | None = None

    @field_validator("url")
    @classmethod
    def check_url(cls, v: str) -> str:
        if len(v) > 2048:
            raise ValueError("url too long (max 2048 characters)")
        parsed = urlparse(v)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("url must start with http:// or https://")
        return v

    @field_validator("alias")
    @classmethod
    def check_alias(cls, v: str | None) -> str | None:
        if v is None:
            return v
        if not ALIAS_RE.fullmatch(v):
            raise ValueError("alias must be 3-50 chars: lowercase letters, digits, - or _")
        if v in RESERVED:
            raise ValueError("alias is reserved")
        return v

    @field_validator("expires_at")
    @classmethod
    def check_expiry(cls, v: datetime | None) -> datetime | None:
        if v is None:
            return v
        if v.tzinfo is None:
            raise ValueError("expires_at must include a timezone, e.g. 2027-01-01T00:00:00Z")
        if v <= datetime.now(timezone.utc):
            raise ValueError("expires_at must be in the future")
        return v


class ShortenResponse(BaseModel):
    code: str
    short_url: str