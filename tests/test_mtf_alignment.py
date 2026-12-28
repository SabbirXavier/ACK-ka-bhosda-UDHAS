"""Focused unit tests for Step 11: Multi-Timeframe Alignment engine (Gate 4)."""

from datetime import datetime, timezone

import pytest

from intelligence.mtf_alignment import (
    analyze_mtf_alignment,
    run_sprint2_intelligence_pipeline,
)


def _tf_cls(label: str, bias: str, quality: str, *, status: str = "OK", start: str = "2026-12-28T09:40:00+00:00"):
    return {
        "status": status,
        "bucket_start": start,
        "bucket_end": "2026-12-28T09:41:00+00:00",
        "regime": {
            "label": label,
            "sub_state": label,
            "directional_bias": bias,
            "structure_quality": quality,
        },
        "evidence": {"spot_change": 5.0, "basis_gap": 0.5},
    }


def _wrap(tf5, tf3, tf1):
    return {
        "status": "OK",
        "selected_expiry": "2026-12-29",
        "latest_timestamp": "2026-12-28T09:44:00+00:00",
        "snapshots_used": 1200,
        "delta_basis": "bar",
        "timeframes": {
            "5m": {"latest_completed": tf5, "current_forming": tf5},
            "3m": {"latest_completed": tf3, "current_forming": tf3},
            "1m": {"latest_completed": tf1, "current_forming": tf1},
        },
        "shadow_oi": {"status": "PROVISIONAL", "used_in_classification": False, "context": None},
    }


def test_full_bullish_and_decay_dragged_alignment():
    clean = analyze_mtf_alignment(
        _wrap(
            _tf_cls("BULLISH_EXPANSION", "BULLISH", "CLEAN"),
            _tf_cls("BULLISH_EXPANSION", "BULLISH", "CLEAN"),
            _tf_cls("BULLISH_EXPANSION", "BULLISH", "CLEAN"),
        )
    )
    assert clean["status"] == "OK"
    assert clean["alignment"]["state"] == "FULL_BULLISH_ALIGNMENT"
    assert clean["alignment"]["clarity"] == "HIGH"
    assert clean["alignment"]["alignment_score"] == 1.0
    assert clean["oi_analytics_enabled"] is False
    assert clean["directional_verdict_enabled"] is False
    assert clean["execution_enabled"] is False
    assert clean["shadow_oi"]["used_in_alignment"] is False

    dragged = analyze_mtf_alignment(
        _wrap(
            _tf_cls("BEARISH_DRIFT_DECAY", "BEARISH", "DECAY_DRAGGED"),
            _tf_cls("BEARISH_EXPANSION", "BEARISH", "CLEAN"),
            _tf_cls("BEARISH_EXPANSION", "BEARISH", "CLEAN"),
        )
    )
    assert dragged["alignment"]["state"] == "FULL_BEARISH_ALIGNMENT_DECAY_DRAGGED"
    assert dragged["alignment"]["clarity"] == "MODERATE"
    assert dragged["alignment"]["alignment_score"] == -1.0


def test_higher_tf_pause_pullback_and_3m_divergence_friction():
    pause = analyze_mtf_alignment(
        _wrap(
            _tf_cls("BULLISH_EXPANSION", "BULLISH", "CLEAN"),
            _tf_cls("BULLISH_EXPANSION", "BULLISH", "CLEAN"),
            _tf_cls("NO_CLEAR_EDGE", "NEUTRAL", "NEUTRAL"),
        )
    )
    assert pause["alignment"]["state"] == "HIGHER_TF_BULLISH_1M_PAUSE"
    assert pause["alignment"]["alignment_score"] == 0.8

    pullback = analyze_mtf_alignment(
        _wrap(
            _tf_cls("BULLISH_EXPANSION", "BULLISH", "CLEAN"),
            _tf_cls("BULLISH_EXPANSION", "BULLISH", "CLEAN"),
            _tf_cls("BEARISH_EXPANSION", "BEARISH", "CLEAN"),
        )
    )
    assert pullback["alignment"]["state"] == "HIGHER_TF_BULLISH_1M_PULLBACK"
    assert pullback["alignment"]["alignment_score"] == 0.6

    # Matches actual live tape: 5m bearish decay, 3m divergence, 1m neutral
    friction = analyze_mtf_alignment(
        _wrap(
            _tf_cls("BEARISH_DRIFT_DECAY", "BEARISH", "DECAY_DRAGGED"),
            _tf_cls("SPOT_PREMIUM_DIVERGENCE", "NEUTRAL", "DIVERGENT"),
            _tf_cls("NO_CLEAR_EDGE", "NEUTRAL", "NEUTRAL"),
        )
    )
    assert friction["alignment"]["state"] == "ANCHOR_WITH_3M_DIVERGENCE_FRICTION"
    assert friction["alignment"]["clarity"] == "LOW"
    assert friction["alignment"]["alignment_score"] == -0.5


def test_volatility_compression_conflict_and_early_impulse():
    vol = analyze_mtf_alignment(
        _wrap(
            _tf_cls("VOLATILITY_EXPANSION", "NEUTRAL", "UNSTABLE"),
            _tf_cls("BULLISH_EXPANSION", "BULLISH", "CLEAN"),
            _tf_cls("BULLISH_EXPANSION", "BULLISH", "CLEAN"),
        )
    )
    assert vol["alignment"]["state"] == "VOLATILITY_EXPANSION_UNSTABLE"
    assert vol["alignment"]["clarity"] == "NONE"

    comp = analyze_mtf_alignment(
        _wrap(
            _tf_cls("RANGE_COMPRESSION", "NEUTRAL", "COMPRESSED"),
            _tf_cls("RANGE_COMPRESSION", "NEUTRAL", "COMPRESSED"),
            _tf_cls("NO_CLEAR_EDGE", "NEUTRAL", "NEUTRAL"),
        )
    )
    assert comp["alignment"]["state"] == "MULTI_TF_RANGE_COMPRESSION"

    conflict = analyze_mtf_alignment(
        _wrap(
            _tf_cls("BULLISH_EXPANSION", "BULLISH", "CLEAN"),
            _tf_cls("BEARISH_EXPANSION", "BEARISH", "CLEAN"),
            _tf_cls("BEARISH_EXPANSION", "BEARISH", "CLEAN"),
        )
    )
    assert conflict["alignment"]["state"] == "CONFLICTING_HIGHER_TIMEFRAMES"
    assert conflict["alignment"]["alignment_score"] == 0.0

    early = analyze_mtf_alignment(
        _wrap(
            _tf_cls("NO_CLEAR_EDGE", "NEUTRAL", "NEUTRAL"),
            _tf_cls("BULLISH_EXPANSION", "BULLISH", "CLEAN"),
            _tf_cls("BULLISH_EXPANSION", "BULLISH", "CLEAN"),
        )
    )
    assert early["alignment"]["state"] == "EARLY_BULLISH_IMPULSE_UNCONFIRMED_5M"
    assert early["alignment"]["alignment_score"] == 0.5


def test_degraded_timeframe_and_invalid_scope():
    degraded = analyze_mtf_alignment(
        _wrap(
            _tf_cls("DATA_DEGRADED", "NEUTRAL", "DEGRADED", status="DATA_DEGRADED"),
            _tf_cls("BULLISH_EXPANSION", "BULLISH", "CLEAN"),
            _tf_cls("BULLISH_EXPANSION", "BULLISH", "CLEAN"),
        )
    )
    assert degraded["status"] == "DATA_DEGRADED"
    assert degraded["alignment"]["state"] == "DEGRADED_TIMEFRAME_DATA"
    assert "DEGRADED_5M" in degraded["alignment"]["reasons"]

    with pytest.raises(ValueError):
        analyze_mtf_alignment({}, bucket_scope="bad_scope")


def test_end_to_end_sprint2_pipeline():
    strikes = [25200.0, 25250.0, 25300.0, 25350.0, 25400.0, 25450.0, 25500.0, 25550.0]
    snaps = []
    # 6 clean bullish minutes (09:20..09:25 UTC) -> 5m, 3m, 1m all complete & bullish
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
                "timestamp": f"2026-12-28T09:{minute:02d}:{sec:02d}+00:00",
                "underlying": "NIFTY",
                "spot": round(25340.0 + tick * 10.0, 2),
                "contracts": contracts,
            })

    as_of = datetime(2026, 12, 28, 9, 26, 0, tzinfo=timezone.utc)
    res = run_sprint2_intelligence_pipeline(
        snaps,
        as_of=as_of,
        enforce_freshness=False,
    )
    assert res["status"] == "OK"
    assert res["oi_analytics_enabled"] is False
    assert res["mtf_alignment"]["status"] == "OK"
    assert res["mtf_alignment"]["alignment"]["state"] == "FULL_BULLISH_ALIGNMENT"
    assert res["mtf_alignment"]["alignment"]["clarity"] == "HIGH"
