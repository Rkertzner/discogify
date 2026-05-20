"""Build YouTube search query strings for a given track."""
from __future__ import annotations

from discogify.db.models import Track


def build_queries(track: Track, label: str | None = None) -> list[str]:
    """
    Return an ordered list of query strings to try, most specific first.

    Strategy:
      1. "{artist} - {title}"              — most direct
      2. "{artist} - {title} {label}"      — adds label context when available
      3. "{artist} - {title} vinyl"        — generic fallback

    Args:
        track: the Track to search for
        label: release label name (joined from releases table)

    Returns:
        List of 2–3 query strings. Caller should try them in order.
    """
    artist = track.artist.strip()
    title = track.title.strip()
    base = f"{artist} - {title}"

    queries = [base]
    if label and label.lower() not in ("unknown", ""):
        queries.append(f"{base} {label.strip()}")
    queries.append(f"{base} vinyl")

    # Deduplicate while preserving order
    seen: set[str] = set()
    result = []
    for q in queries:
        if q not in seen:
            seen.add(q)
            result.append(q)
    return result
