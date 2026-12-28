"""Step 16 unit tests: 3m/5m read-only OI Buildup Context Engine (Lots + Easy Hinglish)."""

from datetime import datetime, timezone

from intelligence.oi_context_engine import (
    NIFTY_LOT_SIZE,
    analyze_window_oi_context,
)
from intelligence.sprint2_api import build_sprint2_intelligence


def _make_oi_snapshots(ce_ltp_d, ce_oi_lots_d, pe_ltp_d, pe_oi_lots_d):
    strikes = [25300.0, 25350.0, 25400.0, 25450.0, 25500.0]
    snaps = []
    for idx_t, (ts, frac) in enumerate((
        ("2026-12-28T09:20:10+00:00", 0.0),
        ("2026-12-28T09:24:50+00:00", 1.0),
    )):
        contracts = []
        for s in strikes:
            contracts.append({
                "strike": s,
                "option_type": "CE",
                "expiry": "2026-12-29",
                "ltp": round(120.0 + ce_ltp_d * frac, 2),
                "open_interest": 1000 * NIFTY_LOT_SIZE + int(ce_oi_lots_d * frac) * NIFTY_LOT_SIZE,
            })
            contracts.append({
                "strike": s,
                "option_type": "PE",
                "expiry": "2026-12-29",
                "ltp": round(110.0 + pe_ltp_d * frac, 2),
                "open_interest": 1000 * NIFTY_LOT_SIZE + int(pe_oi_lots_d * frac) * NIFTY_LOT_SIZE,
            })
        snaps.append({
            "id": idx_t + 1,
            "timestamp": ts,
            "underlying": "NIFTY",
            "spot": 25400.0,
            "contracts": contracts,
        })
    return snaps


def test_1m_is_explicitly_excluded():
    res = analyze_window_oi_context(
        [],
        tf_label="1m",
        bucket_start="2026-12-28T09:20:00+00:00",
        bucket_end="2026-12-28T09:21:00+00:00",
        atm=25400.0,
    )
    assert res["status"] == "EXCLUDED_1M_CADENCE"
    assert res["used_in_classification"] is False
    assert "1m" in res["hinglish_scenario"]


def test_bullish_bearish_and_range_oi_scenarios():
    bull_snaps = _make_oi_snapshots(ce_ltp_d=5.0, ce_oi_lots_d=50, pe_ltp_d=-4.0, pe_oi_lots_d=60)
    bull = analyze_window_oi_context(
        bull_snaps,
        tf_label="5m",
        bucket_start="2026-12-28T09:20:00+00:00",
        bucket_end="2026-12-28T09:25:00+00:00",
        atm=25400.0,
        selected_expiry="2026-12-29",
    )
    assert bull["status"] == "OK"
    assert bull["ce"]["delta_oi_lots"] == 250.0
    assert bull["pe"]["delta_oi_lots"] == 300.0
    assert bull["ce"]["state"] == "LONG_BUILDUP"
    assert bull["pe"]["state"] == "SHORT_BUILDUP"
    assert bull["scenario"] == "BULLISH_OI_SUPPORT"
    assert bull["bias"] == "BULLISH"
    assert bull["used_in_classification"] is False

    bear_snaps = _make_oi_snapshots(ce_ltp_d=-4.0, ce_oi_lots_d=80, pe_ltp_d=5.0, pe_oi_lots_d=70)
    bear = analyze_window_oi_context(
        bear_snaps,
        tf_label="3m",
        bucket_start="2026-12-28T09:20:00+00:00",
        bucket_end="2026-12-28T09:25:00+00:00",
        atm=25400.0,
    )
    assert bear["scenario"] == "BEARISH_OI_PRESSURE"
    assert bear["bias"] == "BEARISH"

    rng_snaps = _make_oi_snapshots(ce_ltp_d=-3.0, ce_oi_lots_d=60, pe_ltp_d=-3.0, pe_oi_lots_d=60)
    rng = analyze_window_oi_context(
        rng_snaps,
        tf_label="5m",
        bucket_start="2026-12-28T09:20:00+00:00",
        bucket_end="2026-12-28T09:25:00+00:00",
        atm=25400.0,
    )
    assert rng["scenario"] == "RANGE_WRITING_BOTH_SIDES"
    assert rng["bias"] == "NEUTRAL"


def test_sprint2_api_attaches_oi_context_without_affecting_gate3_or_gate4():
    strikes = [25200.0, 25250.0, 25300.0, 25350.0, 25400.0, 25450.0, 25500.0, 25550.0]
    snaps = []
    sid = 1
    for minute in range(20, 26):
        step = minute - 20
        for sec in (10, 50):
            tick = step + (0.6 if sec == 50 else 0.0)
            contracts = []
            for idx, s in enumerate(strikes):
                contracts.append({
                    "strike": s,
                    "option_type": "CE",
                    "expiry": "2026-12-29",
                    "ltp": round(250.0 - idx * 25.0 + tick * 6.0, 2),
                    "open_interest": (1000 + int(tick * 25)) * NIFTY_LOT_SIZE,
                })
                contracts.append({
                    "strike": s,
                    "option_type": "PE",
                    "expiry": "2026-12-29",
                    "ltp": round(40.0 + idx * 20.0 - tick * 5.0, 2),
                    "open_interest": (1000 + int(tick * 35)) * NIFTY_LOT_SIZE,
                })
            snaps.append({
                "id": sid,
                "timestamp": f"2026-12-28T09:{minute:02d}:{sec:02d}+00:00",
                "underlying": "NIFTY",
                "spot": round(25340.0 + tick * 10.0, 2),
                "contracts": contracts,
            })
            sid += 1

    payload = build_sprint2_intelligence(
        snapshots_override=snaps,
        as_of=datetime(2026, 12, 28, 9, 25, 52, tzinfo=timezone.utc),
        allow_stale=False,
    )
    assert payload["status"] == "OK"
    assert payload["shadow_oi"]["used_in_classification"] is False
    assert payload["shadow_oi"]["used_in_alignment"] is False

    oi5 = payload["timeframes"]["5m"]["latest_completed"]["oi_context"]
    oi3 = payload["timeframes"]["3m"]["latest_completed"]["oi_context"]
    oi1 = payload["timeframes"]["1m"]["latest_completed"]["oi_context"]
    assert oi5["status"] == "OK"
    assert oi3["status"] == "OK"
    assert oi1["status"] == "EXCLUDED_1M_CADENCE"
    assert oi5["bias"] == "BULLISH"
    assert oi5["used_in_classification"] is False
