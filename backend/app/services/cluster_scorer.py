"""
cluster_scorer.py
─────────────────
Advanced cluster scoring algorithm that ranks candidate DOM clusters
based on multiple structural heuristics.

Scoring dimensions
──────────────────
* node_count       – larger clusters are more likely the main content list
* text_density     – items with meaningful text are preferred
* heading_presence – items containing headings are valued higher
* image_presence   – visual content indicators (e.g. product/article cards)
* link_presence    – clickable / navigable items
* depth_score      – prefer mid-depth nodes (not too shallow / too deep)
* class_quality    – names like "card", "item", "product" are good signals
"""

from __future__ import annotations

import logging
import re
from collections import defaultdict
from typing import Dict, List, Optional, Tuple

from bs4 import Tag

logger = logging.getLogger(__name__)

# Minimum members per cluster
_MIN_CLUSTER: int = 3

# Patterns in class/id names that strongly suggest rich content blocks
_GOOD_CLASS_RE = re.compile(
    r"\b(card|item|product|article|post|entry|result|listing|row|tile|feature|story|thread|news|blog|feed|review|comment)\b",
    re.IGNORECASE,
)

# Patterns that suggest noisy / navigational containers
_BAD_CLASS_RE = re.compile(
    r"\b(nav|menu|footer|header|sidebar|breadcrumb|pagination|ad|banner|promo|social|share|comment-?form|widget)\b",
    re.IGNORECASE,
)


def _cluster_fingerprint(tag: Tag) -> str:
    """Build a structural fingerprint that captures tag + sorted classes + parent context."""
    classes = sorted(tag.get("class", []))
    base = f"{tag.name}.{'.'.join(classes)}" if classes else tag.name

    if not classes and isinstance(tag.parent, Tag):
        parent_classes = sorted(tag.parent.get("class", []))
        parent_sig = (
            f"{tag.parent.name}.{'.'.join(parent_classes)}"
            if parent_classes
            else tag.parent.name
        )
        return f"{parent_sig}>{base}"

    return base


def _score_cluster(tags: List[Tag], sig: str) -> float:
    """Compute a composite score for a cluster.

    Parameters
    ----------
    tags  : tags in the cluster
    sig   : fingerprint string (used for class quality checks)

    Returns
    -------
    float  – higher is better
    """
    n = len(tags)
    if n < _MIN_CLUSTER:
        return 0.0

    # 1. Node count score – logarithmic to avoid huge pages dominating
    count_score = min(n / 20.0, 1.0)

    # 2. Text density – average text length per item
    total_text = sum(len(t.get_text(strip=True)) for t in tags)
    avg_text = total_text / n
    text_score = min(avg_text / 200.0, 1.0)

    # 3. Heading presence – fraction of items containing a heading
    heading_count = sum(1 for t in tags if t.find(["h1", "h2", "h3", "h4", "h5", "h6"]))
    heading_score = heading_count / n

    # 4. Image presence
    image_count = sum(1 for t in tags if t.find("img"))
    image_score = image_count / n

    # 5. Link presence
    link_count = sum(1 for t in tags if t.find("a", href=True))
    link_score = link_count / n

    # 6. Class quality from sig string
    class_bonus = 0.3 if _GOOD_CLASS_RE.search(sig) else 0.0
    class_malus = -0.5 if _BAD_CLASS_RE.search(sig) else 0.0

    # 7. Variety – items should not all have identical text (navigation items do)
    unique_texts = len({t.get_text(strip=True)[:40] for t in tags})
    variety_score = min(unique_texts / n, 1.0)

    # Composite – weighted sum
    score = (
        count_score   * 0.20
        + text_score  * 0.20
        + heading_score * 0.15
        + image_score   * 0.10
        + link_score    * 0.10
        + variety_score * 0.15
        + class_bonus
        + class_malus
    )

    logger.debug(
        "Cluster '%s' n=%d score=%.3f "
        "(cnt=%.2f txt=%.2f h=%.2f img=%.2f lnk=%.2f var=%.2f cls=%+.2f)",
        sig, n, score,
        count_score, text_score, heading_score, image_score,
        link_score, variety_score, class_bonus + class_malus,
    )
    return score


def detect_best_cluster(
    candidates: List[Tag],
    min_cluster_size: int = _MIN_CLUSTER,
    top_k: int = 1,
) -> List[Tuple[str, List[Tag], float]]:
    """Detect and rank the best repeating-block clusters.

    This is a drop-in replacement or complement to the simpler
    ``detect_repeating_blocks`` from ``pattern_detector``.

    Parameters
    ----------
    candidates:
        Candidate elements from ``dom_parser.get_candidate_elements``.
    min_cluster_size:
        Clusters smaller than this are discarded.
    top_k:
        Return the top *k* clusters (sorted by score descending).

    Returns
    -------
    list[tuple[str, list[Tag], float]]
        Each entry is ``(signature, tags, score)``.
        Returns empty list if no qualifying cluster is found.
    """
    groups: Dict[str, List[Tag]] = defaultdict(list)
    for tag in candidates:
        sig = _cluster_fingerprint(tag)
        groups[sig].append(tag)

    qualifying = {
        sig: tags
        for sig, tags in groups.items()
        if len(tags) >= min_cluster_size
    }

    if not qualifying:
        logger.warning("No cluster with ≥ %d items found", min_cluster_size)
        return []

    scored: List[Tuple[str, List[Tag], float]] = [
        (sig, tags, _score_cluster(tags, sig))
        for sig, tags in qualifying.items()
    ]

    # Filter out zero-score clusters (flagged bad)
    scored = [(s, t, sc) for s, t, sc in scored if sc > 0]

    scored.sort(key=lambda x: x[2], reverse=True)

    if scored:
        best = scored[0]
        logger.info(
            "Best cluster: '%s' n=%d score=%.3f",
            best[0], len(best[1]), best[2],
        )

    return scored[:top_k]


def get_detection_diagnostics(
    candidates: List[Tag],
    min_cluster_size: int = _MIN_CLUSTER,
) -> Dict:
    """Return diagnostic information about all clusters found.

    Useful for the debug log panel in the frontend.
    """
    groups: Dict[str, List[Tag]] = defaultdict(list)
    for tag in candidates:
        sig = _cluster_fingerprint(tag)
        groups[sig].append(tag)

    qualifying = {
        sig: tags
        for sig, tags in groups.items()
        if len(tags) >= min_cluster_size
    }

    cluster_info = []
    for sig, tags in qualifying.items():
        score = _score_cluster(tags, sig)
        cluster_info.append({
            "signature": sig,
            "count": len(tags),
            "score": round(score, 3),
            "has_headings": any(t.find(["h1", "h2", "h3", "h4"]) for t in tags[:5]),
            "has_images": any(t.find("img") for t in tags[:5]),
            "has_links": any(t.find("a", href=True) for t in tags[:5]),
        })

    cluster_info.sort(key=lambda x: x["score"], reverse=True)

    return {
        "total_candidates": len(candidates),
        "total_clusters": len(groups),
        "qualifying_clusters": len(qualifying),
        "clusters": cluster_info[:10],  # Top 10 for display
    }
