"""
nlp_extractor.py
────────────────
Natural-language query interpreter that maps free-form user prompts to
structured field extraction from already-detected DOM blocks.

No external AI model required — this uses keyword/intent matching to
classify what the user wants, then filters the extraction accordingly.

Examples
--------
"extract article title and link"  → fields: title, link
"product name, price and rating"  → fields: title, price, rating
"blog posts with image"           → fields: title, link, image, date
"author and description"          → fields: author, description
"""

from __future__ import annotations

import re
import logging
from typing import Dict, List, Optional, Set, Tuple

from bs4 import Tag

from app.services.field_extractor import extract_fields

logger = logging.getLogger(__name__)

# ── Keyword → canonical field name mapping ───────────────────────────────

_FIELD_KEYWORDS: Dict[str, List[str]] = {
    "title": [
        "title", "name", "heading", "headline", "product name",
        "article", "post title", "subject", "item name", "label",
    ],
    "link": [
        "link", "url", "href", "source", "read more", "permalink",
        "article link", "product link",
    ],
    "image": [
        "image", "img", "photo", "picture", "thumbnail", "cover",
        "illustration", "avatar",
    ],
    "price": [
        "price", "cost", "amount", "fee", "rate", "tariff",
        "value", "currency", "sale price",
    ],
    "description": [
        "description", "summary", "content", "body", "text",
        "excerpt", "abstract", "overview", "details", "intro",
        "snippet",
    ],
    "date": [
        "date", "time", "published", "created", "updated",
        "posted", "timestamp", "when",
    ],
    "author": [
        "author", "writer", "by", "contributor", "publisher",
        "creator", "journalist", "reporter",
    ],
    "rating": [
        "rating", "score", "stars", "review score", "rank",
        "grade", "review",
    ],
    "category": [
        "category", "tag", "section", "topic", "genre", "type",
        "label", "classification",
    ],
    "id": [
        "id", "identifier", "sku", "product id", "item id",
    ],
}

# Reverse map: keyword → field name
_KEYWORD_TO_FIELD: Dict[str, str] = {}
for _field, _keywords in _FIELD_KEYWORDS.items():
    for _kw in _keywords:
        _KEYWORD_TO_FIELD[_kw.lower()] = _field


def parse_requested_fields(query: str) -> Set[str]:
    """Parse a natural-language query and return the set of requested field names.

    Parameters
    ----------
    query:
        Free-form user input, e.g. "extract article title and link".

    Returns
    -------
    set[str]
        Canonical field names (e.g. {"title", "link", "image"}).
        Falls back to {"title", "link"} when nothing is recognised.
    """
    q = query.lower().strip()

    # Remove common noise words
    q = re.sub(r"\b(extract|get|fetch|find|show|give|me|all|the|a|an|and|or|with|from|this|page)\b", " ", q)
    q = re.sub(r"\s+", " ", q).strip()

    found: Set[str] = set()

    # Try multi-word keyword matches first (longest match wins)
    sorted_keywords = sorted(_KEYWORD_TO_FIELD.keys(), key=len, reverse=True)
    remaining = q
    for kw in sorted_keywords:
        if kw in remaining:
            found.add(_KEYWORD_TO_FIELD[kw])
            remaining = remaining.replace(kw, " ")

    # Fallback: single word token matching on original query
    if not found:
        tokens = re.split(r"[\s,;:\.]+", q)
        for token in tokens:
            if token in _KEYWORD_TO_FIELD:
                found.add(_KEYWORD_TO_FIELD[token])

    # Default fallback
    if not found:
        logger.warning("NLP query '%s' produced no recognised fields; defaulting to title+link", query)
        found = {"title", "link"}

    logger.info("NLP query '%s' → fields: %s", query, found)
    return found


# ── High-level field extraction from a block given requested fields ──────

def _extract_date(block: Tag) -> Optional[str]:
    """Try to extract a date/time from the block."""
    # Look for <time> tags first
    time_tag = block.find("time")
    if time_tag:
        dt = time_tag.get("datetime") or time_tag.get_text(strip=True)
        if dt:
            return str(dt)

    # Look for elements with date-related class names
    for tag in block.find_all(True):
        classes = " ".join(tag.get("class", []))
        if any(kw in classes.lower() for kw in ["date", "time", "posted", "published", "created"]):
            text = tag.get_text(strip=True)
            # Basic date pattern check
            if re.search(r"\d{1,4}[-/\.]\d{1,2}[-/\.]\d{1,4}|\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\b", text.lower()):
                return text[:50]

    # Scan all text for date patterns
    full_text = block.get_text(" ", strip=True)
    date_patterns = [
        r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b",
        r"\b\d{4}[/-]\d{1,2}[/-]\d{1,2}\b",
        r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{1,2},?\s+\d{4}\b",
        r"\b\d{1,2}\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d{4}\b",
    ]
    for pat in date_patterns:
        m = re.search(pat, full_text, re.IGNORECASE)
        if m:
            return m.group()

    return None


def _extract_author(block: Tag) -> Optional[str]:
    """Try to extract an author from the block."""
    # Look for <address> or role="author"
    author_tag = block.find(attrs={"rel": "author"}) or block.find("address")
    if author_tag:
        text = author_tag.get_text(strip=True)
        if text:
            return text[:100]

    # Look for elements with author-related class names
    for tag in block.find_all(True):
        classes = " ".join(tag.get("class", []))
        if any(kw in classes.lower() for kw in ["author", "byline", "by-line", "writer", "creator"]):
            text = tag.get_text(strip=True)
            if text and 2 < len(text) < 100:
                return text

    # Look for "by " pattern in text
    full_text = block.get_text(" ", strip=True)
    m = re.search(r"\bby\s+([A-Z][a-z]+(?: [A-Z][a-z]+){0,3})", full_text)
    if m:
        return m.group(1)

    return None


def _extract_rating(block: Tag) -> Optional[str]:
    """Try to extract a rating/score from the block."""
    # Look for elements with rating class
    for tag in block.find_all(True):
        classes = " ".join(tag.get("class", []))
        if any(kw in classes.lower() for kw in ["rating", "score", "stars", "star-rating", "review-score"]):
            text = tag.get_text(strip=True)
            if text:
                return text[:20]

    # attrs like data-rating or aria-label with rating patterns
    for tag in block.find_all(True, attrs={"data-rating": True}):
        return str(tag["data-rating"])[:20]

    # Scan for "X/5", "X/10", "X stars" patterns
    full_text = block.get_text(" ", strip=True)
    m = re.search(r"\b(\d+(?:\.\d+)?)\s*(?:/\s*(?:5|10)|stars?|out of \d+)\b", full_text, re.IGNORECASE)
    if m:
        return m.group()

    return None


def _extract_category(block: Tag) -> Optional[str]:
    """Try to extract a category/tag from the block."""
    for tag in block.find_all(True):
        classes = " ".join(tag.get("class", []))
        if any(kw in classes.lower() for kw in ["category", "tag", "badge", "label", "topic", "genre"]):
            text = tag.get_text(strip=True)
            if text and len(text) < 50:
                return text
    return None


# Extended extraction for fields beyond the default 5
_EXTENDED_EXTRACTORS = {
    "date": _extract_date,
    "author": _extract_author,
    "rating": _extract_rating,
    "category": _extract_category,
}


def extract_fields_nlp(
    block: Tag,
    requested_fields: Set[str],
    base_url: str = "",
) -> Dict[str, Optional[str]]:
    """Extract only the *requested_fields* from a single block.

    First runs the standard extractor for base fields (title, link, image,
    price, description), then applies extended extractors for extras.

    Parameters
    ----------
    block:
        A BeautifulSoup Tag element.
    requested_fields:
        The set of field names the user requested.
    base_url:
        Used for URL resolution.

    Returns
    -------
    dict
        Only the requested fields (with None for unfound ones).
    """
    base = extract_fields(block, base_url)

    result: Dict[str, Optional[str]] = {}
    for field in requested_fields:
        if field in base:
            result[field] = base[field]
        elif field in _EXTENDED_EXTRACTORS:
            result[field] = _EXTENDED_EXTRACTORS[field](block)
        else:
            result[field] = None

    return result


def extract_fields_nlp_batch(
    blocks: List[Tag],
    requested_fields: Set[str],
    base_url: str = "",
) -> List[Dict[str, Optional[str]]]:
    """Run :func:`extract_fields_nlp` over a list of blocks.

    Empty/all-None items are dropped.
    """
    results = []
    for block in blocks:
        item = extract_fields_nlp(block, requested_fields, base_url)
        if any(v is not None for v in item.values()):
            results.append(item)
    return results
