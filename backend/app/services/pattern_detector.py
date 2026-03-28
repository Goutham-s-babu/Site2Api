"""
pattern_detector.py
───────────────────
Detects repeating DOM structures by grouping candidate elements according
to their *signature* (tag name + sorted class list + parent context) and
returning the cluster with the highest number of siblings.

Algorithm
---------
1. Receive a list of candidate ``Tag`` elements from ``dom_parser``.
2. Build a *signature* for every element: ``"parent_tag > tag.class1.class2"``
   or simply ``"tag.class1.class2"`` for elements with classes.
3. Group elements by signature.
4. Discard groups with fewer than ``min_cluster_size`` members.
5. Return the group with the most members (the dominant repeating block).
"""

from __future__ import annotations

import logging
from collections import defaultdict
from typing import Dict, List, Optional, Tuple

from bs4 import Tag

logger = logging.getLogger(__name__)

# Minimum number of elements that must share the same signature to qualify.
_MIN_CLUSTER_SIZE: int = 3


def _signature(tag: Tag) -> str:
    """Build a dot-delimited signature string from *tag*.

    For tagged elements with classes:
        ``<div class="card featured">`` → ``"div.card.featured"``
    For classless elements, include parent context to reduce false grouping:
        ``<tbody> > <tr>`` → ``"tbody>tr"``
    """
    classes = sorted(tag.get("class", []))
    base = f"{tag.name}.{'.'.join(classes)}" if classes else tag.name

    # For classless elements, add parent tag context to distinguish
    # e.g. <tbody><tr> data rows from <thead><tr> header rows.
    if not classes and tag.parent and isinstance(tag.parent, Tag):
        parent_classes = sorted(tag.parent.get("class", []))
        if parent_classes:
            parent_sig = f"{tag.parent.name}.{'.'.join(parent_classes)}"
        else:
            parent_sig = tag.parent.name
        return f"{parent_sig}>{base}"

    return base


def detect_repeating_blocks(
    candidates: List[Tag],
    *,
    min_cluster_size: int = _MIN_CLUSTER_SIZE,
) -> Tuple[Optional[str], List[Tag]]:
    """Detect the dominant repeating block among *candidates*.

    Parameters
    ----------
    candidates:
        Candidate elements produced by :func:`dom_parser.get_candidate_elements`.
    min_cluster_size:
        A cluster must have at least this many members to be considered.

    Returns
    -------
    tuple[str | None, list[Tag]]
        A 2-tuple of ``(winning_signature, list_of_matching_tags)``.
        Returns ``(None, [])`` when no qualifying cluster is found.
    """
    groups: Dict[str, List[Tag]] = defaultdict(list)

    for tag in candidates:
        sig = _signature(tag)
        groups[sig].append(tag)

    # Filter out small clusters and noise.
    qualifying = {
        sig: tags
        for sig, tags in groups.items()
        if len(tags) >= min_cluster_size
    }

    if not qualifying:
        logger.warning("No repeating block detected (min_cluster_size=%d)", min_cluster_size)
        return None, []

    # Pick the cluster with the most members.
    best_sig = max(qualifying, key=lambda s: len(qualifying[s]))
    best_tags = qualifying[best_sig]

    logger.info(
        "Detected repeating block: '%s' (%d elements)",
        best_sig,
        len(best_tags),
    )
    return best_sig, best_tags
