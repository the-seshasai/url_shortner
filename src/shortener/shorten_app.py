from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Depends, APIRouter
from shortener.core.security import require_api_key
from shortener.core import db
from shortener.core.routes_shorten import router
from shortener.core import repo, service

@asynccontextmanager
async def lifespan(app: FastAPI):
    db.open_pool()      # runs once at startup
    yield               # the app serves requests here
    db.close_pool()     # runs once at shutdown


app = FastAPI(title="shortener: shorten service", lifespan=lifespan)
app.include_router(router)


@app.get("/healthz")
def healthz() -> dict:
    return {"status": "ok"}

@router.get("/analytics/{code}", dependencies=[Depends(require_api_key)])
def analytics(code: str) -> dict:
    row = repo.get_stats(code)
    if row is None:
        raise HTTPException(status_code=404, detail="code not found")
    return row