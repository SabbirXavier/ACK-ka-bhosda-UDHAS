from datetime import datetime, timedelta, timezone

import pytest

from core.session_validator import (
    SessionValidator,
    SessionValidationError,
)


def make_snapshot(snapshot_id, timestamp, ce_oi, pe_oi, ce_ltp, pe_ltp):
    return {
        "id": snapshot_id,
        "timestamp": timestamp.isoformat(),
        "underlying": "NIFTY",
        "spot_price": 25000,
        "market_data": {
            "option_chain": [
                {
                    "expiry": "2026-12-31",
                    "strike": 25000,
                    "option_type": "CE",
                    "open_interest": ce_oi,
                    "ltp": ce_ltp,
                },
                {
                    "expiry": "2026-12-31",
                    "strike": 25000,
                    "option_type": "PE",
                    "open_interest": pe_oi,
                    "ltp": pe_ltp,
                },
            ],
            "dataset_status": {
                "quotes": {
                    "request_duration_seconds": 0.15
                },
                "option_chain": {
                    "request_duration_seconds": 0.25
                },
                "positions": {
                    "request_duration_seconds": 0.10
                },
            },
        },
    }


@pytest.fixture
def sample_snapshots():
    start = datetime(2026, 12, 23, 9, 15, tzinfo=timezone.utc)

    return [
        make_snapshot(1, start, 1000, 2000, 100, 110),
        make_snapshot(2, start + timedelta(seconds=1), 1100, 1900, 105, 105),
        make_snapshot(3, start + timedelta(seconds=2), 1100, 2100, 105, 115),
    ]


def test_build_report_counts_oi_and_ltp(sample_snapshots):
    validator = SessionValidator(
        snapshot_reader=lambda *args, **kwargs: sample_snapshots
    )

    report = validator.build_report(
        session_start="2026-12-23T09:15:00+00:00",
        session_end="2026-12-23T09:15:05+00:00",
    )

    assert report["session"]["snapshot_count"] == 3
    assert report["observation_quality"]["valid_pairs"] == 2

    assert report["oi"]["CE"]["changed_observations"] == 1
    assert report["oi"]["CE"]["unchanged_observations"] == 1

    assert report["oi"]["PE"]["changed_observations"] == 2
    assert report["oi"]["PE"]["unchanged_observations"] == 0

    assert report["ltp"]["CE"]["changed"] == 1
    assert report["ltp"]["CE"]["unchanged"] == 1

    assert report["ltp"]["PE"]["changed"] == 2
    assert report["ltp"]["PE"]["unchanged"] == 0


def test_large_snapshot_gap_is_excluded():
    start = datetime(2026, 12, 23, 9, 15, tzinfo=timezone.utc)

    snapshots = [
        make_snapshot(1, start, 1000, 2000, 100, 110),
        make_snapshot(
            2,
            start + timedelta(seconds=20),
            1100,
            2100,
            105,
            115,
        ),
    ]

    validator = SessionValidator(
        snapshot_reader=lambda *args, **kwargs: snapshots
    )

    report = validator.build_report(
        start.isoformat(),
        (start + timedelta(seconds=30)).isoformat(),
        max_observation_gap_seconds=10,
    )

    assert report["observation_quality"]["valid_pairs"] == 0
    assert report["observation_quality"]["excluded_gap_pairs"] == 1


def test_session_rejects_invalid_timestamps():
    validator = SessionValidator(snapshot_reader=lambda *args, **kwargs: [])

    with pytest.raises(SessionValidationError):
        validator.build_report("invalid", "2026-12-23T10:00:00+00:00")


def test_session_rejects_end_before_start():
    validator = SessionValidator(snapshot_reader=lambda *args, **kwargs: [])

    with pytest.raises(SessionValidationError):
        validator.build_report(
            "2026-12-23T10:00:00+00:00",
            "2026-12-23T09:00:00+00:00",
        )


def test_session_requires_two_snapshots():
    start = datetime(2026, 12, 23, 9, 15, tzinfo=timezone.utc)

    snapshots = [
        make_snapshot(1, start, 1000, 2000, 100, 110)
    ]

    validator = SessionValidator(
        snapshot_reader=lambda *args, **kwargs: snapshots
    )

    with pytest.raises(SessionValidationError):
        validator.build_report(
            start.isoformat(),
            (start + timedelta(seconds=10)).isoformat(),
        )


def test_api_timing_summary(sample_snapshots):
    validator = SessionValidator(
        snapshot_reader=lambda *args, **kwargs: sample_snapshots
    )

    report = validator.build_report(
        "2026-12-23T09:15:00+00:00",
        "2026-12-23T09:15:05+00:00",
    )

    timing = report["api_request_timing"]

    assert timing["quotes"]["samples"] == 3
    assert timing["quotes"]["mean_seconds"] == 0.15

    assert timing["option_chain"]["samples"] == 3
    assert timing["positions"]["samples"] == 3


def test_timing_coverage_all_snapshots_timed(sample_snapshots):
    validator = SessionValidator(
        snapshot_reader=lambda *args, **kwargs: sample_snapshots
    )

    report = validator.build_report(
        "2026-12-23T09:15:00+00:00",
        "2026-12-23T09:15:05+00:00",
    )

    coverage = report["timing_metadata_coverage"]

    assert coverage["timed_snapshots"] == 3
    assert coverage["legacy_no_timing_metadata"] == 0
    assert coverage["partial_timing_metadata"] == 0
    assert coverage["timing_coverage_percentage"] == 100.0


def test_timing_coverage_all_snapshots_legacy(sample_snapshots):
    for snapshot in sample_snapshots:
        snapshot["market_data"]["dataset_status"] = {}

    validator = SessionValidator(
        snapshot_reader=lambda *args, **kwargs: sample_snapshots
    )

    report = validator.build_report(
        "2026-12-23T09:15:00+00:00",
        "2026-12-23T09:15:05+00:00",
    )

    coverage = report["timing_metadata_coverage"]

    assert coverage["timed_snapshots"] == 0
    assert coverage["legacy_no_timing_metadata"] == 3
    assert coverage["partial_timing_metadata"] == 0
    assert coverage["timing_coverage_percentage"] == 0.0


def test_timing_coverage_mixed_snapshots(sample_snapshots):
    sample_snapshots[1]["market_data"]["dataset_status"] = {}
    sample_snapshots[2]["market_data"]["dataset_status"]["positions"].pop(
        "request_duration_seconds"
    )

    validator = SessionValidator(
        snapshot_reader=lambda *args, **kwargs: sample_snapshots
    )

    report = validator.build_report(
        "2026-12-23T09:15:00+00:00",
        "2026-12-23T09:15:05+00:00",
    )

    coverage = report["timing_metadata_coverage"]

    assert coverage["timed_snapshots"] == 1
    assert coverage["legacy_no_timing_metadata"] == 1
    assert coverage["partial_timing_metadata"] == 1
    assert coverage["timing_coverage_percentage"] == 33.33


def test_timing_coverage_partial_metadata(sample_snapshots):
    for snapshot in sample_snapshots:
        snapshot["market_data"]["dataset_status"]["positions"].pop(
            "request_duration_seconds"
        )

    validator = SessionValidator(
        snapshot_reader=lambda *args, **kwargs: sample_snapshots
    )

    report = validator.build_report(
        "2026-12-23T09:15:00+00:00",
        "2026-12-23T09:15:05+00:00",
    )

    coverage = report["timing_metadata_coverage"]

    assert coverage["timed_snapshots"] == 0
    assert coverage["legacy_no_timing_metadata"] == 0
    assert coverage["partial_timing_metadata"] == 3
    assert coverage["timing_coverage_percentage"] == 0.0


def test_timestamp_gap_statistics():
    start = datetime(2026, 12, 23, 9, 15, tzinfo=timezone.utc)

    snapshots = [
        make_snapshot(1, start, 1000, 2000, 100, 110),
        make_snapshot(
            2, start + timedelta(seconds=4),
            1100, 1900, 105, 105
        ),
        make_snapshot(
            3, start + timedelta(seconds=10),
            1200, 1800, 110, 100
        ),
    ]

    validator = SessionValidator(
        snapshot_reader=lambda *args, **kwargs: snapshots
    )

    report = validator.build_report(
        start.isoformat(),
        (start + timedelta(seconds=15)).isoformat(),
        max_observation_gap_seconds=10,
    )

    coverage = report["timing_metadata_coverage"]

    assert coverage["timestamp_gap_threshold_seconds"] == 3
    assert coverage["timestamp_gap_count"] == 2
    assert coverage["max_timestamp_gap_seconds"] == 6.0
