"""Focused unit tests for timeframe-scaled threshold profiles & Hinglish API wiring."""

from datetime import datetime, timezone

import pytest

from intelligence.mtf_alignment import run_sprint2_intelligence_pipeline
from intelligence.sprint2_api import build_sprint2_intelligence
from intelligence.threshold_profiles import (
    DEFAULT_PROFILE_NAME,
    get_threshold_profile,
    get_timeframe_thresholds,
)


def _bullish_snaps():
    strikes = [25200.0, 25250.0, 25300.0, 25350.0, 25400.0, 25450.0, 25500.0, 25550.0]
    snaps = []
    snap_id = 1
    for minute in range(20, 26):
        step = minute - 20
        for sec in (10, 50):
            tick = step + (0.6 if sec == 50 else 0.0)
            contracts = []
            for idx, strike in enumerate(strikes):
                contracts.append({
                    "strike": strike,
                    "option_type": "CE",
                    "expiry": "2026-12-29",
                    "ltp": round(250.0 - idx * 25.0 + tick * 6.0, 2),
                })
                contracts.append({
                    "strike": strike,
                    "option_type": "PE",
                    "expiry": "2026-12-29",
                    "ltp": round(40.0 + idx * 20.0 - tick * 5.0, 2),
                })
            snaps.append({
                "id": snap_id,
                "timestamp": f"2026-12-28T09:{minute:02d}:{sec:02d}+00:00",
                "underlying": "NIFTY",
                "spot": round(25340.0 + tick * 10.0, 2),
                "contracts": contracts,
            })
            snap_id += 1
    return snaps


def test_profile_lookup_and_scaling_order():
    prof = get_threshold_profile()
    assert prof["name"] == DEFAULT_PROFILE_NAME == "SCALED_STRICT"

    t1 = get_timeframe_thresholds("1m", "SCALED_STRICT")
    t3 = get_timeframe_thresholds("3m", "SCALED_STRICT")
    t5 = get_timeframe_thresholds("5m", "SCALED_STRICT")
    assert t1["spot_move_threshold_pts"] < t3["spot_move_threshold_pts"] < t5["spot_move_threshold_pts"]
    assert t1["basis_lag_threshold_pts"] < t3["basis_lag_threshold_pts"] < t5["basis_lag_threshold_pts"]
    assert t1["straddle_flat_pts"] < t3["straddle_flat_pts"] < t5["straddle_flat_pts"]

    with pytest.raises(ValueError):
        get_threshold_profile("UNKNOWN_PROFILE")


def test_pipeline_uses_scaled_strict_default_and_allows_flat_legacy():
    snaps = _bullish_snaps()
    as_of = datetime(2026, 12, 28, 9, 26, 0, tzinfo=timezone.utc)

    res_scaled = run_sprint2_intelligence_pipeline(snaps, as_of=as_of, enforce_freshness=False)
    assert res_scaled["status"] == "OK"
    assert res_scaled["threshold_profile"]["name"] == "SCALED_STRICT"
    assert res_scaled["breadth"]["threshold_profile"] == "SCALED_STRICT"
    assert res_scaled["divergence"]["threshold_profile"] == "SCALED_STRICT"
    assert res_scaled["transitions"]["threshold_profile"] == "SCALED_STRICT"

    res_flat = run_sprint2_intelligence_pipeline(
        snaps, as_of=as_of, enforce_freshness=False, threshold_profile="FLAT_LEGACY"
    )
    assert res_flat["status"] == "OK"
    assert res_flat["threshold_profile"]["name"] == "FLAT_LEGACY"


def test_sprint2_api_includes_profile_and_hinglish_tags_on_live_ok():
    snaps = _bullish_snaps()
    fresh_as_of = datetime(2026, 12, 28, 9, 25, 52, tzinfo=timezone.utc)

    payload = build_sprint2_intelligence(
        snapshots_override=snaps,
        as_of=fresh_as_of,
        allow_stale=False,
    )
    assert payload["status"] == "OK"
    assert payload["threshold_profile"]["name"] == "SCALED_STRICT"
    al = payload["mtf_alignment"]["alignment"]
    assert al.get("hinglish_state")
    assert al.get("hinglish_posture")
    assert payload["timeframes"]["5m"]["latest_completed"]["hinglish"]["regime"]
