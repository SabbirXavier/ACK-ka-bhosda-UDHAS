from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional

from core.api_client import KotakAPIClient, APIClientError
from core.data_parser import (
    parse_quotes,
    parse_option_chain,
    parse_positions,
)


class DataFetchError(Exception):
    """Raised when market data retrieval or parsing fails."""


@dataclass(frozen=True)
class FetchResult:
    data: Any
    fetched_at: str
    source: str
    success: bool = True
    request_started_at: Optional[str] = None
    response_received_at: Optional[str] = None
    request_duration_seconds: Optional[float] = None


class KotakDataFetcher:
    """
    Coordinates read-only Kotak market-data retrieval.

    Endpoint paths are supplied externally after verification.
    No trading or order operations are supported.
    """

    REQUIRED_ENDPOINTS = (
        "quotes",
        "option_chain",
        "positions",
    )

    def __init__(
        self,
        api_client: KotakAPIClient,
        endpoints: dict,
        auth_types: Optional[dict] = None,
        enabled_datasets: Optional[tuple] = None,
    ):
        if not isinstance(api_client, KotakAPIClient):
            raise TypeError("A KotakAPIClient instance is required.")

        if not isinstance(endpoints, dict):
            raise TypeError("Endpoints must be a dictionary.")

        self.api = api_client

        selected = enabled_datasets or self.REQUIRED_ENDPOINTS
        if (
            not isinstance(selected, (tuple, list))
            or not selected
            or len(set(selected)) != len(selected)
            or any(name not in self.REQUIRED_ENDPOINTS for name in selected)
        ):
            raise ValueError("Invalid enabled dataset selection.")

        self.enabled_datasets = tuple(selected)
        self.endpoints = {}

        for name in self.REQUIRED_ENDPOINTS:
            path = endpoints.get(name)

            if path is not None:
                self.endpoints[name] = path

        self.auth_types = {
            "quotes": "access",
            "option_chain": "access",
            "positions": "session",
        }

        if auth_types:
            self.auth_types.update(auth_types)

        for name, auth_type in self.auth_types.items():
            if name not in self.REQUIRED_ENDPOINTS:
                raise ValueError(
                    f"Unsupported endpoint configuration: {name}"
                )

            if auth_type not in ("session", "access"):
                raise ValueError(
                    f"Unsupported authentication type for {name}"
                )

    def _fetch_raw(self, name, params=None):
        """Retrieve and validate one configured endpoint."""

        path = self.endpoints.get(name)

        if not path:
            raise DataFetchError(
                f"Endpoint '{name}' is not configured."
            )

        auth_type = self.auth_types.get(name, "session")

        try:
            payload = self.api.get(
                path,
                auth_type=auth_type,
                params=params,
            )
        except APIClientError as exc:
            raise DataFetchError(
                f"Failed to fetch {name}: {exc}"
            ) from None

        return payload

    @staticmethod
    def _result(data, source, timing=None):
        timing = timing or {}
        return FetchResult(
            data=data,
            fetched_at=datetime.now(
                timezone.utc
            ).isoformat(),
            source=source,
            request_started_at=timing.get("request_started_at"),
            response_received_at=timing.get("response_received_at"),
            request_duration_seconds=timing.get(
                "request_duration_seconds"
            ),
        )

    def fetch_quotes(self, params=None):
        """Fetch and normalize quote records."""

        payload = self._fetch_raw("quotes", params)
        timing = getattr(self.api, "last_request_timing", None)

        try:
            quotes = parse_quotes(payload)
        except Exception as exc:
            raise DataFetchError(
                f"Quote parsing failed: {exc}"
            ) from None

        return self._result(quotes, "quotes", timing)

    def fetch_option_chain(self, params=None):
        """Fetch and normalize option contracts."""

        payload = self._fetch_raw("option_chain", params)
        timing = getattr(self.api, "last_request_timing", None)

        try:
            contracts = parse_option_chain(payload)
        except Exception as exc:
            raise DataFetchError(
                f"Option-chain parsing failed: {exc}"
            ) from None

        return self._result(contracts, "option_chain", timing)

    def fetch_positions(self, params=None):
        """Fetch and normalize Kotak position records."""

        payload = self._fetch_raw("positions", params)
        timing = getattr(self.api, "last_request_timing", None)

        try:
            positions = parse_positions(payload)
        except Exception as exc:
            raise DataFetchError(
                f"Position parsing failed: {exc}"
            ) from None

        return self._result(positions, "positions", timing)

    def fetch_all(self, quote_params=None, option_params=None,
                  position_params=None):
        """
        Fetch all three datasets independently.

        A failure in one request does not prevent the other requests.
        """

        results = {}

        requests_to_make = {
            "quotes": (self.fetch_quotes, quote_params),
            "option_chain": (self.fetch_option_chain, option_params),
            "positions": (self.fetch_positions, position_params),
        }

        for name, (method, params) in requests_to_make.items():
            enabled = getattr(
                self, "enabled_datasets", self.REQUIRED_ENDPOINTS
            )
            if name not in enabled:
                continue

            try:
                results[name] = method(params)
            except DataFetchError as exc:
                results[name] = {
                    "success": False,
                    "error": str(exc),
                }

        return results
