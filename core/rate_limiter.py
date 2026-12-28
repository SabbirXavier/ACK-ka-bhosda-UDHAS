import threading
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime


class RateLimiter:
    """
    Thread-safe REST request limiter with
    Retry-After support and exponential backoff.
    """

    def __init__(
        self,
        requests_per_second=5,
        max_backoff=60.0
    ):
        if requests_per_second <= 0:
            raise ValueError("Request rate must be positive")

        self.interval = 1.0 / requests_per_second
        self.max_backoff = max_backoff

        self._lock = threading.Lock()
        self._next_request = 0.0
        self._blocked_until = 0.0
        self._consecutive_429 = 0

    def acquire(self):
        """Wait until the next request is permitted."""

        while True:
            with self._lock:
                now = time.monotonic()

                allowed_at = max(
                    self._next_request,
                    self._blocked_until
                )

                wait_time = allowed_at - now

                if wait_time <= 0:
                    self._next_request = now + self.interval
                    return

            time.sleep(wait_time)

    def notify_response(self, status_code, headers=None):
        """Update backoff state after an HTTP response."""

        headers = headers or {}

        if status_code != 429:
            if 200 <= status_code < 400:
                with self._lock:
                    self._consecutive_429 = 0
            return

        retry_after = self._get_retry_after(headers)

        with self._lock:
            self._consecutive_429 += 1

            if retry_after is None:
                retry_after = min(
                    2 ** self._consecutive_429,
                    self.max_backoff
                )

            retry_after = min(
                max(0.0, retry_after),
                self.max_backoff
            )

            self._blocked_until = max(
                self._blocked_until,
                time.monotonic() + retry_after
            )

    @staticmethod
    def _get_retry_after(headers):
        """Read Retry-After as seconds or HTTP date."""

        value = None

        for key, header_value in headers.items():
            if key.lower() == "retry-after":
                value = header_value
                break

        if value is None:
            return None

        try:
            return max(0.0, float(value))
        except (TypeError, ValueError):
            pass

        try:
            retry_time = parsedate_to_datetime(value)

            if retry_time.tzinfo is None:
                retry_time = retry_time.replace(
                    tzinfo=timezone.utc
                )

            return (
                retry_time - datetime.now(timezone.utc)
            ).total_seconds()

        except (TypeError, ValueError, OverflowError):
            return None
