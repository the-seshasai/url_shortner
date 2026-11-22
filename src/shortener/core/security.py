import secrets

from fastapi import Header, HTTPException

from shortener.core.config import get_settings


def require_api_key(x_api_key: str = Header(default="")) -> None:
    expected = get_settings().api_key
    if not secrets.compare_digest(x_api_key.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="invalid or missing API key")