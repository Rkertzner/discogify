"""Stage: Create/update a YouTube playlist from resolved tracks in the DB."""
from __future__ import annotations

import logging
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Optional

from discogify import config
from discogify.db.access import Database
from discogify.db.models import StageResult

logger = logging.getLogger(__name__)

_SCOPES = ["https://www.googleapis.com/auth/youtube"]
_TOKEN_PATH = Path(config.__file__).parent.parent.parent / ".youtube_token.json"
_CLIENT_SECRET_PATH = Path(config.__file__).parent.parent.parent / "client_secret.json"


def run(
    db: Database,
    *,
    playlist_name: str = "Discogify Collection",
    playlist_id: Optional[str] = None,
    genre: Optional[str] = None,
    dry_run: bool = False,
    limit: Optional[int] = None,
) -> StageResult:
    """
    Insert all resolved/downloaded/extracted tracks into a YouTube playlist.

    Uses video IDs already stored in youtube_url — no searching required.
    Idempotent: skips videos already in the playlist.
    """
    result = StageResult()

    tracks = db.get_tracks_with_youtube_url(limit=limit, genre=genre)
    if not tracks:
        logger.info("No tracks with youtube_url found.")
        return result

    logger.info("Found %d tracks with YouTube URLs", len(tracks))

    video_ids = []
    for t in tracks:
        vid = _extract_video_id(t["youtube_url"])
        if vid:
            video_ids.append((t["track_id"], vid))
        else:
            logger.warning("track_id=%d could not parse video ID from %s", t["track_id"], t["youtube_url"])
            result.failed += 1

    logger.info("Parsed %d valid video IDs", len(video_ids))

    if dry_run:
        logger.info("[dry-run] Would insert %d videos into playlist %r", len(video_ids), playlist_name)
        result.skipped = len(video_ids)
        return result

    youtube = _build_client()

    if playlist_id:
        logger.info("Using existing playlist ID: %s", playlist_id)
    else:
        playlist_id = _get_or_create_playlist(youtube, playlist_name)

    existing = _get_existing_video_ids(youtube, playlist_id)
    logger.info("Playlist already contains %d videos", len(existing))

    for track_id, vid in video_ids:
        result.processed += 1
        if vid in existing:
            result.skipped += 1
            continue
        try:
            _insert_video(youtube, playlist_id, vid)
            existing.add(vid)
            result.succeeded += 1
            logger.info("track_id=%d added video_id=%s", track_id, vid)
            time.sleep(0.3)  # stay well under rate limits
        except Exception as exc:
            err = str(exc)
            if "quotaExceeded" in err:
                logger.error("Quota exceeded — stopping. Run again tomorrow with --limit.")
                result.errors.append((track_id, "quotaExceeded"))
                break
            logger.warning("track_id=%d failed to insert video_id=%s: %s", track_id, vid, exc)
            result.failed += 1
            result.errors.append((track_id, err))

    logger.info(
        "Playlist complete: %s  https://www.youtube.com/playlist?list=%s",
        result, playlist_id,
    )
    return result


# ── Helpers ────────────────────────────────────────────────────────────────────

def _extract_video_id(url: str) -> Optional[str]:
    """Parse the v= parameter from a YouTube watch URL."""
    try:
        parsed = urllib.parse.urlparse(url)
        qs = urllib.parse.parse_qs(parsed.query)
        ids = qs.get("v")
        return ids[0] if ids else None
    except Exception:
        return None


def _build_client():
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    if _TOKEN_PATH.exists():
        creds = Credentials.from_authorized_user_file(str(_TOKEN_PATH), _SCOPES)
        if creds and creds.valid:
            return build("youtube", "v3", credentials=creds, static_discovery=False)
        logger.info("Token expired — re-authenticating...")

    if not _CLIENT_SECRET_PATH.exists():
        logger.error("Missing %s", _CLIENT_SECRET_PATH)
        logger.error("Download OAuth 2.0 Desktop credentials from Google Cloud Console")
        logger.error("and save as: %s", _CLIENT_SECRET_PATH)
        sys.exit(1)

    flow = InstalledAppFlow.from_client_secrets_file(str(_CLIENT_SECRET_PATH), _SCOPES)
    creds = flow.run_local_server(port=0)
    _TOKEN_PATH.write_text(creds.to_json())
    logger.info("Auth successful — token cached at %s", _TOKEN_PATH)
    return build("youtube", "v3", credentials=creds, static_discovery=False)


def _get_or_create_playlist(youtube, name: str) -> str:
    from googleapiclient.errors import HttpError

    response = youtube.playlists().list(part="snippet", mine=True, maxResults=50).execute()
    for item in response.get("items", []):
        if item["snippet"]["title"] == name:
            logger.info("Found existing playlist: %r (%s)", name, item["id"])
            return item["id"]

    response = youtube.playlists().insert(
        part="snippet,status",
        body={
            "snippet": {"title": name, "description": "Created by Discogify"},
            "status": {"privacyStatus": "private"},
        },
    ).execute()
    logger.info("Created playlist: %r (%s)", name, response["id"])
    return response["id"]


def _get_existing_video_ids(youtube, playlist_id: str) -> set[str]:
    from googleapiclient.errors import HttpError

    ids: set[str] = set()
    page_token = None
    while True:
        try:
            response = youtube.playlistItems().list(
                part="contentDetails",
                playlistId=playlist_id,
                maxResults=50,
                pageToken=page_token,
            ).execute()
        except HttpError as exc:
            if exc.resp.status == 404:
                # Newly created playlist hasn't propagated yet — treat as empty
                logger.info("Playlist not yet propagated (404), assuming empty.")
                return set()
            raise
        for item in response.get("items", []):
            ids.add(item["contentDetails"]["videoId"])
        page_token = response.get("nextPageToken")
        if not page_token:
            break
    return ids


def _insert_video(youtube, playlist_id: str, video_id: str) -> None:
    youtube.playlistItems().insert(
        part="snippet",
        body={
            "snippet": {
                "playlistId": playlist_id,
                "resourceId": {"kind": "youtube#video", "videoId": video_id},
            }
        },
    ).execute()
