"""
field_extractor.py
──────────────────
Extracts structured fields from individual DOM blocks (``Tag`` elements).

Extraction rules (with fallbacks)
─────────────────────────────────
* **title** → First heading (h1-h6) → first <a> text → first <span>/<strong>
              text → first meaningful text node in the block.
* **link**  → First <a href> found.
* **image** → First <img> src / data-src.
* **price** → Text matching currency patterns ($, €, £, etc.).
* **description** → First <p> or longish <div>/<span> text that isn't the title.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional

from bs4 import Tag, NavigableString

from app.utils.helpers import normalise_url

# Regex that matches common price patterns like $12.99, €5, £100,00, etc.
_PRICE_RE = re.compile(
    r"""
    (?:                       # currency symbol first …
        [\$€£¥₹]             #   known symbols
        \s*                   #   optional space
        \d[\d,.\s]*           #   digits with possible separators
    )
    |                         # … OR digits-first pattern
    (?:
        \d[\d,.\s]*           #   digits
        \s*                   #   optional space
        [\$€£¥₹]             #   trailing symbol
    )
    """,
    re.VERBOSE,
)


def _get_direct_text(tag: Tag) -> str:
    """Get the direct text of a tag (not its children's text)."""
    parts = []
    for child in tag.children:
        if isinstance(child, NavigableString):
            text = child.strip()
            if text:
                parts.append(text)
    return " ".join(parts)


def _find_title(block: Tag) -> Optional[str]:
    """Extract a title from the block using multiple strategies."""
    
    # Strategy 1: Heading tags (h1-h6)
    heading = block.find(["h1", "h2", "h3", "h4", "h5", "h6"])
    if heading:
        text = heading.get_text(strip=True)
        if text:
            return text

    # Strategy 2: First <a> with meaningful text
    for a_tag in block.find_all("a", limit=5):
        text = a_tag.get_text(strip=True)
        if text and len(text) > 2:
            return text

    # Strategy 3: First <span>, <strong>, <b>, <em>, <label> with text
    for tag_name in ["strong", "b", "em", "span", "label", "td"]:
        tag = block.find(tag_name)
        if tag:
            text = tag.get_text(strip=True)
            if text and len(text) > 2:
                return text

    # Strategy 4: Direct text content of the block itself
    direct = _get_direct_text(block)
    if direct and len(direct) > 2:
        return direct[:200]

    # Strategy 5: Any first text content at all
    full_text = block.get_text(strip=True)
    if full_text and len(full_text) > 2:
        return full_text[:200]

    return None


def extract_fields(block: Tag, base_url: str = "") -> Dict[str, Optional[str]]:
    """Extract structured fields from a single DOM *block*.

    Parameters
    ----------
    block:
        A ``BeautifulSoup`` ``Tag`` representing one repeating element.
    base_url:
        Used to resolve relative ``href`` / ``src`` values.

    Returns
    -------
    dict
        Dictionary with keys: ``title``, ``link``, ``image``, ``price``,
        ``description``.  Values are ``None`` when not found.
    """
    fields: Dict[str, Optional[str]] = {
        "title": None,
        "link": None,
        "image": None,
        "price": None,
        "description": None,
    }

    # ── Title (robust multi-strategy) ────────────────────────────────────
    fields["title"] = _find_title(block)

    # ── Link (first anchor with href) ────────────────────────────────────
    link_tag = block.find("a", href=True)
    if link_tag:
        href = link_tag["href"]
        if href and not href.startswith(("javascript:", "#", "mailto:")):
            fields["link"] = normalise_url(href, base_url)

    # ── Image (first <img> src / data-src) ───────────────────────────────
    img_tag = block.find("img")
    if img_tag:
        src = img_tag.get("src") or img_tag.get("data-src") or img_tag.get("data-lazy-src")
        if src and not src.startswith("data:image/svg"):
            fields["image"] = normalise_url(src, base_url)

    # ── Price (scan inline elements for currency patterns) ───────────────
    for candidate in block.find_all(["span", "div", "p", "small", "strong", "b", "td", "ins"]):
        text = candidate.get_text(strip=True)
        match = _PRICE_RE.search(text)
        if match:
            fields["price"] = match.group().strip()
            break

    # Fallback: check the block's own text for price
    if not fields["price"]:
        block_text = block.get_text(strip=True)
        match = _PRICE_RE.search(block_text)
        if match:
            fields["price"] = match.group().strip()

    # ── Description (first <p> or long text block) ───────────────────────
    for desc_tag in block.find_all(["p", "div", "span", "td"]):
        text = desc_tag.get_text(strip=True)
        # Lowered threshold from 20 to 10 chars to catch short descriptions.
        if text and len(text) > 10 and text != fields.get("title"):
            fields["description"] = text[:500]
            break

    return fields


def extract_fields_batch(blocks: List[Tag], base_url: str = "") -> List[Dict[str, Optional[str]]]:
    """Run :func:`extract_fields` over a list of blocks and return results.

    Empty results (all ``None`` values) are silently dropped.
    """
    results: List[Dict[str, Optional[str]]] = []
    for block in blocks:
        data = extract_fields(block, base_url)
        # Keep items that have at least one non-None value.
        if any(v is not None for v in data.values()):
            results.append(data)
    return results
