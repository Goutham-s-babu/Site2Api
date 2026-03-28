"""
store.py
────────
Simple in-memory data store for API history and public API registry.

In production you would replace this with a database. For this developer
tool, an in-memory dict backed by an optional JSON file is sufficient.
"""

from __future__ import annotations

import json
import logging
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

# Optional persistence file – stored alongside this file during dev
_DATA_FILE = Path(__file__).parent.parent / "data" / "store.json"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class _Store:
    """Thread-safe (GIL) in-memory store with optional JSON persistence."""

    def __init__(self) -> None:
        self.history: List[dict] = []
        self.public_apis: Dict[str, dict] = {}  # slug → api record
        self._load()

    # ── Persistence ───────────────────────────────────────────────────

    def _load(self) -> None:
        if _DATA_FILE.exists():
            try:
                raw = json.loads(_DATA_FILE.read_text(encoding="utf-8"))
                self.history = raw.get("history", [])
                self.public_apis = raw.get("public_apis", {})
                logger.info("Store loaded: %d history, %d public APIs", len(self.history), len(self.public_apis))
            except Exception as exc:
                logger.warning("Could not load store: %s", exc)

    def _save(self) -> None:
        try:
            _DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
            _DATA_FILE.write_text(
                json.dumps({"history": self.history, "public_apis": self.public_apis}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception as exc:
            logger.warning("Could not save store: %s", exc)

    # ── History ───────────────────────────────────────────────────────

    def add_history(
        self,
        *,
        url: str,
        name: str,
        fields: List[str],
        items_count: int,
        source: str,
        method: str = "auto",
        query: Optional[str] = None,
    ) -> dict:
        record = {
            "id": str(uuid.uuid4()),
            "url": url,
            "name": name,
            "source": source,
            "fields": fields,
            "items_count": items_count,
            "method": method,
            "query": query,
            "created_at": _now_iso(),
        }
        self.history.insert(0, record)
        # Keep last 200
        self.history = self.history[:200]
        self._save()
        return record

    def list_history(self, search: Optional[str] = None) -> List[dict]:
        if not search:
            return list(self.history)
        q = search.lower()
        return [h for h in self.history if q in h.get("name", "").lower() or q in h.get("url", "").lower()]

    def delete_history(self, record_id: str) -> bool:
        before = len(self.history)
        self.history = [h for h in self.history if h["id"] != record_id]
        changed = len(self.history) < before
        if changed:
            self._save()
        return changed

    def get_history(self, record_id: str) -> Optional[dict]:
        return next((h for h in self.history if h["id"] == record_id), None)

    # ── Public APIs ───────────────────────────────────────────────────

    @staticmethod
    def _generate_slug(url: str) -> str:
        """Generate a human-friendly slug from a source URL.

        e.g. https://news.ycombinator.com → hackernews-posts
             https://github.com/trending → github-trending
        """
        try:
            from urllib.parse import urlparse
            parsed = urlparse(url)
            host = parsed.hostname or ""
            path = parsed.path.strip("/")

            # Known site aliases
            _ALIASES = {
                "news.ycombinator.com": "hackernews",
                "ycombinator.com": "hackernews",
                "reddit.com": "reddit",
                "github.com": "github",
                "producthunt.com": "producthunt",
                "dev.to": "devto",
                "medium.com": "medium",
                "bbc.com": "bbc",
                "bbc.co.uk": "bbc",
                "cnn.com": "cnn",
                "techcrunch.com": "techcrunch",
            }

            host_clean = host.replace("www.", "")
            prefix = _ALIASES.get(host_clean) or re.sub(r"\.[a-z]{2,}$", "", host_clean).replace(".", "-")

            # Add path segment for specificity
            if path:
                slug_parts = [p for p in path.split("/") if p and len(p) < 20]
                suffix = "-".join(slug_parts[:2]) if slug_parts else "data"
            else:
                suffix = "data"

            slug = f"{prefix}-{suffix}"
            slug = re.sub(r"[^a-z0-9-]", "-", slug.lower())
            slug = re.sub(r"-+", "-", slug).strip("-")
            return slug[:60]
        except Exception:
            return f"api-{str(uuid.uuid4())[:8]}"

    def publish_api(
        self,
        *,
        url: str,
        fields: List[str],
        items: List[dict],
        name: Optional[str] = None,
        history_id: Optional[str] = None,
    ) -> dict:
        slug = self._generate_slug(url)

        # Ensure unique slug
        base = slug
        counter = 2
        while slug in self.public_apis:
            slug = f"{base}-{counter}"
            counter += 1

        from app.utils.helpers import extract_domain
        record = {
            "id": str(uuid.uuid4()),
            "slug": slug,
            "name": name or slug.replace("-", " ").title(),
            "url": url,
            "source": extract_domain(url),
            "fields": fields,
            "items_count": len(items),
            "items": items,
            "history_id": history_id,
            "created_at": _now_iso(),
            "endpoint": f"/api/public/{slug}",
        }
        self.public_apis[slug] = record
        self._save()
        return record

    def list_public_apis(self) -> List[dict]:
        return list(self.public_apis.values())

    def get_public_api(self, slug: str) -> Optional[dict]:
        return self.public_apis.get(slug)

    def delete_public_api(self, slug: str) -> bool:
        if slug in self.public_apis:
            del self.public_apis[slug]
            self._save()
            return True
        return False

    # ── Metrics ───────────────────────────────────────────────────────

    def get_metrics(self) -> dict:
        return {
            "total_apis": len(self.history),
            "total_public_apis": len(self.public_apis),
            "total_items_extracted": sum(h.get("items_count", 0) for h in self.history),
            "recent_history": self.history[:5],
        }


# Singleton instance
store = _Store()
