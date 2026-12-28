"""Focused unit tests for Step 9: Market Regime Classification engine."""

from intelligence.breadth_engine import analyze_bucket_breadth
from intelligence.divergence_engine import analyze_bucket_divergence
from intelligence.regime_engine import (
    classify_bucket_regime,
    classify_timeframes_regime,
)


def _run_pipeline(
    *,
    spot_change: float,
    ce_deltas: list[float],
    pe_deltas: list[float],
    shadow_oi: dict | None = None,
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
    bucket = {
        "window_minutes": 1,
        "bucket_start": "2026-12-28T09:35:00+00:00",
        "bucket_end": "2026-12-28T09:36:00+00:00",
        "is_complete": True,
        "is_contiguous_with_prev": True,
        "spot": {
            "open": spot_open,
            "close": round(spot_open + spot_change, 6),
            "change": spot_change,
            "change_pct": round((spot_change / spot_open) * 100.0, 6),
        },
        "contracts": contracts,
    }
    b = analyze_bucket_breadth(bucket, delta_basis="bar")
    d = analyze_bucket_divergence(b)
    return b, d, classify_bucket_regime(b, d, shadow_oi_context=shadow_oi)


def test_clean_bullish_and_bearish_expansion():
    _, _, bull = _run_pipeline(
        spot_change=12.0,
        ce_deltas=[6.5, 6.2, 6.0, 5.5, 5.0],
        pe_deltas=[-5.5, -5.8, -6.0, -6.5, -7.0],
    )
    assert bull["status"] == "OK"
    assert bull["regime"]["label"] == "BULLISH_EXPANSION"
    assert bull["regime"]["directional_bias"] == "BULLISH"
    assert bull["regime"]["structure_quality"] == "CLEAN"
    assert bull["oi_analytics_enabled"] is False
    assert bull["directional_verdict_enabled"] is False
    assert bull["execution_enabled"] is False

    _, _, bear = _run_pipeline(
        spot_change=-12.0,
        ce_deltas=[-6.5, -6.2, -6.0, -5.5, -5.0],
        pe_deltas=[6.5, 6.8, 7.0, 7.5, 8.0],
    )
    assert bear["status"] == "OK"
    assert bear["regime"]["label"] == "BEARISH_EXPANSION"
    assert bear["regime"]["directional_bias"] == "BEARISH"
    assert bear["regime"]["structure_quality"] == "CLEAN"


def test_bullish_and_bearish_drift_with_straddle_decay():
    _, _, bull_decay = _run_pipeline(
        spot_change=8.0,
        ce_deltas=[4.0, 4.0, 3.5, 3.0, 2.5],
        pe_deltas=[-5.0, -5.0, -5.0, -5.0, -5.0],
    )
    assert bull_decay["regime"]["label"] == "BULLISH_DRIFT_DECAY"
    assert bull_decay["regime"]["directional_bias"] == "BULLISH"
    assert bull_decay["regime"]["structure_quality"] == "DECAY_DRAGGED"

    _, _, bear_decay = _run_pipeline(
        spot_change=-8.0,
        ce_deltas=[-5.0, -5.0, -5.0, -5.0, -5.0],
        pe_deltas=[4.0, 4.0, 3.5, 3.0, 2.5],
    )
    assert bear_decay["regime"]["label"] == "BEARISH_DRIFT_DECAY"
    assert bear_decay["regime"]["directional_bias"] == "BEARISH"
    assert bear_decay["regime"]["structure_quality"] == "DECAY_DRAGGED"


def test_divergence_and_options_leading_regimes():
    _, _, div = _run_pipeline(
        spot_change=12.0,
        ce_deltas=[-1.0, -1.0, -1.0, -1.0, -1.0],
        pe_deltas=[-5.0, -5.0, -5.0, -5.0, -5.0],
    )
    assert div["regime"]["label"] == "SPOT_PREMIUM_DIVERGENCE"
    assert div["regime"]["sub_state"] == "SPOT_UP_CE_LAGGING_STRONG"
    assert div["regime"]["directional_bias"] == "NEUTRAL"
    assert div["regime"]["structure_quality"] == "DIVERGENT"

    _, _, lead = _run_pipeline(
        spot_change=1.0,
        ce_deltas=[5.0, 5.0, 5.0, 5.0, 5.0],
        pe_deltas=[-4.5, -4.5, -4.5, -4.5, -4.5],
    )
    assert lead["regime"]["label"] == "OPTIONS_LEADING_PRESSURE"
    assert lead["regime"]["directional_bias"] == "BULLISH"
    assert lead["regime"]["structure_quality"] == "DIVERGENT"


def test_range_compression_and_volatility_expansion():
    _, _, comp = _run_pipeline(
        spot_change=0.5,
        ce_deltas=[-3.0, -3.0, -3.0, -3.0, -3.0],
        pe_deltas=[-3.0, -3.0, -3.0, -3.0, -3.0],
    )
    assert comp["regime"]["label"] == "RANGE_COMPRESSION"
    assert comp["regime"]["directional_bias"] == "NEUTRAL"
    assert comp["regime"]["structure_quality"] == "COMPRESSED"

    # Gate 2 catches BROAD_BOTH_UP even if Spot moves
    _, _, vol = _run_pipeline(
        spot_change=8.0,
        ce_deltas=[4.0, 4.0, 4.0, 4.0, 4.0],
        pe_deltas=[4.0, 4.0, 4.0, 4.0, 4.0],
    )
    assert vol["regime"]["label"] == "VOLATILITY_EXPANSION"
    assert vol["regime"]["structure_quality"] == "UNSTABLE"


def test_no_clear_edge_data_degraded_and_shadow_oi_quarantine():
    shadow = {"atm_ce_5m_delta": -575900.0, "freshness": "FRESH"}
    _, _, neutral = _run_pipeline(
        spot_change=1.0,
        ce_deltas=[1.0, 1.0, 0.0, -1.0, -1.0],
        pe_deltas=[-1.0, -1.0, 0.0, 1.0, 1.0],
        shadow_oi=shadow,
    )
    assert neutral["regime"]["label"] == "NO_CLEAR_EDGE"
    assert neutral["shadow_oi"]["status"] == "PROVISIONAL"
    assert neutral["shadow_oi"]["used_in_classification"] is False
    assert neutral["shadow_oi"]["context"] == shadow

    degraded = classify_bucket_regime(
        {"status": "INCOMPLETE_FIVE_STRIKE_CLUSTER"},
        {"status": "INCOMPLETE_FIVE_STRIKE_CLUSTER"},
    )
    assert degraded["status"] == "DATA_DEGRADED"
    assert degraded["regime"]["label"] == "DATA_DEGRADED"

    b, d, _ = _run_pipeline(
        spot_change=10.0,
        ce_deltas=[6.0, 6.0, 6.0, 6.0, 6.0],
        pe_deltas=[-6.0, -6.0, -6.0, -6.0, -6.0],
    )
    d_mismatch = {**d, "bucket_start": "2026-12-28T09:99:00+00:00"}
    mismatch = classify_bucket_regime(b, d_mismatch)
    assert mismatch["status"] == "DATA_DEGRADED"
    assert mismatch["regime"]["sub_state"] == "MISMATCHED_BUCKET_INPUTS"


def test_classify_timeframes_regime_wrapper():
    b, d, _ = _run_pipeline(
        spot_change=12.0,
        ce_deltas=[6.5, 6.2, 6.0, 5.5, 5.0],
        pe_deltas=[-5.5, -5.8, -6.0, -6.5, -7.0],
    )
    res = classify_timeframes_regime(
        {
            "status": "OK",
            "selected_expiry": "2026-12-29",
            "latest_timestamp": "2026-12-28T09:36:00+00:00",
            "snapshots_used": 1200,
            "delta_basis": "bar",
            "timeframes": {
                "1m": {"latest_completed": b, "current_forming": {"status": "INSUFFICIENT_DATA"}}
            },
        },
        {
            "status": "OK",
            "timeframes": {
                "1m": {"latest_completed": d, "current_forming": {"status": "INSUFFICIENT_DATA"}}
            },
        },
    )
    assert res["status"] == "OK"
    assert res["timeframes"]["1m"]["latest_completed"]["regime"]["label"] == "BULLISH_EXPANSION"
    assert res["timeframes"]["1m"]["current_forming"]["status"] == "DATA_DEGRADED"
