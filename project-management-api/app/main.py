from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.deps import AuthError
from app.api.routes import (
    activity,
    auth,
    comments,
    issues,
    notifications,
    projects,
    search,
    sprints,
    workflow,
)
from app.api.websockets import board
from app.core.config import settings
from app.core.redis import close_redis, get_redis
from app.services.exceptions import ServiceError


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Warm the Redis connection (best-effort)
    try:
        await get_redis().ping()
    except Exception:
        pass
    yield
    await close_redis()


app = FastAPI(
    title=settings.PROJECT_NAME,
    version="1.0.0",
    description="Jira-like project management platform backend.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---- structured error handlers ----------------------------------------------


@app.exception_handler(ServiceError)
async def service_error_handler(request: Request, exc: ServiceError):
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": exc.message, "detail": exc.detail},
    )


@app.exception_handler(AuthError)
async def auth_error_handler(request: Request, exc: AuthError):
    return JSONResponse(
        status_code=401,
        content={"error": exc.message, "detail": exc.detail},
        headers={"WWW-Authenticate": "Bearer"},
    )


@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(
        status_code=422,
        content={"error": "Validation failed", "detail": {"errors": exc.errors()}},
    )


@app.get("/health", tags=["health"])
async def health():
    redis_ok = True
    try:
        await get_redis().ping()
    except Exception:
        redis_ok = False
    return {"status": "ok", "redis": redis_ok}


# ---- routers ----------------------------------------------------------------

api = settings.API_PREFIX
app.include_router(auth.router, prefix=api)
app.include_router(projects.router, prefix=api)
app.include_router(workflow.router, prefix=api)
app.include_router(issues.router, prefix=api)
app.include_router(sprints.router, prefix=api)
app.include_router(comments.router, prefix=api)
app.include_router(activity.router, prefix=api)
app.include_router(notifications.router, prefix=api)
app.include_router(search.router, prefix=api)

# WebSocket (no /api prefix)
app.include_router(board.router)
