import threading
import time
from datetime import datetime, timezone


class PollingWorker:
    """Single-threaded, non-overlapping market-data polling worker."""

    def __init__(
        self,
        market_data_service,
        interval=1.0,
        fetch_kwargs=None,
        snapshot_callback=None,
        market_clock=None,
        pause_when_closed=False,
        closed_poll_interval=10.0,
    ):
        if interval <= 0:
            raise ValueError("Polling interval must be positive")

        if closed_poll_interval <= 0:
            raise ValueError("closed_poll_interval must be positive")

        if fetch_kwargs is not None and not isinstance(fetch_kwargs, dict):
            raise TypeError("fetch_kwargs must be a dictionary.")

        if snapshot_callback is not None and not callable(snapshot_callback):
            raise TypeError("snapshot_callback must be callable.")

        self.service = market_data_service
        self.interval = float(interval)
        self.fetch_kwargs = dict(fetch_kwargs or {})
        self.snapshot_callback = snapshot_callback
        self.market_clock = market_clock
        self.pause_when_closed = bool(pause_when_closed)
        self.closed_poll_interval = float(closed_poll_interval)

        self._stop_event = threading.Event()
        self._thread = None
        self._lock = threading.Lock()

        self._stats = {
            "running": False,
            "cycles_completed": 0,
            "cycles_failed": 0,
            "consecutive_failures": 0,
            "last_cycle_started": None,
            "last_cycle_completed": None,
            "last_cycle_duration_seconds": None,
            "actual_cycle_interval_seconds": None,
            "last_error": None,
            "overrun_count": 0,
            "callback_failures": 0,
            "last_callback_error": None,
            "paused_market_closed": False,
            "market_state": None,
            "cycles_skipped_closed": 0,
            "hinglish_status": "Shuru Hone Ka Wait",
        }

    def start(self):
        """Start the worker once."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return False

            self._stop_event.clear()

            self._thread = threading.Thread(
                target=self._run,
                name="MarketBrainPollingWorker",
                daemon=True,
            )

            self._stats["running"] = True
            self._thread.start()

        return True

    def stop(self, timeout=10.0):
        """Request graceful shutdown and wait for completion."""
        self._stop_event.set()

        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)

        return thread is None or not thread.is_alive()

    def get_status(self):
        """Return a thread-safe copy of worker statistics."""
        with self._lock:
            status = dict(self._stats)

        status["target_interval_seconds"] = self.interval
        status["pause_when_closed"] = self.pause_when_closed
        status["thread_alive"] = (
            self._thread is not None and self._thread.is_alive()
        )

        return status

    def _run(self):
        previous_cycle_started = None

        try:
            while not self._stop_event.is_set():
                if self.pause_when_closed and self.market_clock is not None:
                    session = self.market_clock.get_status()
                    if not session.is_open:
                        previous_cycle_started = None
                        with self._lock:
                            self._stats["paused_market_closed"] = True
                            self._stats["market_state"] = session.state
                            self._stats["cycles_skipped_closed"] += 1
                            self._stats["hinglish_status"] = (
                                f"Market Band ({session.state}) · Polling Ruki Hui Hai"
                            )
                        if self._stop_event.wait(self.closed_poll_interval):
                            break
                        continue
                    with self._lock:
                        self._stats["paused_market_closed"] = False
                        self._stats["market_state"] = session.state
                        self._stats["hinglish_status"] = "Market Chalu Hai · Live Data Aa Raha"
                else:
                    with self._lock:
                        self._stats["paused_market_closed"] = False
                        self._stats["hinglish_status"] = "Live Polling Chalu Hai"

                cycle_started = time.monotonic()
                started_at = datetime.now(timezone.utc).isoformat()

                actual_interval = None
                if previous_cycle_started is not None:
                    actual_interval = round(
                        cycle_started - previous_cycle_started, 6
                    )

                previous_cycle_started = cycle_started

                with self._lock:
                    self._stats["last_cycle_started"] = started_at
                    self._stats["actual_cycle_interval_seconds"] = actual_interval

                try:
                    snapshot = self.service.fetch_once(**self.fetch_kwargs)
                except Exception as exc:
                    completed_at = datetime.now(timezone.utc).isoformat()
                    duration = time.monotonic() - cycle_started

                    with self._lock:
                        self._stats["cycles_failed"] += 1
                        self._stats["consecutive_failures"] += 1
                        self._stats["last_cycle_completed"] = completed_at
                        self._stats["last_cycle_duration_seconds"] = round(
                            duration, 4
                        )
                        self._stats["last_error"] = type(exc).__name__
                else:
                    completed_at = datetime.now(timezone.utc).isoformat()
                    duration = time.monotonic() - cycle_started

                    with self._lock:
                        self._stats["cycles_completed"] += 1
                        self._stats["consecutive_failures"] = 0
                        self._stats["last_cycle_completed"] = completed_at
                        self._stats["last_cycle_duration_seconds"] = round(
                            duration, 4
                        )
                        self._stats["last_error"] = None

                    if self.snapshot_callback is not None:
                        try:
                            self.snapshot_callback(snapshot)
                        except Exception as callback_exc:
                            with self._lock:
                                self._stats["callback_failures"] += 1
                                self._stats["last_callback_error"] = (
                                    type(callback_exc).__name__
                                )
                        else:
                            with self._lock:
                                self._stats["last_callback_error"] = None

                if duration > self.interval:
                    with self._lock:
                        self._stats["overrun_count"] += 1

                remaining = max(0.0, self.interval - duration)

                if self._stop_event.wait(remaining):
                    break

        finally:
            with self._lock:
                self._stats["running"] = False
