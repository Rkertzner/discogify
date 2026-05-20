# Discogify — Product Requirements Document

**Version:** 1.0
**Author:** Ryan Kertzner
**Status:** Draft for handoff

---

## 1. Overview

Discogify is a local-first tool for semantically organizing a personal vinyl record collection. It ingests a Discogs collection export, automatically acquires audio for every track via YouTube, extracts CLAP embeddings, and exposes a UI for finding sonically similar records and curating named groupings ("Webs") of related tracks.

The product is modeled on [cosine.club](http://cosine.club) — pick a seed track, get a ranked list of similar tracks — but operates against the user's own owned collection rather than a public catalog.

---

## 2. Problem

A working DJ with a 350+ release vinyl collection (1,800+ tracks) cannot mentally hold the full sonic space of their library. Standard organization (genre, label, year, BPM) misses the texture-level similarities that determine what mixes well together. Existing tools either:

- Operate on streaming catalogs, not owned collections (Spotify-style recs)
- Require manual playlist curation (Rekordbox tags)
- Don't surface cross-genre sonic adjacency (a minimal techno track that sits next to an IDM track because they share atmosphere)

Discogify closes that gap by computing real audio embeddings on the user's actual records.

---

## 3. Target User

Single user (POC): a DJ with a public Discogs collection, vinyl-first, organizing for set planning and collection navigation.

Future: any Discogs user with a public collection URL.

---

## 4. Goals

- Automate audio acquisition end-to-end from a Discogs CSV — zero manual YouTube searching
- Surface sonically similar tracks across the entire collection from any seed track
- Allow the user to curate persistent named groupings of tracks
- Keep all data and audio local — no cloud dependency, no streaming

---

## 5. Non-Goals (v1)

- Spatial / map-based visualization (deferred to v2)
- Multi-user support
- Audio playback inside the app (links out to local file or YouTube)
- Real-time ingestion of new records (manual re-run of pipeline)
- Discogs API integration (POC uses exported CSV)
- BPM/key in the similarity computation (display-only)
- Recommendation across collections / social features

---

## 6. User Stories

### Acquisition
- As a user, I export my Discogs collection CSV and feed it into Discogify, and it produces a local MP3 for every track without further input from me.
- As a user, I can see which tracks failed to acquire and manually correct their YouTube URL.

### Discovery
- As a user, I select any track in my collection and see a ranked list of the most sonically similar tracks I own.
- As a user, I can filter that list by BPM range and key.
- As a user, I can see release-level metadata (artist, label, year) and audio metadata (BPM, key, duration) inline with each result.

### Curation
- As a user, I create a named "Web" by picking a seed track and adding similar tracks the system suggests.
- As a user, I can manually add any track in my collection to a Web by searching for it.
- As a user, I can revisit a saved Web and see its members plus updated suggestions based on its centroid.

---

## 7. Feature Scope — v1

### F1. Ingestion
- Parse Discogs collection CSV with embedded tracklist JSON
- Flatten releases into a track-level table
- Persist to SQLite

### F2. YouTube Acquisition
- Per-track query construction with fallback variants
- Headless Playwright scraping of YouTube search results
- Resume-safe (skip tracks already resolved)
- Confidence scoring via duration delta when Discogs duration is available
- CLI-based manual review and override for low-confidence matches

### F3. Audio Download
- yt-dlp batch download to local MP3
- Skip-existing logic
- Structured error log

### F4. Feature Extraction
- CLAP embedding (LAION) per track → 512-d vector stored as BLOB
- BPM via madmom
- Key via librosa chroma + Krumhansl-Schmuckler
- Duration via mutagen
- All persisted to the tracks table

### F5. Similarity Engine
- Cosine similarity 1-to-many against the full embedding store
- Centroid computation for multi-track Webs
- BPM/key filter parameters applied post-similarity

### F6. Web UI
- Track browser with search and metadata display
- Seed track → ranked similarity list with BPM/key filters
- Web creation, editing, persistence
- Web detail view with centroid-based suggestions
- Manual track-add via collection search

---

## 8. Out of Scope — Deferred to Future Versions

| Version | Feature |
|---|---|
| v1.5 | Multi-seed centroid queries (pick 2-3 tracks, find tracks that bridge them) |
| v1.5 | Weighted embedding concat (CLAP + BPM + key) as toggleable similarity mode |
| v2.0 | UMAP 2D spatial visualization with lasso selection |
| v2.0 | Public Discogs URL input via Playwright agent (no CSV needed) |
| v2.0 | Discogs API metadata enrichment |
| v3.0 | 3D spatial viz (react-three-fiber) |

---

## 9. Success Criteria

| Metric | Target |
|---|---|
| Audio acquisition rate | ≥ 90% of tracks acquired automatically |
| Match correctness (manual audit, n=50) | ≥ 85% correct first-try |
| Similarity quality (qualitative, user judgment) | "Top 5 results feel right" for ≥ 80% of seed tracks |
| End-to-end pipeline runtime (1,800 tracks) | ≤ 12 hours unattended |
| Per-query similarity latency | < 200ms |

---

## 10. Constraints

- **Local-first**: no required cloud services, no API keys beyond optional Discogs (future)
- **Zero ongoing cost**: all infra runs on user's machine
- **Resumability**: every pipeline stage must be idempotent and skip already-completed work
- **Transparency**: low-confidence matches must be inspectable and overridable
