from datetime import datetime, timedelta, timezone

from intelligence.oi_tracker import analyze_oi


BASE = datetime(2026, 12, 28, 9, 15, tzinfo=timezone.utc)


def snapshot(seconds, oi=1000, ltp=100):
    stamp = BASE + timedelta(seconds=seconds)
    return {
        "timestamp": stamp.isoformat(),
        "contracts": [{
            "strike": 25300,
            "option_type": "CE",
            "expiry": "2026-12-29",
            "open_interest": oi,
            "ltp": ltp,
        }],
    }


def contract(result):
    return next(iter(result["contracts"].values()))


def test_repeated_oi_is_deduplicated():
    result = analyze_oi([
        snapshot(0, 1000),
        snapshot(1, 1000),
        snapshot(2, 1000),
    ])
    item = contract(result)

    assert item["distinct_oi_updates"] == 1
    assert item["observation_state"] == "VALUE_UNCHANGED"
    assert item["current_oi"] == 1000


def test_changed_oi_creates_new_update():
    result = analyze_oi([
        snapshot(0, 1000),
        snapshot(60, 1100),
    ])
    item = contract(result)

    assert item["distinct_oi_updates"] == 2
    assert item["observation_state"] == "VALUE_CHANGED"
    assert item["current_oi"] == 1100


def test_five_minute_oi_delta():
    result = analyze_oi([
        snapshot(0, 1000),
        snapshot(60, 1050),
        snapshot(120, 1100),
        snapshot(180, 1150),
        snapshot(240, 1200),
        snapshot(300, 1250),
    ])
    item = contract(result)

    assert item["lookbacks"]["5m"]["status"] == "OK"
    assert item["lookbacks"]["5m"]["oi_delta"] == 250


def test_ten_minute_reference_can_be_missing():
    result = analyze_oi([
        snapshot(0, 1000),
        snapshot(300, 1200),
    ])
    item = contract(result)

    assert item["lookbacks"]["10m"]["status"] == "NO_REFERENCE"
    assert item["lookbacks"]["10m"]["oi_delta"] is None


def test_unchanged_poll_does_not_refresh_oi_freshness():
    result = analyze_oi(
        [
            snapshot(0, 1000),
            snapshot(60, 1000),
            snapshot(120, 1000),
            snapshot(181, 1000),
        ],
        current_time=BASE + timedelta(seconds=181),
    )
    item = contract(result)

    assert item["last_observed_age_seconds"] == 0
    assert item["last_value_change_age_seconds"] == 181
    assert item["freshness"] == "STALE"
    assert item["observation_state"] == "VALUE_UNCHANGED"


def test_stale_oi_is_detected():
    result = analyze_oi(
        [snapshot(0, 1000)],
        current_time=BASE + timedelta(seconds=181),
    )
    assert contract(result)["freshness"] == "STALE"


def test_missing_oi_is_not_converted_to_zero():
    result = analyze_oi([
        snapshot(0, None),
        snapshot(60, 1000),
    ])
    item = contract(result)

    assert item["current_oi"] == 1000
    assert item["distinct_oi_updates"] == 1


def test_oi_analytics_remain_disabled():
    result = analyze_oi([snapshot(0, 1000)])

    assert result["oi_analytics_enabled"] is False
    assert result["oi_status"] == "PROVISIONAL"


def test_invalid_contract_side_is_ignored():
    bad = snapshot(0, 1000)
    bad["contracts"][0]["option_type"] = "XX"

    result = analyze_oi([bad])

    assert result["status"] == "NO_VALID_OI"
    assert result["contracts"] == {}
