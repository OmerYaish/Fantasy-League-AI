"""FastAPI entry point. Run with: uvicorn app.main:app --reload"""
import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pymongo.errors import ConnectionFailure, PyMongoError

from app.api.auth import router as auth_router
from app.api.fantasy_data import router as fantasy_data_router
from app.api.health import router as health_router
from app.api.leagues import router as leagues_router
from app.api.points import router as points_router
from app.api.recommendations import router as recommendations_router, warm as warm_recommendations
from app.api.teams import router as teams_router
from app.auth.log_redaction import install_access_log_redaction
from app.core.config import settings
from app.core.database import DatabaseNotConfiguredError, create_client
from app.services.fantasy_queries import DataNotSyncedError


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # The client connects lazily, so the API (and /api/health) starts even if MongoDB is down.
    mongo = create_client(settings)
    app.state.db = None if mongo is None else mongo[settings.mongodb_database]
    # Recommended players: the upcoming matchday's predictions are built in the background (read-only).
    warm_up = asyncio.create_task(warm_recommendations(app)) if settings.recommendations_warm_up else None
    try:
        yield
    finally:
        if warm_up is not None:
            warm_up.cancel()
        if mongo is not None:
            await mongo.close()


install_access_log_redaction()  # no OAuth code or state from the sign-in callback in access logs
app = FastAPI(title=settings.app_name, lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)


def _error(status_code: int, detail: str) -> JSONResponse:
    return JSONResponse(status_code=status_code, content={"detail": detail})


@app.exception_handler(DatabaseNotConfiguredError)
def database_not_configured(request: Request, exc: DatabaseNotConfiguredError) -> JSONResponse:
    return _error(503, f"Database not configured: {exc}")


@app.exception_handler(DataNotSyncedError)
def data_not_synced(request: Request, exc: DataNotSyncedError) -> JSONResponse:
    return _error(503, str(exc))


@app.exception_handler(PyMongoError)
def database_error(request: Request, exc: PyMongoError) -> JSONResponse:
    if isinstance(exc, ConnectionFailure):
        return _error(503, "Database unavailable")
    return _error(500, "Database error")


app.include_router(health_router, prefix="/api")
app.include_router(fantasy_data_router, prefix="/api")
app.include_router(auth_router, prefix="/api")
app.include_router(leagues_router, prefix="/api")
app.include_router(teams_router, prefix="/api")
app.include_router(points_router, prefix="/api")
app.include_router(recommendations_router, prefix="/api")
