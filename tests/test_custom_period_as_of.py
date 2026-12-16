"""A Custom period that ends before the latest week must compute voids,
dollars and the trend as of its own end. Before 2026-12-16 every surface
found voids as of the latest week and only clipped the dollars by week
count, so a void that opened after the window was booked inside it."""

import pandas as pd
import pytest

from app import calculations, data
from conftest import EARLY, WEEKS, scans_for
from test_calculations import SKU, build_world


@pytest.fixture
def world(monkeypatch):
    # gd scans weeks 1..15 and goes dark for weeks 16..20: a void at N=4
    # as of the latest week, but still scanning on WEEKS[12].
    stores, auth, scans = build_world(
        extra_stores=[("gd", "RET-KROGER", "Kroger", "Southeast", "GA", "medium")],
        extra_auth=[(SKU, "gd", EARLY, None)],
        extra_scans=scans_for(SKU, "gd", WEEKS[:15], units=4, dollars=20.0),
    )
    frames = {
        "stores": stores, "auth": auth, "scans": scans,
        "products": pd.DataFrame(), "addresses": pd.DataFrame(),
    }
    monkeypatch.setattr(data, "_load_frames", lambda: frames)
    monkeypatch.setattr(data, "_void_cache", {})
    monkeypatch.setattr(data, "_trend_cache", {})
    return frames


def test_custom_range_ending_early_finds_voids_as_of_its_end(world):
    window = data.period_window("custom", WEEKS[5], WEEKS[12])
    assert data.window_as_of(window) == WEEKS[12]
    early = data.get_voids(4, 0.5, data.window_as_of(window))
    latest = data.get_voids(4, 0.5)
    assert "gd" in set(latest["store_id"])
    assert "gd" not in set(early["store_id"])
    shown = calculations.apply_period(early, window["period_weeks"])
    assert shown["void_dollars"].sum() == 0


def test_preset_periods_share_the_latest_week_cache_entry(world):
    window = data.period_window("26w")
    assert data._as_of_key(data.window_as_of(window)) is None
    data.get_voids(4, 0.5, data.window_as_of(window))
    data.get_voids(4, 0.5)
    assert len(data._void_cache) == 1


def test_custom_range_trend_ends_at_the_custom_end(world):
    window = data.period_window("custom", WEEKS[5], WEEKS[12])
    trend = data.get_trend(
        4, 0.5, trend_weeks=window["period_weeks"], as_of=data.window_as_of(window),
    )
    assert pd.Timestamp(trend["week_ending"].iloc[-1]) == WEEKS[12]
    assert len(trend) == window["period_weeks"]
    assert trend["void_count"].sum() == 0


def test_pairs_checked_follows_the_as_of(world):
    assert data.pairs_checked(WEEKS[12]) == data.pairs_checked() == 6
