"""Dataclasses for all entities crossing module boundaries."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import numpy as np


# ── Pipeline result ────────────────────────────────────────────────────────────

@dataclass
class StageResult:
    """Uniform return type for every pipeline stage's run() function."""
    processed: int = 0
    succeeded: int = 0
    failed: int = 0
    skipped: int = 0
    errors: list[tuple[int, str]] = field(default_factory=list)  # (track_id, msg)

    def __str__(self) -> str:
        return (
            f"processed={self.processed} succeeded={self.succeeded} "
            f"failed={self.failed} skipped={self.skipped}"
        )


# ── Domain entities ────────────────────────────────────────────────────────────

@dataclass
class Release:
    release_id: int
    artist: str
    title: str
    label: Optional[str]
    format: Optional[str]
    year: Optional[int]
    genres: Optional[str]
    styles: Optional[str]
    added_at: Optional[str]
    rating: Optional[int]


@dataclass
class Track:
    track_id: int
    release_id: int
    position: Optional[str]
    title: str
    artist: str
    discogs_duration: Optional[str]

    # acquisition
    youtube_url: Optional[str] = None
    youtube_title: Optional[str] = None
    youtube_duration: Optional[int] = None
    match_confidence: Optional[float] = None
    manual_override: int = 0
    acquire_status: str = "pending"
    acquire_error: Optional[str] = None

    # extraction
    duration_sec: Optional[float] = None
    bpm: Optional[float] = None
    music_key: Optional[str] = None
    embedding: Optional[bytes] = None
    extract_status: str = "pending"
    extract_error: Optional[str] = None


@dataclass
class Web:
    web_id: int
    name: str
    seed_track: Optional[int]
    created_at: str


# ── Similarity results ─────────────────────────────────────────────────────────

@dataclass
class SimilarityResult:
    track_id: int
    release_id: int
    artist: str
    title: str
    position: Optional[str]
    release_title: str
    year: Optional[int]
    label: Optional[str]
    bpm: Optional[float]
    music_key: Optional[str]
    duration_sec: Optional[float]
    youtube_url: Optional[str]
    similarity: float  # cosine similarity 0..1


# ── Embedding helpers ──────────────────────────────────────────────────────────

def embedding_to_blob(arr: np.ndarray) -> bytes:
    """Convert a float32 numpy array to raw bytes for SQLite BLOB storage."""
    return arr.astype(np.float32).tobytes()


def blob_to_embedding(blob: bytes) -> np.ndarray:
    """Reconstruct a float32 numpy array from a SQLite BLOB."""
    return np.frombuffer(blob, dtype=np.float32)
