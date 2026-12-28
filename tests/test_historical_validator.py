"""Focused unit tests for Step 14: Historical Replay & Calibration engine."""

from intelligence.historical_validator import (
    build_historical_timeframes,
    extract_strike_from_symbol,
    run_historical_replay,
)


def _mock_session():
    strikes = [25200.0, 25250.0, 25300.0, 25350.0, 25400.0, 25450.0, 25500.0, 25550.0]
    spot_candles = []
    option_candles = []

    # 15 contiguous 1-minute candles (09:15..09:29 IST) with steady bullish drift
    for i in range(15):
        ts = f"2026-12-23T09:{15 + i:02d}:00+0530"
        s_open = 25300.0 + i * 6.0
        s_close = s_open + 6.0
        spot_candles.append({
            "candle_timestamp": ts,
            "open": s_open,
            "high": s_close + 1.0,
            "low": s_open - 1.0,
            "close": s_close,
        })
        for idx, strike in enumerate(strikes):
            ce_open = 260.0 - idx * 25.0 + i * 3.5
            ce_close = ce_open + 3.5
            pe_open = 60.0 + idx * 20.0 - i * 2.5
            pe_close = max(5.0, pe_open - 2.5)
            option_candles.append({
                "trading_symbol": f"NIFTY26DEC{int(strike)}CE",
                "option_type": "CE",
                "expiry": "2026-12-29",
                "candle_timestamp": ts,
                "open": ce_open,
                "high": ce_close + 0.5,
                "low": ce_open - 0.5,
                "close": ce_close,
            })
            option_candles.append({
                "trading_symbol": f"NIFTY26DEC{int(strike)}PE",
                "option_type": "PE",
                "expiry": "2026-12-29",
                "candle_timestamp": ts,
                "open": pe_open,
                "high": pe_open + 0.5,
                "low": pe_close - 0.5,
                "close": pe_close,
            })

    return {
        "status": "OK",
        "trade_date": "2026-12-23",
        "selected_expiry": "2026-12-29",
        "spot_candles": spot_candles,
        "option_candles": option_candles,
    }


def test_extract_strike_from_symbol():
    assert extract_strike_from_symbol("NIFTY26DEC23550CE") == 23550.0
    assert extract_strike_from_symbol("NIFTY26DEC25400PE") == 25400.0
    assert extract_strike_from_symbol("INVALID") is None


def test_historical_ohlc_rollup_and_zero_lookahead_replay():
    session = _mock_session()
    built = build_historical_timeframes(
        session["spot_candles"],
        session["option_candles"],
        windows_minutes=(1, 3, 5),
        selected_expiry="2026-12-29",
    )
    assert built["status"] == "OK"
    assert built["timeframes"]["1m"]["bucket_count"] == 15
    assert built["timeframes"]["3m"]["bucket_count"] == 5
    assert built["timeframes"]["5m"]["bucket_count"] == 3
    assert built["timeframes"]["5m"]["gaps_detected"] == 0

    b5_0 = built["timeframes"]["5m"]["buckets"][0]
    assert b5_0["spot"]["open"] == 25300.0
    assert b5_0["spot"]["close"] == 25330.0
    assert b5_0["spot"]["change"] == 30.0

    rep = run_historical_replay(
        trade_date="2026-12-23",
        delta_basis="bar",
        preloaded_session=session,
    )
    assert rep["status"] == "OK"
    assert rep["oi_analytics_enabled"] is False
    assert rep["directional_verdict_enabled"] is False
    assert rep["execution_enabled"] is False

    # First 4 minutes (09:15..09:18) must be skipped until first 5m bar closes at 09:20 IST
    assert rep["mtf_warmup_skipped_minutes"] == 4
    assert rep["mtf_evaluated_minutes"] == 11
    assert "FULL_BULLISH_ALIGNMENT" in rep["mtf_alignment_forward_spot"]
    stats = rep["mtf_alignment_forward_spot"]["FULL_BULLISH_ALIGNMENT"]
    assert stats["fwd_5m_mean_pts"] > 0
    assert stats["fwd_5m_up_pct"] == 100.0
