"""Tiny stand-in for Ollama's OpenAI-compatible endpoint.

Useful for developing the demo without pulling a model:

    uv run uvicorn scripts.mock_ollama:app --port 11434
"""

from __future__ import annotations

import asyncio
import json
import os
from typing import AsyncIterator

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse

app = FastAPI(title="mock-ollama")
CHAT_STATUS = int(os.environ.get("MOCK_CHAT_STATUS", "200"))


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
    if CHAT_STATUS != 200:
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
        "This answer came from the ",
        "LOCAL model. The cloud key was ",
        "never needed. Your agents keep working.",
    ]
    if question:
        words.insert(0, f'You asked: "{question[:80]}". ')

    async def stream() -> AsyncIterator[bytes]:
        for word in words:
            chunk = {
                "id": "chatcmpl-mock",
                "object": "chat.completion.chunk",
                "choices": [{"index": 0, "delta": {"content": word}, "finish_reason": None}],
            }
            yield f"data: {json.dumps(chunk)}\n\n".encode()
            await asyncio.sleep(0.02)
        yield b"data: [DONE]\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream")
