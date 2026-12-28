from urllib.parse import urljoin, urlparse

import requests
import time
from datetime import datetime, timezone

from core.authentication import KotakSession
from core.rate_limiter import RateLimiter


class APIClientError(Exception):
    """Sanitized API client error."""


class KotakAPIClient:
    """
    Read-only Kotak Neo REST client.

    Supports:
    - Access-token authentication for quotes/scripmaster.
    - Session authentication for post-login GET APIs.

    No order or other write methods are provided.
    """

    def __init__(
        self,
        access_token,
        session=None,
        http_session=None,
        rate_limiter=None,
        timeout=(5, 15),
        access_base_url=None,
    ):
        self.access_token = access_token
        self.session = session
        self.access_base_url = access_base_url
        self.http = http_session or requests.Session()
        self.rate_limiter = rate_limiter or RateLimiter(
            requests_per_second=5
        )
        self.timeout = timeout
        self.last_request_timing = None

    @staticmethod
    def _validate_base_url(base_url):
        parsed = urlparse(base_url or "")

        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or not parsed.hostname.endswith(
                ".kotaksecurities.com"
            )
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise APIClientError("Invalid Kotak base URL.")

        return base_url.rstrip("/") + "/"

    @staticmethod
    def _validate_path(path):
        if (
            not isinstance(path, str)
            or not path
            or path.startswith("/")
            or "://" in path
            or "\\" in path
            or any(part in (".", "..") for part in path.split("/"))
        ):
            raise APIClientError("Invalid API path.")

        return path

    def _build_headers(self, auth_type):
        if auth_type == "access":
            if not self.access_token:
                raise APIClientError(
                    "Kotak access token is missing."
                )

            return {
                "Authorization": self.access_token,
                "Content-Type": "application/json",
            }

        if auth_type == "session":
            if not isinstance(self.session, KotakSession):
                raise APIClientError(
                    "Authenticated Kotak session is unavailable."
                )

            if not self.session.auth_token or not self.session.sid:
                raise APIClientError(
                    "Kotak session credentials are incomplete."
                )

            return {
                "Auth": self.session.auth_token,
                "sid": self.session.sid,
                "neo-fin-key": "neotradeapi",
                "Content-Type": "application/json",
            }

        raise APIClientError("Unsupported authentication mode.")

    def get(
        self,
        path,
        *,
        auth_type="session",
        params=None,
    ):
        """Perform a read-only GET request."""

        path = self._validate_path(path)

        if auth_type == "access":
            if not self.access_token:
                raise APIClientError(
                    "Kotak access token is missing."
                )

            if not self.access_base_url:
                raise APIClientError(
                    "Access API base URL is not configured."
                )

            base_url = self._validate_base_url(
                self.access_base_url
            )

        elif auth_type == "session":
            if not isinstance(self.session, KotakSession):
                raise APIClientError(
                    "Authenticated Kotak session is unavailable."
                )

            base_url = self._validate_base_url(
                self.session.base_url
            )

        else:
            raise APIClientError("Unsupported authentication mode.")

        url = urljoin(base_url, path)
        headers = self._build_headers(auth_type)

        self.rate_limiter.acquire()

        request_started_at = datetime.now(timezone.utc).isoformat()
        request_started_monotonic = time.monotonic()

        try:
            response = self.http.get(
                url,
                headers=headers,
                params=params,
                timeout=self.timeout,
            )
            response_received_at = datetime.now(timezone.utc).isoformat()
            request_duration_seconds = round(
                time.monotonic() - request_started_monotonic, 6
            )
            self.last_request_timing = {
                "request_started_at": request_started_at,
                "response_received_at": response_received_at,
                "request_duration_seconds": request_duration_seconds,
            }
        except requests.RequestException:
            raise APIClientError(
                "Kotak API network request failed."
            ) from None

        self.rate_limiter.notify_response(
            response.status_code,
            response.headers,
        )

        if response.status_code == 429:
            raise APIClientError(
                "Kotak API rate limit reached."
            )

        if not 200 <= response.status_code < 300:
            raise APIClientError(
                f"Kotak API HTTP error: {response.status_code}"
            )

        try:
            payload = response.json()
        except (ValueError, TypeError):
            raise APIClientError(
                "Kotak API returned invalid JSON."
            ) from None

        return payload
