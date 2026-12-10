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
    ) -> None:
        self.primary_status = primary_status
        self.primary_mode = primary_mode
        self.local_status = local_status
        self.calls: list[Request] = []

    async def handler(self, request: Request) -> Response:
        self.calls.append(request)
        url = str(request.url)
        if "cloud.test" in url:
            if self.primary_mode == "timeout":
                await asyncio.sleep(0.05)
                raise httpx.ReadTimeout("primary timed out")
            if self.primary_status != 200:
                return Response(self.primary_status, json={"error": {"message": "nope"}})
        if "local.test" in url and self.local_status != 200:
            return Response(self.local_status, json={"error": {"message": "ollama down"}})
        payload = json.dumps(
            {"id": "chatcmpl-1", "object": "chat.completion", "choices": []}
        )

        async def body():
            yield f"data: {payload}\n\n".encode()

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


async def post(app, *, auth: str | None = SECRET):
    headers = {"Authorization": auth} if auth else {}
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://router") as ac:
        return await ac.post(
            "/v1/chat/completions",
            json={"model": "cloud-model", "messages": [{"role": "user", "content": "hi"}]},
            headers=headers,
        )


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
