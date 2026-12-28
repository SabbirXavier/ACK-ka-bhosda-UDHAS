"""Focused unit tests for Step 4: 1-minute parameterized timeframe aggregation."""

from datetime import datetime, timezone

import pytest

from intelligence.timeframe_aggregator import (
    aggregate_timeframes,
    aggregate_window,
)


def _snap(ts: str, spot, contracts=None):
    return {
        "timestamp": ts,
        "underlying": "NIFTY",
        "spot": spot,
        "contracts": contracts or [],
    }


def test_empty_and_invalid_window():
    res = aggregate_window([], window_minutes=1)
    assert res["status"] == "INSUFFICIENT_DATA"
    assert res["buckets"] == []
    assert res["oi_analytics_enabled"] is False
    assert res["execution_enabled"] is False

    for bad in (0, -1, True, 1.5, "1"):
        with pytest.raises(ValueError):
            aggregate_window([], window_minutes=bad)


def test_stale_observation_rejected_when_freshness_enforced():
    snaps = [_snap("2026-12-28T09:20:00+00:00", 25350.0)]
    as_of = datetime(2026, 12, 28, 9, 20, 10, tzinfo=timezone.utc)

    res = aggregate_window(snaps, window_minutes=1, as_of=as_of)
    assert res["status"] == "STALE_CURRENT_OBSERVATION"
    assert res["buckets"] == []

    # Historical replay mode bypasses wall-clock freshness check safely
    hist_forming = aggregate_window(snaps, window_minutes=1, as_of=as_of, enforce_freshness=False)
    assert hist_forming["status"] == "OK"
    assert hist_forming["bucket_count"] == 1
    assert hist_forming["buckets"][0]["is_complete"] is False  # 09:20-09:21 bar still open at 09:20:10

    as_of_closed = datetime(2026, 12, 28, 9, 21, 0, tzinfo=timezone.utc)
    hist_closed = aggregate_window(snaps, window_minutes=1, as_of=as_of_closed, enforce_freshness=False)
    assert hist_closed["status"] == "OK"
    assert hist_closed["buckets"][0]["is_complete"] is True


def test_one_minute_ohlc_distinct_changes_and_forming_bar():
    snaps = [
        # Out-of-order deliberately to verify timestamp sorting
        _snap(
            "2026-12-28T09:24:30+00:00",
            25355.0,
            [
                {"strike": 25350, "option_type": "CE", "expiry": "2026-12-29", "ltp": 84.0, "open_interest": 1000},
                {"strike": 25350, "option_type": "PE", "expiry": "2026-12-29", "ltp": 58.0, "open_interest": 2000},
            ],
        ),
        _snap(
            "2026-12-28T09:24:05+00:00",
            25350.0,
            [
                {"strike": 25350, "option_type": "CE", "expiry": "2026-12-29", "ltp": 80.0, "open_interest": 1000},
                {"strike": 25350, "option_type": "PE", "expiry": "2026-12-29", "ltp": 62.0, "open_interest": 2000},
            ],
        ),
        _snap(
            "2026-12-28T09:24:45+00:00",
            25355.0,  # unchanged tick
            [
                {"strike": 25350, "option_type": "CE", "expiry": "2026-12-29", "ltp": 84.0, "open_interest": 1000},
                {"strike": 25350, "option_type": "PE", "expiry": "2026-12-29", "ltp": 59.0, "open_interest": 2000},
            ],
        ),
        # Forming 09:25 minute bar
        _snap(
            "2026-12-28T09:25:10+00:00",
            25360.0,
            [
                {"strike": 25350, "option_type": "CE", "expiry": "2026-12-29", "ltp": 88.0, "open_interest": 1000},
                {"strike": 25350, "option_type": "PE", "expiry": "2026-12-29", "ltp": 55.0, "open_interest": 2000},
            ],
        ),
    ]
    as_of = datetime(2026, 12, 28, 9, 25, 12, tzinfo=timezone.utc)

    res = aggregate_window(snaps, window_minutes=1, as_of=as_of)
    assert res["status"] == "OK"
    assert res["selected_expiry"] == "2026-12-29"
    assert res["bucket_count"] == 2
    assert res["completed_bucket_count"] == 1
    assert res["gaps_detected"] == 0

    b0, b1 = res["buckets"]
    assert b0["bucket_start"] == "2026-12-28T09:24:00+00:00"
    assert b0["bucket_end"] == "2026-12-28T09:25:00+00:00"
    assert b0["is_complete"] is True
    assert b0["spot"]["open"] == 25350.0
    assert b0["spot"]["high"] == 25355.0
    assert b0["spot"]["low"] == 25350.0
    assert b0["spot"]["close"] == 25355.0
    assert b0["spot"]["change"] == 5.0
    assert b0["spot"]["observations"] == 3
    assert b0["spot"]["distinct_changes"] == 1  # unchanged 25355 tick not double-counted

    ce0 = b0["contracts"]["25350.0_CE"]
    assert ce0["open"] == 80.0
    assert ce0["close"] == 84.0
    assert ce0["change"] == 4.0
    assert ce0["observations"] == 3
    assert ce0["distinct_changes"] == 1

    assert b1["bucket_start"] == "2026-12-28T09:25:00+00:00"
    assert b1["is_complete"] is False
    assert b1["is_contiguous_with_prev"] is True
    assert b1["spot"]["prev_close_change"] == 5.0
    assert b1["contracts"]["25350.0_CE"]["prev_close_change"] == 4.0
    assert b1["contracts"]["25350.0_PE"]["prev_close_change"] == -4.0

    assert res["latest_completed_bucket"]["bucket_start"] == b0["bucket_start"]
    assert res["current_bucket"]["bucket_start"] == b1["bucket_start"]


def test_gap_detection_no_interpolation_and_no_bridge_delta():
    snaps = [
        _snap("2026-12-28T09:20:10+00:00", 25300.0),
        # 09:21 and 09:22 missing completely
        _snap("2026-12-28T09:23:10+00:00", 25330.0),
    ]
    as_of = datetime(2026, 12, 28, 9, 23, 12, tzinfo=timezone.utc)

    res = aggregate_window(snaps, window_minutes=1, as_of=as_of)
    assert res["status"] == "OK"
    assert res["bucket_count"] == 2  # missing minutes NOT fabricated
    assert res["gaps_detected"] == 2
    assert res["buckets"][1]["is_contiguous_with_prev"] is False
    assert res["buckets"][1]["spot"]["prev_close_change"] is None


def test_missing_values_never_converted_to_zero():
    snaps = [
        _snap(
            "2026-12-28T09:24:05+00:00",
            None,
            [
                {"strike": 25350, "option_type": "CE", "ltp": None},
                {"strike": 25350, "option_type": "PE", "ltp": float("nan")},
                {"strike": 25400, "option_type": "CE", "ltp": True},
            ],
        ),
    ]
    as_of = datetime(2026, 12, 28, 9, 24, 7, tzinfo=timezone.utc)

    res = aggregate_window(snaps, window_minutes=1, as_of=as_of)
    assert res["status"] == "OK"
    b = res["buckets"][0]
    assert b["spot"]["open"] is None
    assert b["spot"]["close"] is None
    assert b["spot"]["observations"] == 0
    assert b["contracts"] == {}


def test_ambiguous_expiry_rejected_unless_explicitly_selected():
    snaps = [
        _snap(
            "2026-12-28T09:24:05+00:00",
            25350.0,
            [
                {"strike": 25350, "option_type": "CE", "expiry": "2026-12-29", "ltp": 80.0},
                {"strike": 25350, "option_type": "CE", "expiry": "2027-01-05", "ltp": 190.0},
            ],
        )
    ]
    as_of = datetime(2026, 12, 28, 9, 24, 7, tzinfo=timezone.utc)

    ambiguous = aggregate_window(snaps, window_minutes=1, as_of=as_of)
    assert ambiguous["status"] == "AMBIGUOUS_EXPIRY"
    assert ambiguous["expiries_found"] == ["2026-12-29", "2027-01-05"]

    filtered = aggregate_window(snaps, window_minutes=1, expiry="2026-12-29", as_of=as_of)
    assert filtered["status"] == "OK"
    assert filtered["selected_expiry"] == "2026-12-29"
    assert filtered["buckets"][0]["contracts"]["25350.0_CE"]["close"] == 80.0


def test_single_pass_multi_timeframe_entrypoint_1m():
    snaps = [
        _snap("2026-12-28T09:24:05+00:00", 25350.0),
        _snap("2026-12-28T09:25:05+00:00", 25355.0),
    ]
    as_of = datetime(2026, 12, 28, 9, 25, 7, tzinfo=timezone.utc)

    res = aggregate_timeframes(snaps, windows_minutes=(1,), as_of=as_of)
    assert res["status"] == "OK"
    assert "1m" in res["timeframes"]
    assert res["timeframes"]["1m"]["bucket_count"] == 2


def test_three_minute_alignment_and_gap_handling():
    # UTC 03:45 = IST 09:15; 03:48 = 09:18; 03:51 skipped; 03:54 = 09:24
    snaps = [
        _snap("2026-12-28T03:45:10+00:00", 25300.0),
        _snap("2026-12-28T03:47:50+00:00", 25310.0),
        _snap("2026-12-28T03:48:05+00:00", 25315.0),
        _snap("2026-12-28T03:54:10+00:00", 25340.0),
    ]
    as_of = datetime(2026, 12, 28, 3, 54, 12, tzinfo=timezone.utc)

    res = aggregate_window(snaps, window_minutes=3, as_of=as_of)
    assert res["status"] == "OK"
    assert res["window_label"] == "3m"
    assert res["bucket_count"] == 3
    assert res["completed_bucket_count"] == 2
    assert res["gaps_detected"] == 1

    b0, b1, b2 = res["buckets"]
    assert b0["bucket_start"] == "2026-12-28T03:45:00+00:00"
    assert b0["bucket_end"] == "2026-12-28T03:48:00+00:00"
    assert b0["spot"]["open"] == 25300.0
    assert b0["spot"]["close"] == 25310.0
    assert b0["spot"]["change"] == 10.0
    assert b0["is_complete"] is True

    assert b1["bucket_start"] == "2026-12-28T03:48:00+00:00"
    assert b1["is_contiguous_with_prev"] is True
    assert b1["spot"]["prev_close_change"] == 5.0
    assert b1["is_complete"] is True

    assert b2["bucket_start"] == "2026-12-28T03:54:00+00:00"
    assert b2["is_contiguous_with_prev"] is False
    assert b2["spot"]["prev_close_change"] is None
    assert b2["is_complete"] is False


def test_five_minute_alignment_contracts_and_gap_handling():
    # UTC 03:45 = IST 09:15; 03:50 = 09:20; 03:55 skipped; 04:00 = 09:30
    snaps = [
        _snap(
            "2026-12-28T03:45:10+00:00",
            25300.0,
            [
                {"strike": 25350, "option_type": "CE", "expiry": "2026-12-29", "ltp": 80.0},
                {"strike": 25350, "option_type": "PE", "expiry": "2026-12-29", "ltp": 60.0},
            ],
        ),
        _snap(
            "2026-12-28T03:49:50+00:00",
            25320.0,
            [
                {"strike": 25350, "option_type": "CE", "expiry": "2026-12-29", "ltp": 90.0},
                {"strike": 25350, "option_type": "PE", "expiry": "2026-12-29", "ltp": 50.0},
            ],
        ),
        _snap(
            "2026-12-28T03:50:15+00:00",
            25325.0,
            [
                {"strike": 25350, "option_type": "CE", "expiry": "2026-12-29", "ltp": 93.0},
                {"strike": 25350, "option_type": "PE", "expiry": "2026-12-29", "ltp": 48.0},
            ],
        ),
        _snap(
            "2026-12-28T04:00:05+00:00",
            25350.0,
            [
                {"strike": 25350, "option_type": "CE", "expiry": "2026-12-29", "ltp": 105.0},
                {"strike": 25350, "option_type": "PE", "expiry": "2026-12-29", "ltp": 38.0},
            ],
        ),
    ]
    as_of = datetime(2026, 12, 28, 4, 0, 7, tzinfo=timezone.utc)

    res = aggregate_window(snaps, window_minutes=5, as_of=as_of)
    assert res["status"] == "OK"
    assert res["window_label"] == "5m"
    assert res["bucket_count"] == 3
    assert res["completed_bucket_count"] == 2
    assert res["gaps_detected"] == 1

    b0, b1, b2 = res["buckets"]
    assert b0["bucket_start"] == "2026-12-28T03:45:00+00:00"
    assert b0["bucket_end"] == "2026-12-28T03:50:00+00:00"
    assert b0["contracts"]["25350.0_CE"]["change"] == 10.0
    assert b0["contracts"]["25350.0_PE"]["change"] == -10.0

    assert b1["bucket_start"] == "2026-12-28T03:50:00+00:00"
    assert b1["is_contiguous_with_prev"] is True
    assert b1["contracts"]["25350.0_CE"]["prev_close_change"] == 3.0
    assert b1["contracts"]["25350.0_PE"]["prev_close_change"] == -2.0

    assert b2["bucket_start"] == "2026-12-28T04:00:00+00:00"
    assert b2["is_contiguous_with_prev"] is False
    assert b2["contracts"]["25350.0_CE"]["prev_close_change"] is None
    assert b2["is_complete"] is False


def test_multi_timeframe_1m_3m_5m_ohlc_invariants():
    # 15 contiguous minutes (09:15..09:29 UTC) -> 15x 1m, 5x 3m, 3x 5m
    spot_seq = [
        25300, 25308, 25304, 25312, 25315,
        25310, 25302, 25298, 25305, 25311,
        25318, 25325, 25320, 25329, 25332,
    ]
    snaps = []
    for i, spot in enumerate(spot_seq):
        minute = 15 + i
        snaps.append(
            _snap(
                f"2026-12-28T09:{minute:02d}:30+00:00",
                float(spot),
                [
                    {"strike": 25350, "option_type": "CE", "expiry": "2026-12-29", "ltp": 80.0 + i},
                    {"strike": 25350, "option_type": "PE", "expiry": "2026-12-29", "ltp": 65.0 - 0.5 * i},
                ],
            )
        )

    as_of = datetime(2026, 12, 28, 9, 30, 0, tzinfo=timezone.utc)
    res = aggregate_timeframes(
        snaps,
        windows_minutes=(1, 3, 5),
        as_of=as_of,
        enforce_freshness=False,
    )
    assert res["status"] == "OK"
    assert res["oi_analytics_enabled"] is False
    assert res["directional_verdict_enabled"] is False
    assert res["execution_enabled"] is False

    tf1 = res["timeframes"]["1m"]
    tf3 = res["timeframes"]["3m"]
    tf5 = res["timeframes"]["5m"]

    assert tf1["completed_bucket_count"] == 15
    assert tf3["completed_bucket_count"] == 5
    assert tf5["completed_bucket_count"] == 3
    assert tf1["gaps_detected"] == 0
    assert tf3["gaps_detected"] == 0
    assert tf5["gaps_detected"] == 0

    # Verify exact 1m -> 3m and 1m -> 5m OHLC roll-up invariants
    for label, step, buckets in (("3m", 3, tf3["buckets"]), ("5m", 5, tf5["buckets"])):
        for idx, b in enumerate(buckets):
            chunk = tf1["buckets"][idx * step : (idx + 1) * step]
            assert b["spot"]["open"] == chunk[0]["spot"]["open"], label
            assert b["spot"]["close"] == chunk[-1]["spot"]["close"], label
            assert b["spot"]["high"] == max(c["spot"]["high"] for c in chunk), label
            assert b["spot"]["low"] == min(c["spot"]["low"] for c in chunk), label
            assert b["snapshot_count"] == sum(c["snapshot_count"] for c in chunk), label
