"""
main.py – FastAPI Application Entry Point
──────────────────────────────────────────
Site2API  •  Convert any website into a structured JSON API.

Start the server:

    cd backend
    uvicorn app.main:app --reload --port 8000

Interactive docs:

    http://localhost:8000/docs
"""

from __future__ import annotations

import asyncio
import logging
import sys

if sys.platform == 'win32':
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.routers import extract, proxy, api_keys
from app.routers import nlp, history, public_api, projects

# ── Logging ──────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s │ %(levelname)-8s │ %(name)s │ %(message)s",
)

# ── App ──────────────────────────────────────────────────────────────────
app = FastAPI(
    title="Site2API",
    description=(
        "Convert any website into a structured JSON API.  "
        "Provide a URL and receive structured data extracted from "
        "repeating page elements such as product cards, article lists, "
        "and news feeds."
    ),
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
)

# ── CORS (allow all origins for development) ─────────────────────────────
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Routers ──────────────────────────────────────────────────────────────
app.include_router(extract.router)
app.include_router(proxy.router)
app.include_router(nlp.router)
app.include_router(history.router)
app.include_router(public_api.router)
app.include_router(projects.router)
app.include_router(api_keys.router)



# ── Health check ─────────────────────────────────────────────────────────
@app.get("/", tags=["Health"])
async def health_check() -> dict:
    """Simple health-check endpoint confirming the service is running."""
    return {
        "service": "Site2API",
        "status": "healthy",
        "version": "1.0.0",
        "docs": "/docs",
    }
