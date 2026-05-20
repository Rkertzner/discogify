"""1-to-many cosine similarity query against the full embedding store."""
from __future__ import annotations

import logging
from typing import Optional

import numpy as np

from discogify.db.access import Database
from discogify.db.models import SimilarityResult

logger = logging.getLogger(__name__)


def similar_to_track(
    db: Database,
    track_id: int,
    *,
    top_k: int = 50,
    bpm_range: Optional[tuple[float, float]] = None,
    keys: Optional[list[str]] = None,
) -> list[SimilarityResult]:
    """
    Return the top-K most similar tracks to the given seed track.

    Args:
        db: open Database instance (embeddings loaded from DB)
        track_id: seed track
        top_k: number of results to return
        bpm_range: optional (min_bpm, max_bpm) post-filter
        keys: optional list of key strings to restrict results

    Returns:
        Ranked list of SimilarityResult, excluding the seed track itself.
    """
    raise NotImplementedError("Phase 6 not yet implemented")
