from functools import lru_cache
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException

from shortener.core import service, repo
from shortener.core.codegen import make_cipher
from shortener.core.config import get_settings
from shortener.core.schema import ShortenRequest, ShortenResponse
from shortener.core.security import require_api_key

router = APIRouter()


@lru_cache
def get_cipher():
    return make_cipher(get_settings().code_key)


@router.post(
    "/shorten",
    status_code=201,
    response_model=ShortenResponse,
    dependencies=[Depends(require_api_key)],
)
def shorten(body: ShortenRequest) -> ShortenResponse:
    settings = get_settings()

    own_host = urlparse(settings.base_url).hostname
    if urlparse(body.url).hostname == own_host:
        raise HTTPException(status_code=422, detail="cannot shorten a link to this service")

    try:
        code = service.create_short_url(body.url, get_cipher(), body.alias, body.expires_at)
    except service.AliasTaken:
        raise HTTPException(status_code=409, detail="alias already taken")
    except service.CodeGenerationFailed:
        raise HTTPException(status_code=503, detail="could not generate a code, try again")

    return ShortenResponse(code=code, short_url=f"{settings.base_url.rstrip('/')}/{code}")

@router.get("/analytics/{code}", dependencies=[Depends(require_api_key)])
def analytics(code: str) -> dict:
    row = repo.get_stats(code)
    if row is None:
        raise HTTPException(status_code=404, detail="code not found")
    return row