"""SQLite access layer — all reads and writes go through here."""
from __future__ import annotations

import logging
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Generator, Optional

import numpy as np

from discogify.db.models import (
    Release,
    SimilarityResult,
    Track,
    Web,
    blob_to_embedding,
    embedding_to_blob,
)

logger = logging.getLogger(__name__)

_SCHEMA_PATH = Path(__file__).parent / "schema.sql"


class Database:
    """
    Thin wrapper around a SQLite connection.

    Usage:
        db = Database(path)
        with db.transaction():
            db.upsert_release(release)
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._apply_schema()
        logger.info("Database opened at %s", path)

    # ── Schema ─────────────────────────────────────────────────────────────────

    def _apply_schema(self) -> None:
        sql = _SCHEMA_PATH.read_text()
        self._conn.executescript(sql)
        self._conn.commit()

    # ── Transaction context manager ────────────────────────────────────────────

    @contextmanager
    def transaction(self) -> Generator[sqlite3.Connection, None, None]:
        """Yields the raw connection inside a BEGIN/COMMIT block."""
        try:
            yield self._conn
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise

    # ── Releases ───────────────────────────────────────────────────────────────

    def upsert_release(self, r: Release) -> None:
        """Insert release if not present; never overwrites existing rows."""
        self._conn.execute(
            """
            INSERT OR IGNORE INTO releases
                (release_id, artist, title, label, format, year, genres, styles, added_at, rating)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (r.release_id, r.artist, r.title, r.label, r.format,
             r.year, r.genres, r.styles, r.added_at, r.rating),
        )

    def get_release_labels(self) -> dict[int, Optional[str]]:
        """Return a {release_id: label} mapping for all releases."""
        rows = self._conn.execute("SELECT release_id, label FROM releases").fetchall()
        return {r["release_id"]: r["label"] for r in rows}

    def release_exists(self, release_id: int) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM releases WHERE release_id = ?", (release_id,)
        ).fetchone()
        return row is not None

    # ── Tracks ─────────────────────────────────────────────────────────────────

    def insert_track(self, t: Track) -> int:
        """Insert a new track row; returns the assigned track_id."""
        cur = self._conn.execute(
            """
            INSERT INTO tracks
                (release_id, position, title, artist, discogs_duration,
                 acquire_status, extract_status)
            VALUES (?, ?, ?, ?, ?, 'pending', 'pending')
            """,
            (t.release_id, t.position, t.title, t.artist, t.discogs_duration),
        )
        return cur.lastrowid  # type: ignore[return-value]

    def track_exists(self, release_id: int, position: Optional[str], title: str) -> bool:
        row = self._conn.execute(
            "SELECT 1 FROM tracks WHERE release_id = ? AND COALESCE(position,'') = COALESCE(?,'') AND title = ?",
            (release_id, position, title),
        ).fetchone()
        return row is not None

    def get_tracks_by_acquire_status(self, status: str, limit: Optional[int] = None) -> list[Track]:
        sql = "SELECT * FROM tracks WHERE acquire_status = ? ORDER BY track_id"
        params: tuple[Any, ...] = (status,)
        if limit is not None:
            sql += " LIMIT ?"
            params = (status, limit)
        rows = self._conn.execute(sql, params).fetchall()
        return [_row_to_track(r) for r in rows]

    def get_tracks_by_extract_status(self, status: str, limit: Optional[int] = None) -> list[Track]:
        sql = (
            "SELECT * FROM tracks "
            "WHERE acquire_status = 'downloaded' AND extract_status = ? "
            "ORDER BY track_id"
        )
        params: tuple[Any, ...] = (status,)
        if limit is not None:
            sql += " LIMIT ?"
            params = (status, limit)
        rows = self._conn.execute(sql, params).fetchall()
        return [_row_to_track(r) for r in rows]

    def get_track(self, track_id: int) -> Optional[Track]:
        row = self._conn.execute(
            "SELECT * FROM tracks WHERE track_id = ?", (track_id,)
        ).fetchone()
        return _row_to_track(row) if row else None

    # ── Acquire-stage writes ───────────────────────────────────────────────────

    def set_track_resolved(
        self,
        track_id: int,
        *,
        youtube_url: str,
        youtube_title: str,
        youtube_duration: Optional[int],
        match_confidence: float,
    ) -> None:
        self._conn.execute(
            """
            UPDATE tracks SET
                youtube_url = ?, youtube_title = ?, youtube_duration = ?,
                match_confidence = ?, acquire_status = 'resolved',
                acquire_error = NULL, updated_at = CURRENT_TIMESTAMP
            WHERE track_id = ?
            """,
            (youtube_url, youtube_title, youtube_duration, match_confidence, track_id),
        )

    def set_track_downloaded(self, track_id: int) -> None:
        self._conn.execute(
            """
            UPDATE tracks SET acquire_status = 'downloaded', updated_at = CURRENT_TIMESTAMP
            WHERE track_id = ?
            """,
            (track_id,),
        )

    def set_track_acquire_failed(self, track_id: int, error: str) -> None:
        self._conn.execute(
            """
            UPDATE tracks SET acquire_status = 'failed', acquire_error = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE track_id = ?
            """,
            (error, track_id),
        )

    def set_track_youtube_url(self, track_id: int, url: str, title: Optional[str] = None) -> None:
        """Manual override — resets to resolved so download will re-run."""
        self._conn.execute(
            """
            UPDATE tracks SET
                youtube_url = ?, youtube_title = ?, manual_override = 1,
                acquire_status = 'resolved', acquire_error = NULL,
                updated_at = CURRENT_TIMESTAMP
            WHERE track_id = ?
            """,
            (url, title, track_id),
        )

    def clear_track_youtube_url(self, track_id: int) -> None:
        """Remove a YouTube match and reset the track to pending for re-search."""
        self._conn.execute(
            """
            UPDATE tracks SET
                youtube_url = NULL, youtube_title = NULL, youtube_duration = NULL,
                match_confidence = NULL, manual_override = 0,
                acquire_status = 'pending', acquire_error = NULL,
                updated_at = CURRENT_TIMESTAMP
            WHERE track_id = ?
            """,
            (track_id,),
        )

    # ── Extract-stage writes ───────────────────────────────────────────────────

    def set_track_extracted(
        self,
        track_id: int,
        *,
        duration_sec: float,
        bpm: Optional[float],
        music_key: Optional[str],
        embedding: np.ndarray,
    ) -> None:
        self._conn.execute(
            """
            UPDATE tracks SET
                duration_sec = ?, bpm = ?, music_key = ?, embedding = ?,
                extract_status = 'extracted', extract_error = NULL,
                updated_at = CURRENT_TIMESTAMP
            WHERE track_id = ?
            """,
            (duration_sec, bpm, music_key, embedding_to_blob(embedding), track_id),
        )

    def set_track_extract_failed(self, track_id: int, error: str) -> None:
        self._conn.execute(
            """
            UPDATE tracks SET extract_status = 'failed', extract_error = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE track_id = ?
            """,
            (error, track_id),
        )

    # ── Similarity helpers ─────────────────────────────────────────────────────

    def load_embeddings(self) -> tuple[np.ndarray, list[int]]:
        """
        Load all extracted embeddings into memory.

        Returns:
            matrix: (N, 512) float32 array, L2-normalised
            track_ids: list of track_id values in the same row order
        """
        rows = self._conn.execute(
            "SELECT track_id, embedding FROM tracks WHERE extract_status = 'extracted' AND embedding IS NOT NULL"
        ).fetchall()
        if not rows:
            return np.empty((0, 512), dtype=np.float32), []

        track_ids = [r["track_id"] for r in rows]
        matrix = np.stack([blob_to_embedding(r["embedding"]) for r in rows])
        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
        norms = np.where(norms == 0, 1.0, norms)  # avoid div-by-zero
        return (matrix / norms).astype(np.float32), track_ids

    def get_tracks_with_metadata(self, track_ids: list[int]) -> list[dict[str, Any]]:
        """Fetch track + release metadata for a list of track_ids."""
        placeholders = ",".join("?" * len(track_ids))
        rows = self._conn.execute(
            f"""
            SELECT t.track_id, t.release_id, t.artist, t.title, t.position,
                   t.bpm, t.music_key, t.duration_sec, t.youtube_url,
                   r.title AS release_title, r.year, r.label
            FROM tracks t
            JOIN releases r USING (release_id)
            WHERE t.track_id IN ({placeholders})
            """,
            track_ids,
        ).fetchall()
        return [dict(r) for r in rows]

    def get_tracks_with_youtube_url(
        self,
        limit: Optional[int] = None,
        genre: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        """Return all tracks that have a youtube_url, ordered by track_id.

        Args:
            genre: if provided, only return tracks whose release genre contains this string
                   (case-insensitive substring match, e.g. 'Electronic')
        """
        params: list[Any] = []
        sql = (
            "SELECT t.track_id, t.youtube_url FROM tracks t "
            "JOIN releases r USING (release_id) "
            "WHERE t.youtube_url IS NOT NULL AND t.acquire_status != 'failed'"
        )
        if genre:
            sql += " AND LOWER(r.genres) LIKE ?"
            params.append(f"%{genre.lower()}%")
        sql += " ORDER BY t.track_id"
        if limit is not None:
            sql += " LIMIT ?"
            params.append(limit)
        rows = self._conn.execute(sql, tuple(params)).fetchall()
        return [dict(r) for r in rows]

    def get_dashboard_tracks(self) -> list[dict[str, Any]]:
        """
        Full track list joined with release metadata for the dashboard UI.
        Returns one dict per track, ordered by track_id.
        """
        rows = self._conn.execute(
            """
            SELECT
                t.track_id, t.release_id, t.position,
                t.artist, t.title,
                r.title  AS release_title,
                r.label,
                t.discogs_duration,
                t.acquire_status,
                t.match_confidence,
                t.youtube_url,
                t.youtube_title,
                t.youtube_duration,
                t.manual_override,
                t.acquire_error,
                t.extract_status,
                t.extract_error,
                t.bpm,
                t.music_key
            FROM tracks t
            JOIN releases r USING (release_id)
            ORDER BY t.track_id
            """
        ).fetchall()
        return [dict(r) for r in rows]

    # ── Status counters ────────────────────────────────────────────────────────

    def status_summary(self) -> dict[str, int]:
        """Return counts grouped by acquire_status and extract_status."""
        summary: dict[str, int] = {}
        for row in self._conn.execute(
            "SELECT acquire_status, COUNT(*) as n FROM tracks GROUP BY acquire_status"
        ):
            summary[f"acquire_{row['acquire_status']}"] = row["n"]
        for row in self._conn.execute(
            "SELECT extract_status, COUNT(*) as n FROM tracks GROUP BY extract_status"
        ):
            summary[f"extract_{row['extract_status']}"] = row["n"]
        summary["releases"] = self._conn.execute("SELECT COUNT(*) FROM releases").fetchone()[0]
        summary["tracks"] = self._conn.execute("SELECT COUNT(*) FROM tracks").fetchone()[0]
        return summary

    def reset_failed(self) -> int:
        """Re-queue all failed tracks as pending. Returns count of rows reset."""
        cur = self._conn.execute(
            "UPDATE tracks SET acquire_status = 'pending', acquire_error = NULL "
            "WHERE acquire_status = 'failed'"
        )
        self._conn.commit()
        return cur.rowcount

    def reset_download_failed(self) -> int:
        """Re-queue failed tracks that have a youtube_url back to resolved for re-download."""
        cur = self._conn.execute(
            "UPDATE tracks SET acquire_status = 'resolved', acquire_error = NULL "
            "WHERE acquire_status = 'failed' AND youtube_url IS NOT NULL"
        )
        self._conn.commit()
        return cur.rowcount

    def reset_extract_failed(self) -> int:
        """Re-queue extract-failed tracks back to pending for re-extraction."""
        cur = self._conn.execute(
            "UPDATE tracks SET extract_status = 'pending', extract_error = NULL "
            "WHERE extract_status = 'failed'"
        )
        self._conn.commit()
        return cur.rowcount

    # ── Webs ───────────────────────────────────────────────────────────────────

    def create_web(self, name: str, seed_track_id: Optional[int] = None) -> int:
        cur = self._conn.execute(
            "INSERT INTO webs (name, seed_track) VALUES (?, ?)",
            (name, seed_track_id),
        )
        self._conn.commit()
        return cur.lastrowid  # type: ignore[return-value]

    def add_track_to_web(self, web_id: int, track_id: int, weight: float = 1.0) -> None:
        self._conn.execute(
            "INSERT OR IGNORE INTO web_tracks (web_id, track_id, weight) VALUES (?, ?, ?)",
            (web_id, track_id, weight),
        )
        self._conn.commit()

    def get_web_track_ids(self, web_id: int) -> list[int]:
        rows = self._conn.execute(
            "SELECT track_id FROM web_tracks WHERE web_id = ?", (web_id,)
        ).fetchall()
        return [r["track_id"] for r in rows]

    def list_webs(self) -> list[Web]:
        rows = self._conn.execute("SELECT * FROM webs ORDER BY created_at DESC").fetchall()
        return [Web(r["web_id"], r["name"], r["seed_track"], r["created_at"]) for r in rows]

    # ── Lifecycle ──────────────────────────────────────────────────────────────

    def close(self) -> None:
        self._conn.close()


# ── Private helpers ────────────────────────────────────────────────────────────

def _row_to_track(row: sqlite3.Row) -> Track:
    return Track(
        track_id=row["track_id"],
        release_id=row["release_id"],
        position=row["position"],
        title=row["title"],
        artist=row["artist"],
        discogs_duration=row["discogs_duration"],
        youtube_url=row["youtube_url"],
        youtube_title=row["youtube_title"],
        youtube_duration=row["youtube_duration"],
        match_confidence=row["match_confidence"],
        manual_override=row["manual_override"],
        acquire_status=row["acquire_status"],
        acquire_error=row["acquire_error"],
        duration_sec=row["duration_sec"],
        bpm=row["bpm"],
        music_key=row["music_key"],
        embedding=bytes(row["embedding"]) if row["embedding"] else None,
        extract_status=row["extract_status"],
        extract_error=row["extract_error"],
    )
