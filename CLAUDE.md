# CLAUDE.md

Working notes for Claude Code implementing Discogify. Read `PRD_Discogify.md` for product scope and `TRD_Discogify.md` for full technical spec. This file is the operating manual.

---

## What this project is

Local-first tool that ingests a Discogs vinyl collection CSV, downloads audio for each track from YouTube, extracts CLAP embeddings + BPM + key, and surfaces sonically similar tracks via cosine similarity. Modeled on cosine.club but for the user's own collection.

---

## Architecture invariants — do not violate

1. **`discogify/` never imports from `app/`.** The backend is framework-agnostic.
2. **`discogify.db` is the single source of truth.** MP3s are ephemeral and reproducible.
3. **Every pipeline stage is idempotent.** Re-running must skip completed work via status filters.
4. **Stages communicate only through the DB.** No global state, no in-memory pipelines.
5. **No business logic in `app/`.** UI calls into `discogify/` and renders results. That's it.

---

## Implementation order

Build in strict dependency order. Each phase exits when its acceptance test passes.

### Phase 0: Bootstrap
- `pyproject.toml` with deps from TRD §8
- `discogify/db/schema.sql` + access layer
- `discogify/config.py`
- Empty stage modules with stub `run()` signatures
- **Exit:** `python -m discogify.pipeline --help` works; DB is created on first run.

### Phase 1: Ingest
- `discogify/ingest/csv_parser.py`
- Parse CSV, explode `tracklist` JSON, populate `releases` + `tracks`
- **Exit:** Running ingest on `collection_cache.csv` produces 353 releases and 1,859 tracks in DB. Re-run is a no-op.

### Phase 2: Acquire (search)
- `discogify/acquire/query_builder.py`, `yt_search.py`
- Playwright headless YT search with fallback queries + confidence scoring
- **Exit:** Run on 20-track sample → ≥18 have `youtube_url` populated, confidence scores look reasonable.

### Phase 3: Test Mode UI (Streamlit) — DO THIS BEFORE FULL ACQUIRE RUN
- `app/streamlit_app.py` — Pipeline Dashboard page only
- Per-track table with status, YT link, confidence, override action
- **Exit:** User can manually fix a false positive in the UI without dropping to the CLI.

Why now: catching false positives early is cheaper than re-downloading later. Don't run the full 1,859-track acquire until the override loop works.

### Phase 4: Acquire (download)
- `discogify/acquire/yt_download.py` — yt-dlp wrapper
- **Exit:** 20-track sample fully downloaded to `audio_cache/pending/`.

### Phase 5: Extract
- `discogify/extract/{clap,bpm,key,pipeline}.py`
- Per-track: load MP3 → CLAP + BPM + key + duration → write DB → delete MP3
- **Exit:** 20-track sample fully extracted, embeddings non-zero, BPM in 60–200 range, MP3s deleted.

### Phase 6: Similarity
- `discogify/similarity/{cosine,centroid}.py`
- In-memory matrix, top-K query
- **Exit:** Sanity check — pick 5 known tracks, top-3 results pass the smell test.

### Phase 7: Full UI
- Streamlit Pages 2 (Track Browser) and 3 (Similarity View) from TRD §6
- Web creation/editing
- **Exit:** Can create a Web from a seed track and add results to it.

### Phase 8: Full pipeline run
- Run end-to-end on full 1,859-track collection
- Use Test Mode UI to fix false positives
- **Exit:** ≥90% acquired, ≥85% match correctness on a 50-track audit.

---

## Stage contract

Every stage module exports:

```python
def run(db: Database, *, dry_run: bool = False, limit: int | None = None) -> StageResult:
    """
    Process all rows whose status indicates they're ready for this stage.
    Idempotent: skip rows already past this stage.
    """
```

Where:

```python
@dataclass
class StageResult:
    processed: int
    succeeded: int
    failed: int
    skipped: int
    errors: list[tuple[int, str]]  # (track_id, error_msg)
```

The top-level `discogify/pipeline.py` chains stages. Each stage logs to `discogify.log` and updates DB transactionally per-track (no batch transactions — we want partial progress on crash).

---

## Coding conventions

- **Type hints everywhere.** Use `from __future__ import annotations`.
- **Dataclasses over dicts** for structured data crossing module boundaries.
- **Pathlib over os.path.**
- **Logging via `logging.getLogger(__name__)`.** No `print()` in `discogify/`. Streamlit can use `st.write` freely.
- **No silent excepts.** Catch specific exceptions; let unexpected ones crash with a stack trace.
- **DB writes are explicit.** No ORM. Raw SQL via `sqlite3` with parameterized queries. Schema lives in one `.sql` file.
- **Config through `discogify/config.py`**, not scattered constants. Env-var override pattern: `os.getenv("DISCOGIFY_DB_PATH", DEFAULT_DB_PATH)`.

---

## Testing conventions

- Unit tests for pure logic (query builder, confidence scoring, key estimation, centroid math).
- Integration tests for stages — use a temp SQLite + 5-track fixture CSV.
- **Do not write tests for Playwright scraping or yt-dlp.** They're inherently flaky and external. Test the wrapper logic with mocks; manually verify the real network calls.
- Pytest. Fixtures in `tests/conftest.py`.

---

## Known gotchas

| Gotcha | Mitigation |
|---|---|
| `madmom` doesn't install cleanly on Python 3.12+ | Pin Python 3.11 in `pyproject.toml` |
| CLAP model is ~1.5GB, slow first download | Cache via HF hub default; warn user on first run |
| Playwright Chromium needs `playwright install` after `pip install` | Add to README setup steps |
| YouTube Shorts pollute search results | Filter by URL pattern in `yt_search.py` (skip `/shorts/`) |
| Some Discogs tracks have empty `duration` (35% of collection) | Confidence defaults to 0.7, flag for review |
| Special chars in artist names (Bjarki "Blessuð Börnin") | Use UTF-8 throughout; quote properly in YT queries |
| madmom output is sometimes 2× the true BPM (140 vs 70) | Apply heuristic: if BPM < 80, double it (electronic music range is 100–180) |
| librosa key estimation on percussive electronic music with no harmonic content | Accept as best-effort; surface low-confidence keys as "?" in UI |
| SQLite `BLOB` for embeddings: store as `np.float32().tobytes()`, read with `np.frombuffer(blob, dtype=np.float32)` | Don't pickle |

---

## Things NOT to do

- **Don't add features outside the PRD's v1 feature scope (F1–F6).** UMAP, multi-seed, weighted embeddings, public-URL ingest are all v2+. If tempted, write a note in TRD §11 instead.
- **Don't introduce a real database (Postgres, etc.).** SQLite is sufficient for this scale.
- **Don't add an ORM (SQLAlchemy, peewee).** Raw SQL is clearer for a project this small.
- **Don't store MP3s permanently by default.** Discard mode is the default for a reason.
- **Don't call the YouTube Data API.** The whole point of Playwright scraping is avoiding the quota.
- **Don't call the Discogs API.** v1 uses CSV only. The API path is a v2 feature.
- **Don't build a generic recommendation framework.** This is a single-purpose tool, not a platform.
- **Don't optimize prematurely.** 1,859 tracks × 512-d float32 = 3.7 MB. In-memory matmul is fine. No FAISS, no vector DB.
- **Don't write to `discogify.db` from `app/` directly without going through `discogify/db/access.py`.** All writes go through the access layer so we can add validation/logging in one place.

---

## CLI surface

```bash
# One-shot full pipeline
python -m discogify.pipeline run

# Individual stages
python -m discogify.pipeline ingest
python -m discogify.pipeline acquire-search [--limit N]
python -m discogify.pipeline acquire-download [--limit N]
python -m discogify.pipeline extract [--limit N]

# Utilities
python -m discogify.pipeline status        # print counts by status
python -m discogify.pipeline reset-failed  # mark failed rows as pending for retry

# UI
streamlit run app/streamlit_app.py
```

---

## When you finish a phase

1. Run the phase's exit criteria.
2. Commit with a message referencing the phase: `Phase 2: Playwright YT search with fallback queries`.
3. Update this file's "Status" section (add it if missing) with what's done.
4. Move to the next phase. Don't skip ahead.

---

## Status

_(To be updated as phases complete.)_

- [ ] Phase 0: Bootstrap
- [ ] Phase 1: Ingest
- [ ] Phase 2: Acquire (search)
- [ ] Phase 3: Test Mode UI
- [ ] Phase 4: Acquire (download)
- [ ] Phase 5: Extract
- [ ] Phase 6: Similarity
- [ ] Phase 7: Full UI
- [ ] Phase 8: Full pipeline run
