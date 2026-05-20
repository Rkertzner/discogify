# Discogify — Technical Requirements Document

**Version:** 1.0
**Author:** Ryan Kertzner
**Status:** Draft for handoff
**Companion docs:** `PRD_Discogify.md`, `CLAUDE.md`

---

## 1. Architecture Overview

Two-layer separation: a backend Python package (`discogify/`) handles all ETL, audio analysis, and similarity computation. A frontend layer (`app/`) handles UI only and depends on `discogify/` — never the reverse.

```
┌─────────────────────────────────────────────────────────────┐
│  app/  (frontend)                                           │
│  ┌────────────────────┐    ┌───────────────────────────┐   │
│  │ Streamlit (v1)     │ →  │ FastAPI + React (v1.5+)   │   │
│  └────────────────────┘    └───────────────────────────┘   │
└──────────────────────────┬──────────────────────────────────┘
                           │ imports
                           ▼
┌─────────────────────────────────────────────────────────────┐
│  discogify/  (backend, framework-agnostic)                  │
│  ┌────────┐  ┌─────────┐  ┌─────────┐  ┌──────────────┐    │
│  │ ingest │→ │ acquire │→ │ extract │→ │ similarity   │    │
│  └────────┘  └─────────┘  └─────────┘  └──────────────┘    │
│       │           │            │              │             │
│       └───────────┴────────────┴──────────────┘             │
│                       │                                     │
│                       ▼                                     │
│                ┌──────────────┐                             │
│                │  db (SQLite) │ ← single source of truth    │
│                └──────────────┘                             │
└─────────────────────────────────────────────────────────────┘
                           │
                           ▼
                ┌──────────────────┐
                │  audio_cache/    │ ← ephemeral, delete-after-extract
                └──────────────────┘
```

---

## 2. Repository Structure

```
discogify/
├── discogify/                    # backend package
│   ├── __init__.py
│   ├── config.py                 # constants, paths, env vars
│   ├── db/
│   │   ├── schema.sql
│   │   ├── models.py             # dataclasses for Track, Release, Web
│   │   └── access.py             # SQLite read/write helpers
│   ├── ingest/
│   │   └── csv_parser.py         # CSV + tracklist JSON → DB
│   ├── acquire/
│   │   ├── query_builder.py      # track → YT search query
│   │   ├── yt_search.py          # Playwright headless scraper
│   │   └── yt_download.py        # yt-dlp wrapper
│   ├── extract/
│   │   ├── clap.py               # CLAP embedding
│   │   ├── bpm.py                # madmom
│   │   ├── key.py                # librosa chroma + Krumhansl
│   │   └── pipeline.py           # orchestrates per-track extraction
│   ├── similarity/
│   │   ├── cosine.py             # 1-to-many cosine
│   │   └── centroid.py           # multi-track centroid for Webs
│   └── pipeline.py               # top-level orchestrator (CLI entry)
├── app/                          # frontend
│   └── streamlit_app.py          # v1 UI
├── tests/
├── audio_cache/                  # gitignored, ephemeral
├── discogify.db                  # gitignored, SQLite store
├── pyproject.toml
├── PRD_Discogify.md
├── TRD_Discogify.md
└── CLAUDE.md
```

---

## 3. Data Model

### SQLite Schema

```sql
CREATE TABLE releases (
    release_id    INTEGER PRIMARY KEY,
    artist        TEXT NOT NULL,
    title         TEXT NOT NULL,
    label         TEXT,
    format        TEXT,
    year          INTEGER,
    genres        TEXT,
    styles        TEXT,
    added_at      TEXT,
    rating        INTEGER
);

CREATE TABLE tracks (
    track_id            INTEGER PRIMARY KEY AUTOINCREMENT,
    release_id          INTEGER NOT NULL REFERENCES releases(release_id),
    position            TEXT,                  -- "A1", "B2", etc.
    title               TEXT NOT NULL,
    artist              TEXT NOT NULL,
    discogs_duration    TEXT,                  -- raw "5:32" string from Discogs

    -- acquisition
    youtube_url         TEXT,
    youtube_title       TEXT,
    youtube_duration    INTEGER,               -- seconds
    match_confidence    REAL,                  -- 0..1
    manual_override     INTEGER DEFAULT 0,     -- 1 if user corrected
    acquire_status      TEXT,                  -- 'pending' | 'resolved' | 'downloaded' | 'failed'
    acquire_error       TEXT,

    -- extraction
    duration_sec        REAL,
    bpm                 REAL,
    music_key           TEXT,                  -- e.g. "Am", "F#"
    embedding           BLOB,                  -- 512 float32 = 2048 bytes
    extract_status      TEXT,                  -- 'pending' | 'extracted' | 'failed'
    extract_error       TEXT,

    created_at          TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at          TEXT
);

CREATE INDEX idx_tracks_release ON tracks(release_id);
CREATE INDEX idx_tracks_acquire ON tracks(acquire_status);
CREATE INDEX idx_tracks_extract ON tracks(extract_status);

CREATE TABLE webs (
    web_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,
    seed_track  INTEGER REFERENCES tracks(track_id),
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE web_tracks (
    web_id    INTEGER REFERENCES webs(web_id) ON DELETE CASCADE,
    track_id  INTEGER REFERENCES tracks(track_id),
    weight    REAL DEFAULT 1.0,
    added_at  TEXT DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (web_id, track_id)
);
```

### Status state machine

Each track moves through two independent state machines:

```
acquire_status:  pending → resolved → downloaded → (extracted)
                       └→ failed  ←─┘

extract_status:  pending → extracted
                       └→ failed
```

Idempotency: every stage queries by status and only processes rows in the expected state. Re-running the pipeline is safe.

---

## 4. Storage & Lifecycle

### MP3 lifecycle (`discard` mode, default)

```
yt-dlp downloads → audio_cache/pending/{track_id}.mp3
extract.pipeline reads MP3 → writes embedding, bpm, key, duration to DB
extract.pipeline deletes MP3
```

### Modes (config flag)

| Mode | Behavior |
|---|---|
| `discard` | Delete MP3 immediately after extraction succeeds (default) |
| `keep` | Move to `audio_cache/done/{track_id}.mp3` after extraction |

### Disk peak

With concurrency cap of 3 download workers, peak audio cache ≈ 3 in-flight × ~10 MB ≈ 30 MB. SQLite ends at ~5 MB for the full collection.

### Single source of truth

`discogify.db` is the only persistent artifact. MP3s, scratch files, and Streamlit cache are all reproducible from the DB plus the source CSV. Backups = copy the `.db` file.

---

## 5. Pipeline Stages

Each stage is implemented as a module under `discogify/` with a uniform contract:

```python
def run(db: Database, *, dry_run: bool = False, limit: int | None = None) -> StageResult:
    """Idempotent. Reads pending rows from DB, processes, writes results."""
```

### Stage 1: Ingest (`discogify/ingest/`)

**Input:** Discogs collection CSV (path from config)
**Output:** Rows in `releases` and `tracks` tables

Steps:
1. Parse CSV with pandas
2. For each row: insert into `releases` if not exists
3. Parse `tracklist` JSON column; for each track, insert into `tracks` with `acquire_status='pending'`
4. Skip releases already ingested (`release_id` is the natural key)

Edge cases handled:
- Empty `tracklist` JSON (skip release, log warning)
- Missing `duration` field on a track (store NULL)
- Special characters in `title` / `artist` (UTF-8 throughout)

---

### Stage 2: Acquire — Search (`discogify/acquire/yt_search.py`)

**Input:** `tracks` rows where `acquire_status='pending'`
**Output:** `youtube_url`, `youtube_title`, `youtube_duration`, `match_confidence`, `acquire_status='resolved'`

Steps:
1. Build query via `query_builder.py`:
   - Primary: `f"{artist} - {title}"`
   - Fallback A: `f"{artist} - {title} {label}"`
   - Fallback B: `f"{artist} - {title} vinyl"`
2. Launch headless Chromium via Playwright
3. Navigate to `https://www.youtube.com/results?search_query={query}`
4. Extract first non-Shorts video URL + title + duration
5. Compute `match_confidence`:
   - If `discogs_duration` is present: confidence = 1.0 if delta ≤ 30s, 0.5 if ≤ 60s, 0.1 if > 60s
   - If absent: confidence = 0.7 (neutral; flagged for review)
6. Persist; mark `acquire_status='resolved'`

Rate limiting: 3–8s randomized delay between requests. Resume-safe via `acquire_status` filter.

Failure mode: if no result found after all fallbacks, set `acquire_status='failed'` with `acquire_error` populated.

---

### Stage 3: Acquire — Download (`discogify/acquire/yt_download.py`)

**Input:** `tracks` rows where `acquire_status='resolved'`
**Output:** MP3 in `audio_cache/pending/{track_id}.mp3`, `acquire_status='downloaded'`

Steps:
1. yt-dlp invocation: `yt-dlp -x --audio-format mp3 --audio-quality 192 -o "{cache}/pending/{track_id}.%(ext)s" {url}`
2. On success: update `acquire_status='downloaded'`
3. On failure (404, geo-block, DRM): `acquire_status='failed'`, log error

Skip-existing: check filesystem before invoking yt-dlp.

---

### Stage 4: Extract (`discogify/extract/pipeline.py`)

**Input:** `tracks` rows where `acquire_status='downloaded'` AND `extract_status='pending'`
**Output:** `embedding`, `bpm`, `music_key`, `duration_sec`, `extract_status='extracted'`. MP3 deleted (or moved to `done/` if `keep` mode).

Steps:
1. Load MP3 with librosa (22050 Hz mono for analysis)
2. Compute features in parallel where possible:
   - `clap.embed(audio)` → 512-d float32 array → BLOB
   - `bpm.estimate(audio)` → float (madmom DBNBeatTrackingProcessor)
   - `key.estimate(audio)` → string (librosa chroma + Krumhansl-Schmuckler key profiles)
   - `duration_sec` from librosa
3. Write all features to DB in a single transaction
4. Delete MP3 (or move per mode)

Concurrency: 1 worker. CLAP runs on GPU if available, falls back to CPU. Per-track extraction time: ~30–90s on CPU, ~10–20s on GPU.

---

### Stage 5: Similarity (`discogify/similarity/`)

Pure compute, no DB writes. Loaded into memory at app startup.

```python
def similar_to_track(track_id: int, top_k: int = 50,
                     bpm_range: tuple[float, float] | None = None,
                     keys: list[str] | None = None) -> list[SimilarityResult]
```

1. Load all embeddings into a `(N, 512)` numpy matrix (cached in memory)
2. Cosine similarity = matrix · query_vector (both L2-normalized)
3. Apply BPM/key filters post-similarity
4. Return top-K with track metadata joined

```python
def centroid_query(track_ids: list[int], weights: list[float] | None = None,
                   top_k: int = 50, exclude_seeds: bool = True) -> list[SimilarityResult]
```

Centroid = weighted mean of input embeddings, L2-normalized. Same cosine logic against full collection.

---

## 6. Frontend — Test Mode UI (Streamlit, v1)

`app/streamlit_app.py` exposes three pages:

### Page 1: Pipeline Dashboard (test mode)

Live view of pipeline state. Refreshes every 5s.

- **Top-level counters:** total tracks, % resolved, % downloaded, % extracted, % failed
- **Per-track table** (sortable, filterable):
  | track_id | artist | title | acquire_status | YT link (clickable, embed preview) | confidence | extract_status | actions |
- **Filters:** by status (failed only, low confidence only), by release
- **Actions per row:**
  - "Open YT" — opens link in new tab, embeds player inline
  - "Override URL" — text input → updates `youtube_url`, sets `manual_override=1`, resets `acquire_status='resolved'`, clears any cached MP3, requeues for download
  - "Re-search" — re-runs Stage 2 for this track only
- **Log tail:** last 100 log lines from the pipeline, streamed from a log file

### Page 2: Track Browser

Search/filter the collection. Click any track → goes to Page 3.

### Page 3: Similarity View

- Selected seed track at top with metadata + embedded YT player
- Ranked similarity list (top 50 default)
- BPM range slider, key multi-select filter
- "Add to Web" button per result
- Web sidebar: list of saved Webs, click to open Web detail (centroid suggestions)

### Why Streamlit for v1

- Zero-config UI for the ETL feedback loop, which is the highest-friction part
- Direct Python imports of `discogify/` — no API layer needed
- Fine for single-user local app
- Trivial to swap for FastAPI + React in v1.5 once ETL is stable

---

## 7. Configuration

Single `discogify/config.py`:

```python
from pathlib import Path

DB_PATH = Path("discogify.db")
AUDIO_CACHE = Path("audio_cache")
CSV_PATH = Path("collection_cache.csv")

LIFECYCLE_MODE = "discard"           # "discard" | "keep"
DOWNLOAD_CONCURRENCY = 3
EXTRACT_CONCURRENCY = 1
YT_SEARCH_DELAY_SEC = (3, 8)         # uniform random range

CLAP_MODEL = "laion/clap-htsat-unfused"
SAMPLE_RATE = 22050

LOG_PATH = Path("discogify.log")
```

Env-var overrides supported via `os.getenv` for path-related values.

---

## 8. Stack & Dependencies

| Layer | Choice | Rationale |
|---|---|---|
| Lang | Python 3.11+ | Required by madmom + CLAP |
| DB | SQLite (stdlib) | Local-first, single-file backups |
| Web scraping | Playwright | Robust against YT layout changes vs. requests+bs4 |
| Audio download | yt-dlp | Best-in-class, handles edge cases |
| Audio I/O | librosa, soundfile | Standard |
| BPM | madmom | More accurate than librosa for 4/4 electronic |
| Key | librosa chroma + Krumhansl | Pure-Python, no extra deps |
| Embedding | LAION CLAP (`transformers`) | Trained on music+text, genre-aware |
| Similarity | numpy | In-memory `(N, 512)` matmul is fast at this scale |
| UI v1 | Streamlit | Fastest path to ETL feedback loop |
| UI v1.5 | FastAPI + React + Vite | When ETL is stable and we want polish |
| Package mgmt | `uv` or `pip-tools` | Recommend `uv` for speed |

---

## 9. Performance Targets

| Operation | Target |
|---|---|
| YT search (per track, with delay) | 5–10s |
| yt-dlp download (per track) | 30–120s |
| CLAP + BPM + key extraction (per track, CPU) | 30–90s |
| Full pipeline (1,859 tracks, sequential bottleneck = download) | ~6–10 hrs |
| Similarity query (1-to-many, 1,859 tracks) | < 50ms |
| Centroid query | < 60ms |
| Streamlit page load | < 2s |

---

## 10. Failure & Recovery

| Failure | Detection | Recovery |
|---|---|---|
| YT search returns no result | empty result page | mark `acquire_status='failed'`, surface in test UI |
| yt-dlp download error | non-zero exit | retry once, then `acquire_status='failed'` |
| Audio file corrupt / unreadable | librosa raises | `extract_status='failed'`, MP3 retained for inspection |
| Wrong YT match (false positive) | user judgment in test UI | manual override URL → re-download → re-extract |
| CLAP model download fails | network / HF error | hard-fail, surface in logs, no retry |
| SQLite write conflict | rare with single writer | sqlite WAL mode + retry-with-backoff |

The test mode UI is the primary recovery surface — every failure mode has a corresponding action button.

---

## 11. Future Migration Paths

| Future feature | Touch points |
|---|---|
| Discogs URL agent (replace CSV) | Add `discogify/ingest/discogs_scraper.py`; same DB output schema |
| Spatial UMAP viz (v2) | New endpoint in similarity layer; new Streamlit/React page |
| Multi-seed centroid as primary UX | Already implemented in similarity layer; just wire UI |
| Weighted CLAP+BPM+key embeddings | Add `combined_embedding` BLOB column; toggleable mode in similarity layer |
| FastAPI + React frontend | `discogify/` is already framework-agnostic; add `app/api/` |

The backend package is designed so all of these are additive — none require schema changes to existing columns.

---

## 12. Open Questions

| # | Question | Owner |
|---|---|---|
| 1 | CLAP on Apple Silicon (MPS) — does the HF model support it, or CPU-only? | Verify during Stage 4 implementation |
| 2 | YouTube blocking under sustained Playwright traffic — do we need residential proxy fallback? | Defer until empirically observed |
| 3 | Krumhansl key estimation accuracy on electronic music with sparse harmonic content (techno) — acceptable or need alternative? | Validate qualitatively on 20-track sample |
| 4 | madmom install on newer Python — known to lag CPython releases | Pin Python 3.11 if 3.12+ breaks it |

---

## 13. What Lives Where (handoff cheat sheet)

| Concern | Location |
|---|---|
| Schema source of truth | `discogify/db/schema.sql` |
| Pipeline entry point | `discogify/pipeline.py` (CLI) |
| Per-stage logic | `discogify/{ingest,acquire,extract,similarity}/` |
| All UI code | `app/` (no business logic here) |
| Config | `discogify/config.py` |
| Conventions / coding rules | `CLAUDE.md` |
