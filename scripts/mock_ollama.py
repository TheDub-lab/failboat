"""Tiny stand-in for Ollama's OpenAI-compatible endpoint.

Useful for developing the demo without pulling a model:

    uv run uvicorn scripts.mock_ollama:app --port 11434

Environment:
    MOCK_LABEL          label baked into the streamed answer (default: LOCAL)
    MOCK_CHAT_STATUS    status returned instead of a stream (default: 200)
    MOCK_FAIL_AFTER     number of successful calls before MOCK_CHAT_STATUS is
                        returned (default: 0 — always use MOCK_CHAT_STATUS when set)

For the demo video, run a "cloud" instance that succeeds once and then returns
429. That makes the failover reproducible without a real key:

    MOCK_LABEL=CLOUD MOCK_FAIL_AFTER=1 MOCK_CHAT_STATUS=429 \
      uv run uvicorn scripts.mock_ollama:app --port 11435
"""

from __future__ import annotations

import asyncio
import json
import os
from typing import AsyncIterator

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse

app = FastAPI(title="mock-ollama")

LABEL = os.environ.get("MOCK_LABEL", "LOCAL")
CHAT_STATUS = int(os.environ.get("MOCK_CHAT_STATUS", "200"))
FAIL_AFTER = int(os.environ.get("MOCK_FAIL_AFTER", "0"))
_call_count = 0


@app.get("/v1/models")
async def models() -> JSONResponse:
    return JSONResponse(
        {
            "object": "list",
            "data": [{"id": "mock-model:1.5b", "object": "model", "owned_by": "mock"}],
        }
    )


@app.post("/v1/chat/completions")
async def chat(request: Request) -> Response:
    global _call_count
    _call_count += 1

    fails_now = CHAT_STATUS != 200 and (
        FAIL_AFTER == 0 or _call_count > FAIL_AFTER
    )
    if fails_now:
        return JSONResponse(
            {"error": {"message": "mock primary failure", "type": "mock"}},
            status_code=CHAT_STATUS,
        )

    body = await request.json()
    question = ""
    for message in reversed(body.get("messages", [])):
        if message.get("role") == "user":
            question = message.get("content", "")
            break

    words = [
        f"This answer came from the {LABEL} model. ",
        "Your agent network is running on the router you chose. ",
    ]
    if question:
        words.insert(0, f'You asked: "{question[:70]}". ')

    async def stream() -> AsyncIterator[bytes]:
        for word in words:
            chunk = {
                "id": "chatcmpl-mock",
                "object": "chat.completion.chunk",
                "choices": [{"index": 0, "delta": {"content": word}, "finish_reason": None}],
            }
            yield f"data: {json.dumps(chunk)}\n\n".encode()
            await asyncio.sleep(0.05)
        yield b"data: [DONE]\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream")
