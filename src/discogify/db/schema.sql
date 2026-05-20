-- Discogify schema — single source of truth.
-- Applied idempotently at DB init via IF NOT EXISTS guards.

PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS releases (
    release_id    INTEGER PRIMARY KEY,   -- Discogs release ID (natural key)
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

CREATE TABLE IF NOT EXISTS tracks (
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
    acquire_status      TEXT DEFAULT 'pending', -- pending | resolved | downloaded | failed
    acquire_error       TEXT,

    -- extraction
    duration_sec        REAL,
    bpm                 REAL,
    music_key           TEXT,                  -- e.g. "Am", "F#"
    embedding           BLOB,                  -- 512 × float32 = 2048 bytes
    extract_status      TEXT DEFAULT 'pending', -- pending | extracted | failed
    extract_error       TEXT,

    created_at          TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at          TEXT
);

CREATE INDEX IF NOT EXISTS idx_tracks_release  ON tracks(release_id);
CREATE INDEX IF NOT EXISTS idx_tracks_acquire  ON tracks(acquire_status);
CREATE INDEX IF NOT EXISTS idx_tracks_extract  ON tracks(extract_status);

CREATE TABLE IF NOT EXISTS webs (
    web_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL UNIQUE,
    seed_track  INTEGER REFERENCES tracks(track_id),
    created_at  TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS web_tracks (
    web_id    INTEGER NOT NULL REFERENCES webs(web_id) ON DELETE CASCADE,
    track_id  INTEGER NOT NULL REFERENCES tracks(track_id),
    weight    REAL DEFAULT 1.0,
    added_at  TEXT DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (web_id, track_id)
);
