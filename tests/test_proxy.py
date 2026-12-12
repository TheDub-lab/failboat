"""Failover tests using a mock upstream — no real keys or Ollama required."""

from __future__ import annotations

import asyncio
import json

import httpx
from httpx import ASGITransport, AsyncClient, MockTransport, Request, Response

from failboat.app import create_app
from failboat.config import Settings

SECRET = "Bearer sk-this-key-must-never-leak"


def settings(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "primary_base_url": "https://cloud.test/v1",
        "primary_model": "cloud-model",
        "local_base_url": "http://local.test/v1",
        "local_model": "local-model:1.5b",
        "first_token_timeout": 2.0,
        "connect_timeout": 1.0,
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


class FakeUpstream:
    def __init__(
        self,
        *,
        primary_status: int = 200,
        primary_mode: str = "normal",
        local_status: int = 200,
        primary_body: dict | None = None,
    ) -> None:
        self.primary_status = primary_status
        self.primary_mode = primary_mode
        self.local_status = local_status
        self.primary_body = primary_body or {"error": {"message": "nope"}}
        self.calls: list[Request] = []

    async def handler(self, request: Request) -> Response:
        self.calls.append(request)
        url = str(request.url)
        if "cloud.test" in url:
            if self.primary_mode == "timeout":
                await asyncio.sleep(0.05)
                raise httpx.ReadTimeout("primary timed out")
            if self.primary_status != 200:
                return Response(self.primary_status, json=self.primary_body)
        if "local.test" in url and self.local_status != 200:
            return Response(self.local_status, json={"error": {"message": "ollama down"}})

        if json.loads(request.content).get("stream") is not True:
            return Response(
                200,
                json={"id": "chatcmpl-1", "object": "chat.completion", "choices": []},
            )

        payload = json.dumps(
            {"id": "chatcmpl-1", "object": "chat.completion", "choices": []}
        )
        mode = self.primary_mode if "cloud.test" in url else "normal"

        async def body():
            if mode == "slow_first":
                await asyncio.sleep(0.6)
            yield f"data: {payload}\n\n".encode()
            if mode == "slow_second":
                await asyncio.sleep(0.6)
                yield b"data: [DONE]\n\n"
            if mode == "interrupt":
                raise httpx.ReadError("connection dropped mid-stream")

        return Response(
            200,
            content=body(),
            headers={"content-type": "text/event-stream"},
        )


def build(upstream: FakeUpstream, *, app_settings: Settings | None = None):
    client = AsyncClient(transport=MockTransport(upstream.handler))
    app = create_app(settings=app_settings or settings(), client=client)
    # ASGITransport does not execute lifespan hooks, so wire the client directly.
    app.state.client = client
    return app


async def post(app, *, auth: str | None = SECRET, stream: bool = True):
    headers = {"Authorization": auth} if auth else {}
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://router") as ac:
        return await ac.post(
            "/v1/chat/completions",
            json={
                "model": "cloud-model",
                "stream": stream,
                "messages": [{"role": "user", "content": "hi"}],
            },
            headers=headers,
        )


async def get_status(app) -> dict:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://router") as ac:
        return (await ac.get("/status")).json()


async def test_cloud_success_stays_on_primary() -> None:
    upstream = FakeUpstream()
    response = await post(build(upstream))

    assert response.status_code == 200
    assert response.headers["x-served-by"] == "cloud"
    assert response.headers["x-failboat-reason"] == "ok"
    assert "data:" in response.text
    assert len(upstream.calls) == 1
    assert upstream.calls[0].headers["authorization"] == SECRET
    assert json.loads(upstream.calls[0].content)["model"] == "cloud-model"


async def test_429_fails_over_and_drops_credential() -> None:
    upstream = FakeUpstream(primary_status=429)
    response = await post(build(upstream))

    assert response.status_code == 200
    assert response.headers["x-served-by"] == "local"
    assert response.headers["x-failboat-reason"] == "primary_429"
    assert len(upstream.calls) == 2
    local = upstream.calls[1]
    assert "authorization" not in local.headers
    assert json.loads(local.content)["model"] == "local-model:1.5b"


async def test_timeout_fails_over() -> None:
    upstream = FakeUpstream(primary_mode="timeout")
    response = await post(build(upstream))

    assert response.headers["x-served-by"] == "local"
    assert response.headers["x-failboat-reason"] == "primary_timeout"
    assert len(upstream.calls) == 2


async def test_no_key_skips_primary() -> None:
    upstream = FakeUpstream()
    response = await post(build(upstream), auth=None)

    assert response.headers["x-served-by"] == "local"
    assert response.headers["x-failboat-reason"] == "no_primary_key"
    assert len(upstream.calls) == 1
    assert "cloud.test" not in str(upstream.calls[0].url)


async def test_client_error_does_not_fail_over() -> None:
    upstream = FakeUpstream(primary_status=400)
    response = await post(build(upstream))

    assert response.status_code == 400
    assert response.headers["x-served-by"] == "none"
    assert len(upstream.calls) == 1


async def test_local_failure_reports_unknown_outcome() -> None:
    upstream = FakeUpstream(primary_status=503, local_status=500)
    response = await post(build(upstream))

    assert response.status_code == 502
    assert response.headers["x-served-by"] == "none"
    assert "unavailable" in response.json()["error"]["message"].lower()


async def test_invalid_json_is_rejected() -> None:
    app = build(FakeUpstream())
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://router") as ac:
        response = await ac.post(
            "/v1/chat/completions",
            content=b"not json",
            headers={"Authorization": SECRET},
        )
    assert response.status_code == 400


async def test_credential_never_appears_in_logs_or_status(caplog) -> None:
    upstream = FakeUpstream(primary_status=429)
    app = build(upstream)
    response = await post(app)

    assert SECRET not in caplog.text
    assert SECRET not in response.text

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://router") as ac:
        status = (await ac.get("/status")).json()
    assert status["last_backend"] == "local"
    assert SECRET not in json.dumps(status)


# ---- regression tests for the stream / timeout / status fixes ---------------


async def test_stream_interrupted_after_first_token_emits_error_event() -> None:
    app = build(FakeUpstream(primary_mode="interrupt"))
    response = await post(app)

    assert response.headers["x-served-by"] == "cloud"
    assert "chatcmpl-1" in response.text  # the first chunk still arrived
    assert "interrupted" in response.text  # ...followed by an explicit error event
    assert '"type": "failboat_error"' in response.text
    assert "[DONE]" not in response.text

    status = await get_status(app)
    assert status["last_reason"] == "stream_interrupted"
    assert status["total_requests"] == 1  # amends the request, not a new one


async def test_slow_first_token_still_fails_over() -> None:
    upstream = FakeUpstream(primary_mode="slow_first")
    response = await post(build(upstream, app_settings=settings(first_token_timeout=0.2)))

    assert response.headers["x-served-by"] == "local"
    assert response.headers["x-failboat-reason"] == "primary_timeout"


async def test_pause_after_first_token_does_not_trigger_failover() -> None:
    upstream = FakeUpstream(primary_mode="slow_second")
    response = await post(build(upstream, app_settings=settings(first_token_timeout=0.2)))

    assert response.headers["x-served-by"] == "cloud"
    assert "[DONE]" in response.text
    assert "interrupted" not in response.text
    assert len(upstream.calls) == 1


async def test_non_streaming_request_returns_json_not_sse() -> None:
    upstream = FakeUpstream()
    response = await post(build(upstream), stream=False)

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    assert response.headers["x-served-by"] == "cloud"
    assert response.json()["object"] == "chat.completion"


async def test_non_streaming_request_fails_over_and_drops_credential() -> None:
    upstream = FakeUpstream(primary_status=429)
    response = await post(build(upstream), stream=False)

    assert response.headers["x-served-by"] == "local"
    assert response.headers["x-failboat-reason"] == "primary_429"
    assert response.headers["content-type"].startswith("application/json")
    assert response.json()["object"] == "chat.completion"
    assert "authorization" not in upstream.calls[1].headers


async def test_status_reports_none_when_local_also_fails() -> None:
    app = build(FakeUpstream(primary_status=503, local_status=500))
    response = await post(app)

    assert response.status_code == 502
    status = await get_status(app)
    assert status["last_backend"] == "none"
    assert status["backends"].get("local", 0) == 0


async def test_status_does_not_keep_upstream_error_bodies() -> None:
    leaky = {"error": {"message": "Incorrect API key provided: sk-this-key-must-never-leak"}}
    app = build(FakeUpstream(primary_status=400, primary_body=leaky))
    response = await post(app)

    assert response.status_code == 400  # the caller still sees their own error
    status = await get_status(app)
    assert "sk-this-key" not in json.dumps(status)
    assert status["last_error"] == "HTTP 400"
