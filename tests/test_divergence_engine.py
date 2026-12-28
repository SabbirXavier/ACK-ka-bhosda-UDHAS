"""Focused unit tests for Step 8: Spot-Premium Divergence engine."""

import pytest

from intelligence.breadth_engine import analyze_bucket_breadth
from intelligence.divergence_engine import (
    analyze_bucket_divergence,
    analyze_timeframes_divergence,
)


def _breadth_from_deltas(
    *,
    spot_change: float,
    ce_deltas: list[float],
    pe_deltas: list[float],
):
    strikes = [25250.0, 25300.0, 25350.0, 25400.0, 25450.0]
    ce_opens = [150.0, 115.0, 80.0, 55.0, 35.0]
    pe_opens = [30.0, 45.0, 60.0, 85.0, 115.0]

    contracts = {}
    for s, co, cd, po, pd in zip(strikes, ce_opens, ce_deltas, pe_opens, pe_deltas):
        contracts[f"{s}_CE"] = {
            "strike": s,
            "option_type": "CE",
            "open": co,
            "close": round(co + cd, 6),
            "change": cd,
            "change_pct": round((cd / co) * 100.0, 6),
        }
        contracts[f"{s}_PE"] = {
            "strike": s,
            "option_type": "PE",
            "open": po,
            "close": round(po + pd, 6),
            "change": pd,
            "change_pct": round((pd / po) * 100.0, 6),
        }

    spot_open = 25340.0
    spot_close = round(spot_open + spot_change, 6)
    bucket = {
        "window_minutes": 1,
        "bucket_start": "2026-12-28T09:30:00+00:00",
        "bucket_end": "2026-12-28T09:31:00+00:00",
        "is_complete": True,
        "is_contiguous_with_prev": True,
        "spot": {
            "open": spot_open,
            "close": spot_close,
            "change": spot_change,
            "change_pct": round((spot_change / spot_open) * 100.0, 6),
        },
        "contracts": contracts,
    }
    return analyze_bucket_breadth(bucket, delta_basis="bar")


def test_confirmed_bullish_and_bearish_alignments():
    bull = analyze_bucket_divergence(
        _breadth_from_deltas(
            spot_change=12.0,
            ce_deltas=[6.5, 6.2, 6.0, 5.5, 5.0],
            pe_deltas=[-5.5, -5.8, -6.0, -6.5, -7.0],
        )
    )
    assert bull["status"] == "OK"
    assert bull["divergence"]["is_divergent"] is False
    assert bull["divergence"]["type"] == "CONFIRMED_BULLISH_ALIGNMENT"
    assert bull["divergence"]["severity"] == "NONE"
    assert bull["oi_analytics_enabled"] is False
    assert bull["directional_verdict_enabled"] is False
    assert bull["execution_enabled"] is False

    bear = analyze_bucket_divergence(
        _breadth_from_deltas(
            spot_change=-12.0,
            ce_deltas=[-6.5, -6.2, -6.0, -5.5, -5.0],
            pe_deltas=[5.5, 5.8, 6.0, 6.5, 7.0],
        )
    )
    assert bear["status"] == "OK"
    assert bear["divergence"]["is_divergent"] is False
    assert bear["divergence"]["type"] == "CONFIRMED_BEARISH_ALIGNMENT"


def test_spot_up_ce_lagging_strong_divergence():
    # Spot rallies +12, but CE falls -1 and PE falls -5 (straddle shrinking, call wall)
    res = analyze_bucket_divergence(
        _breadth_from_deltas(
            spot_change=12.0,
            ce_deltas=[-1.0, -1.0, -1.0, -1.0, -1.0],
            pe_deltas=[-5.0, -5.0, -5.0, -5.0, -5.0],
        )
    )
    assert res["status"] == "OK"
    d = res["divergence"]
    assert d["is_divergent"] is True
    assert d["type"] == "SPOT_UP_CE_LAGGING"
    assert d["severity"] == "STRONG"
    assert "CE_AVG_NON_EXPANDING" in d["reasons"]
    assert "SYNTHETIC_LAGGING_SPOT_UP" in d["reasons"]
    assert "STRADDLE_DECAY_ABSORPTION" in d["reasons"]
    assert res["metrics"]["basis_gap"] == -8.0


def test_spot_down_pe_lagging_strong_divergence():
    # Spot drops -12, but PE refuses to expand (-0.5) while CE drops -4.5 (put floor)
    res = analyze_bucket_divergence(
        _breadth_from_deltas(
            spot_change=-12.0,
            ce_deltas=[-4.5, -4.5, -4.5, -4.5, -4.5],
            pe_deltas=[-0.5, -0.5, -0.5, -0.5, -0.5],
        )
    )
    assert res["status"] == "OK"
    d = res["divergence"]
    assert d["is_divergent"] is True
    assert d["type"] == "SPOT_DOWN_PE_LAGGING"
    assert d["severity"] == "STRONG"
    assert "PE_AVG_NON_EXPANDING" in d["reasons"]
    assert "SYNTHETIC_ABSORBING_SPOT_DOWN" in d["reasons"]
    assert res["metrics"]["basis_gap"] == 8.0


def test_options_leading_bullish_and_bearish_on_flat_spot():
    lead_up = analyze_bucket_divergence(
        _breadth_from_deltas(
            spot_change=1.0,
            ce_deltas=[5.0, 5.0, 5.0, 5.0, 5.0],
            pe_deltas=[-4.5, -4.5, -4.5, -4.5, -4.5],
        )
    )
    assert lead_up["divergence"]["is_divergent"] is True
    assert lead_up["divergence"]["type"] == "OPTIONS_LEADING_BULLISH"
    assert lead_up["divergence"]["severity"] == "STRONG"  # syn=+9.5, gap=+8.5

    lead_dn = analyze_bucket_divergence(
        _breadth_from_deltas(
            spot_change=-1.0,
            ce_deltas=[-3.5, -3.5, -3.5, -3.5, -3.5],
            pe_deltas=[3.0, 3.0, 3.0, 3.0, 3.0],
        )
    )
    assert lead_dn["divergence"]["is_divergent"] is True
    assert lead_dn["divergence"]["type"] == "OPTIONS_LEADING_BEARISH"
    assert lead_dn["divergence"]["severity"] == "MODERATE"  # syn=-6.5, gap=-5.5


def test_flat_spot_volatility_expansion_and_decay_compression():
    vol_up = analyze_bucket_divergence(
        _breadth_from_deltas(
            spot_change=0.5,
            ce_deltas=[4.0, 4.0, 4.0, 4.0, 4.0],
            pe_deltas=[4.0, 4.0, 4.0, 4.0, 4.0],
        )
    )
    assert vol_up["divergence"]["is_divergent"] is True
    assert vol_up["divergence"]["type"] == "VOLATILITY_EXPANSION_UNCONFIRMED_BY_SPOT"

    decay = analyze_bucket_divergence(
        _breadth_from_deltas(
            spot_change=0.5,
            ce_deltas=[-3.0, -3.0, -3.0, -3.0, -3.0],
            pe_deltas=[-3.0, -3.0, -3.0, -3.0, -3.0],
        )
    )
    assert decay["divergence"]["is_divergent"] is False
    assert decay["divergence"]["type"] == "PREMIUM_DECAY_COMPRESSION"


def test_upstream_error_propagation_and_timeframes_wrapper():
    err = analyze_bucket_divergence({"status": "INCOMPLETE_FIVE_STRIKE_CLUSTER"})
    assert err["status"] == "INCOMPLETE_FIVE_STRIKE_CLUSTER"
    assert err["oi_analytics_enabled"] is False

    good_b = _breadth_from_deltas(
        spot_change=10.0,
        ce_deltas=[5.5, 5.5, 5.5, 5.5, 5.5],
        pe_deltas=[-5.0, -5.0, -5.0, -5.0, -5.0],
    )
    wrapped = analyze_timeframes_divergence(
        {
            "status": "OK",
            "selected_expiry": "2026-12-29",
            "latest_timestamp": "2026-12-28T09:31:00+00:00",
            "snapshots_used": 1200,
            "delta_basis": "bar",
            "timeframes": {
                "1m": {"latest_completed": good_b, "current_forming": {"status": "INSUFFICIENT_DATA"}}
            },
        }
    )
    assert wrapped["status"] == "OK"
    assert wrapped["timeframes"]["1m"]["latest_completed"]["divergence"]["type"] == "CONFIRMED_BULLISH_ALIGNMENT"
    assert wrapped["timeframes"]["1m"]["current_forming"]["status"] == "INSUFFICIENT_DATA"

    with pytest.raises(ValueError):
        analyze_bucket_divergence(good_b, spot_move_threshold_pts=0)
