"""Stage 1: Parse Discogs collection JSON and populate releases + tracks tables."""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Optional

from discogify import config
from discogify.db.access import Database
from discogify.db.models import Release, StageResult, Track

logger = logging.getLogger(__name__)


def run(
    db: Database,
    *,
    json_path: Path = config.JSON_PATH,
    dry_run: bool = False,
    limit: Optional[int] = None,
) -> StageResult:
    """
    Parse collection_cache.json and upsert into releases + tracks.

    Idempotent: releases already in the DB are skipped; tracks are only inserted
    if their (release_id, position, title) triple doesn't already exist.
    """
    result = StageResult()

    if not json_path.exists():
        raise FileNotFoundError(f"Collection JSON not found: {json_path}")

    data = json.loads(json_path.read_text(encoding="utf-8"))
    collection: list[dict[str, Any]] = data["collection"]
    if limit is not None:
        collection = collection[:limit]

    logger.info("Ingesting %d releases from %s", len(collection), json_path)

    for entry in collection:
        release_id = int(entry["release_id"])
        result.processed += 1

        try:
            release = Release(
                release_id=release_id,
                artist=str(entry.get("artist", "")),
                title=str(entry.get("title", "")),
                label=entry.get("label") or None,
                format=entry.get("format") or None,
                year=_int_or_none(entry.get("year")),
                genres=entry.get("genres") or None,
                styles=entry.get("styles") or None,
                added_at=entry.get("added") or None,
                rating=_int_or_none(entry.get("rating")),
            )

            raw_tracklist = entry.get("tracklist") or []
            if not raw_tracklist:
                logger.warning("release_id=%d has empty tracklist, skipping tracks", release_id)
                if not dry_run:
                    with db.transaction():
                        db.upsert_release(release)
                result.skipped += 1
                continue

            tracks = _parse_tracklist(release_id, raw_tracklist, release.artist)
            if not tracks:
                logger.warning("release_id=%d tracklist parsed to zero tracks", release_id)
                if not dry_run:
                    with db.transaction():
                        db.upsert_release(release)
                result.skipped += 1
                continue

            if not dry_run:
                with db.transaction():
                    db.upsert_release(release)
                    for track in tracks:
                        if not db.track_exists(release_id, track.position, track.title):
                            db.insert_track(track)

            result.succeeded += 1

        except Exception as exc:
            logger.error("release_id=%d ingest failed: %s", release_id, exc, exc_info=True)
            result.failed += 1
            result.errors.append((release_id, str(exc)))

    logger.info("Ingest complete: %s", result)
    return result


# ── Helpers ────────────────────────────────────────────────────────────────────

def _parse_tracklist(
    release_id: int,
    entries: list[dict[str, Any]],
    release_artist: str,
) -> list[Track]:
    tracks = []
    for entry in entries:
        title = str(entry.get("title", "")).strip()
        if not title:
            continue
        artist = str(entry.get("artists", release_artist)).strip() or release_artist
        duration = str(entry.get("duration", "")).strip() or None
        position = str(entry.get("position", "")).strip() or None

        tracks.append(Track(
            track_id=0,  # assigned by DB autoincrement
            release_id=release_id,
            position=position,
            title=title,
            artist=artist,
            discogs_duration=duration,
        ))
    return tracks


def _int_or_none(val: object) -> Optional[int]:
    if val is None:
        return None
    try:
        return int(val)
    except (ValueError, TypeError):
        return None
