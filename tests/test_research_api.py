from datetime import datetime, timedelta, timezone

import intelligence.research_api as api


def make_snapshots():
    base = datetime.now(timezone.utc) - timedelta(minutes=10)
    snapshots = []

    for seconds in (0, 300, 600):
        timestamp = (base + timedelta(seconds=seconds)).isoformat()
        contracts = []

        for strike in (25200, 25250, 25300, 25350, 25400):
            for side in ("CE", "PE"):
                contracts.append({
                    "strike": strike,
                    "option_type": side,
                    "expiry": "2026-12-29",
                    "ltp": 100 + seconds / 60,
                    "open_interest": (
                        100000 + seconds + strike
                        if side == "CE"
                        else 200000 + seconds + strike
                    ),
                })

        snapshots.append({
            "timestamp": timestamp,
            "underlying": "NIFTY",
            "spot_price": 25300 + seconds / 60,
            "expiry": "2026-12-29",
            "market_data": {
                "quotes": [{"ltp": 25300 + seconds / 60}],
                "option_chain": contracts,
            },
        })

    return snapshots


def normalized_snapshots():
    result = []
    for row_id, row in enumerate(make_snapshots(), start=1):
        data = row["market_data"]
        quotes = data.get("quotes") or []
        result.append({
            "id": row_id,
            "timestamp": row["timestamp"],
            "underlying": row["underlying"],
            "spot": row["spot_price"] if row["spot_price"] is not None
                    else quotes[0].get("ltp"),
            "contracts": [
                {
                    "strike": c.get("strike"),
                    "option_type": c.get("option_type"),
                    "expiry": c.get("expiry"),
                    "ltp": c.get("ltp"),
                    "open_interest": c.get("open_interest"),
                }
                for c in data.get("option_chain") or []
            ],
        })
    return result


def test_builds_five_strike_matrix(monkeypatch):
    monkeypatch.setattr(
        api.snapshot_cache,
        "get_snapshots",
        lambda underlying="NIFTY", limit=1200: normalized_snapshots(),
    )

    result = api.build_combined_research()

    assert result["status"] == "OK"
    assert len(result["matrix"]) == 5
    assert sum(row["is_atm"] for row in result["matrix"]) == 1
    assert all(row["CE"] is not None for row in result["matrix"])
    assert all(row["PE"] is not None for row in result["matrix"])


def test_oi_verdict_and_alerts_remain_disabled(monkeypatch):
    monkeypatch.setattr(
        api.snapshot_cache,
        "get_snapshots",
        lambda underlying="NIFTY", limit=1200: normalized_snapshots(),
    )

    result = api.build_combined_research()

    assert result["oi_status"] == "PROVISIONAL"
    assert result["oi_analytics_enabled"] is False
    assert result["directional_verdict_enabled"] is False
    assert result["alerts_enabled"] is False
    assert result["execution_enabled"] is False


def test_empty_database_returns_waiting(monkeypatch):
    monkeypatch.setattr(
        api.snapshot_cache,
        "get_snapshots",
        lambda underlying="NIFTY", limit=1200: [],
    )

    result = api.build_combined_research()

    assert result["status"] == "WAITING_FOR_DATA"
    assert result["matrix"] == []
    assert result["execution_enabled"] is False


def test_invalid_limit_rejected():
    for limit in (0, -1, 1201, True, 1.5):
        try:
            api.build_combined_research(limit=limit)
        except ValueError:
            continue
        raise AssertionError(f"Invalid limit accepted: {limit}")


def test_duplicate_pair_is_rejected(monkeypatch):
    snapshots = make_snapshots()
    snapshots[-1]["market_data"]["option_chain"].append(
        dict(snapshots[-1]["market_data"]["option_chain"][0])
    )

    monkeypatch.setattr(
        api.snapshot_cache,
        "get_snapshots",
        lambda underlying="NIFTY", limit=1200: [
            {
                "id": i,
                "timestamp": row["timestamp"],
                "underlying": row["underlying"],
                "spot": row["spot_price"],
                "contracts": row["market_data"]["option_chain"],
            }
            for i, row in enumerate(snapshots, start=1)
        ],
    )

    result = api.build_combined_research()

    assert result["status"] == "PAIRING_INVALID"
    assert result["pairing_errors"]
    assert result["directional_verdict_enabled"] is False
