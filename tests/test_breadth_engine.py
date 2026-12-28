"""Focused unit tests for Step 7: CE/PE strength, 5-strike breadth, and ATM straddle."""

from datetime import datetime, timezone

import pytest

from intelligence.breadth_engine import (
    analyze_bucket_breadth,
    analyze_timeframes_breadth,
)
from intelligence.timeframe_aggregator import aggregate_timeframes


def _make_bucket(
    *,
    spot_open: float = 25340.0,
    spot_close: float = 25350.0,
    ce_deltas: list[float] | None = None,
    pe_deltas: list[float] | None = None,
    is_contiguous: bool = True,
    omit_contract: str | None = None,
):
    strikes = [25250.0, 25300.0, 25350.0, 25400.0, 25450.0]
    ce_opens = [150.0, 115.0, 80.0, 55.0, 35.0]
    pe_opens = [30.0, 45.0, 60.0, 85.0, 115.0]
    ce_deltas = ce_deltas if ce_deltas is not None else [10.0, 10.0, 10.0, 10.0, 10.0]
    pe_deltas = pe_deltas if pe_deltas is not None else [-8.0, -8.0, -8.0, -8.0, -8.0]

    contracts = {}
    for s, co, cd, po, pd in zip(strikes, ce_opens, ce_deltas, pe_opens, pe_deltas):
        ce_key = f"{s}_CE"
        pe_key = f"{s}_PE"
        if ce_key != omit_contract:
            contracts[ce_key] = {
                "strike": s,
                "option_type": "CE",
                "open": co,
                "close": round(co + cd, 6),
                "change": cd,
                "change_pct": round((cd / co) * 100.0, 6),
                "prev_close_change": cd if is_contiguous else None,
                "prev_close_change_pct": round((cd / co) * 100.0, 6) if is_contiguous else None,
            }
        if pe_key != omit_contract:
            contracts[pe_key] = {
                "strike": s,
                "option_type": "PE",
                "open": po,
                "close": round(po + pd, 6),
                "change": pd,
                "change_pct": round((pd / po) * 100.0, 6),
                "prev_close_change": pd if is_contiguous else None,
                "prev_close_change_pct": round((pd / po) * 100.0, 6) if is_contiguous else None,
            }

    spot_change = round(spot_close - spot_open, 6)
    return {
        "window_minutes": 1,
        "bucket_start": "2026-12-28T09:24:00+00:00",
        "bucket_end": "2026-12-28T09:25:00+00:00",
        "is_complete": True,
        "is_contiguous_with_prev": is_contiguous,
        "spot": {
            "open": spot_open,
            "close": spot_close,
            "change": spot_change,
            "change_pct": round((spot_change / spot_open) * 100.0, 6),
            "prev_close_change": spot_change if is_contiguous else None,
            "prev_close_change_pct": round((spot_change / spot_open) * 100.0, 6) if is_contiguous else None,
        },
        "contracts": contracts,
    }


def test_broad_ce_up_pe_down_and_straddle_expansion():
    bucket = _make_bucket()
    res = analyze_bucket_breadth(bucket, delta_basis="bar")

    assert res["status"] == "OK"
    assert res["atm"] == 25350.0
    assert res["paired_strikes_count"] == 5
    assert res["oi_analytics_enabled"] is False
    assert res["directional_verdict_enabled"] is False
    assert res["execution_enabled"] is False

    b = res["breadth"]
    assert b["cluster_state"] == "BROAD_CE_UP_PE_DOWN"
    assert b["bullish_breadth_count"] == 5
    assert b["bearish_breadth_count"] == 0
    assert b["net_breadth_score"] == 1.0
    assert b["ce_counts"] == {"up": 5, "down": 0, "flat": 0}
    assert b["pe_counts"] == {"up": 0, "down": 5, "flat": 0}

    s = res["strength"]
    assert s["avg_ce_change"] == 10.0
    assert s["avg_pe_change"] == -8.0
    assert s["avg_synthetic_forward_change"] == 18.0
    assert s["relative_strength_pct_spread"] > 0

    straddle = res["atm_straddle"]
    assert straddle["strike"] == 25350.0
    assert straddle["close"] == 142.0  # (80+10) + (60-8)
    assert straddle["change"] == 2.0
    assert straddle["state"] == "EXPANDING"


def test_broad_both_down_compression_and_straddle_contraction():
    bucket = _make_bucket(
        spot_open=25350.0,
        spot_close=25350.5,
        ce_deltas=[-3.0, -3.0, -3.0, -3.0, -3.0],
        pe_deltas=[-4.0, -4.0, -4.0, -4.0, -4.0],
    )
    res = analyze_bucket_breadth(bucket, delta_basis="bar")
    assert res["status"] == "OK"
    assert res["breadth"]["cluster_state"] == "BROAD_BOTH_DOWN"
    assert res["breadth"]["net_breadth_score"] == 0.0
    assert res["atm_straddle"]["change"] == -7.0
    assert res["atm_straddle"]["state"] == "CONTRACTING"


def test_broad_both_up_volatility_expansion():
    bucket = _make_bucket(
        ce_deltas=[5.0, 5.0, 5.0, 5.0, 5.0],
        pe_deltas=[6.0, 6.0, 6.0, 6.0, 6.0],
    )
    res = analyze_bucket_breadth(bucket, delta_basis="bar")
    assert res["status"] == "OK"
    assert res["breadth"]["cluster_state"] == "BROAD_BOTH_UP"
    assert res["atm_straddle"]["change"] == 11.0
    assert res["atm_straddle"]["state"] == "EXPANDING"


def test_mixed_breadth_and_flat_tick_band():
    bucket = _make_bucket(
        ce_deltas=[4.0, 3.0, 0.02, -3.0, -4.0],
        pe_deltas=[-4.0, -3.0, -0.03, 3.0, 4.0],
    )
    res = analyze_bucket_breadth(bucket, delta_basis="bar")
    assert res["status"] == "OK"
    assert res["breadth"]["cluster_state"] == "MIXED_BREADTH"
    assert res["breadth"]["classification_counts"]["CE_UP_PE_DOWN"] == 2
    assert res["breadth"]["classification_counts"]["CE_DOWN_PE_UP"] == 2
    assert res["breadth"]["classification_counts"]["BOTH_FLAT"] == 1
    assert res["breadth"]["net_breadth_score"] == 0.0


def test_incomplete_cluster_rejected_without_zero_coercion():
    bucket = _make_bucket(omit_contract="25450.0_PE")
    res = analyze_bucket_breadth(bucket, delta_basis="bar")
    assert res["status"] == "INCOMPLETE_FIVE_STRIKE_CLUSTER"
    assert res["paired_strikes_count"] == 4
    assert res["missing_contracts"] == ["25450.0_PE"]
    assert res["oi_analytics_enabled"] is False


def test_non_contiguous_bucket_blocked_for_prev_close_basis():
    bucket = _make_bucket(is_contiguous=False)
    prev_res = analyze_bucket_breadth(bucket, delta_basis="prev_close")
    assert prev_res["status"] == "INSUFFICIENT_CONTIGUOUS_HISTORY"

    bar_res = analyze_bucket_breadth(bucket, delta_basis="bar")
    assert bar_res["status"] == "OK"


def test_invalid_arguments_and_end_to_end_aggregator_pipeline():
    with pytest.raises(ValueError):
        analyze_bucket_breadth({}, delta_basis="invalid")

    strikes = [25250.0, 25300.0, 25350.0, 25400.0, 25450.0]
    snaps = []
    # 6 minutes (09:20..09:25 UTC) with clear bullish drift across all 5 strikes
    for minute in range(20, 26):
        step = minute - 20
        for sec in (10, 50):
            tick = step + (0.4 if sec == 50 else 0.0)
            contracts = []
            for idx, strike in enumerate(strikes):
                contracts.append({
                    "strike": strike,
                    "option_type": "CE",
                    "expiry": "2026-12-29",
                    "ltp": round(150.0 - idx * 25.0 + tick * 2.0, 2),
                })
                contracts.append({
                    "strike": strike,
                    "option_type": "PE",
                    "expiry": "2026-12-29",
                    "ltp": round(30.0 + idx * 20.0 - tick * 1.5, 2),
                })
            snaps.append({
                "timestamp": f"2026-12-28T09:{minute:02d}:{sec:02d}+00:00",
                "underlying": "NIFTY",
                "spot": round(25345.0 + tick * 2.5, 2),
                "contracts": contracts,
            })

    as_of = datetime(2026, 12, 28, 9, 25, 52, tzinfo=timezone.utc)
    agg = aggregate_timeframes(snaps, windows_minutes=(1, 3, 5), as_of=as_of)
    breadth = analyze_timeframes_breadth(agg, delta_basis="bar")

    assert breadth["status"] == "OK"
    assert breadth["oi_analytics_enabled"] is False
    for tf in ("1m", "3m", "5m"):
        lc = breadth["timeframes"][tf]["latest_completed"]
        assert lc["status"] == "OK", tf
        assert lc["breadth"]["cluster_state"] == "BROAD_CE_UP_PE_DOWN", tf
        assert lc["paired_strikes_count"] == 5, tf
