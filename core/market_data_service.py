from dataclasses import asdict, dataclass, is_dataclass
from datetime import datetime, timezone
from threading import Lock
from typing import Optional

from core.data_fetcher import KotakDataFetcher, FetchResult
from core.health_monitor import HealthMonitor
from database.db import save_market_snapshot


@dataclass(frozen=True)
class DatasetStatus:
    name: str
    success: bool
    fetched_at: Optional[str]
    error: Optional[str]
    record_count: int
    request_started_at: Optional[str] = None
    response_received_at: Optional[str] = None
    request_duration_seconds: Optional[float] = None


@dataclass(frozen=True)
class MarketSnapshot:
    snapshot_id: int
    created_at: str
    quotes: object
    option_chain: object
    positions: object
    dataset_status: dict
    all_successful: bool


class MarketDataService:
    """
    Central read-only market-data coordinator.

    Coordinates fetching, snapshot retention and health monitoring.
    Does not place, modify or cancel orders.
    """

    DATASETS = ("quotes", "option_chain", "positions")

    def __init__(
        self,
        fetcher: KotakDataFetcher,
        health_monitor: Optional[HealthMonitor] = None,
        snapshot_underlying: Optional[str] = None,
        api_poll_interval_seconds: Optional[float] = None,
    ):
        if not isinstance(fetcher, KotakDataFetcher):
            raise TypeError("A KotakDataFetcher instance is required.")

        self.fetcher = fetcher
        self.datasets = tuple(
            getattr(fetcher, "enabled_datasets", self.DATASETS)
        )
        self.health = health_monitor or HealthMonitor()
        self.snapshot_underlying = snapshot_underlying
        self.api_poll_interval_seconds = api_poll_interval_seconds
        self._latest_persisted_id = None
        self._latest_persistence_error = None

        self._lock = Lock()
        self._snapshot_counter = 0
        self._latest_snapshot = None
        self._latest_positions = None
        self._latest_success = {
            name: None for name in self.datasets
        }
        self._latest_errors = {
            name: None for name in self.datasets
        }

    @staticmethod
    def _record_count(data):
        if isinstance(data, (list, tuple, dict)):
            return len(data)
        return 0

    def _normalize_result(self, name, result):
        if isinstance(result, FetchResult):
            return DatasetStatus(
                name=name,
                success=True,
                fetched_at=result.fetched_at,
                error=None,
                record_count=self._record_count(result.data),
                request_started_at=getattr(
                    result, "request_started_at", None
                ),
                response_received_at=getattr(
                    result, "response_received_at", None
                ),
                request_duration_seconds=getattr(
                    result, "request_duration_seconds", None
                ),
            )

        if isinstance(result, dict) and result.get("success") is False:
            return DatasetStatus(
                name=name,
                success=False,
                fetched_at=None,
                error=str(result.get("error", "Unknown fetch error")),
                record_count=0,
            )

        return DatasetStatus(
            name=name,
            success=False,
            fetched_at=None,
            error="Unexpected fetch result.",
            record_count=0,
        )

    @staticmethod
    def _json_safe(value):
        """Convert normalized dataclasses and containers to JSON-safe data."""
        if is_dataclass(value) and not isinstance(value, type):
            return asdict(value)
        if isinstance(value, dict):
            return {
                str(key): MarketDataService._json_safe(item)
                for key, item in value.items()
            }
        if isinstance(value, (list, tuple)):
            return [
                MarketDataService._json_safe(item)
                for item in value
            ]
        return value

    def _persist_snapshot(self, snapshot):
        """Persist a complete quote and option-chain snapshot when configured."""
        if not getattr(self, "snapshot_underlying", None):
            return

        if snapshot.quotes is None or snapshot.option_chain is None:
            return

        contracts = self._json_safe(snapshot.option_chain)
        expiries = sorted({
            item.get("expiry")
            for item in contracts
            if isinstance(item, dict) and item.get("expiry")
        })

        market_data = {
            "snapshot_id": snapshot.snapshot_id,
            "quotes": self._json_safe(snapshot.quotes),
            "option_chain": contracts,
            "positions": self._json_safe(snapshot.positions),
            "source_metadata": {
                "source": "KOTAK_NEO_REST",
                "api_poll_interval_seconds": getattr(
                    self, "api_poll_interval_seconds", None
                ),
                "exchange_published_frequency_seconds": None,
                "exchange_frequency_status": "NOT_SPECIFIED",
                "exchange_timestamp": None,
                "delivery_latency_ms": None,
            },
            "dataset_status": {
                name: {
                    "success": status.success,
                    "fetched_at": status.fetched_at,
                    "error": status.error,
                    "record_count": status.record_count,
                    "request_started_at": status.request_started_at,
                    "response_received_at": status.response_received_at,
                    "request_duration_seconds": status.request_duration_seconds,
                }
                for name, status in snapshot.dataset_status.items()
            },
        }

        try:
            record_id = save_market_snapshot(
                underlying=self.snapshot_underlying,
                spot_price=None,
                expiry=expiries[0] if len(expiries) == 1 else None,
                market_data=market_data,
                timestamp=snapshot.created_at,
            )
        except Exception as exc:
            self._latest_persisted_id = None
            self._latest_persistence_error = (
                f"Snapshot persistence failed: {type(exc).__name__}"
            )
        else:
            self._latest_persisted_id = record_id
            self._latest_persistence_error = None

    def fetch_once(
        self,
        quote_params=None,
        option_params=None,
        position_params=None,
    ):
        """Fetch all datasets and retain the latest snapshot."""

        results = self.fetcher.fetch_all(
            quote_params=quote_params,
            option_params=option_params,
            position_params=position_params,
        )

        statuses = {}
        datasets = getattr(self, "datasets", self.DATASETS)

        for name in datasets:
            statuses[name] = self._normalize_result(
                name,
                results.get(
                    name,
                    {
                        "success": False,
                        "error": "Dataset result missing.",
                    },
                ),
            )

        successful = [
            status for status in statuses.values()
            if status.success
        ]

        failed = [
            status for status in statuses.values()
            if not status.success
        ]

        with self._lock:
            for name, status in statuses.items():
                if status.success:
                    self._latest_success[name] = status.fetched_at
                    self._latest_errors[name] = None
                    if name == "positions":
                        self._latest_positions = getattr(
                            results.get("positions"), "data", None
                        )
                else:
                    self._latest_errors[name] = status.error

            if successful and failed:
                # Some datasets succeeded and others failed.
                self.health.record_partial_success()

            elif successful:
                # Every dataset succeeded.
                self.health.record_success()

            else:
                # Every dataset failed.
                self.health.record_failure()

            self._snapshot_counter += 1

            snapshot = MarketSnapshot(
                snapshot_id=self._snapshot_counter,
                created_at=datetime.now(
                    timezone.utc
                ).isoformat(),
                quotes=(
                    getattr(results.get("quotes"), "data", None)
                    if statuses.get("quotes") and statuses["quotes"].success
                    else None
                ),
                option_chain=(
                    getattr(results.get("option_chain"), "data", None)
                    if statuses.get("option_chain") and statuses["option_chain"].success
                    else None
                ),
                positions=(
                    getattr(results.get("positions"), "data", None)
                    if statuses.get("positions") and statuses["positions"].success
                    else getattr(self, "_latest_positions", None)
                ),
                dataset_status=statuses,
                all_successful=bool(datasets) and len(successful) == len(datasets),
            )

            self._latest_snapshot = snapshot

        self._persist_snapshot(snapshot)
        return snapshot

    def get_latest_snapshot(self):
        """Return the latest retained snapshot."""

        with self._lock:
            return self._latest_snapshot

    def get_position_monitor_status(self):
        """Report whether retained position data is fresh or stale."""
        with self._lock:
            position_enabled = "positions" in getattr(
                self, "datasets", self.DATASETS
            )
            last_success = self._latest_success.get("positions")
            last_error = self._latest_errors.get("positions")
            positions_available = getattr(
                self, "_latest_positions", None
            ) is not None

        if not position_enabled or last_success is None:
            state = "UNAVAILABLE"
        elif last_error is not None:
            state = "STALE"
        else:
            state = "LIVE"

        return {
            "state": state,
            "last_success": last_success,
            "last_error": last_error,
            "positions_available": positions_available,
        }

    def get_service_status(self):
        """Return health and per-dataset status."""

        with self._lock:
            latest = self._latest_snapshot

            datasets = {
                name: {
                    "last_success": self._latest_success[name],
                    "last_error": self._latest_errors[name],
                }
                for name in getattr(self, "datasets", self.DATASETS)
            }

        health_status = self.health.get_status()

        return {
            "health": health_status,
            "latest_snapshot_id": (
                latest.snapshot_id if latest else None
            ),
            "datasets": datasets,
        }
