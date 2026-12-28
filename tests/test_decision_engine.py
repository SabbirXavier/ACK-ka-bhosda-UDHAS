from datetime import datetime, timedelta, timezone

from intelligence.decision_engine import (
    calculate_rolling_changes,
    OI_VERDICT,
)


def make_snapshot(seconds, spot, ce, pe):
    stamp = datetime(2026, 12, 28, 9, 15, tzinfo=timezone.utc)
    stamp += timedelta(seconds=seconds)
    return {
        "timestamp": stamp.isoformat(),
        "spot": spot,
        "contracts": [
            {"strike": 25300, "option_type": "CE", "ltp": ce},
            {"strike": 25300, "option_type": "PE", "ltp": pe},
        ],
    }


def test_rolling_changes_use_prior_snapshot():
    now = datetime.now(timezone.utc)
    current = {
        "timestamp": now.isoformat(),
        "spot": 101,
        "contracts": [
            {"strike": 100, "option_type": "CE", "ltp": 15},
        ],
    }
    prior = {
        "timestamp": (now - timedelta(seconds=300)).isoformat(),
        "spot": 99,
        "contracts": [
            {"strike": 100, "option_type": "CE", "ltp": 12},
        ],
    }

    result = calculate_rolling_changes([prior, current])

    assert result["status"] == "OK"
    assert result["lookbacks"]["5m"]["spot_change"] == 2
    assert result["lookbacks"]["5m"]["premium_changes"]["100_CE"] == 3


def test_missing_lookback_is_not_fabricated():
    now = datetime.now(timezone.utc)
    current = {
        "timestamp": now.isoformat(),
        "spot": 100,
        "contracts": [],
    }

    result = calculate_rolling_changes([current])

    assert result["lookbacks"]["5m"]["status"] == "INSUFFICIENT_LOOKBACK"
    assert result["lookbacks"]["10m"]["status"] == "INSUFFICIENT_LOOKBACK"


def test_stale_current_snapshot_is_rejected():
    old = datetime.now(timezone.utc) - timedelta(minutes=2)
    snapshot = {
        "timestamp": old.isoformat(),
        "spot": 100,
        "contracts": [],
    }

    result = calculate_rolling_changes([snapshot])

    assert result["status"] == "STALE_CURRENT_OBSERVATION"


def test_oi_is_always_suspended():
    now = datetime.now(timezone.utc)
    snapshot = {
        "timestamp": now.isoformat(),
        "spot": 100,
        "contracts": [],
    }

    result = calculate_rolling_changes([snapshot])

    assert result["oi_analytics_enabled"] is False
    assert result["oi_verdict"] == OI_VERDICT
    assert "UNVERIFIED" in result["oi_status"]


def test_invalid_ltp_does_not_create_premium_delta():
    now = datetime.now(timezone.utc)
    prior = {
        "timestamp": (now - timedelta(seconds=300)).isoformat(),
        "spot": 100,
        "contracts": [
            {"strike": 100, "option_type": "CE", "ltp": None},
        ],
    }
    current = {
        "timestamp": now.isoformat(),
        "spot": 101,
        "contracts": [
            {"strike": 100, "option_type": "CE", "ltp": 12},
        ],
    }

    result = calculate_rolling_changes([prior, current])

    assert "100_CE" not in result["lookbacks"]["5m"]["premium_changes"]
