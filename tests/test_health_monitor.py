from datetime import datetime, timezone, timedelta
from time import sleep

import pytest

from core.health_monitor import HealthMonitor


def test_initial_state_offline():
    monitor = HealthMonitor()
    status = monitor.get_status()

    assert status.state == "OFFLINE"
    assert status.connected is False
    assert status.last_success is None


def test_success_sets_healthy():
    monitor = HealthMonitor()
    monitor.record_success()

    status = monitor.get_status()

    assert status.state == "HEALTHY"
    assert status.connected is True
    assert status.consecutive_failures == 0


def test_failure_sets_degraded():
    monitor = HealthMonitor()
    monitor.record_success()
    monitor.record_failure()

    status = monitor.get_status()

    assert status.state == "DEGRADED"
    assert status.connected is True
    assert status.consecutive_failures == 1


def test_repeated_failures_set_offline():
    monitor = HealthMonitor(offline_after_failures=3)
    monitor.record_success()

    monitor.record_failure()
    monitor.record_failure()
    monitor.record_failure()

    status = monitor.get_status()

    assert status.state == "OFFLINE"
    assert status.connected is False
    assert status.consecutive_failures == 3


def test_success_resets_failure_counter():
    monitor = HealthMonitor()
    monitor.record_success()
    monitor.record_failure()
    monitor.record_success()

    status = monitor.get_status()

    assert status.state == "HEALTHY"
    assert status.consecutive_failures == 0


def test_rate_limit_tracking():
    monitor = HealthMonitor()
    monitor.record_success()
    monitor.record_failure(status_code=429)

    status = monitor.get_status()

    assert status.rate_limit_events == 1
    assert status.state == "DEGRADED"


def test_stale_data_detection():
    monitor = HealthMonitor(stale_after_seconds=0.05)
    monitor.record_success()

    sleep(0.08)

    status = monitor.get_status()

    assert status.state == "STALE"
    assert status.data_age_seconds >= 0.05


def test_timezone_aware_timestamp():
    monitor = HealthMonitor()
    timestamp = datetime.now(timezone.utc)

    monitor.record_success(timestamp)

    status = monitor.get_status()

    assert status.last_success.endswith("+00:00")


def test_naive_timestamp_rejected():
    monitor = HealthMonitor()

    with pytest.raises(ValueError):
        monitor.record_success(datetime.now())


def test_invalid_stale_threshold_rejected():
    with pytest.raises(ValueError):
        HealthMonitor(stale_after_seconds=0)


def test_invalid_failure_threshold_rejected():
    with pytest.raises(ValueError):
        HealthMonitor(offline_after_failures=0)


def test_reset():
    monitor = HealthMonitor()
    monitor.record_success()
    monitor.record_failure(status_code=429)

    monitor.reset()

    status = monitor.get_status()

    assert status.state == "OFFLINE"
    assert status.connected is False
    assert status.consecutive_failures == 0
    assert status.rate_limit_events == 0


def test_timestamp_can_be_converted_to_utc():
    monitor = HealthMonitor()

    timestamp = datetime(
        2026, 12, 23, 12, 0,
        tzinfo=timezone(timedelta(hours=5, minutes=30))
    )

    monitor.record_success(timestamp)

    status = monitor.get_status()

    assert status.last_success.startswith(
        "2026-12-23T06:30:00"
    )
