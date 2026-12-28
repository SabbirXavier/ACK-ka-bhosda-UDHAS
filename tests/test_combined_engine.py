from datetime import datetime, timedelta, timezone

from intelligence.combined_engine import analyze_combined


BASE = datetime(2026, 12, 28, 9, 15, tzinfo=timezone.utc)


def make_snapshot(seconds, spot, ce_ltp, pe_ltp, ce_oi, pe_oi):
    stamp = BASE + timedelta(seconds=seconds)
    return {
        "timestamp": stamp.isoformat(),
        "spot": spot,
        "contracts": [
            {
                "strike": 25300,
                "option_type": "CE",
                "expiry": "2026-12-29",
                "ltp": ce_ltp,
                "open_interest": ce_oi,
            },
            {
                "strike": 25300,
                "option_type": "PE",
                "expiry": "2026-12-29",
                "ltp": pe_ltp,
                "open_interest": pe_oi,
            },
        ],
    }


def test_combines_spot_premium_and_oi():
    result = analyze_combined([
        make_snapshot(-300, 25300, 100, 80, 1000, 2000),
        make_snapshot(0, 25320, 110, 75, 1200, 1800),
    ], current_time=BASE)

    assert result["status"] == "OK"
    assert result["spot"]["5m_change"] == 20
    assert result["contracts"]["25300_CE_2026-12-29"]["premium_change"]["5m"] == 10
    assert result["contracts"]["25300_PE_2026-12-29"]["premium_change"]["5m"] == -5
    assert result["contracts"]["25300_CE_2026-12-29"]["oi"]["lookbacks"]["5m"]["oi_delta"] == 200


def test_oi_and_directional_verdicts_remain_disabled():
    result = analyze_combined([
        make_snapshot(0, 25300, 100, 80, 1000, 2000),
    ], current_time=BASE)

    assert result["oi_analytics_enabled"] is False
    assert result["directional_verdict_enabled"] is False
    assert result["alerts_enabled"] is False


def test_empty_input_is_safe():
    result = analyze_combined([])

    assert result["status"] == "INSUFFICIENT_DATA"
    assert result["contracts"] == {}
    assert result["directional_verdict_enabled"] is False


def test_latest_chain_defines_contract_universe():
    old = make_snapshot(-300, 25300, 100, 80, 1000, 2000)
    current = make_snapshot(0, 25320, 110, 75, 1200, 1800)
    current["contracts"] = current["contracts"][:1]

    result = analyze_combined([old, current], current_time=BASE)

    assert list(result["contracts"]) == ["25300_CE_2026-12-29"]
