from core.historical_engine import HistoricalEngine, HistoricalEngineError


def make_snapshot(snapshot_id, timestamp, contracts):
    return {
        "id": snapshot_id,
        "timestamp": timestamp,
        "market_data": {
            "option_chain": contracts
        }
    }


def contract(strike, option_type, oi, ltp):
    return {
        "symbol": f"NIFTY_TEST_{strike}_{option_type}",
        "strike": strike,
        "option_type": option_type,
        "expiry": "2026-12-29",
        "open_interest": oi,
        "ltp": ltp,
    }


def test_historical_oi_and_price_comparison():
    snapshots = [
        make_snapshot(
            2,
            "2026-12-23T09:15:04+00:00",
            [
                contract(25000, "CE", 1200, 150),
                contract(25000, "PE", 1800, 140),
            ],
        ),
        make_snapshot(
            1,
            "2026-12-23T09:15:00+00:00",
            [
                contract(25000, "CE", 1000, 145),
                contract(25000, "PE", 2000, 150),
            ],
        ),
    ]

    engine = HistoricalEngine(
        snapshot_reader=lambda *args, **kwargs: snapshots
    )

    result = engine.compare_window("NIFTY", 3)

    assert result["status"] == "OK"
    assert result["actual_elapsed_seconds"] == 4
    assert result["CE"]["oi_change"] == 200
    assert result["PE"]["oi_change"] == -200

    ce = next(c for c in result["contracts"] if c["option_type"] == "CE")

    assert ce["price_change"] == 5
    assert ce["oi_change"] == 200


def test_insufficient_historical_data():
    snapshots = [
        make_snapshot(
            1,
            "2026-12-23T09:15:00+00:00",
            [contract(25000, "CE", 1000, 150)],
        )
    ]

    engine = HistoricalEngine(
        snapshot_reader=lambda *args, **kwargs: snapshots
    )

    result = engine.compare_window("NIFTY", 3)

    assert result["status"] == "INSUFFICIENT_HISTORY"


def test_missing_contract_is_not_treated_as_zero():
    snapshots = [
        make_snapshot(
            2,
            "2026-12-23T09:15:04+00:00",
            [contract(25000, "CE", 1200, 150)],
        ),
        make_snapshot(
            1,
            "2026-12-23T09:15:00+00:00",
            [contract(25100, "CE", 1000, 145)],
        ),
    ]

    engine = HistoricalEngine(
        snapshot_reader=lambda *args, **kwargs: snapshots
    )

    result = engine.compare_window("NIFTY", 3)

    assert result["status"] == "OK"
    assert result["contracts_compared"] == 0
    assert result["CE"]["oi_change"] is None


def test_invalid_window_rejected():
    engine = HistoricalEngine(snapshot_reader=lambda *args, **kwargs: [])

    try:
        engine.compare_window("NIFTY", 0)
        assert False, "Expected HistoricalEngineError"
    except ValueError:
        pass


def test_oi_update_measurement_excludes_gaps_over_ten_seconds():
    snapshots = [
        make_snapshot(
            3,
            "2026-12-23T09:15:20+00:00",
            [contract(25000, "CE", 1300, 150)],
        ),
        make_snapshot(
            2,
            "2026-12-23T09:15:15+00:00",
            [contract(25000, "CE", 1200, 150)],
        ),
        make_snapshot(
            1,
            "2026-12-23T09:15:00+00:00",
            [contract(25000, "CE", 1000, 150)],
        ),
    ]

    engine = HistoricalEngine(
        snapshot_reader=lambda *args, **kwargs: snapshots
    )

    result = engine.measure_oi_updates(
        "NIFTY",
        max_observation_gap_seconds=10,
    )

    assert result["status"] == "OK"
    assert result["valid_snapshot_pairs"] == 1
    assert result["excluded_snapshot_pairs"] == 1
    assert result["CE"]["changed_observations"] == 1
    assert result["CE"]["unchanged_observations"] == 0


def test_oi_update_measurement_detects_unchanged_oi():
    snapshots = [
        make_snapshot(
            2,
            "2026-12-23T09:15:05+00:00",
            [contract(25000, "CE", 1000, 150)],
        ),
        make_snapshot(
            1,
            "2026-12-23T09:15:00+00:00",
            [contract(25000, "CE", 1000, 150)],
        ),
    ]

    engine = HistoricalEngine(
        snapshot_reader=lambda *args, **kwargs: snapshots
    )

    result = engine.measure_oi_updates("NIFTY")

    assert result["status"] == "OK"
    assert result["CE"]["unchanged_observations"] == 1
    assert result["CE"]["changed_observations"] == 0


def test_oi_update_measurement_calculates_change_spacing():
    snapshots = [
        make_snapshot(
            4,
            "2026-12-23T09:15:15+00:00",
            [contract(25000, "CE", 1300, 150)],
        ),
        make_snapshot(
            3,
            "2026-12-23T09:15:10+00:00",
            [contract(25000, "CE", 1200, 150)],
        ),
        make_snapshot(
            2,
            "2026-12-23T09:15:05+00:00",
            [contract(25000, "CE", 1200, 150)],
        ),
        make_snapshot(
            1,
            "2026-12-23T09:15:00+00:00",
            [contract(25000, "CE", 1000, 150)],
        ),
    ]

    engine = HistoricalEngine(
        snapshot_reader=lambda *args, **kwargs: snapshots
    )

    result = engine.measure_oi_updates("NIFTY")

    ce = result["contracts"][0]

    assert ce["changed_observations"] == 2
    assert ce["unchanged_observations"] == 1
    assert ce["observed_change_spacing_seconds"] == 10.0
    assert ce["change_spacing_samples"] == 1


def test_oi_update_measurement_rejects_invalid_gap():
    engine = HistoricalEngine(
        snapshot_reader=lambda *args, **kwargs: []
    )

    try:
        engine.measure_oi_updates(
            "NIFTY",
            max_observation_gap_seconds=0,
        )
        assert False, "Expected HistoricalEngineError"
    except HistoricalEngineError:
        pass


def test_oi_change_spacing_does_not_cross_excluded_gap():
    snapshots = [
        make_snapshot(
            4,
            "2026-12-23T09:15:25+00:00",
            [contract(25000, "CE", 1300, 150)],
        ),
        make_snapshot(
            3,
            "2026-12-23T09:15:20+00:00",
            [contract(25000, "CE", 1200, 150)],
        ),
        make_snapshot(
            2,
            "2026-12-23T09:15:05+00:00",
            [contract(25000, "CE", 1100, 150)],
        ),
        make_snapshot(
            1,
            "2026-12-23T09:15:00+00:00",
            [contract(25000, "CE", 1000, 150)],
        ),
    ]

    engine = HistoricalEngine(
        snapshot_reader=lambda *args, **kwargs: snapshots
    )

    result = engine.measure_oi_updates("NIFTY")

    ce = result["contracts"][0]

    assert result["valid_snapshot_pairs"] == 2
    assert result["excluded_snapshot_pairs"] == 1
    assert ce["changed_observations"] == 2
    assert ce["observed_change_spacing_seconds"] is None
    assert ce["change_spacing_samples"] == 0


def test_oi_spacing_does_not_cross_missing_contract():
    snapshots = [
        make_snapshot(
            5,
            "2026-12-23T09:15:20+00:00",
            [contract(25000, "CE", 1300, 150)],
        ),
        make_snapshot(
            4,
            "2026-12-23T09:15:15+00:00",
            [],
        ),
        make_snapshot(
            3,
            "2026-12-23T09:15:10+00:00",
            [contract(25000, "CE", 1200, 150)],
        ),
        make_snapshot(
            2,
            "2026-12-23T09:15:05+00:00",
            [contract(25000, "CE", 1200, 150)],
        ),
        make_snapshot(
            1,
            "2026-12-23T09:15:00+00:00",
            [contract(25000, "CE", 1000, 150)],
        ),
    ]

    engine = HistoricalEngine(
        snapshot_reader=lambda *args, **kwargs: snapshots
    )

    result = engine.measure_oi_updates("NIFTY")
    ce = next(c for c in result["contracts"] if c["option_type"] == "CE")

    assert ce["changed_observations"] == 1
    assert ce["observed_change_spacing_seconds"] is None
    assert ce["change_spacing_samples"] == 0


def test_oi_spacing_does_not_cross_invalid_oi_value():
    snapshots = [
        make_snapshot(
            5,
            "2026-12-23T09:15:20+00:00",
            [contract(25000, "CE", 1300, 150)],
        ),
        make_snapshot(
            4,
            "2026-12-23T09:15:15+00:00",
            [contract(25000, "CE", None, 150)],
        ),
        make_snapshot(
            3,
            "2026-12-23T09:15:10+00:00",
            [contract(25000, "CE", 1200, 150)],
        ),
        make_snapshot(
            2,
            "2026-12-23T09:15:05+00:00",
            [contract(25000, "CE", 1200, 150)],
        ),
        make_snapshot(
            1,
            "2026-12-23T09:15:00+00:00",
            [contract(25000, "CE", 1000, 150)],
        ),
    ]

    engine = HistoricalEngine(
        snapshot_reader=lambda *args, **kwargs: snapshots
    )

    result = engine.measure_oi_updates("NIFTY")
    ce = next(c for c in result["contracts"] if c["option_type"] == "CE")

    assert ce["changed_observations"] == 1
    assert ce["observed_change_spacing_seconds"] is None
    assert ce["change_spacing_samples"] == 0
