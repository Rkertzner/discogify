"""Centroid-based similarity query for multi-track Webs."""
from __future__ import annotations

import logging
from typing import Optional

import numpy as np

from discogify.db.access import Database
from discogify.db.models import SimilarityResult

logger = logging.getLogger(__name__)


def centroid_query(
    db: Database,
    track_ids: list[int],
    *,
    weights: Optional[list[float]] = None,
    top_k: int = 50,
    exclude_seeds: bool = True,
) -> list[SimilarityResult]:
    """
    Compute the weighted centroid of the given tracks and return the most similar
    tracks in the collection.

    Args:
        db: open Database instance
        track_ids: seed tracks whose embeddings form the centroid
        weights: per-track weights (uniform if None)
        top_k: number of results to return
        exclude_seeds: if True, seed tracks are excluded from results

    Returns:
        Ranked list of SimilarityResult ordered by descending cosine similarity.
    """
    raise NotImplementedError("Phase 6 not yet implemented")
