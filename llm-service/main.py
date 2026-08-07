"""FastAPI application for k8s LogJedi LLM analysis service."""

import secrets
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

import config
from routers import analyze, health

# Paths reachable without authentication (liveness/readiness probes only)
AUTH_EXEMPT_PATHS = {"/health", "/ready"}


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    # shutdown cleanup if needed


def create_app() -> FastAPI:
    """Build the app. Interactive docs are disabled when auth is enforced (S14)."""
    auth_enabled = bool(config.LLM_SERVICE_AUTH_HEADER)
    app = FastAPI(
        title="k8s LogJedi LLM Service",
        description="Analyzes failed Kubernetes workloads and returns explanations and optional patches.",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None if auth_enabled else "/docs",
        redoc_url=None if auth_enabled else "/redoc",
    )
    if config.CORS_ALLOW_ORIGINS:
        allow_all = config.CORS_ALLOW_ORIGINS == ["*"]
        app.add_middleware(
            CORSMiddleware,
            allow_origins=["*"] if allow_all else config.CORS_ALLOW_ORIGINS,
            allow_credentials=not allow_all,
            allow_methods=["GET", "POST", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type", "Accept"],
        )
    app.include_router(analyze.router, prefix="")
    app.include_router(health.router, prefix="")

    @app.middleware("http")
    async def security_middleware(request: Request, call_next):
        # S12: reject oversized bodies based on declared Content-Length
        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                if int(content_length) > config.MAX_REQUEST_BODY_BYTES:
                    return JSONResponse(status_code=413, content={"detail": "request body too large"})
            except ValueError:
                return JSONResponse(status_code=400, content={"detail": "invalid Content-Length"})

        # S2: exact-match Authorization header on everything except health probes
        expected = config.LLM_SERVICE_AUTH_HEADER
        if expected and request.url.path not in AUTH_EXEMPT_PATHS:
            provided = request.headers.get("authorization", "")
            if not secrets.compare_digest(provided.encode("utf-8"), expected.encode("utf-8")):
                return JSONResponse(status_code=401, content={"detail": "unauthorized"})

        return await call_next(request)

    return app


app = create_app()


if __name__ == "__main__":
    uvicorn.run("main:app", host=config.HOST, port=config.PORT, reload=True)
