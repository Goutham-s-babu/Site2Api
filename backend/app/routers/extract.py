"""
extract.py – API Router
────────────────────────
Exposes the core endpoints of the Site2API service:

* ``GET  /api/extract``              – auto-detect repeating elements + capture API calls
* ``POST /api/extract-by-selector``  – extract using a user-provided CSS selector
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Query, Depends
from pydantic import BaseModel, Field

from app.core.auth import verify_session_or_api_key

from app.models.response_models import ExtractionResponse, ExtractedItem, CapturedApiCall
from app.services.page_fetcher import fetch_page, fetch_page_with_network, fetch_screenshot
from app.services.dom_parser import parse_html, get_candidate_elements
from app.services.pattern_detector import detect_repeating_blocks
from app.services.cluster_scorer import detect_best_cluster, get_detection_diagnostics
from app.services.field_extractor import extract_fields_batch
from app.services.selector_extractor import extract_by_selector
from app.utils.helpers import is_valid_url, extract_domain
from app.store import store

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["Extraction"])


# ── Request body for the selector-based endpoint ─────────────────────────

class SelectorRequest(BaseModel):
    """Request body for ``POST /api/extract-by-selector``."""

    url: str = Field(..., description="Target webpage URL.", examples=["https://example.com/products"])
    selector: str = Field(..., description="CSS selector for the target elements.", examples=[".product-card"])


# ── Helpers ──────────────────────────────────────────────────────────────

async def _fetch_and_validate(url: str) -> str:
    """Validate the URL, fetch the page, and return raw HTML.

    Raises appropriate ``HTTPException`` on failure.
    """
    if not is_valid_url(url):
        raise HTTPException(status_code=400, detail=f"Invalid URL: {url}")

    try:
        html = await fetch_page(url)
    except TimeoutError as exc:
        raise HTTPException(status_code=408, detail=str(exc))
    except ConnectionError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc))

    return html


async def _fetch_with_network_and_validate(url: str) -> dict:
    """Validate the URL, fetch the page with network interception, and return
    ``{"html": str, "api_calls": list}``.
    """
    if not is_valid_url(url):
        raise HTTPException(status_code=400, detail=f"Invalid URL: {url}")

    try:
        result = await fetch_page_with_network(url)
    except TimeoutError as exc:
        raise HTTPException(status_code=408, detail=str(exc))
    except ConnectionError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc))

    return result


def _build_response(items: list[dict], url: str, api_calls: list[dict] | None = None) -> ExtractionResponse:
    """Construct the standard :class:`ExtractionResponse`."""
    return ExtractionResponse(
        source=extract_domain(url),
        count=len(items),
        items=[ExtractedItem(**item) for item in items],
        api_calls=[CapturedApiCall(**call) for call in (api_calls or [])],
    )


# ── Endpoints ────────────────────────────────────────────────────────────

@router.get(
    "/extract",
    response_model=ExtractionResponse,
    summary="Auto-extract repeating elements + capture API calls",
    responses={
        400: {"description": "Invalid URL"},
        404: {"description": "No repeating elements detected"},
        408: {"description": "Page load timed out"},
        502: {"description": "Site unreachable"},
    },
)
async def auto_extract(
    url: str = Query(..., description="Target webpage URL to extract from."),
    current_user: dict = Depends(verify_session_or_api_key)
) -> ExtractionResponse:
    """Fetch a webpage, auto-detect repeating content blocks, capture all
    network API calls made during page load, and return structured JSON.

    **Example**::

        GET /api/extract?url=https://news.ycombinator.com
    """
    # Use network-intercepting fetch to capture API calls
    result = await _fetch_with_network_and_validate(url)
    html = result["html"]
    api_calls = result["api_calls"]

    # Parse and detect repeating blocks using advanced cluster scorer.
    soup = parse_html(html)
    candidates = get_candidate_elements(soup)
    clusters = detect_best_cluster(candidates, top_k=1)

    if not clusters:
        # Fallback to the simpler pattern detector
        signature, blocks = detect_repeating_blocks(candidates)
        confidence = 50.0
    else:
        signature, blocks, score = clusters[0]
        confidence = round(min(score * 100, 99), 1)

    if not blocks:
        # Still return API calls even if no repeating elements found
        if api_calls:
            return ExtractionResponse(
                source=extract_domain(url),
                count=0,
                items=[],
                api_calls=[CapturedApiCall(**call) for call in api_calls],
            )
        raise HTTPException(
            status_code=404,
            detail="No repeating elements detected on the page.",
        )

    logger.info("Auto-extract: signature='%s', blocks=%d, confidence=%.1f%%", signature, len(blocks), confidence)

    items = extract_fields_batch(blocks, base_url=url)

    if not items and not api_calls:
        raise HTTPException(
            status_code=404,
            detail="Repeating elements found but no structured fields could be extracted.",
        )

    # Save to history
    try:
        if items:
            fields = [k for k, v in items[0].items() if v is not None]
            store.add_history(
                url=url,
                name=extract_domain(url),
                fields=fields,
                items_count=len(items),
                source=extract_domain(url),
                method="auto",
            )
    except Exception as exc:
        logger.warning("Failed to save to history: %s", exc)

    response = _build_response(items, url, api_calls)
    # Attach confidence (extra field) — frontend can read from raw JSON
    return response


@router.post(
    "/extract-by-selector",
    response_model=ExtractionResponse,
    summary="Extract using a CSS selector",
    responses={
        400: {"description": "Invalid URL or selector"},
        408: {"description": "Page load timed out"},
        502: {"description": "Site unreachable"},
    },
)
async def selector_extract(
    body: SelectorRequest,
    current_user: dict = Depends(verify_session_or_api_key)
) -> ExtractionResponse:
    """Fetch a webpage and extract structured data from elements that match
    the provided CSS selector.

    **Example body**::

        {
            "url": "https://example.com/products",
            "selector": ".product-card"
        }
    """
    html = await _fetch_and_validate(body.url)

    try:
        items = extract_by_selector(html, body.selector, base_url=body.url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if not items:
        raise HTTPException(
            status_code=404,
            detail=f"Selector '{body.selector}' matched elements but no structured fields could be extracted.",
        )

    return _build_response(items, body.url)


@router.get(
    "/screenshot",
    summary="Capture a screenshot and detect interactive elements",
    responses={
        400: {"description": "Invalid URL"},
        408: {"description": "Page load timed out"},
        502: {"description": "Site unreachable"},
    },
)
async def screenshot(
    url: str = Query(..., description="Target webpage URL to screenshot."),
    current_user: dict = Depends(verify_session_or_api_key)
) -> dict:
    """Render a webpage with Playwright and return a base64-encoded PNG
    screenshot plus bounding box data for interactive elements.

    **Example**::

        GET /api/screenshot?url=https://news.ycombinator.com
    """
    if not is_valid_url(url):
        raise HTTPException(status_code=400, detail=f"Invalid URL: {url}")

    try:
        result = await fetch_screenshot(url)
    except TimeoutError as exc:
        raise HTTPException(status_code=408, detail=str(exc))
    except ConnectionError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc))

    result["url"] = url
    return result


@router.get(
    "/diagnostics",
    summary="Run extraction diagnostics for a URL",
    description="Returns cluster analysis, field detection stats and diagnostic logs.",
)
async def diagnostics(
    url: str = Query(..., description="Target URL to analyse."),
    current_user: dict = Depends(verify_session_or_api_key)
) -> dict:
    """Analyse a page and return diagnostics without full extraction.

    Useful for the debug panel in the frontend.
    """
    if not is_valid_url(url):
        raise HTTPException(status_code=400, detail=f"Invalid URL: {url}")

    logs: list[str] = []

    try:
        logs.append("Fetching page with Playwright…")
        result = await _fetch_with_network_and_validate(url)
        html = result["html"]
        logs.append(f"Page loaded – {len(html):,} chars of HTML")

        soup = parse_html(html)
        candidates = get_candidate_elements(soup)
        logs.append(f"DOM traversal complete – {len(candidates)} candidate elements")

        diag = get_detection_diagnostics(candidates)
        logs.append(f"Cluster analysis complete – {diag['qualifying_clusters']} qualifying clusters found")

        clusters = detect_best_cluster(candidates, top_k=3)
        if clusters:
            best = clusters[0]
            logs.append(
                f"Best cluster: '{best[0]}' – {len(best[1])} items, score {best[2]:.2f}"
            )
            items = extract_fields_batch(best[1], base_url=url)
            logs.append(f"Field extraction complete – {len(items)} items")
            if items:
                fields = [k for k, v in items[0].items() if v is not None]
                logs.append(f"Detected fields: {', '.join(fields)}")
                logs.append("Schema generated successfully")
        else:
            logs.append("No qualifying cluster found")

        logs.append("Diagnostics complete")

        return {
            "url": url,
            "logs": logs,
            "diagnostics": diag,
            "clusters_found": len(clusters),
        }
    except Exception as exc:
        logs.append(f"Error: {exc}")
        return {
            "url": url,
            "logs": logs,
            "diagnostics": {},
            "clusters_found": 0,
            "error": str(exc),
        }
