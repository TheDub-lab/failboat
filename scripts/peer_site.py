"""Serve the peer agent site from a separate origin for the linking demo.

    uv run uvicorn scripts.peer_site:app --port 8002 --host 127.0.0.1

Cross-origin artifact fetches are explicitly allowed: the peer publishes
public JSON only. No credential is ever sent to this origin.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

app = FastAPI(title="failboat-peer-site")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET", "OPTIONS"],
    allow_headers=["*"],
)

site_dir = Path(__file__).resolve().parent.parent / "peer-site"
app.mount("/", StaticFiles(directory=str(site_dir), html=True), name="peer-site")
