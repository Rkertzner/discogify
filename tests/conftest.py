"""Shared pytest fixtures for all tests."""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

import pandas as pd
import pytest

from discogify.db.access import Database


@pytest.fixture
def tmp_db(tmp_path: Path) -> Database:
    """A fresh in-memory-ish Database backed by a temp file."""
    db = Database(tmp_path / "test.db")
    yield db
    db.close()


@pytest.fixture
def fixture_csv(tmp_path: Path) -> Path:
    """
    A minimal 5-release, ~15-track collection CSV matching the real export format.
    Sufficient for integration-testing the ingest stage without network access.
    """
    tracklist_a = json.dumps([
        {"position": "A1", "title": "Track One", "duration": "6:30", "artists": "Artist A"},
        {"position": "A2", "title": "Track Two", "duration": "5:15", "artists": "Artist A"},
        {"position": "B1", "title": "Track Three", "duration": "7:00", "artists": "Artist A"},
    ])
    tracklist_b = json.dumps([
        {"position": "A", "title": "The Only Track", "duration": "9:12", "artists": "Artist B"},
        {"position": "B1", "title": "Dub Version", "duration": "5:57", "artists": "Artist B"},
        {"position": "B2", "title": "Ambient Coda", "duration": "1:34", "artists": "Artist B"},
    ])
    tracklist_no_dur = json.dumps([
        {"position": "A1", "title": "No Duration A", "duration": "", "artists": "Artist C"},
        {"position": "A2", "title": "No Duration B", "duration": "", "artists": "Artist C"},
        {"position": "B1", "title": "No Duration C", "duration": "", "artists": "Artist C"},
    ])
    tracklist_unicode = json.dumps([
        {"position": "A1", "title": "Bless\u00f0 B\u00f6rnin", "duration": "", "artists": "Bjarki"},
        {"position": "A2", "title": "Alone in Sandkassi", "duration": "", "artists": "Bjarki"},
    ])
    tracklist_single = json.dumps([
        {"position": "AA", "title": "Long Suite", "duration": "18:00", "artists": "Artist E"},
    ])

    rows = [
        dict(release_id=1001, artist="Artist A", title="Release Alpha", label="Label X",
             format="Vinyl", year=2000, genres="Electronic", styles="Techno",
             added="2025-01-01 00:00:00+00:00", rating=4,
             tracklist=tracklist_a, track_count=3),
        dict(release_id=1002, artist="Artist B", title="Release Beta", label="Label Y",
             format="Vinyl", year=2005, genres="Electronic", styles="House",
             added="2025-02-01 00:00:00+00:00", rating=5,
             tracklist=tracklist_b, track_count=3),
        dict(release_id=1003, artist="Artist C", title="Release Gamma", label="Label Z",
             format="Vinyl", year=2010, genres="Electronic", styles="Ambient",
             added="2025-03-01 00:00:00+00:00", rating=3,
             tracklist=tracklist_no_dur, track_count=3),
        dict(release_id=1004, artist="Bjarki", title="Happy Earthday", label="!K7 Records",
             format="Vinyl", year=2019, genres="Electronic", styles="IDM, Techno",
             added="2025-04-01 00:00:00+00:00", rating=0,
             tracklist=tracklist_unicode, track_count=2),
        dict(release_id=1005, artist="Artist E", title="Release Epsilon", label="Label W",
             format="Vinyl", year=1998, genres="Electronic", styles="Drone",
             added="2025-05-01 00:00:00+00:00", rating=2,
             tracklist=tracklist_single, track_count=1),
    ]

    csv_path = tmp_path / "collection_cache.csv"
    pd.DataFrame(rows).to_csv(csv_path, index=False)
    return csv_path
