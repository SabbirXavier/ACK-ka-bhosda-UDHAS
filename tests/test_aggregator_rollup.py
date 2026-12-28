"""Step 17B parity tests: verify single-pass 1m + roll-up matches tick-by-tick aggregation."""

from datetime import datetime, timezone

from intelligence.timeframe_aggregator import (
    _aggregate_parsed_window,
    _prepare_snapshots,
    aggregate_timeframes,
)


def _sample_snapshots_with_gap_and_repeats():
    strikes = [25300.0, 25350.0, 25400.0, 25450.0, 25500.0]
    snaps = []
    # Include repeated prices, a missing-spot tick, and a 2-minute gap (skip min 23-24)
    minutes = [20, 21, 22, 25, 26, 27]
    for m_idx, minute in enumerate(minutes):
        for sec, delta in ((10, 0.0), (30, 0.0), (50, 1.5)):
            contracts = []
            for s_idx, strike in enumerate(strikes):
                contracts.append({
                    "strike": strike,
                    "option_type": "CE",
                    "expiry": "2026-12-29",
                    "ltp": round(150.0 - s_idx * 20.0 + m_idx * 2.0 + delta, 2),
                })
                contracts.append({
                    "strike": strike,
                    "option_type": "PE",
                    "expiry": "2026-12-29",
                    "ltp": round(40.0 + s_idx * 15.0 - m_idx * 1.5 - delta, 2),
                })
            spot_val = None if (minute == 21 and sec == 30) else round(25400.0 + m_idx * 5.0 + delta, 2)
            snaps.append({
                "timestamp": f"2026-12-28T09:{minute:02d}:{sec:02d}+00:00",
                "underlying": "NIFTY",
                "spot": spot_val,
                "contracts": contracts,
            })
    return snaps


def test_rollup_matches_reference_tick_by_tick_exactly():
    snaps = _sample_snapshots_with_gap_and_repeats()
    as_of = datetime(2026, 12, 28, 9, 28, 0, tzinfo=timezone.utc)

    fast = aggregate_timeframes(
        snaps,
        windows_minutes=(1, 3, 5),
        as_of=as_of,
        enforce_freshness=False,
    )
    assert fast["status"] == "OK"

    status, prepared = _prepare_snapshots(snaps, as_of=as_of, enforce_freshness=False)
    assert status == "OK"

    for minutes in (1, 3, 5):
        ref_tf = _aggregate_parsed_window(prepared, minutes)
        fast_tf = fast["timeframes"][f"{minutes}m"]
        assert fast_tf == ref_tf, f"Mismatch on {minutes}m window"


def test_rollup_preserves_ambiguous_expiry_guard():
    snaps = _sample_snapshots_with_gap_and_repeats()[:2]
    snaps[1]["contracts"][0]["expiry"] = "2027-01-05"
    res = aggregate_timeframes(snaps, windows_minutes=(1, 3, 5), enforce_freshness=False)
    assert res["status"] == "AMBIGUOUS_EXPIRY"
    assert res["expiries_found"] == ["2026-12-29", "2027-01-05"]
