"""Discogify Streamlit UI — Pipeline Dashboard (Phase 3)."""
from __future__ import annotations

import sys
import time
from pathlib import Path

import pandas as pd
import streamlit as st

# Ensure src/ is importable when running via `streamlit run`
_SRC = Path(__file__).parent.parent
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

import requests

from discogify import config
from discogify.db.access import Database

# ── Page config ────────────────────────────────────────────────────────────────

st.set_page_config(
    page_title="Discogify",
    page_icon="🎛",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── DB connection (cached across reruns) ──────────────────────────────────────

def get_db() -> Database:
    if "db" not in st.session_state:
        st.session_state["db"] = Database(config.DB_PATH)
    return st.session_state["db"]


# ── Helpers ────────────────────────────────────────────────────────────────────

def _confidence_color(score: float | None) -> str:
    if score is None or (isinstance(score, float) and score != score):  # None or NaN
        return "⬜"
    if score >= 0.9:
        return "🟢"
    if score >= 0.6:
        return "🟡"
    return "🔴"


def _fmt_confidence(score: float | None) -> str:
    import math
    if score is None or (isinstance(score, float) and math.isnan(score)):
        return "—"
    return f"{_confidence_color(score)} {score:.2f}"


def _fetch_yt_title(url: str) -> Optional[str]:
    """Resolve a YouTube URL to its video title via the oEmbed API."""
    try:
        r = requests.get(
            "https://www.youtube.com/oembed",
            params={"url": url, "format": "json"},
            timeout=6,
        )
        if r.ok:
            return r.json().get("title")
    except Exception:
        pass
    return None


def _yt_duration_str(secs: int | float | None) -> str:
    import math
    if secs is None or (isinstance(secs, float) and math.isnan(secs)):
        return "—"
    total = int(secs)
    m, s = divmod(total, 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


# ── Sidebar ────────────────────────────────────────────────────────────────────

def render_sidebar(df: pd.DataFrame) -> pd.DataFrame:
    st.sidebar.title("Discogify")
    st.sidebar.caption("Pipeline Dashboard")
    st.sidebar.divider()

    st.sidebar.subheader("Filters")

    # Status filter
    statuses = ["all"] + sorted(df["acquire_status"].dropna().unique().tolist())
    status_filter = st.sidebar.selectbox("Acquire status", statuses)

    # Confidence filter
    conf_filter = st.sidebar.selectbox(
        "Confidence",
        ["all", "low (< 0.5)", "medium (0.5–0.9)", "high (≥ 0.9)", "unscored"],
    )

    # Manual override filter
    overrides_only = st.sidebar.checkbox("Manual overrides only")

    # Text search
    search = st.sidebar.text_input("Search artist / title", "").strip().lower()

    st.sidebar.divider()
    if st.sidebar.button("🔄 Refresh now"):
        st.cache_data.clear()
        st.rerun()

    # Apply filters
    mask = pd.Series([True] * len(df), index=df.index)

    if status_filter != "all":
        mask &= df["acquire_status"] == status_filter

    if conf_filter == "low (< 0.5)":
        mask &= df["match_confidence"].notna() & (df["match_confidence"] < 0.5)
    elif conf_filter == "medium (0.5–0.9)":
        mask &= df["match_confidence"].notna() & (df["match_confidence"] >= 0.5) & (df["match_confidence"] < 0.9)
    elif conf_filter == "high (≥ 0.9)":
        mask &= df["match_confidence"].notna() & (df["match_confidence"] >= 0.9)
    elif conf_filter == "unscored":
        mask &= df["match_confidence"].isna()

    if overrides_only:
        mask &= df["manual_override"] == 1

    if search:
        mask &= (
            df["artist"].str.lower().str.contains(search, na=False)
            | df["title"].str.lower().str.contains(search, na=False)
            | df["release_title"].str.lower().str.contains(search, na=False)
        )

    return df[mask].reset_index(drop=True)


# ── Metrics row ────────────────────────────────────────────────────────────────

def render_metrics(summary: dict) -> None:
    total = summary.get("tracks", 0)
    pending  = summary.get("acquire_pending", 0)
    resolved = summary.get("acquire_resolved", 0)
    downloaded = summary.get("acquire_downloaded", 0)
    failed   = summary.get("acquire_failed", 0)
    extracted = summary.get("extract_extracted", 0)

    done = resolved + downloaded + extracted
    frac = done / total if total else 0.0
    pct_str = f"{frac * 100:.1f}%"

    c1, c2, c3, c4, c5, c6, c7 = st.columns(7)
    c1.metric("Releases", summary.get("releases", 0))
    c2.metric("Tracks", total)
    c3.metric("Pending", pending)
    c4.metric("Resolved", resolved)
    c5.metric("Downloaded", downloaded)
    c6.metric("Extracted", extracted)
    c7.metric("Failed", failed)

    st.progress(frac, text=f"{pct_str} acquired or beyond")


# ── Track table ────────────────────────────────────────────────────────────────

_PAGE_SIZE = 200


def render_track_table(df: pd.DataFrame, db: Database) -> None:
    total = len(df)
    n_pages = max(1, (total + _PAGE_SIZE - 1) // _PAGE_SIZE)

    if "table_page" not in st.session_state:
        st.session_state["table_page"] = 1
    # Clamp after filters may reduce n_pages
    st.session_state["table_page"] = max(1, min(st.session_state["table_page"], n_pages))
    page = st.session_state["table_page"]

    col_prev, col_label, col_next = st.columns([1, 4, 1])
    with col_prev:
        if st.button("◀", disabled=(page <= 1), key="page_prev"):
            st.session_state["table_page"] -= 1
            st.rerun()
    with col_label:
        st.markdown(
            f"<p style='text-align:center;margin:6px 0'>Page {page} / {n_pages}</p>",
            unsafe_allow_html=True,
        )
    with col_next:
        if st.button("▶", disabled=(page >= n_pages), key="page_next"):
            st.session_state["table_page"] += 1
            st.rerun()

    page = st.session_state["table_page"]
    start = (page - 1) * _PAGE_SIZE
    df = df.iloc[start : start + _PAGE_SIZE].reset_index(drop=True)

    display = df[[
        "track_id", "artist", "title", "release_title",
        "discogs_duration", "acquire_status", "match_confidence",
        "youtube_title", "youtube_url", "extract_status",
    ]].copy()

    display["match_confidence"] = display["match_confidence"].apply(_fmt_confidence)
    display["youtube_url"] = display["youtube_url"].fillna("")
    # Duplicate URL for the read-only clickable link column
    display.insert(
        display.columns.get_loc("youtube_url"),
        "yt_open",
        display["youtube_url"],
    )

    edited = st.data_editor(
        display,
        use_container_width=True,
        height=440,
        column_config={
            "track_id":         st.column_config.NumberColumn("ID", width="small", disabled=True),
            "artist":           st.column_config.TextColumn("Artist", disabled=True),
            "title":            st.column_config.TextColumn("Track", disabled=True),
            "release_title":    st.column_config.TextColumn("Release", disabled=True),
            "discogs_duration": st.column_config.TextColumn("Discogs dur.", width="small", disabled=True),
            "acquire_status":   st.column_config.TextColumn("Acquire", width="small", disabled=True),
            "match_confidence": st.column_config.TextColumn("Confidence", width="small", disabled=True),
            "youtube_title":    st.column_config.TextColumn("YT title", disabled=True),
            "yt_open":          st.column_config.LinkColumn("Open", display_text="▶", width="small", disabled=True),
            "youtube_url":      st.column_config.TextColumn("YouTube URL"),  # editable
            "extract_status":   st.column_config.TextColumn("Extract", width="small", disabled=True),
        },
        hide_index=True,
        key="track_table",
    )

    # Process any inline URL edits (ignore the read-only yt_open duplicate)
    changed = edited[edited["youtube_url"] != display["youtube_url"]]
    if not changed.empty:
        with st.spinner(f"Saving {len(changed)} change(s)…"):
            for _, row in changed.iterrows():
                track_id = int(row["track_id"])
                new_url = str(row["youtube_url"]).strip()
                if not new_url:
                    with db.transaction():
                        db.clear_track_youtube_url(track_id)
                    st.toast(f"Track {track_id} cleared → re-queued for search")
                else:
                    title = _fetch_yt_title(new_url)
                    with db.transaction():
                        db.set_track_youtube_url(track_id, new_url, title)
                    st.toast(f"Track {track_id} updated: {title or new_url}")
        st.cache_data.clear()
        st.rerun()

    st.caption(f"Page {page}/{n_pages} — showing {start + 1}–{min(start + _PAGE_SIZE, total)} of {total} tracks")


# ── Action panel ───────────────────────────────────────────────────────────────

def render_action_panel(df: pd.DataFrame, db: Database) -> None:
    st.subheader("Track actions")

    track_options = {
        f"[{row.track_id}] {row.artist} — {row.title}": row.track_id
        for row in df.itertuples()
    }
    if not track_options:
        st.info("No tracks match the current filter.")
        return

    selected_label = st.selectbox("Select track", list(track_options.keys()))
    track_id = track_options[selected_label]

    row = df[df["track_id"] == track_id].iloc[0]

    col_info, col_actions = st.columns([2, 1])

    with col_info:
        st.markdown(f"**Artist:** {row['artist']}")
        st.markdown(f"**Track:** {row['title']}  |  **Discogs dur.:** {row['discogs_duration'] or '—'}")
        if row["youtube_url"]:
            st.markdown(f"**Current URL:** [{row['youtube_title'] or row['youtube_url']}]({row['youtube_url']})")
            yt_dur = _yt_duration_str(row.get("youtube_duration"))
            conf = _fmt_confidence(row.get("match_confidence"))
            st.markdown(f"**YT duration:** {yt_dur}  |  **Confidence:** {conf}")
        else:
            st.markdown("**Current URL:** *(none)*")
        if row.get("acquire_error"):
            st.error(f"Acquire error: {row['acquire_error']}")

    with col_actions:
        # Override URL
        new_url = st.text_input("Override YouTube URL", key=f"override_{track_id}")
        if st.button("Apply override", key=f"apply_{track_id}") and new_url.strip():
            with st.spinner("Fetching video title…"):
                title = _fetch_yt_title(new_url.strip())
            with db.transaction():
                db.set_track_youtube_url(track_id, new_url.strip(), title)
            st.success(f"Updated: {title or new_url.strip()}")
            st.cache_data.clear()
            time.sleep(0.5)
            st.rerun()

        if st.button("✕ Clear URL", key=f"clear_{track_id}"):
            with db.transaction():
                db.clear_track_youtube_url(track_id)
            st.success(f"Track {track_id} cleared, re-queued for search.")
            st.cache_data.clear()
            time.sleep(0.5)
            st.rerun()

        st.divider()

        # Re-search
        if st.button("🔍 Re-search YouTube", key=f"research_{track_id}"):
            with st.spinner("Searching YouTube…"):
                _resarch_track(db, track_id, row)
            st.cache_data.clear()
            time.sleep(0.5)
            st.rerun()


def _resarch_track(db: Database, track_id: int, row: pd.Series) -> None:
    """Run a fresh YT search for a single track and update the DB."""
    from playwright.sync_api import sync_playwright
    from discogify.acquire.yt_search import _process_track, _SearchHit
    from discogify.db.models import StageResult, Track

    label_map = db.get_release_labels()
    track = db.get_track(track_id)
    if track is None:
        st.error(f"Track {track_id} not found.")
        return

    # Reset to pending so _process_track will write
    with db.transaction():
        db.set_track_acquire_failed(track_id, "re-searching")  # temp, gets overwritten

    result = StageResult()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        ctx = browser.new_context()
        page = ctx.new_page()
        try:
            _process_track(db, page, track, label_map.get(track.release_id), result, dry_run=False)
        finally:
            browser.close()

    if result.succeeded:
        updated = db.get_track(track_id)
        st.success(f"Found: {updated.youtube_title} (confidence {updated.match_confidence:.2f})")
    else:
        st.warning("No result found after all fallback queries.")


# ── Log tail ───────────────────────────────────────────────────────────────────

def render_log_tail() -> None:
    with st.expander("Pipeline log (last 100 lines)", expanded=False):
        if config.LOG_PATH.exists():
            lines = config.LOG_PATH.read_text(encoding="utf-8", errors="replace").splitlines()
            st.code("\n".join(lines[-100:]), language=None)
        else:
            st.info("No log file yet.")


# ── Main ───────────────────────────────────────────────────────────────────────

@st.cache_data(ttl=10)
def load_data(_db_key: int) -> tuple[pd.DataFrame, dict]:
    """Cache results for 10s. _db_key forces invalidation on new DB instance."""
    db = get_db()
    rows = db.get_dashboard_tracks()
    df = pd.DataFrame(rows) if rows else pd.DataFrame()
    summary = db.status_summary()
    return df, summary


@st.fragment(run_every=5)
def render_live_metrics() -> None:
    """Re-runs every 5 seconds independently of the rest of the page."""
    _, summary = load_data(id(get_db()))
    render_metrics(summary)


def main() -> None:
    db = get_db()
    df_all, summary = load_data(id(db))

    if df_all.empty:
        st.warning("No tracks in DB yet. Run `python -m discogify.pipeline ingest` first.")
        return

    render_live_metrics()
    st.divider()

    df_filtered = render_sidebar(df_all)

    tab_table, tab_actions, tab_log = st.tabs(["Track table", "Actions", "Log"])

    with tab_table:
        render_track_table(df_filtered, db)

    with tab_actions:
        render_action_panel(df_filtered, db)

    with tab_log:
        render_log_tail()


main()
