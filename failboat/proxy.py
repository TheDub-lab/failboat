"""The failover engine.

One OpenAI-compatible endpoint. Requests go to the cloud router first; on a
timeout, connection failure, or a configured error status, the *same* request is
retried against the visitor's local Ollama server with no credential attached.

The credential is read from the incoming request and forwarded only to the
primary. It is never logged, persisted, or sent to a peer site.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import AsyncIterator

import httpx
from fastapi import Response
from fastapi.responses import StreamingResponse

from .config import Settings
from .status import StatusStore

log = logging.getLogger("failboat.proxy")


def _response_headers(backend: str, reason: str) -> dict[str, str]:
    return {
        "Cache-Control": "no-cache",
        "X-Accel-Buffering": "no",
        "X-Served-By": backend,
        "X-Failboat-Reason": reason,
    }


def _error_response(message: str, status: int, backend: str, reason: str) -> Response:
    body = json.dumps({"error": {"message": message, "type": "failboat_error"}})
    return Response(
        body,
        status_code=status,
        media_type="application/json",
        headers=_response_headers(backend, reason),
    )


def _is_timeout(exc: BaseException) -> bool:
    return isinstance(exc, (asyncio.TimeoutError, httpx.TimeoutException))


async def handle_chat(
    body: bytes,
    auth: str | None,
    settings: Settings,
    client: httpx.AsyncClient,
    store: StatusStore,
) -> Response:
    """Handle a chat completion request, failing over to the local model."""
    try:
        payload = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return _error_response("Request body must be valid JSON.", 400, "none", "invalid_json")

    credential = auth.strip() if auth and auth.strip().lower().startswith("bearer ") else None

    timeout = httpx.Timeout(
        connect=settings.connect_timeout,
        read=settings.first_token_timeout,
        write=30.0,
        pool=5.0,
    )
    # A cold local model can take tens of seconds to load into memory. Give it
    # a generous budget without slowing down failover from the cloud.
    local_timeout = httpx.Timeout(
        connect=settings.connect_timeout,
        read=settings.local_first_token_timeout,
        write=30.0,
        pool=5.0,
    )

    primary_url = f"{settings.primary_base_url}/chat/completions"
    local_url = f"{settings.local_base_url}/chat/completions"
    reason = "no_primary_configured"

    use_primary = bool(settings.primary_base_url) and (
        bool(credential) or not settings.skip_primary_without_key
    )

    if use_primary:
        headers = {"Content-Type": "application/json"}
        if credential:
            headers["Authorization"] = credential
        try:
            request = client.build_request(
                "POST", primary_url, json=payload, headers=headers, timeout=timeout
            )
            response = await client.send(request, stream=True)
            if response.status_code >= 400:
                detail = (await response.aread())[:300].decode("utf-8", "replace")
                status_code = response.status_code
                await response.aclose()
                reason = f"primary_{status_code}"
                if status_code not in settings.fallback_statuses:
                    log.warning("Primary rejected request with %s (no failover configured)", status_code)
                    store.record("none", reason, error=detail)
                    return _error_response(detail or "Primary router rejected the request.", status_code, "none", reason)
                log.warning("Primary returned %s — failing over locally", status_code)
            else:
                chunks = response.aiter_raw()
                first = None
                async for chunk in chunks:
                    if chunk:
                        first = chunk
                        break
                if first is None:
                    reason = "primary_empty_response"
                    await response.aclose()
                    log.warning("Primary returned an empty stream — failing over locally")
                else:
                    store.record("cloud", "ok")

                    async def cloud_stream() -> AsyncIterator[bytes]:
                        try:
                            yield first
                            async for chunk in chunks:
                                if chunk:
                                    yield chunk
                        except (httpx.HTTPError, asyncio.TimeoutError):
                            # Too late to fail over: the user already saw tokens.
                            log.warning("Primary stream interrupted after first token")
                        finally:
                            await response.aclose()

                    return StreamingResponse(
                        cloud_stream(),
                        media_type="text/event-stream",
                        headers=_response_headers("cloud", "ok"),
                    )
        except (httpx.HTTPError, asyncio.TimeoutError) as exc:
            reason = "primary_timeout" if _is_timeout(exc) else "primary_error"
            log.warning("Primary unavailable (%s) — failing over locally", type(exc).__name__)
    elif settings.skip_primary_without_key and not credential:
        reason = "no_primary_key"

    # ---- local fallback -------------------------------------------------
    local_payload = dict(payload)
    local_payload["model"] = settings.local_model

    store.record("local", reason, error=reason if reason.startswith("primary_") else None)

    try:
        request = client.build_request(
            "POST",
            local_url,
            json=local_payload,
            headers={"Content-Type": "application/json"},
            timeout=local_timeout,
        )
        response = await client.send(request, stream=True)
    except (httpx.HTTPError, asyncio.TimeoutError) as exc:
        log.error("Local model unavailable (%s)", type(exc).__name__)
        return _error_response(
            "Local model is unavailable. Start Ollama and pull a model, then retry.",
            502,
            "none",
            reason,
        )

    if response.status_code >= 400:
        detail = (await response.aread())[:300].decode("utf-8", "replace")
        await response.aclose()
        log.error("Local model returned %s: %s", response.status_code, detail)
        return _error_response(
            "Local model is unavailable or rejected the request; no response was produced.",
            502,
            "none",
            reason,
        )

    async def local_stream() -> AsyncIterator[bytes]:
        try:
            async for chunk in response.aiter_raw():
                if chunk:
                    yield chunk
        except (httpx.HTTPError, asyncio.TimeoutError):
            log.warning("Local stream interrupted")
        finally:
            await response.aclose()

    return StreamingResponse(
        local_stream(),
        media_type="text/event-stream",
        headers=_response_headers("local", reason),
    )
