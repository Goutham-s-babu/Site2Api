"""
nlp.py – Natural Language Extraction Router
─────────────────────────────────────────────
Provides an endpoint that accepts a free-form natural language query
alongside a URL, interprets the requested fields, and returns structured
extraction results filtered to those fields.

POST /api/extract-nlp

Body:
    { "url": "https://...", "query": "extract article title and link" }
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.models.response_models import ExtractionResponse, CapturedApiCall
from app.services.page_fetcher import fetch_page_with_network
from app.services.dom_parser import parse_html, get_candidate_elements
from app.services.cluster_scorer import detect_best_cluster
from app.services.nlp_extractor import parse_requested_fields, extract_fields_nlp_batch
from app.utils.helpers import is_valid_url, extract_domain
from app.store import store

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["NLP Extraction"])


class NLPRequest(BaseModel):
    url: str = Field(..., description="Target webpage URL.")
    query: str = Field(..., description="Natural language description of desired data.")


@router.post(
    "/extract-nlp",
    summary="Natural language extraction",
    description=(
        "Interpret a free-form query (e.g. 'extract article titles and links') "
        "and return matching structured data from the page."
    ),
)
async def nlp_extract(body: NLPRequest) -> dict:
    """Interpret natural-language query and extract matching fields."""
    if not is_valid_url(body.url):
        raise HTTPException(status_code=400, detail=f"Invalid URL: {body.url}")

    # Parse which fields the user wants
    requested_fields = parse_requested_fields(body.query)

    # Fetch page
    try:
        result = await fetch_page_with_network(body.url)
    except TimeoutError as exc:
        raise HTTPException(status_code=408, detail=str(exc))
    except (ConnectionError, RuntimeError) as exc:
        raise HTTPException(status_code=502, detail=str(exc))

    html = result["html"]
    api_calls = result.get("api_calls", [])

    # Detect best cluster
    soup = parse_html(html)
    candidates = get_candidate_elements(soup)
    clusters = detect_best_cluster(candidates, top_k=1)

    if not clusters:
        raise HTTPException(
            status_code=404,
            detail="No repeating content blocks detected on the page.",
        )

    _, blocks, score = clusters[0]

    # Extract only requested fields
    items = extract_fields_nlp_batch(blocks, requested_fields, base_url=body.url)

    if not items:
        raise HTTPException(
            status_code=404,
            detail=f"Could not extract fields {requested_fields} from detected blocks.",
        )

    # Save to history
    try:
        store.add_history(
            url=body.url,
            name=extract_domain(body.url),
            fields=list(requested_fields),
            items_count=len(items),
            source=extract_domain(body.url),
            method="nlp",
            query=body.query,
        )
    except Exception as exc:
        logger.warning("Failed to save history: %s", exc)

    return {
        "source": extract_domain(body.url),
        "count": len(items),
        "query": body.query,
        "requested_fields": list(requested_fields),
        "confidence": round(min(score * 100, 99), 1),
        "items": items,
        "api_calls": [CapturedApiCall(**c).model_dump() for c in api_calls],
    }
