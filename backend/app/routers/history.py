"""
history.py – History & Metrics Router
──────────────────────────────────────
Manages the user's extraction history and dashboard metrics.

GET  /api/history          – list history entries
GET  /api/history/metrics  – dashboard metrics
GET  /api/history/{id}     – get one entry
DELETE /api/history/{id}   – delete one entry
"""

from __future__ import annotations

import logging
from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from app.store import store

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["History"])


@router.get("/history/metrics", summary="Dashboard metrics")
async def get_metrics() -> dict:
    """Return aggregate usage metrics for the dashboard."""
    return store.get_metrics()


@router.get("/history", summary="List extraction history")
async def list_history(
    search: Optional[str] = Query(None, description="Filter by name or URL"),
) -> dict:
    items = store.list_history(search=search)
    return {"count": len(items), "items": items}


@router.get("/history/{record_id}", summary="Get history entry")
async def get_history_entry(record_id: str) -> dict:
    record = store.get_history(record_id)
    if not record:
        raise HTTPException(status_code=404, detail="History entry not found")
    return record


@router.delete("/history/{record_id}", summary="Delete history entry")
async def delete_history_entry(record_id: str) -> dict:
    deleted = store.delete_history(record_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="History entry not found")
    return {"status": "deleted", "id": record_id}
