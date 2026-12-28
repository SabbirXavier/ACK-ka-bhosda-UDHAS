from dataclasses import dataclass
from datetime import datetime, timezone
from threading import Lock
from typing import Optional


@dataclass(frozen=True)
class HealthStatus:
    state: str
    connected: bool
    last_success: Optional[str]
    data_age_seconds: Optional[float]
    consecutive_failures: int
    rate_limit_events: int
    message: str


class HealthMonitor:
    """
    Thread-safe API and market-data health monitor.

    Freshness is based on the last successful data fetch.
    A successful HTTP response alone does not prove that
    the returned market data is current.
    """

    VALID_STATES = {
        "HEALTHY",
        "DEGRADED",
        "STALE",
        "OFFLINE",
    }

    def __init__(
        self,
        stale_after_seconds=10,
        offline_after_failures=3,
    ):
        if stale_after_seconds <= 0:
            raise ValueError("Stale threshold must be positive.")

        if offline_after_failures <= 0:
            raise ValueError("Failure threshold must be positive.")

        self.stale_after_seconds = float(stale_after_seconds)
        self.offline_after_failures = int(offline_after_failures)

        self._lock = Lock()
        self._last_success = None
        self._last_success_monotonic = None
        self._consecutive_failures = 0
        self._rate_limit_events = 0
        self._connected = False
        self._partial_failure = False

    def record_success(self, timestamp=None):
        """Record a successful data retrieval."""

        timestamp = timestamp or datetime.now(timezone.utc)

        if not isinstance(timestamp, datetime):
            raise ValueError("Timestamp must be a datetime.")

        if timestamp.tzinfo is None:
            raise ValueError("Timestamp must be timezone-aware.")

        timestamp = timestamp.astimezone(timezone.utc)

        from time import monotonic

        with self._lock:
            self._last_success = timestamp
            self._last_success_monotonic = monotonic()
            self._consecutive_failures = 0
            self._connected = True
            self._partial_failure = False

    def record_partial_success(self):
        """Record successful connectivity with incomplete datasets."""

        from time import monotonic

        with self._lock:
            self._last_success = datetime.now(timezone.utc)
            self._last_success_monotonic = monotonic()
            self._consecutive_failures = 0
            self._connected = True
            self._partial_failure = True

    def record_failure(self, status_code=None):
        """Record a failed API request."""

        with self._lock:
            self._partial_failure = False
            self._consecutive_failures += 1

            if status_code == 429:
                self._rate_limit_events += 1

            if (
                self._consecutive_failures
                >= self.offline_after_failures
            ):
                self._connected = False
            self._partial_failure = False

    def get_status(self):
        """Return current health classification."""

        from time import monotonic

        with self._lock:
            failures = self._consecutive_failures
            rate_limits = self._rate_limit_events
            connected = self._connected
            partial_failure = self._partial_failure
            last_success = self._last_success
            last_monotonic = self._last_success_monotonic

        age = None

        if last_monotonic is not None:
            age = max(0.0, monotonic() - last_monotonic)

        if failures >= self.offline_after_failures:
            state = "OFFLINE"
            message = "Repeated API failures. Connection unavailable."

        elif last_success is None:
            state = "OFFLINE"
            message = "No successful data retrieval recorded."

        elif age > self.stale_after_seconds:
            state = "STALE"
            message = "Market data has exceeded the freshness threshold."

        elif failures > 0 or rate_limits > 0 or partial_failure:
            state = "DEGRADED"
            message = "API has recent failures or rate-limit events."

        else:
            state = "HEALTHY"
            message = "Data retrieval is operating normally."

        return HealthStatus(
            state=state,
            connected=connected,
            last_success=(
                last_success.isoformat()
                if last_success else None
            ),
            data_age_seconds=age,
            consecutive_failures=failures,
            rate_limit_events=rate_limits,
            message=message,
        )

    def reset(self):
        """Reset monitor state."""

        with self._lock:
            self._last_success = None
            self._last_success_monotonic = None
            self._consecutive_failures = 0
            self._rate_limit_events = 0
            self._connected = False
