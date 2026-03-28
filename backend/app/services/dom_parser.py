"""
dom_parser.py
─────────────
Parses raw HTML into a BeautifulSoup tree and provides helper functions
to traverse and extract candidate DOM blocks for downstream pattern analysis.
"""

from __future__ import annotations

import logging
from typing import List

from bs4 import BeautifulSoup, Tag

logger = logging.getLogger(__name__)

# Tags that never contain meaningful repeating content.
_SKIP_TAGS: set[str] = {
    "script", "style", "noscript", "meta", "link", "head", "br", "hr", "svg",
    "path", "iframe", "input", "button", "form", "select", "option",
    "textarea", "nav", "footer", "header",
}

# Tags that are strong candidates for repeating content blocks even without classes.
_CONTENT_TAGS: set[str] = {
    "div", "article", "section", "li", "tr", "td", "th",
    "a", "span", "p", "figure", "card",
}


def parse_html(html: str) -> BeautifulSoup:
    """Parse *html* into a ``BeautifulSoup`` tree using the ``lxml`` parser.

    Returns
    -------
    BeautifulSoup
        The parsed DOM tree.
    """
    soup = BeautifulSoup(html, "lxml")
    logger.debug("Parsed HTML – total elements: %d", len(list(soup.descendants)))
    return soup


def get_candidate_elements(
    soup: BeautifulSoup,
    *,
    max_nodes: int = 2000,
) -> List[Tag]:
    """Walk the DOM and return up to *max_nodes* ``Tag`` elements that could
    be part of a repeating content block.

    Includes tags that either:
      * Carry at least one CSS class, OR
      * Are known content tags (div, li, tr, article, etc.) with child content.

    Parameters
    ----------
    soup:
        The parsed DOM tree.
    max_nodes:
        Performance cap – stop collecting after this many qualifying tags.

    Returns
    -------
    list[Tag]
        A flat list of candidate elements in document order.
    """
    candidates: List[Tag] = []
    for tag in soup.find_all(True):  # True = all tags
        if len(candidates) >= max_nodes:
            break
        if tag.name in _SKIP_TAGS:
            continue

        # Include tags with CSS classes (original behaviour).
        if tag.get("class"):
            candidates.append(tag)
        # Also include known content tags even without classes,
        # as long as they contain some text content.
        elif tag.name in _CONTENT_TAGS and tag.get_text(strip=True):
            candidates.append(tag)

    logger.info("Collected %d candidate elements (cap=%d)", len(candidates), max_nodes)
    return candidates
