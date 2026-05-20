"""Central configuration. All constants and env-var overrides live here."""
from __future__ import annotations

import os
from pathlib import Path

# Two levels up from src/discogify/config.py → project root
_PROJECT_ROOT = Path(__file__).parent.parent.parent

# ── Paths ─────────────────────────────────────────────────────────────────────
DB_PATH = Path(os.getenv("DISCOGIFY_DB_PATH", str(_PROJECT_ROOT / "discogify.db")))
AUDIO_CACHE = Path(os.getenv("DISCOGIFY_AUDIO_CACHE", str(_PROJECT_ROOT / "audio_cache")))
CSV_PATH = Path(os.getenv("DISCOGIFY_CSV_PATH", str(_PROJECT_ROOT / "collection_cache.csv")))
JSON_PATH = Path(os.getenv("DISCOGIFY_JSON_PATH", str(_PROJECT_ROOT / "collection_cache.json")))
LOG_PATH = Path(os.getenv("DISCOGIFY_LOG_PATH", str(_PROJECT_ROOT / "discogify.log")))

# ── Pipeline behaviour ─────────────────────────────────────────────────────────
# "discard" → delete MP3 after extraction (default)
# "keep"    → move MP3 to audio_cache/done/ after extraction
LIFECYCLE_MODE: str = os.getenv("DISCOGIFY_LIFECYCLE_MODE", "discard")
DOWNLOAD_CONCURRENCY: int = int(os.getenv("DISCOGIFY_DOWNLOAD_CONCURRENCY", "3"))
EXTRACT_CONCURRENCY: int = int(os.getenv("DISCOGIFY_EXTRACT_CONCURRENCY", "1"))

# ── YouTube search ─────────────────────────────────────────────────────────────
# Randomised delay (seconds) between Playwright requests to avoid rate-limiting
YT_SEARCH_DELAY_SEC: tuple[float, float] = (
    float(os.getenv("DISCOGIFY_SEARCH_DELAY_MIN", "3")),
    float(os.getenv("DISCOGIFY_SEARCH_DELAY_MAX", "8")),
)

# ── Confidence scoring ────────────────────────────────────────────────────────
# Duration delta thresholds (seconds) used to score YT search matches
CONFIDENCE_HIGH_DELTA_SEC: int = 30   # delta ≤ 30s  → confidence 1.0
CONFIDENCE_MID_DELTA_SEC: int = 60    # delta ≤ 60s  → confidence 0.5
                                       # delta > 60s  → confidence 0.1
CONFIDENCE_NO_DURATION: float = 0.7   # no discogs_duration → neutral score

# ── Audio / ML ────────────────────────────────────────────────────────────────
CLAP_MODEL: str = os.getenv("DISCOGIFY_CLAP_MODEL", "laion/clap-htsat-unfused")
SAMPLE_RATE: int = int(os.getenv("DISCOGIFY_SAMPLE_RATE", "48000"))

