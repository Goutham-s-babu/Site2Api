"""
selector_extractor.py
─────────────────────
Extracts structured data from a page using a user-provided CSS selector.

This is the engine behind the ``POST /api/extract-by-selector`` endpoint.
Instead of auto-detecting repeating blocks, the caller specifies exactly
which elements to target (e.g. ``.product-card``, ``article.post``).
"""

from __future__ import annotations

import logging
from typing import Dict, List, Optional

from bs4 import BeautifulSoup, Tag

from app.services.field_extractor import extract_fields

logger = logging.getLogger(__name__)


def extract_by_selector(
    html: str,
    selector: str,
    base_url: str = "",
) -> List[Dict[str, Optional[str]]]:
    """Find all elements matching *selector* in *html* and extract fields.

    Parameters
    ----------
    html:
        Raw page HTML (already fetched / rendered).
    selector:
        A CSS selector string (passed to ``BeautifulSoup.select``).
    base_url:
        Used to resolve relative URLs within extracted fields.

    Returns
    -------
    list[dict]
        A list of extracted-field dictionaries, one per matched element.
        Empty results (all ``None`` values) are dropped.

    Raises
    ------
    ValueError
        If the selector is empty or returns zero matches.
    """
    if not selector or not selector.strip():
        raise ValueError("CSS selector must not be empty.")

    soup = BeautifulSoup(html, "lxml")
    elements: List[Tag] = soup.select(selector)

    if not elements:
        raise ValueError(
            f"Selector '{selector}' matched 0 elements on the page."
        )

    logger.info("Selector '%s' matched %d elements", selector, len(elements))

    results: List[Dict[str, Optional[str]]] = []
    for el in elements:
        data = extract_fields(el, base_url)
        if any(v is not None for v in data.values()):
            results.append(data)

    return results
