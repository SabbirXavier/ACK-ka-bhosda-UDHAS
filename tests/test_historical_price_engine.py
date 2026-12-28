import pytest

import database.db as db

from core.historical_price_engine import (
    HistoricalPriceEngine,
    HistoricalPriceEngineError,
)


@pytest.fixture
def price_database(tmp_path, monkeypatch):
    database_path = tmp_path / "test_price_engine.db"
    monkeypatch.setattr(db, "DATABASE_PATH", database_path)

    db.init_database()

    with db.get_connection() as conn:
        conn.execute("""
            CREATE TABLE historical_option_candles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trade_date TEXT NOT NULL,
                instrument_token INTEGER NOT NULL,
                trading_symbol TEXT NOT NULL,
                option_type TEXT NOT NULL,
                expiry TEXT NOT NULL,
                interval TEXT NOT NULL,
                candle_timestamp TEXT NOT NULL,
                open REAL NOT NULL,
                high REAL NOT NULL,
                low REAL NOT NULL,
                close REAL NOT NULL,
                volume REAL NOT NULL,
                oi REAL,
                oi_status TEXT,
                session_class TEXT NOT NULL,
                raw_candle TEXT
            )
        """)

    return database_path


def insert_option_candles(rows):
    with db.get_connection() as conn:
        conn.executemany("""
            INSERT INTO historical_option_candles (
                trade_date, instrument_token, trading_symbol,
                option_type, expiry, interval, candle_timestamp,
                open, high, low, close, volume,
                oi, oi_status, session_class, raw_candle
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, rows)


def add_spot_candles():
    candles = [
        ["2026-12-23T09:15:00+0530", 100, 102, 99, 101, 0],
        ["2026-12-23T09:16:00+0530", 101, 103, 100, 102, 0],
        ["2026-12-23T09:17:00+0530", 102, 104, 101, 103, 0],
    ]

    db.save_historical_spot_candles(
        candles=candles,
        trade_date="2026-12-23",
    )


def option_rows(option_type="CE", symbol="NIFTY26DEC25500CE"):
    return [
        (
            "2026-12-23", 1001, symbol, option_type,
            "2026-12-29", "1min",
            "2026-12-23T09:15:00+0530",
            100, 102, 99, 101, 1000,
            None, "NOT_RETURNED_BY_PROVIDER",
            "REGULAR_SESSION", "[]",
        ),
        (
            "2026-12-23", 1001, symbol, option_type,
            "2026-12-29", "1min",
            "2026-12-23T09:16:00+0530",
            101, 104, 100, 103, 1200,
            None, "NOT_RETURNED_BY_PROVIDER",
            "REGULAR_SESSION", "[]",
        ),
        (
            "2026-12-23", 1001, symbol, option_type,
            "2026-12-29", "1min",
            "2026-12-23T09:17:00+0530",
            103, 104, 102, 103, 0,
            None, "NOT_RETURNED_BY_PROVIDER",
            "REGULAR_SESSION", "[]",
        ),
    ]


def test_report_reads_aligned_spot_and_option_data(price_database):
    add_spot_candles()
    insert_option_candles(option_rows())

    engine = HistoricalPriceEngine()
    report = engine.build_price_response_report("2026-12-23")

    assert report["status"] == "OK"
    assert report["spot_candles"] == 3
    assert report["option_contracts"] == 1
    assert report["CE"]["contracts"] == 1
    assert report["PE"]["contracts"] == 0
    assert report["CE"]["aligned_changes"] == 2
    assert report["CE"]["active_volume_observations"] == 1
    assert report["CE"]["zero_volume_observations"] == 1
    assert report["CE"]["active_price_change_observations"] == 1
    assert report["oi_status"] == "OI_UNAVAILABLE"


def test_spot_returns_are_calculated_correctly(price_database):
    add_spot_candles()

    engine = HistoricalPriceEngine()
    report = engine.build_price_response_report("2026-12-23")

    assert len(report["spot_returns"]) == 2
    assert report["spot_returns"][0]["change"] == 1
    assert report["spot_returns"][1]["change"] == 1


def test_missing_spot_data_returns_insufficient_status(price_database):
    engine = HistoricalPriceEngine()
    report = engine.build_price_response_report("2026-12-23")

    assert report["status"] == "INSUFFICIENT_DATA"
    assert report["spot_candles"] == 0
    assert report["oi_status"] == "OI_UNAVAILABLE"


def test_reject_invalid_trade_date(price_database):
    engine = HistoricalPriceEngine()

    with pytest.raises(HistoricalPriceEngineError):
        engine.build_price_response_report("23-12-2026")


def test_reject_unsupported_interval(price_database):
    engine = HistoricalPriceEngine()

    with pytest.raises(HistoricalPriceEngineError):
        engine.build_price_response_report(
            "2026-12-23",
            interval="2min",
        )


def test_timestamp_gap_is_not_compared(price_database):
    add_spot_candles()

    rows = option_rows()
    rows = [rows[0], rows[2]]

    insert_option_candles(rows)

    engine = HistoricalPriceEngine()
    report = engine.build_price_response_report("2026-12-23")

    assert report["CE"]["aligned_changes"] == 0
    assert report["CE"]["timestamp_gap_count"] == 1


def test_zero_volume_price_change_is_not_active(price_database):
    add_spot_candles()

    rows = option_rows()
    rows[1] = rows[1][:11] + (0,) + rows[1][12:]

    insert_option_candles(rows)

    engine = HistoricalPriceEngine()
    report = engine.build_price_response_report("2026-12-23")

    assert report["CE"]["zero_volume_observations"] == 2
    assert report["CE"]["active_volume_observations"] == 0
    assert report["CE"]["active_price_change_observations"] == 0


def test_put_contract_is_counted_separately(price_database):
    add_spot_candles()

    rows = option_rows(
        option_type="PE",
        symbol="NIFTY26DEC25500PE",
    )
    insert_option_candles(rows)

    engine = HistoricalPriceEngine()
    report = engine.build_price_response_report("2026-12-23")

    assert report["CE"]["contracts"] == 0
    assert report["PE"]["contracts"] == 1
    assert report["PE"]["aligned_changes"] == 2


def test_outside_session_option_candles_are_excluded(price_database):
    add_spot_candles()

    rows = option_rows()
    outside = list(rows[0])
    outside[6] = "2026-12-23T15:30:00+0530"
    outside[14] = "OUTSIDE_SESSION"

    insert_option_candles(rows + [tuple(outside)])

    engine = HistoricalPriceEngine()
    report = engine.build_price_response_report("2026-12-23")

    assert report["option_contracts"] == 1
    assert report["contracts"][0]["candles"] == 3


def test_extract_strike_from_option_symbol():
    engine = HistoricalPriceEngine()

    assert engine._extract_strike("NIFTY26DEC27000CE") == 27000
    assert engine._extract_strike("NIFTY26DEC25500PE") == 25500
    assert engine._extract_strike("INVALID_SYMBOL") is None


def test_moneyness_classification():
    engine = HistoricalPriceEngine()

    assert engine._moneyness("CE", 25400, 25450) == "ITM"
    assert engine._moneyness("CE", 25500, 25450) == "OTM"
    assert engine._moneyness("PE", 25500, 25450) == "ITM"
    assert engine._moneyness("PE", 25400, 25450) == "OTM"
    assert engine._moneyness("CE", 25450, 25450) == "ATM"
    assert engine._moneyness("PE", 25450, 25450) == "ATM"


def test_atm_pairing_uses_both_option_sides(price_database):
    add_spot_candles()

    insert_option_candles(
        option_rows("CE", "NIFTY26DEC00100CE")
        + option_rows("PE", "NIFTY26DEC00100PE")
    )

    engine = HistoricalPriceEngine()
    report = engine.build_price_response_report("2026-12-23")

    assert report["available_strikes"] == [100]
    assert report["atm_observation_count"] == 2
    assert report["missing_atm_pairs"] == 0

    first = report["atm_observations"][0]

    assert first["atm_strike"] == 100
    assert first["ce"]["close"] == 103
    assert first["pe"]["close"] == 103


def test_atm_pairing_excludes_unpaired_strike(price_database):
    add_spot_candles()

    insert_option_candles(
        option_rows("CE", "NIFTY26DEC00100CE")
    )

    engine = HistoricalPriceEngine()
    report = engine.build_price_response_report("2026-12-23")

    assert report["available_strikes"] == [100]
    assert report["atm_observation_count"] == 0
    assert report["missing_atm_pairs"] == 2


def test_nearby_strike_window_contains_five_positions(price_database):
    add_spot_candles()

    rows = []

    for strike in (50, 75, 100, 125, 150):
        for side in ("CE", "PE"):
            symbol = f"NIFTY26DEC{strike:05d}{side}"
            rows.extend(option_rows(side, symbol))

    insert_option_candles(rows)

    engine = HistoricalPriceEngine()
    report = engine.build_price_response_report("2026-12-23")

    assert report["nearby_observation_count"] == 2
    assert report["nearby_missing_pairs"] == 0

    first = report["nearby_observations"][0]

    assert first["atm_strike"] == 100
    assert [x["position"] for x in first["strikes"]] == [
        -2, -1, 0, 1, 2
    ]
    assert [x["strike"] for x in first["strikes"]] == [
        50, 75, 100, 125, 150
    ]
    assert all(x["pair_available"] for x in first["strikes"])


def test_nearby_window_handles_chain_boundary(price_database):
    add_spot_candles()

    rows = (
        option_rows("CE", "NIFTY26DEC00100CE")
        + option_rows("PE", "NIFTY26DEC00100PE")
        + option_rows("CE", "NIFTY26DEC00125CE")
        + option_rows("PE", "NIFTY26DEC00125PE")
    )

    insert_option_candles(rows)

    engine = HistoricalPriceEngine()
    report = engine.build_price_response_report("2026-12-23")

    first = report["nearby_observations"][0]

    assert first["atm_strike"] == 100
    assert len(first["strikes"]) == 2
    assert [x["position"] for x in first["strikes"]] == [0, 1]
    assert report["nearby_missing_pairs"] == 0


@pytest.mark.parametrize(
    "ce_change,pe_change,expected",
    [
        (5, -3, "CE_UP_PE_DOWN"),
        (-5, 3, "CE_DOWN_PE_UP"),
        (5, 3, "BOTH_UP"),
        (-5, -3, "BOTH_DOWN"),
        (0, 0, "BOTH_FLAT"),
        (5, 0, "MIXED"),
        (0, -3, "MIXED"),
    ],
)
def test_premium_response_classification(
    ce_change, pe_change, expected
):
    engine = HistoricalPriceEngine()

    ce = {
        "change": ce_change,
        "zero_volume": False,
    }
    pe = {
        "change": pe_change,
        "zero_volume": False,
    }

    assert engine._premium_response(ce, pe) == expected


def test_premium_response_rejects_inactive_pair():
    engine = HistoricalPriceEngine()

    ce = {"change": 5, "zero_volume": True}
    pe = {"change": -3, "zero_volume": False}

    assert (
        engine._premium_response(ce, pe)
        == "INACTIVE_OR_INCOMPLETE"
    )


def test_premium_response_rejects_missing_pair():
    engine = HistoricalPriceEngine()

    assert (
        engine._premium_response(None, None)
        == "INACTIVE_OR_INCOMPLETE"
    )


def test_nearby_observation_includes_spot_direction(price_database):
    add_spot_candles()

    rows = (
        option_rows("CE", "NIFTY26DEC00100CE")
        + option_rows("PE", "NIFTY26DEC00100PE")
    )
    insert_option_candles(rows)

    engine = HistoricalPriceEngine()
    report = engine.build_price_response_report("2026-12-23")

    first = report["nearby_observations"][0]

    assert first["spot_change"] == 1
    assert first["spot_direction"] == "UP"
    assert first["spot_change_pct"] is not None


def test_combined_ce_pe_counts_reconcile(price_database):
    add_spot_candles()

    rows = (
        option_rows("CE", "NIFTY26DEC00100CE")
        + option_rows("PE", "NIFTY26DEC00100PE")
    )
    insert_option_candles(rows)

    engine = HistoricalPriceEngine()
    report = engine.build_price_response_report("2026-12-23")

    combined = report["nearby_observations"][0]["combined_ce_pe"]

    assert combined["active_pairs"] == 1
    assert combined["inactive_pairs"] == 0
    assert combined["ce_up"] == 1
    assert combined["pe_up"] == 1
    assert combined["both_up"] == 1

    assert (
        combined["ce_up_pe_down"]
        + combined["ce_down_pe_up"]
        + combined["both_up"]
        + combined["both_down"]
        + combined["both_flat"]
        + combined["mixed"]
    ) == combined["active_pairs"]


def test_combined_summary_counts_inactive_pairs(price_database):
    add_spot_candles()

    rows = option_rows("CE", "NIFTY26DEC00100CE")
    rows += option_rows("PE", "NIFTY26DEC00100PE")

    rows[1] = rows[1][:11] + (0,) + rows[1][12:]

    insert_option_candles(rows)

    engine = HistoricalPriceEngine()
    report = engine.build_price_response_report("2026-12-23")

    combined = report["nearby_observations"][0]["combined_ce_pe"]

    assert combined["active_pairs"] == 0
    assert combined["inactive_pairs"] == 1
    assert combined["ce_up"] == 0
    assert combined["pe_up"] == 0


def test_combined_summary_has_no_missing_pair_in_complete_chain(price_database):
    db.save_historical_spot_candles(
        candles=[
            ["2026-12-23T09:15:00+0530", 25500, 25502, 25498, 25500, 0],
            ["2026-12-23T09:16:00+0530", 25500, 25502, 25498, 25501, 0],
            ["2026-12-23T09:17:00+0530", 25501, 25503, 25499, 25502, 0],
        ],
        trade_date="2026-12-23",
    )

    rows = []
    token = 2000

    for strike in (25400, 25450, 25500, 25550, 25600):
        for side in ("CE", "PE"):
            contract_rows = option_rows(
                side,
                f"NIFTY26DEC{strike}{side}",
            )

            contract_rows = [
                row[:1] + (token,) + row[2:]
                for row in contract_rows
            ]

            rows.extend(contract_rows)
            token += 1

    insert_option_candles(rows)

    engine = HistoricalPriceEngine()
    report = engine.build_price_response_report("2026-12-23")

    assert report["available_strikes"] == [
        25400, 25450, 25500, 25550, 25600
    ]

    for item in report["nearby_observations"]:
        combined = item["combined_ce_pe"]

        if item["timestamp"].endswith("09:16:00+0530"):
            assert combined["active_pairs"] == 5
            assert combined["inactive_pairs"] == 0
        elif item["timestamp"].endswith("09:17:00+0530"):
            assert combined["active_pairs"] == 0
            assert combined["inactive_pairs"] == 5

        response_total = sum(
            combined[key]
            for key in (
                "ce_up_pe_down",
                "ce_down_pe_up",
                "both_up",
                "both_down",
                "both_flat",
                "mixed",
            )
        )

        assert response_total == combined['active_pairs']


def _persistence_observation(timestamp, category=None, inactive=False):
    categories = (
        "ce_up_pe_down", "ce_down_pe_up", "both_up",
        "both_down", "both_flat", "mixed",
    )
    combined = {
        "active_pairs": 0 if inactive else 1,
        "inactive_pairs": 1 if inactive else 0,
        **{key: 0 for key in categories},
    }
    if category is not None:
        combined[category] = 1
    return {"timestamp": timestamp, "combined_ce_pe": combined}


def _persistence_report(observations, interval="1min"):
    return {
        "status": "OK",
        "trade_date": "2026-12-23",
        "interval": interval,
        "oi_status": "OI_UNAVAILABLE",
        "nearby_observations": observations,
    }


def test_persistence_plurality_and_tie_classification():
    engine = HistoricalPriceEngine()
    observations = [
        _persistence_observation(
            "2026-12-23T09:16:00+0530", "ce_up_pe_down"
        ),
        {
            "timestamp": "2026-12-23T09:17:00+0530",
            "combined_ce_pe": {
                "active_pairs": 4, "inactive_pairs": 0,
                "ce_up_pe_down": 2, "ce_down_pe_up": 2,
                "both_up": 0, "both_down": 0,
                "both_flat": 0, "mixed": 0,
            },
        },
    ]

    result = engine.build_premium_persistence_report(
        _persistence_report(observations)
    )

    assert result["active_observations"] == 2
    assert result["tied_observations"] == 1
    assert result["summary"]["CE_UP_PE_DOWN"]["total_observations"] == 1
    assert result["summary"]["TIED"]["total_observations"] == 1


def test_persistence_streak_duration_and_median():
    engine = HistoricalPriceEngine()
    observations = [
        _persistence_observation(
            f"2026-12-23T09:{minute}:00+0530", "ce_up_pe_down"
        )
        for minute in ("16", "17", "18", "19", "20")
    ]

    result = engine.build_premium_persistence_report(
        _persistence_report(observations)
    )
    summary = result["summary"]["CE_UP_PE_DOWN"]

    assert summary["streak_count"] == 1
    assert summary["total_observations"] == 5
    assert summary["average_duration_minutes"] == 5
    assert summary["median_duration_minutes"] == 5
    assert summary["maximum_duration_minutes"] == 5
    assert summary["streaks_2plus_minutes"] == 1
    assert summary["streaks_3plus_minutes"] == 1
    assert summary["streaks_5plus_minutes"] == 1


def test_persistence_breaks_streak_across_timestamp_gap():
    engine = HistoricalPriceEngine()
    observations = [
        _persistence_observation(
            "2026-12-23T09:16:00+0530", "ce_up_pe_down"
        ),
        _persistence_observation(
            "2026-12-23T09:17:00+0530", "ce_up_pe_down"
        ),
        _persistence_observation(
            "2026-12-23T09:19:00+0530", "ce_up_pe_down"
        ),
        _persistence_observation(
            "2026-12-23T09:20:00+0530", "ce_up_pe_down"
        ),
    ]

    result = engine.build_premium_persistence_report(
        _persistence_report(observations)
    )
    summary = result["summary"]["CE_UP_PE_DOWN"]

    assert result["timestamp_gap_breaks"] == 1
    assert summary["streak_count"] == 2
    assert summary["total_observations"] == 4
    assert summary["average_duration_minutes"] == 2
    assert summary["median_duration_minutes"] == 2


def test_persistence_breaks_streak_at_inactive_observation():
    engine = HistoricalPriceEngine()
    observations = [
        _persistence_observation(
            "2026-12-23T09:16:00+0530", "ce_up_pe_down"
        ),
        _persistence_observation(
            "2026-12-23T09:17:00+0530", inactive=True
        ),
        _persistence_observation(
            "2026-12-23T09:18:00+0530", "ce_up_pe_down"
        ),
    ]

    result = engine.build_premium_persistence_report(
        _persistence_report(observations)
    )
    summary = result["summary"]["CE_UP_PE_DOWN"]

    assert result["inactive_observations"] == 1
    assert result["inactive_breaks"] == 1
    assert summary["streak_count"] == 2
    assert summary["total_observations"] == 2
    assert summary["maximum_duration_minutes"] == 1


def test_persistence_rejects_unreconciled_category_counts():
    engine = HistoricalPriceEngine()
    observation = _persistence_observation(
        "2026-12-23T09:16:00+0530", "ce_up_pe_down"
    )
    observation["combined_ce_pe"]["ce_up_pe_down"] = 2

    with pytest.raises(HistoricalPriceEngineError):
        engine.build_premium_persistence_report(
            _persistence_report([observation])
        )
