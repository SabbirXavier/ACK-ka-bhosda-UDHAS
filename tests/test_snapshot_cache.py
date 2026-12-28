import pytest
import intelligence.snapshot_cache as module


def make_row(row_id, timestamp, spot=25300):
    return {
        "id": row_id,
        "timestamp": timestamp,
        "underlying": "NIFTY",
        "spot_price": None,
        "market_data": {
            "quotes": [{"ltp": spot}],
            "option_chain": [
                {
                    "strike": 25300,
                    "option_type": "CE",
                    "expiry": "2026-12-29",
                    "ltp": 100,
                    "open_interest": 5000,
                }
            ],
        },
    }


@pytest.fixture
def fake_database(monkeypatch):
    rows = [
        make_row(1, "2026-12-28T09:15:00+05:30"),
        make_row(2, "2026-12-28T09:16:00+05:30"),
        make_row(3, "2026-12-28T09:17:00+05:30"),
    ]

    def get_snapshots(underlying, limit, ascending=False):
        selected = sorted(rows, key=lambda r: r["id"], reverse=True)[:limit]
        return sorted(selected, key=lambda r: r["id"], reverse=ascending)

    def get_after_id(underlying, last_id):
        return sorted(
            [r for r in rows if r["id"] > last_id],
            key=lambda r: r["id"],
        )

    def latest_id(underlying):
        return max((r["id"] for r in rows), default=0)

    monkeypatch.setattr(module, "get_market_snapshots", get_snapshots)
    monkeypatch.setattr(module, "get_market_snapshots_after_id", get_after_id)
    monkeypatch.setattr(module, "get_latest_market_snapshot_id", latest_id)

    return rows


def test_cold_load_normalizes_and_sorts(fake_database):
    cache = module.SnapshotCache()
    result = cache.get_snapshots(limit=3)

    assert [r["id"] for r in result] == [1, 2, 3]
    assert result[0]["spot"] == 25300
    assert result[0]["contracts"][0]["open_interest"] == 5000


def test_warm_load_adds_new_rows(fake_database):
    cache = module.SnapshotCache()
    cache.get_snapshots(limit=3)

    fake_database.append(
        make_row(4, "2026-12-28T09:18:00+05:30")
    )

    result = cache.get_snapshots(limit=3)

    assert [r["id"] for r in result] == [2, 3, 4]


def test_out_of_order_timestamp_is_sorted(fake_database):
    cache = module.SnapshotCache()
    cache.get_snapshots(limit=4)

    fake_database.append(
        make_row(4, "2026-12-28T09:14:00+05:30")
    )

    result = cache.get_snapshots(limit=4)

    assert [r["id"] for r in result] == [4, 1, 2, 3]


def test_database_reset_rebuilds_cache(fake_database):
    cache = module.SnapshotCache()
    cache.get_snapshots(limit=3)

    fake_database[:] = [
        make_row(1, "2026-12-28T10:00:00+05:30"),
        make_row(2, "2026-12-28T10:01:00+05:30"),
    ]

    result = cache.get_snapshots(limit=3)

    assert [r["id"] for r in result] == [1, 2]
    assert result[0]["spot"] == 25300


def test_limit_change_rebuilds_cache(fake_database):
    cache = module.SnapshotCache()

    assert len(cache.get_snapshots(limit=3)) == 3
    assert len(cache.get_snapshots(limit=2)) == 2


def test_separate_underlyings_have_separate_cache_entries(
    fake_database, monkeypatch
):
    original = module.get_market_snapshots

    def get_snapshots(underlying, limit, ascending=False):
        if underlying == "BANKNIFTY":
            return [
                {
                    **make_row(10, "2026-12-28T09:15:00+05:30"),
                    "underlying": "BANKNIFTY",
                }
            ]
        return original(underlying, limit, ascending)

    monkeypatch.setattr(module, "get_market_snapshots", get_snapshots)

    cache = module.SnapshotCache()
    nifty = cache.get_snapshots("NIFTY", 3)
    banknifty = cache.get_snapshots("BANKNIFTY", 3)

    assert nifty[0]["underlying"] == "NIFTY"
    assert banknifty[0]["underlying"] == "BANKNIFTY"


def test_invalid_limits_rejected():
    cache = module.SnapshotCache()

    for limit in (0, -1, 1201, True, 1.5):
        with pytest.raises(ValueError):
            cache.get_snapshots(limit=limit)
