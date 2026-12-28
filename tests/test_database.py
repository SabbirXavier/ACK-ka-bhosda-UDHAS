import json
import sqlite3

import pytest

import database.db as db


@pytest.fixture
def temporary_database(tmp_path, monkeypatch):
    database_path = tmp_path / "test_market_brain.db"
    monkeypatch.setattr(db, "DATABASE_PATH", database_path)

    db.init_database()
    return database_path


def test_save_market_snapshot(temporary_database):
    market_data = {
        "CE": [{"symbol": "NIFTY_TEST_CE", "ltp": 150.5}],
        "PE": [{"symbol": "NIFTY_TEST_PE", "ltp": 120.5}],
    }

    snapshot_id = db.save_market_snapshot(
        underlying="NIFTY",
        spot_price=25000.0,
        expiry="2026-12-29",
        market_data=market_data,
    )

    with db.get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM market_snapshots WHERE id = ?",
            (snapshot_id,),
        ).fetchone()

    assert row is not None
    assert row["underlying"] == "NIFTY"
    assert row["spot_price"] == 25000.0
    assert row["expiry"] == "2026-12-29"
    assert json.loads(row["market_data"]) == market_data


def test_reject_invalid_underlying(temporary_database):
    with pytest.raises(ValueError):
        db.save_market_snapshot(
            underlying=" ",
            spot_price=25000.0,
            expiry=None,
            market_data={},
        )


def test_reject_non_dictionary_market_data(temporary_database):
    with pytest.raises(ValueError):
        db.save_market_snapshot(
            underlying="NIFTY",
            spot_price=25000.0,
            expiry=None,
            market_data=[],
        )


def test_reject_non_finite_json_values(temporary_database):
    with pytest.raises(ValueError):
        db.save_market_snapshot(
            underlying="NIFTY",
            spot_price=25000.0,
            expiry=None,
            market_data={"ltp": float("nan")},
        )

    with db.get_connection() as conn:
        count = conn.execute(
            "SELECT COUNT(*) FROM market_snapshots"
        ).fetchone()[0]

    assert count == 0


def test_snapshot_rollback_on_database_error(temporary_database):
    with pytest.raises(sqlite3.IntegrityError):
        with db.get_connection() as conn:
            conn.execute(
                """
                INSERT INTO market_snapshots
                (timestamp, underlying, spot_price, expiry, market_data)
                VALUES (?, ?, ?, ?, ?)
                """,
                (None, "NIFTY", 25000, None, "{}"),
            )

    with db.get_connection() as conn:
        count = conn.execute(
            "SELECT COUNT(*) FROM market_snapshots"
        ).fetchone()[0]

    assert count == 0


def test_get_market_snapshots(temporary_database):
    db.save_market_snapshot(
        underlying="NIFTY",
        spot_price=25000.0,
        expiry="2026-12-29",
        market_data={"ltp": 25000},
        timestamp="2026-12-23T09:15:00+00:00",
    )

    db.save_market_snapshot(
        underlying="NIFTY",
        spot_price=25010.0,
        expiry="2026-12-29",
        market_data={"ltp": 25010},
        timestamp="2026-12-23T09:16:00+00:00",
    )

    db.save_market_snapshot(
        underlying="BANKNIFTY",
        spot_price=60000.0,
        expiry="2026-12-29",
        market_data={"ltp": 60000},
        timestamp="2026-12-23T09:17:00+00:00",
    )

    snapshots = db.get_market_snapshots("NIFTY")

    assert len(snapshots) == 2
    assert snapshots[0]["spot_price"] == 25000.0
    assert snapshots[1]["spot_price"] == 25010.0
    assert snapshots[0]["market_data"] == {"ltp": 25000}


def test_get_market_snapshots_limit_and_descending(temporary_database):
    for minute in range(3):
        db.save_market_snapshot(
            underlying="NIFTY",
            spot_price=25000.0 + minute,
            expiry=None,
            market_data={"minute": minute},
            timestamp=f"2026-12-23T09:{15 + minute:02d}:00+00:00",
        )

    snapshots = db.get_market_snapshots(
        "NIFTY",
        limit=2,
        ascending=False,
    )

    assert len(snapshots) == 2
    assert snapshots[0]["market_data"]["minute"] == 2
    assert snapshots[1]["market_data"]["minute"] == 1


def test_get_market_snapshots_reject_invalid_limit(temporary_database):
    with pytest.raises(ValueError):
        db.get_market_snapshots("NIFTY", limit=0)


# --------------------------------------------------
# HISTORICAL SPOT CANDLE TESTS
# --------------------------------------------------

def test_save_historical_spot_candles(temporary_database):
    candles = [
        ["2026-12-23T09:15:00+0530", 25409.6, 25423.7,
         25354.6, 25369.1, 0],
        ["2026-12-23T09:16:00+0530", 25368.05, 25416.2,
         25356.65, 25404.35, 0],
    ]

    inserted = db.save_historical_spot_candles(
        candles=candles,
        trade_date="2026-12-23",
    )

    assert inserted == 2

    saved = db.get_historical_spot_candles("2026-12-23")

    assert len(saved) == 2
    assert saved[0]["open"] == 25409.6
    assert saved[0]["close"] == 25369.1
    assert saved[0]["volume"] == 0


def test_spot_candle_duplicate_protection(temporary_database):
    candles = [
        ["2026-12-23T09:15:00+0530", 100, 110, 95, 105, 0]
    ]

    first = db.save_historical_spot_candles(
        candles, "2026-12-23"
    )
    second = db.save_historical_spot_candles(
        candles, "2026-12-23"
    )

    assert first == 1
    assert second == 0
    assert len(db.get_historical_spot_candles("2026-12-23")) == 1


def test_spot_candle_rejects_invalid_ohlc(temporary_database):
    candles = [
        ["2026-12-23T09:15:00+0530", 100, 90, 95, 105, 0]
    ]

    with pytest.raises(ValueError):
        db.save_historical_spot_candles(
            candles, "2026-12-23"
        )

    assert db.get_historical_spot_candles("2026-12-23") == []


def test_spot_candle_rejects_wrong_trade_date(temporary_database):
    candles = [
        ["2026-12-24T09:15:00+0530", 100, 110, 95, 105, 0]
    ]

    with pytest.raises(ValueError):
        db.save_historical_spot_candles(
            candles, "2026-12-23"
        )


def test_spot_candle_rejects_duplicate_input_timestamp(temporary_database):
    candle = ["2026-12-23T09:15:00+0530", 100, 110, 95, 105, 0]

    with pytest.raises(ValueError):
        db.save_historical_spot_candles(
            [candle, candle], "2026-12-23"
        )


def test_spot_candle_rejects_non_finite_values(temporary_database):
    candles = [
        ["2026-12-23T09:15:00+0530", 100, float("nan"), 95, 105, 0]
    ]

    with pytest.raises(ValueError):
        db.save_historical_spot_candles(
            candles, "2026-12-23"
        )


def test_spot_candle_retrieval_is_chronological(temporary_database):
    candles = [
        ["2026-12-23T09:17:00+0530", 102, 110, 100, 108, 0],
        ["2026-12-23T09:15:00+0530", 100, 105, 95, 102, 0],
        ["2026-12-23T09:16:00+0530", 102, 108, 99, 104, 0],
    ]

    db.save_historical_spot_candles(candles, "2026-12-23")

    saved = db.get_historical_spot_candles("2026-12-23")

    assert [row["candle_timestamp"] for row in saved] == [
        "2026-12-23T09:15:00+0530",
        "2026-12-23T09:16:00+0530",
        "2026-12-23T09:17:00+0530",
    ]
