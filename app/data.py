"""Startup data load and parameter-keyed void cache.

Tables load once per process (module-level, like Door Math) and the
tested pure-pandas core in app/calculations.py does all the math.
If the database is unreachable at startup, every frame is empty and
the UI shows "data temporarily unavailable" — the app never crashes
on a dead database.
"""

import logging
import threading

import numpy as np
import pandas as pd

from app import calculations, db

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_frames: dict[str, pd.DataFrame] = {}
_void_cache: dict[tuple, pd.DataFrame] = {}
_trend_cache: dict[tuple, pd.DataFrame] = {}


def _load_frames() -> dict[str, pd.DataFrame]:
    with _lock:
        if _frames:
            return _frames
        logger.info("Loading Cinderhaven frames from Postgres...")
        loaded = {
            "stores": db.get_stores(),
            "auth": db.get_auth(),
            "scans": db.get_scans(),
            "products": db.get_products(),
            "addresses": db.get_addresses(),
        }
        # A failed load must not be cached: db.py returns empty frames on
        # any database failure, and caching those would leave the worker
        # degraded forever after a transient blip. Return without
        # populating _frames so the next access retries.
        if loaded["stores"].empty or loaded["auth"].empty or loaded["scans"].empty:
            logger.warning(
                "Database load incomplete (stores=%d, auth=%d, scans=%d) — "
                "will retry on next access",
                len(loaded["stores"]), len(loaded["auth"]), len(loaded["scans"]),
            )
            return loaded
        _frames.update(loaded)
        logger.info(
            "Loaded: %d stores, %d auths, %d scan rows",
            len(_frames["stores"]), len(_frames["auth"]), len(_frames["scans"]),
        )
        return _frames


def data_available() -> bool:
    f = _load_frames()
    return not (f["stores"].empty or f["auth"].empty or f["scans"].empty)


def refresh():
    """Drop everything and reload on next access (manual refresh hook)."""
    with _lock:
        _frames.clear()
        _void_cache.clear()
        _trend_cache.clear()


def get_products() -> pd.DataFrame:
    return _load_frames()["products"].copy()


def get_stores() -> pd.DataFrame:
    return _load_frames()["stores"].copy()


def get_addresses() -> pd.DataFrame:
    return _load_frames()["addresses"].copy()


def as_of_week():
    f = _load_frames()
    if f["scans"].empty:
        return None
    return f["scans"]["week_ending"].max()


def week_range():
    """(first, last) scan week — the span the data covers. None when
    the data has not loaded."""
    f = _load_frames()
    if f["scans"].empty:
        return None
    return f["scans"]["week_ending"].min(), f["scans"]["week_ending"].max()


def all_weeks():
    """Sorted array of every distinct scan week — the grid the period
    resolver windows over. None when the data has not loaded."""
    f = _load_frames()
    if f["scans"].empty:
        return None
    return np.sort(f["scans"]["week_ending"].unique())


def period_window(period, custom_start=None, custom_end=None):
    """Resolve the selected reporting period against the real week grid.
    Every preset ends at the latest data week; a Custom range supplies
    its own end, which callers pass on as the as-of (window_as_of).
    Returns resolve_period's dict, or None with no data."""
    weeks = all_weeks()
    if weeks is None or len(weeks) == 0:
        return None
    return calculations.resolve_period(
        weeks, period, as_of=None,
        custom_start=custom_start, custom_end=custom_end,
    )


def _as_of_key(as_of):
    """Normalize an as-of date for cache keys and engine calls. None,
    or any date at or after the latest data week, means the latest
    week, so every preset period shares one cache entry."""
    if as_of is None:
        return None
    latest = as_of_week()
    if latest is None or pd.Timestamp(as_of) >= latest:
        return None
    return pd.Timestamp(as_of)


def window_as_of(window):
    """The as-of date a resolved period implies: its end. Presets end at
    the latest week; a Custom range can end earlier, and then voids,
    dollars and the trend must all be computed as of that end, not the
    latest week (otherwise a void opened after the window is booked
    inside it). The end is snapped to the last data week at or before
    it: the date picker accepts any day, and a mid-week as-of would put
    a non-week date in the "week ending" labels, let the trend's last
    point (a data week) disagree with the exception report, and give
    every day its own cache entry."""
    if not window or window["end"] is None:
        return None
    weeks = all_weeks()
    if weeks is None or len(weeks) == 0:
        return None
    end = np.datetime64(pd.Timestamp(window["end"]))
    idx = np.searchsorted(weeks, end, side="right") - 1
    return pd.Timestamp(weeks[max(idx, 0)])


def pairs_checked(as_of=None) -> int:
    """Authorized item-store pairs in force at the as-of week: the base
    the void count is drawn from. Same filter find_voids starts from."""
    f = _load_frames()
    if f["auth"].empty or f["scans"].empty:
        return 0
    return len(calculations._active_auth(f["auth"], _as_of_key(as_of) or as_of_week()))


def get_voids(void_weeks_n: int, slow_mover_min: float, as_of=None) -> pd.DataFrame:
    """Cached exception list for a parameter combination, computed as of
    `as_of` (default: the latest data week), with product names merged
    on for display."""
    as_of = _as_of_key(as_of)
    key = (void_weeks_n, slow_mover_min, as_of)
    if key not in _void_cache:
        f = _load_frames()
        if f["stores"].empty or f["auth"].empty or f["scans"].empty:
            return calculations._empty_result()
        voids = calculations.find_voids(
            f["stores"], f["auth"], f["scans"],
            as_of=as_of,
            void_weeks_n=void_weeks_n,
            slow_mover_min_weekly_units=slow_mover_min,
        )
        if not f["products"].empty:
            voids = voids.merge(f["products"], on="sku", how="left")
        _void_cache[key] = voids
    return _void_cache[key].copy()


def get_trend(
    void_weeks_n: int, slow_mover_min: float, trend_weeks: int = 26, as_of=None
) -> pd.DataFrame:
    as_of = _as_of_key(as_of)
    key = (void_weeks_n, slow_mover_min, trend_weeks, as_of)
    if key not in _trend_cache:
        f = _load_frames()
        if f["stores"].empty or f["auth"].empty or f["scans"].empty:
            return pd.DataFrame(columns=["week_ending", "void_count"])
        _trend_cache[key] = calculations.void_trend(
            f["stores"], f["auth"], f["scans"],
            as_of=as_of,
            void_weeks_n=void_weeks_n,
            slow_mover_min_weekly_units=slow_mover_min,
            trend_weeks=trend_weeks,
        )
    return _trend_cache[key].copy()
