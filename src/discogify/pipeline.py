"""
Top-level pipeline orchestrator and CLI entry point.

Usage:
    python -m discogify.pipeline --help
    python -m discogify.pipeline run
    python -m discogify.pipeline ingest
    python -m discogify.pipeline acquire-search [--limit N]
    python -m discogify.pipeline acquire-download [--limit N]
    python -m discogify.pipeline extract [--limit N]
    python -m discogify.pipeline status
    python -m discogify.pipeline reset-failed
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from discogify import config
from discogify.db.access import Database
from discogify.db.models import StageResult

logger = logging.getLogger(__name__)


def _setup_logging() -> None:
    fmt = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    logging.basicConfig(
        level=logging.INFO,
        format=fmt,
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(config.LOG_PATH, encoding="utf-8"),
        ],
    )


def _log_result(stage: str, result: StageResult) -> None:
    logger.info("[%s] %s", stage, result)
    if result.errors:
        for track_id, msg in result.errors:
            logger.warning("[%s] track_id=%d error=%s", stage, track_id, msg)


# ── Subcommand handlers ────────────────────────────────────────────────────────

def cmd_ingest(db: Database, args: argparse.Namespace) -> None:
    from discogify.ingest.csv_parser import run
    result = run(db, dry_run=args.dry_run)
    _log_result("ingest", result)
    summary = db.status_summary()
    logger.info("DB now has %d releases, %d tracks", summary["releases"], summary["tracks"])


def cmd_acquire_search(db: Database, args: argparse.Namespace) -> None:
    from discogify.acquire.yt_search import run
    result = run(db, dry_run=args.dry_run, limit=args.limit)
    _log_result("acquire-search", result)


def cmd_acquire_download(db: Database, args: argparse.Namespace) -> None:
    from discogify.acquire.yt_download import run
    result = run(db, dry_run=args.dry_run, limit=args.limit)
    _log_result("acquire-download", result)


def cmd_extract(db: Database, args: argparse.Namespace) -> None:
    from discogify.extract.pipeline import run
    result = run(db, dry_run=args.dry_run, limit=args.limit)
    _log_result("extract", result)


def cmd_run(db: Database, args: argparse.Namespace) -> None:
    """Run the full pipeline end-to-end."""
    for fn in (cmd_ingest, cmd_acquire_search, cmd_acquire_download, cmd_extract):
        fn(db, args)


def cmd_status(db: Database, _args: argparse.Namespace) -> None:
    summary = db.status_summary()
    print("\n── Discogify status ──────────────────────")
    print(f"  releases            : {summary.get('releases', 0)}")
    print(f"  tracks (total)      : {summary.get('tracks', 0)}")
    print(f"  acquire pending     : {summary.get('acquire_pending', 0)}")
    print(f"  acquire resolved    : {summary.get('acquire_resolved', 0)}")
    print(f"  acquire downloaded  : {summary.get('acquire_downloaded', 0)}")
    print(f"  acquire failed      : {summary.get('acquire_failed', 0)}")
    print(f"  extract pending     : {summary.get('extract_pending', 0)}")
    print(f"  extract extracted   : {summary.get('extract_extracted', 0)}")
    print(f"  extract failed      : {summary.get('extract_failed', 0)}")
    print()


def cmd_reset_failed(db: Database, _args: argparse.Namespace) -> None:
    n = db.reset_failed()
    logger.info("reset-failed: %d tracks re-queued as pending", n)


def cmd_reset_download_failed(db: Database, _args: argparse.Namespace) -> None:
    n = db.reset_download_failed()
    logger.info("reset-download-failed: %d tracks re-queued as resolved", n)


def cmd_reset_extract_failed(db: Database, _args: argparse.Namespace) -> None:
    n = db.reset_extract_failed()
    logger.info("reset-extract-failed: %d tracks re-queued as pending", n)


def cmd_create_playlist(db: Database, args: argparse.Namespace) -> None:
    from discogify.playlist.yt_playlist import run
    result = run(
        db,
        playlist_name=args.name,
        playlist_id=args.playlist_id or None,
        genre=args.genre or None,
        dry_run=args.dry_run,
        limit=args.limit,
    )
    _log_result("create-playlist", result)


# ── Argument parser ────────────────────────────────────────────────────────────

def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="discogify",
        description="Local-first sonic similarity engine for vinyl collections.",
    )
    parser.add_argument(
        "--db", type=Path, default=config.DB_PATH, metavar="PATH",
        help=f"Path to SQLite database (default: {config.DB_PATH})",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Run without writing to DB or disk",
    )

    sub = parser.add_subparsers(dest="command", metavar="COMMAND")
    sub.required = True

    # run
    sub.add_parser("run", help="Run the full pipeline end-to-end")

    # ingest
    sub.add_parser("ingest", help="Parse collection CSV into DB")

    # acquire-search
    p_search = sub.add_parser("acquire-search", help="Search YouTube for each pending track")
    p_search.add_argument("--limit", type=int, default=None, metavar="N",
                          help="Process at most N tracks")

    # acquire-download
    p_dl = sub.add_parser("acquire-download", help="Download resolved tracks via yt-dlp")
    p_dl.add_argument("--limit", type=int, default=None, metavar="N")

    # extract
    p_ex = sub.add_parser("extract", help="Extract CLAP + BPM + key from downloaded tracks")
    p_ex.add_argument("--limit", type=int, default=None, metavar="N")

    # status
    sub.add_parser("status", help="Print counts by pipeline status")

    # reset-failed
    sub.add_parser("reset-failed", help="Re-queue all failed tracks as pending")

    # reset-download-failed
    sub.add_parser("reset-download-failed", help="Re-queue download-failed tracks (with URL) back to resolved")

    # reset-extract-failed
    sub.add_parser("reset-extract-failed", help="Re-queue extract-failed tracks back to pending")

    # create-playlist
    p_pl = sub.add_parser("create-playlist", help="Push resolved tracks into a YouTube playlist")
    p_pl.add_argument("--name", default="Discogify Collection", metavar="NAME",
                      help="Playlist name to create or find (default: 'Discogify Collection')")
    p_pl.add_argument("--playlist-id", default="", metavar="ID",
                      help="Append to an existing playlist by ID instead of creating one")
    p_pl.add_argument("--limit", type=int, default=None, metavar="N",
                      help="Insert at most N videos (use 200 to stay within daily quota)")
    p_pl.add_argument("--genre", default="", metavar="GENRE",
                      help="Only include tracks whose release genre contains this string (e.g. 'Electronic')")

    return parser


_COMMANDS = {
    "run": cmd_run,
    "ingest": cmd_ingest,
    "acquire-search": cmd_acquire_search,
    "acquire-download": cmd_acquire_download,
    "extract": cmd_extract,
    "status": cmd_status,
    "reset-failed": cmd_reset_failed,
    "reset-download-failed": cmd_reset_download_failed,
    "reset-extract-failed": cmd_reset_extract_failed,
    "create-playlist": cmd_create_playlist,
}


def main() -> None:
    _setup_logging()
    parser = _build_parser()
    args = parser.parse_args()

    db = Database(args.db)
    try:
        _COMMANDS[args.command](db, args)
    finally:
        db.close()


if __name__ == "__main__":
    main()
