"""
public_api.py – Public API Registry Router
───────────────────────────────────────────
Allows users to publish extracted data as a shareable public endpoint.

POST   /api/public/publish    – publish a new public API
GET    /api/public             – list all public APIs
GET    /api/public/{slug}      – fetch data from a public API
DELETE /api/public/{slug}      – remove a public API
"""

from __future__ import annotations

import logging
from typing import List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.store import store

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/public", tags=["Public APIs"])


class PublishRequest(BaseModel):
    url: str = Field(..., description="Source URL of the extraction.")
    fields: List[str] = Field(..., description="List of field names in the data.")
    items: List[dict] = Field(..., description="Extracted items to publish.")
    name: Optional[str] = Field(None, description="Optional human-friendly API name.")


@router.post("/publish", summary="Publish extracted data as a public API")
async def publish_api(body: PublishRequest) -> dict:
    """Publish extracted items as a shareable public endpoint."""
    if not body.items:
        raise HTTPException(status_code=400, detail="No items to publish.")

    record = store.publish_api(
        url=body.url,
        fields=body.fields,
        items=body.items,
        name=body.name,
    )

    logger.info("Published public API: slug='%s' items=%d", record["slug"], len(body.items))

    # Return without embedding all items in the publish confirmation
    return {
        "id": record["id"],
        "slug": record["slug"],
        "name": record["name"],
        "endpoint": record["endpoint"],
        "items_count": record["items_count"],
        "created_at": record["created_at"],
        "public_url": f"https://site2api.dev/api/public/{record['slug']}",
        "local_url": f"http://localhost:8000/api/public/{record['slug']}",
    }


@router.get("", summary="List all public APIs")
async def list_public_apis() -> dict:
    apis = store.list_public_apis()
    # Don't embed full item data in list view
    summary = [
        {
            "id": a["id"],
            "slug": a["slug"],
            "name": a["name"],
            "source": a["source"],
            "fields": a["fields"],
            "items_count": a["items_count"],
            "created_at": a["created_at"],
            "endpoint": a["endpoint"],
        }
        for a in apis
    ]
    return {"count": len(summary), "apis": summary}


@router.get("/{slug}", summary="Fetch data from a public API")
async def get_public_api(slug: str) -> dict:
    """Return the stored data for a published API slug."""
    record = store.get_public_api(slug)
    if not record:
        raise HTTPException(
            status_code=404,
            detail=f"No public API found with slug '{slug}'.",
        )
    return {
        "source": record["source"],
        "count": record["items_count"],
        "fields": record["fields"],
        "items": record["items"],
        "published_at": record["created_at"],
        "slug": slug,
    }


@router.delete("/{slug}", summary="Remove a public API")
async def delete_public_api(slug: str) -> dict:
    deleted = store.delete_public_api(slug)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"No public API with slug '{slug}'.")
    return {"status": "deleted", "slug": slug}
