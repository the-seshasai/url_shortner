from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import RedirectResponse

from shortener.core import cache, db, resolver


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.open_pool()
    cache.open_cache()
    yield
    cache.close_cache()
    db.close_pool()


# no /docs or /openapi.json on the public-facing service
app = FastAPI(title="shortener: redirect service", lifespan=lifespan,
              docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/healthz")          # must come before /{code}, or "healthz" would be treated as a code
def healthz() -> dict:
    return {"status": "ok"}


@app.get("/{code}")
def redirect(code: str):
    try:
        url = resolver.resolve(code)
    except resolver.NotFound:
        raise HTTPException(status_code=404, detail="not found")
    except resolver.Expired:
        raise HTTPException(status_code=410, detail="link expired")
    return RedirectResponse(url, status_code=302)