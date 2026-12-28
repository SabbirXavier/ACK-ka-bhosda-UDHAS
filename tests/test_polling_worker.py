import threading
import time

from core.polling_worker import PollingWorker


class MockService:
    def __init__(self, delay=0):
        self.calls = 0
        self.delay = delay
        self.active = 0
        self.max_active = 0
        self.lock = threading.Lock()

    def fetch_once(self):
        with self.lock:
            self.calls += 1
            self.active += 1
            self.max_active = max(self.max_active, self.active)

        try:
            time.sleep(self.delay)
        finally:
            with self.lock:
                self.active -= 1


def test_worker_starts_and_stops():
    service = MockService()
    worker = PollingWorker(service, interval=0.05)

    assert worker.start() is True
    time.sleep(0.18)
    assert worker.stop() is True

    assert service.calls >= 2
    assert worker.get_status()["running"] is False


def test_worker_does_not_overlap_cycles():
    service = MockService(delay=0.03)
    worker = PollingWorker(service, interval=0.01)

    worker.start()
    time.sleep(0.15)
    worker.stop()

    assert service.max_active == 1
    assert worker.get_status()["overrun_count"] >= 1


def test_worker_recovers_after_fetch_error():
    class FailingOnceService:
        def __init__(self):
            self.calls = 0

        def fetch_once(self):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("Mock failure")

    service = FailingOnceService()
    worker = PollingWorker(service, interval=0.03)

    worker.start()
    time.sleep(0.12)
    worker.stop()

    status = worker.get_status()

    assert service.calls >= 2
    assert status["cycles_failed"] == 1
    assert status["cycles_completed"] >= 1
    assert status["consecutive_failures"] == 0
    assert status["last_error"] is None


def test_worker_calls_snapshot_callback():
    class SnapshotService:
        def __init__(self):
            self.calls = 0

        def fetch_once(self):
            self.calls += 1
            return {"snapshot_id": self.calls}

    service = SnapshotService()
    received = []

    worker = PollingWorker(
        service,
        interval=0.03,
        snapshot_callback=received.append,
    )

    assert worker.start() is True
    time.sleep(0.13)
    assert worker.stop() is True

    assert len(received) >= 2
    assert received[0]["snapshot_id"] == 1
    assert len(received) == service.calls


def test_callback_failure_does_not_stop_polling():
    class SnapshotService:
        def __init__(self):
            self.calls = 0

        def fetch_once(self):
            self.calls += 1
            return {"snapshot_id": self.calls}

    def failing_callback(snapshot):
        raise RuntimeError("Research processing failure")

    service = SnapshotService()

    worker = PollingWorker(
        service,
        interval=0.03,
        snapshot_callback=failing_callback,
    )

    assert worker.start() is True
    time.sleep(0.13)
    assert worker.stop() is True

    status = worker.get_status()

    assert service.calls >= 2
    assert status["cycles_completed"] >= 2
    assert status["cycles_failed"] == 0
    assert status["callback_failures"] >= 2
    assert status["running"] is False
