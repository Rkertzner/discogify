how"""Stage 2: Headless Playwright YouTube search → resolve youtube_url per track."""
from __future__ import annotations

import logging
import random
import time
import urllib.parse
from dataclasses import dataclass
from typing import Optional

from playwright.sync_api import Page, sync_playwright

from discogify import config
from discogify.acquire.query_builder import build_queries
from discogify.db.access import Database
from discogify.db.models import StageResult, Track

logger = logging.getLogger(__name__)

_YT_SEARCH_URL = "https://www.youtube.com/results?search_query={query}"


@dataclass
class _SearchHit:
    url: str
    title: str
    duration_sec: Optional[int]


# ── Public stage entry point ───────────────────────────────────────────────────

def run(db: Database, *, dry_run: bool = False, limit: Optional[int] = None) -> StageResult:
    """
    For each track with acquire_status='pending', search YouTube and populate
    youtube_url, youtube_title, youtube_duration, match_confidence.

    Uses a single browser session across all tracks.
    Sets acquire_status='resolved' on success, 'failed' on exhausted fallbacks.
    """
    result = StageResult()
    tracks = db.get_tracks_by_acquire_status("pending", limit=limit)

    if not tracks:
        logger.info("No pending tracks to search.")
        return result

    label_map = db.get_release_labels()
    logger.info("Searching YouTube for %d pending tracks", len(tracks))

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        ctx = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            )
        )
        page = ctx.new_page()
        page.set_default_timeout(15_000)

        try:
            for track in tracks:
                result.processed += 1
                label = label_map.get(track.release_id)
                _process_track(db, page, track, label, result, dry_run)
        finally:
            browser.close()

    logger.info("Search complete: %s", result)
    return result


# ── Per-track logic ────────────────────────────────────────────────────────────

def _process_track(
    db: Database,
    page: Page,
    track: Track,
    label: Optional[str],
    result: StageResult,
    dry_run: bool,
) -> None:
    queries = build_queries(track, label)
    hit: Optional[_SearchHit] = None

    for query in queries:
        try:
            hit = _search_youtube(page, query)
            if hit:
                break
        except Exception as exc:
            logger.warning("track_id=%d query=%r search error: %s", track.track_id, query, exc)
        finally:
            _rate_limit()

    if hit is None:
        logger.warning("track_id=%d no result found after all fallbacks", track.track_id)
        result.failed += 1
        result.errors.append((track.track_id, "no YouTube result found"))
        if not dry_run:
            with db.transaction():
                db.set_track_acquire_failed(track.track_id, "no YouTube result found")
        return

    confidence = _score_confidence(track, hit.title, track.discogs_duration, hit.duration_sec)
    logger.info(
        "track_id=%d confidence=%.2f url=%s title=%r",
        track.track_id, confidence, hit.url, hit.title,
    )
    result.succeeded += 1

    if not dry_run:
        with db.transaction():
            db.set_track_resolved(
                track.track_id,
                youtube_url=hit.url,
                youtube_title=hit.title,
                youtube_duration=hit.duration_sec,
                match_confidence=confidence,
            )


# ── Playwright scraping ────────────────────────────────────────────────────────

def _search_youtube(page: Page, query: str) -> Optional[_SearchHit]:
    """Navigate to YT search and return the first non-Shorts video result."""
    url = _YT_SEARCH_URL.format(query=urllib.parse.quote_plus(query))
    page.goto(url, wait_until="domcontentloaded")

    # Wait for at least one video renderer to appear
    page.wait_for_selector("ytd-video-renderer", timeout=12_000)

    renderers = page.query_selector_all("ytd-video-renderer")
    for renderer in renderers:
        link_el = renderer.query_selector("a#video-title")
        if link_el is None:
            continue

        href = link_el.get_attribute("href") or ""
        if "/shorts/" in href:
            continue
        if not href.startswith("/watch"):
            continue

        qs = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
        video_id = qs.get("v", [None])[0]
        if not video_id:
            continue
        video_url = f"https://www.youtube.com/watch?v={video_id}"
        title = (link_el.get_attribute("title") or link_el.inner_text()).strip()

        duration_sec = _extract_duration(renderer)
        return _SearchHit(url=video_url, title=title, duration_sec=duration_sec)

    return None


def _extract_duration(renderer: object) -> Optional[int]:
    """Extract video duration in seconds from a ytd-video-renderer element."""
    # Query the overlay element directly — its inner_text() gives "5:32" or "1:23:45"
    el = renderer.query_selector(  # type: ignore[attr-defined]
        "ytd-thumbnail-overlay-time-status-renderer"
    )
    if el is None:
        return None
    text = el.inner_text().strip()
    return _parse_duration_str(text)


# ── Confidence scoring ─────────────────────────────────────────────────────────

def _score_confidence(
    track: Track,
    yt_title: str,
    discogs_duration: Optional[str],
    yt_duration_sec: Optional[int],
) -> float:
    """
    Score how well the YouTube result matches the expected track.

    Primary signal: does the YT title contain the artist name and/or track title?
      - Both present → 1.0
      - One present  → 0.6
      - Neither      → 0.3

    Sanity penalty: if Discogs duration is known and the YT video is off by
    more than 5 minutes, subtract 0.2 (catches DJ mixes / wrong versions).

    Score is clamped to [0.1, 1.0].
    """
    yt_norm = _normalize(yt_title)
    artist_match = _normalize(track.artist) in yt_norm
    title_match = _normalize(track.title) in yt_norm

    if artist_match and title_match:
        score = 1.0
    elif artist_match or title_match:
        score = 0.6
    else:
        score = 0.3

    # Duration sanity check — only penalise extreme mismatches (>5 min)
    if discogs_duration and yt_duration_sec is not None:
        discogs_sec = _parse_duration_str(discogs_duration)
        if discogs_sec is not None and abs(discogs_sec - yt_duration_sec) > 300:
            score = max(0.1, score - 0.2)

    return round(score, 2)


# ── Utilities ──────────────────────────────────────────────────────────────────

def _parse_duration_str(text: str) -> Optional[int]:
    """
    Parse a duration string like "5:32" or "1:23:45" into total seconds.
    Returns None if the string can't be parsed.
    """
    text = text.strip()
    if not text:
        return None
    parts = text.split(":")
    try:
        parts_int = [int(p) for p in parts]
    except ValueError:
        return None

    if len(parts_int) == 2:
        return parts_int[0] * 60 + parts_int[1]
    if len(parts_int) == 3:
        return parts_int[0] * 3600 + parts_int[1] * 60 + parts_int[2]
    return None


def _normalize(text: str) -> str:
    """Lowercase and strip punctuation for loose string matching."""
    import re
    return re.sub(r"[^\w\s]", "", text.lower())


def _rate_limit() -> None:
    delay = random.uniform(*config.YT_SEARCH_DELAY_SEC)
    time.sleep(delay)
