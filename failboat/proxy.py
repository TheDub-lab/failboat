"""The failover engine.

One OpenAI-compatible endpoint. Requests go to the cloud router first; on a
timeout, connection failure, or a configured error status, the *same* request is
retried against the visitor's local Ollama server with no credential attached.

The credential is read from the incoming request and forwarded only to the
primary. It is never logged, persisted, or sent to a peer site.

Timeouts, precisely:

* ``first_token_timeout`` covers connect + headers + the first body chunk of a
  streaming cloud request. Missing it triggers failover.
* ``stream_idle_timeout`` is the longest silence tolerated *after* the first
  chunk. Missing it ends the stream with an explicit error event (it is too
  late to fail over).
* ``request_timeout`` bounds a whole non-streaming (``stream: false``) cloud
  response.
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

_JSON = {"Content-Type": "application/json"}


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


def _sse_error(message: str) -> bytes:
    event = {"error": {"message": message, "type": "failboat_error"}}
    return f"data: {json.dumps(event)}\n\n".encode()


def _is_timeout(exc: BaseException) -> bool:
    return isinstance(exc, (asyncio.TimeoutError, httpx.TimeoutException))


def _timeout(settings: Settings, read: float) -> httpx.Timeout:
    return httpx.Timeout(connect=settings.connect_timeout, read=read, write=30.0, pool=5.0)


async def _open_stream(
    client: httpx.AsyncClient,
    url: str,
    payload: dict,
    headers: dict[str, str],
    timeout: httpx.Timeout,
    first_token_timeout: float | None,
):
    """Send a streaming request and wait for the first non-empty body chunk.

    Returns ``(response, chunks, first)``. ``first`` is ``None`` when the body
    ended without any data; ``chunks`` is ``None`` for an error status (nothing
    was read). Only the wait for the *first* chunk is bounded by
    ``first_token_timeout``; the caller keeps iterating ``chunks`` afterwards
    under the (longer) per-read idle timeout carried by ``timeout``.
    """
    opened: dict[str, httpx.Response] = {}

    async def go():
        request = client.build_request("POST", url, json=payload, headers=headers, timeout=timeout)
        response = await client.send(request, stream=True)
        opened["response"] = response
        if response.status_code >= 400:
            return response, None, None
        chunks = response.aiter_raw()
        async for chunk in chunks:
            if chunk:
                return response, chunks, chunk
        return response, chunks, None

    try:
        return await asyncio.wait_for(go(), timeout=first_token_timeout)
    except (httpx.HTTPError, asyncio.TimeoutError):
        response = opened.get("response")
        if response is not None:
            await response.aclose()
        raise


async def _relay(
    chunks: AsyncIterator[bytes] | None,
    response: httpx.Response,
    first: bytes | None,
    store: StatusStore,
    backend: str,
) -> AsyncIterator[bytes]:
    """Forward an upstream stream; surface a mid-stream failure explicitly."""
    try:
        if first is not None:
            yield first
        if chunks is not None:
            async for chunk in chunks:
                if chunk:
                    yield chunk
    except (httpx.HTTPError, asyncio.TimeoutError) as exc:
        log.warning("%s stream interrupted after it started (%s)", backend, type(exc).__name__)
        store.mark_interrupted(backend)
        yield _sse_error(
            f"The {backend} model's stream was interrupted before it finished. "
            "The answer above is incomplete."
        )
    finally:
        await response.aclose()


def _classify_primary_status(
    status_code: int, detail: str, settings: Settings, store: StatusStore
) -> tuple[Response | None, str]:
    """Return ``(response, reason)``; a ``None`` response means fail over."""
    reason = f"primary_{status_code}"
    if status_code in settings.fallback_statuses:
        log.warning("Primary returned %s — failing over locally", status_code)
        return None, reason
    log.warning("Primary rejected request with %s (no failover configured)", status_code)
    # The upstream body goes back to the caller (it is their own request) but
    # is never kept: providers sometimes echo part of a key in error text.
    store.record("none", reason, error=f"HTTP {status_code}")
    return (
        _error_response(detail or "Primary router rejected the request.", status_code, "none", reason),
        reason,
    )


async def _try_primary_stream(client, url, payload, headers, settings, store):
    try:
        response, chunks, first = await _open_stream(
            client,
            url,
            payload,
            headers,
            _timeout(settings, settings.stream_idle_timeout),
            settings.first_token_timeout,
        )
    except (httpx.HTTPError, asyncio.TimeoutError) as exc:
        log.warning("Primary unavailable (%s) — failing over locally", type(exc).__name__)
        return None, "primary_timeout" if _is_timeout(exc) else "primary_error"

    if response.status_code >= 400:
        detail = (await response.aread())[:300].decode("utf-8", "replace")
        status_code = response.status_code
        await response.aclose()
        return _classify_primary_status(status_code, detail, settings, store)

    if first is None:
        await response.aclose()
        log.warning("Primary returned an empty stream — failing over locally")
        return None, "primary_empty_response"

    store.record("cloud", "ok")
    return (
        StreamingResponse(
            _relay(chunks, response, first, store, "cloud"),
            media_type="text/event-stream",
            headers=_response_headers("cloud", "ok"),
        ),
        "ok",
    )


async def _try_primary_buffered(client, url, payload, headers, settings, store):
    try:
        request = client.build_request(
            "POST", url, json=payload, headers=headers, timeout=_timeout(settings, settings.request_timeout)
        )
        response = await asyncio.wait_for(client.send(request), timeout=settings.request_timeout)
    except (httpx.HTTPError, asyncio.TimeoutError) as exc:
        log.warning("Primary unavailable (%s) — failing over locally", type(exc).__name__)
        return None, "primary_timeout" if _is_timeout(exc) else "primary_error"

    if response.status_code >= 400:
        detail = response.content[:300].decode("utf-8", "replace")
        return _classify_primary_status(response.status_code, detail, settings, store)

    store.record("cloud", "ok")
    return _buffered_response(response, "cloud", "ok"), "ok"


def _buffered_response(upstream: httpx.Response, backend: str, reason: str) -> Response:
    return Response(
        upstream.content,
        status_code=200,
        media_type=upstream.headers.get("content-type", "application/json"),
        headers=_response_headers(backend, reason),
    )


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
    if not isinstance(payload, dict):
        return _error_response("Request body must be a JSON object.", 400, "none", "invalid_json")

    credential = auth.strip() if auth and auth.strip().lower().startswith("bearer ") else None
    # OpenAI semantics: streaming only when explicitly requested.
    wants_stream = payload.get("stream") is True

    primary_url = f"{settings.primary_base_url}/chat/completions"
    local_url = f"{settings.local_base_url}/chat/completions"
    reason = "no_primary_configured"

    use_primary = bool(settings.primary_base_url) and (
        bool(credential) or not settings.skip_primary_without_key
    )

    if use_primary:
        headers = dict(_JSON)
        if credential:
            headers["Authorization"] = credential
        attempt = _try_primary_stream if wants_stream else _try_primary_buffered
        result, reason = await attempt(client, primary_url, payload, headers, settings, store)
        if result is not None:
            return result
    elif settings.skip_primary_without_key and not credential:
        reason = "no_primary_key"

    # ---- local fallback -------------------------------------------------
    # A cold local model can take tens of seconds to load into memory, so the
    # local read timeout is generous. It never delays failover from the cloud.
    local_payload = dict(payload)
    local_payload["model"] = settings.local_model
    local_timeout = _timeout(settings, settings.local_first_token_timeout)
    failure_note = reason if reason.startswith("primary_") else None

    try:
        request = client.build_request(
            "POST", local_url, json=local_payload, headers=dict(_JSON), timeout=local_timeout
        )
        response = await client.send(request, stream=wants_stream)
    except (httpx.HTTPError, asyncio.TimeoutError) as exc:
        log.error("Local model unavailable (%s)", type(exc).__name__)
        store.record("none", reason, error="local_unavailable")
        return _error_response(
            "Local model is unavailable. Start Ollama and pull a model, then retry.",
            502,
            "none",
            reason,
        )

    if response.status_code >= 400:
        if wants_stream:
            detail = (await response.aread())[:300].decode("utf-8", "replace")
            await response.aclose()
        else:
            detail = response.content[:300].decode("utf-8", "replace")
        log.error("Local model returned %s: %s", response.status_code, detail)
        store.record("none", reason, error=f"local HTTP {response.status_code}")
        return _error_response(
            "Local model is unavailable or rejected the request; no response was produced.",
            502,
            "none",
            reason,
        )

    # Only now is it true that the local model is serving this request.
    store.record("local", reason, error=failure_note)

    if not wants_stream:
        return _buffered_response(response, "local", reason)

    return StreamingResponse(
        _relay(response.aiter_raw(), response, None, store, "local"),
        media_type="text/event-stream",
        headers=_response_headers("local", reason),
    )
