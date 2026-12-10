"""FastAPI application factory."""

from __future__ import annotations

import logging
import re
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from .config import Settings
from .proxy import handle_chat
from .status import StatusStore

log = logging.getLogger("failboat.app")

_PARAMETER_RE = re.compile(r"(\d+(?:\.\d+)?)\s*b\b", re.IGNORECASE)


def _capability_tier(billions: float | None) -> str:
    if billions is None:
        return "unknown"
    if billions < 3:
        return "small"
    if billions < 15:
        return "medium"
    return "large"


def create_app(settings: Settings | None = None, client: httpx.AsyncClient | None = None) -> FastAPI:
    """Build an app. Passing a client is primarily useful for tests."""
    settings = settings or Settings.from_env()
    store = StatusStore()
    owns_client = client is None

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.client = client or httpx.AsyncClient()
        yield
        if owns_client:
            await app.state.client.aclose()

    app = FastAPI(title="Failboat", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.store = store

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.allowed_origins),
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Served-By", "X-Failboat-Reason"],
    )

    @app.get("/")
    async def root() -> RedirectResponse:
        return RedirectResponse("/app/")

    @app.post("/v1/chat/completions")
    async def chat(request: Request) -> object:
        body = await request.body()
        return await handle_chat(
            body,
            request.headers.get("authorization"),
            settings,
            request.app.state.client,
            store,
        )

    @app.get("/v1/models")
    async def models() -> JSONResponse:
        return JSONResponse(
            {
                "object": "list",
                "data": [
                    {"id": settings.primary_model, "object": "model", "owned_by": "primary"},
                    {"id": settings.local_model, "object": "model", "owned_by": "local"},
                ],
            }
        )

    @app.get("/status")
    async def status() -> JSONResponse:
        snapshot = store.snapshot()
        snapshot["configured"] = {
            "primary": settings.primary_base_url or None,
            "primary_model": settings.primary_model,
            "local": settings.local_base_url,
            "local_model": settings.local_model,
        }
        return JSONResponse(snapshot)

    @app.get("/health")
    async def health() -> JSONResponse:
        async def probe(base_url: str) -> bool:
            if not base_url:
                return False
            try:
                response = await app.state.client.get(f"{base_url}/models", timeout=2.0)
                return response.status_code < 500
            except httpx.HTTPError:
                return False

        primary_ok, local_ok = await probe(settings.primary_base_url), await probe(settings.local_base_url)
        return JSONResponse(
            {
                "primary": primary_ok,
                "local": local_ok,
                "ready": local_ok,
            },
            status_code=200 if local_ok else 503,
        )

    @app.get("/capabilities")
    async def capabilities() -> JSONResponse:
        match = _PARAMETER_RE.search(settings.local_model)
        billions = float(match.group(1)) if match else None
        return JSONResponse(
            {
                "local_model": settings.local_model,
                "parameter_size_b": billions,
                "tier": _capability_tier(billions),
                "supports_streaming": True,
                "supports_tool_calls": None,
            }
        )

    site_dir = Path(__file__).resolve().parent.parent / "site"
    if site_dir.is_dir():
        app.mount("/app", StaticFiles(directory=str(site_dir), html=True), name="site")

    return app


app = create_app()
