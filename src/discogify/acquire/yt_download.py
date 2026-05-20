"""Stage 3: yt-dlp wrapper — download resolved tracks to audio_cache/pending/."""
from __future__ import annotations

import logging
import random
import time
import urllib.parse
from pathlib import Path
from typing import Optional

from discogify import config
from discogify.db.access import Database
from discogify.db.models import StageResult

logger = logging.getLogger(__name__)

# Delay between downloads (seconds) to avoid rate-limiting
_DELAY_SEC = (8.0, 15.0)


def run(db: Database, *, dry_run: bool = False, limit: Optional[int] = None) -> StageResult:
    """
    For each track with acquire_status='resolved', download audio via yt-dlp.

    Output: audio_cache/pending/{track_id}.mp3
    Sets acquire_status='downloaded' on success, 'failed' on error.
    """
    result = StageResult()
    tracks = db.get_tracks_by_acquire_status("resolved", limit=limit)

    if not tracks:
        logger.info("No resolved tracks to download.")
        return result

    pending_dir = config.AUDIO_CACHE / "pending"
    pending_dir.mkdir(parents=True, exist_ok=True)

    logger.info("Downloading %d resolved tracks", len(tracks))

    for i, track in enumerate(tracks):
        result.processed += 1
        out_path = pending_dir / f"{track.track_id}.mp3"

        if out_path.exists():
            logger.info("track_id=%d already on disk, marking downloaded", track.track_id)
            if not dry_run:
                with db.transaction():
                    db.set_track_downloaded(track.track_id)
            result.succeeded += 1
            continue

        # Strip playlist/radio params — use clean watch?v=ID only
        clean_url = _clean_url(track.youtube_url)

        if dry_run:
            logger.info("[dry-run] would download track_id=%d url=%s", track.track_id, clean_url)
            result.skipped += 1
            continue

        logger.info("track_id=%d downloading %s", track.track_id, clean_url)
        try:
            _download(clean_url, out_path)
            with db.transaction():
                db.set_track_downloaded(track.track_id)
            result.succeeded += 1
            logger.info("track_id=%d downloaded → %s", track.track_id, out_path.name)
        except Exception as exc:
            err = str(exc)[:200]
            logger.warning("track_id=%d download failed: %s", track.track_id, err)
            with db.transaction():
                db.set_track_acquire_failed(track.track_id, err)
            result.failed += 1
            result.errors.append((track.track_id, err))

        # Rate-limit delay between every request (skip after last track)
        if i < len(tracks) - 1:
            delay = random.uniform(*_DELAY_SEC)
            logger.debug("Sleeping %.1fs before next download", delay)
            time.sleep(delay)

    logger.info("Download complete: %s", result)
    return result


def _clean_url(url: str) -> str:
    """Strip playlist/radio/autoplay params, returning a clean watch?v=ID URL."""
    parsed = urllib.parse.urlparse(url)
    qs = urllib.parse.parse_qs(parsed.query)
    video_id = qs.get("v", [None])[0]
    if video_id:
        return f"https://www.youtube.com/watch?v={video_id}"
    return url  # fallback: use as-is


def _download(url: str, out_path: Path) -> None:
    """Download audio from a YouTube URL to out_path as MP3."""
    import yt_dlp

    ydl_opts = {
        "format": "bestaudio/best",
        "outtmpl": str(out_path.with_suffix("")),  # yt-dlp appends extension
        "postprocessors": [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "192",
        }],
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "sleep_interval": 3,
        "max_sleep_interval": 6,
    }

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.download([url])
