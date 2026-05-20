"""Stage 4: Per-track extraction orchestrator (CLAP + BPM + key + duration)."""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

from discogify import config
from discogify.db.access import Database
from discogify.db.models import StageResult

logger = logging.getLogger(__name__)

# Suppress noisy HuggingFace/httpx logs
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("huggingface_hub").setLevel(logging.WARNING)
logging.getLogger("transformers").setLevel(logging.WARNING)


def run(db: Database, *, dry_run: bool = False, limit: Optional[int] = None) -> StageResult:
    """
    For each track with acquire_status='downloaded' and extract_status='pending':
      1. Load MP3 with librosa
      2. Extract CLAP embedding, BPM, key, duration
      3. Write all features to DB in a single transaction
      4. Delete MP3 (or move to done/ if LIFECYCLE_MODE='keep')

    Sets extract_status='extracted' on success, 'failed' on error.
    MP3 is retained on failure for manual inspection.
    """
    result = StageResult()
    tracks = db.get_tracks_by_extract_status("pending", limit=limit)

    if not tracks:
        logger.info("No downloaded tracks pending extraction.")
        return result

    logger.info("Extracting features for %d tracks", len(tracks))

    for track in tracks:
        result.processed += 1
        mp3_path = config.AUDIO_CACHE / "pending" / f"{track.track_id}.mp3"

        if not mp3_path.exists():
            logger.warning("track_id=%d MP3 not found at %s — skipping", track.track_id, mp3_path)
            result.skipped += 1
            continue

        if dry_run:
            logger.info("[dry-run] would extract track_id=%d", track.track_id)
            result.skipped += 1
            continue

        try:
            features = _extract(mp3_path)
            with db.transaction():
                db.set_track_extracted(
                    track.track_id,
                    duration_sec=features["duration_sec"],
                    bpm=features["bpm"],
                    music_key=features["music_key"],
                    embedding=features["embedding"],
                )
            _handle_mp3(mp3_path)
            result.succeeded += 1
            logger.info(
                "track_id=%d extracted — dur=%.1fs bpm=%s key=%s",
                track.track_id,
                features["duration_sec"],
                features["bpm"],
                features["music_key"],
            )
        except Exception as exc:
            err = str(exc)[:200]
            logger.warning("track_id=%d extraction failed: %s", track.track_id, err)
            with db.transaction():
                db.set_track_extract_failed(track.track_id, err)
            result.failed += 1
            result.errors.append((track.track_id, err))

    logger.info("Extraction complete: %s", result)
    return result


_BPM_KEY_SR = 22050   # sufficient for beat/chroma analysis, keeps array ~half the size
_CLAP_SR = 48000      # CLAP was trained at 48kHz


def _extract(mp3_path: Path) -> dict:
    import librosa
    from discogify.extract import clap, bpm as bpm_mod, key as key_mod

    # Load at 22050 Hz — adequate for BPM/key, avoids OOM in STFT
    audio, sr = librosa.load(str(mp3_path), sr=_BPM_KEY_SR, mono=True)
    duration_sec = float(len(audio) / sr)

    # CLAP resamples internally per-chunk to 48kHz
    embedding = clap.embed(audio, sr)
    estimated_bpm = bpm_mod.estimate(audio, sr)
    estimated_key = key_mod.estimate(audio, sr)

    return {
        "duration_sec": duration_sec,
        "bpm": estimated_bpm,
        "music_key": estimated_key,
        "embedding": embedding,
    }


def _handle_mp3(mp3_path: Path) -> None:
    if config.LIFECYCLE_MODE == "keep":
        done_dir = config.AUDIO_CACHE / "done"
        done_dir.mkdir(parents=True, exist_ok=True)
        mp3_path.rename(done_dir / mp3_path.name)
    else:
        mp3_path.unlink()
