"""Step 17A tests: Post-Market / Off-Hours Auto-Pause Guard in PollingWorker."""

import time
from dataclasses import dataclass

from core.polling_worker import PollingWorker


@dataclass(frozen=True)
class _FakeSession:
    state: str
    is_open: bool


class _ToggleClock:
    def __init__(self, is_open: bool, state: str = "POST_MARKET"):
        self.is_open = is_open
        self.state = state

    def get_status(self):
        return _FakeSession(state=self.state, is_open=self.is_open)


class _DummyService:
    def __init__(self):
        self.calls = 0

    def fetch_once(self, **kwargs):
        self.calls += 1
        return {"id": self.calls}


def test_worker_pauses_when_market_closed_and_resumes_on_open():
    svc = _DummyService()
    clock = _ToggleClock(is_open=False, state="POST_MARKET")
    worker = PollingWorker(
        market_data_service=svc,
        interval=0.05,
        market_clock=clock,
        pause_when_closed=True,
        closed_poll_interval=0.05,
    )

    worker.start()
    time.sleep(0.18)
    paused_status = worker.get_status()

    assert svc.calls == 0
    assert paused_status["paused_market_closed"] is True
    assert paused_status["market_state"] == "POST_MARKET"
    assert paused_status["cycles_skipped_closed"] >= 1
    assert "Market Band" in paused_status["hinglish_status"]

    # Simulate market open -> worker resumes automatically
    clock.state = "OPEN"
    clock.is_open = True
    time.sleep(0.18)
    worker.stop(timeout=2.0)

    open_status = worker.get_status()
    assert svc.calls >= 1
    assert open_status["paused_market_closed"] is False
    assert open_status["cycles_completed"] >= 1
    assert "Market Chalu" in open_status["hinglish_status"]
