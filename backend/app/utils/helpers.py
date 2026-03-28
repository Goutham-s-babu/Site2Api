"""
helpers.py
──────────
Utility functions shared across the Site2API backend.
"""

from __future__ import annotations

from urllib.parse import urljoin, urlparse

import validators


def is_valid_url(url: str) -> bool:
    """Return *True* if *url* is a syntactically valid HTTP(S) URL."""
    return bool(validators.url(url))


def extract_domain(url: str) -> str:
    """Extract the bare domain (e.g. ``example.com``) from a full URL."""
    parsed = urlparse(url)
    return parsed.netloc or parsed.path.split("/")[0]


def normalise_url(href: str, base_url: str) -> str:
    """Convert a potentially relative *href* into an absolute URL using *base_url*.

    Returns the original *href* unchanged when it is already absolute.
    """
    if href and not href.startswith(("http://", "https://", "//")):
        return urljoin(base_url, href)
    return href


def encodeURIComponent(s: str) -> str:
    """Standard URL encoding helper."""
    from urllib.parse import quote
    return quote(s, safe="~()*!.'")
