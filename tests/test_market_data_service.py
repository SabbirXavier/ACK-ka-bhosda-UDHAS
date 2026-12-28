from datetime import datetime, timezone

from core.market_data_service import MarketDataService
from core.data_fetcher import KotakDataFetcher, FetchResult
from core.health_monitor import HealthMonitor


class FakeFetcher:
    def __init__(self, fail=None):
        self.fail = set(fail or [])
        self.calls = 0

    def fetch_all(
        self,
        quote_params=None,
        option_params=None,
        position_params=None,
    ):
        self.calls += 1

        results = {}

        data = {
            "quotes": [{"symbol": "NIFTY", "ltp": 25000}],
            "option_chain": [{"symbol": "NIFTY25000CE"}],
            "positions": [{"symbol": "NIFTY", "quantity": 50}],
        }

        for name, records in data.items():
            if name in self.fail:
                results[name] = {
                    "success": False,
                    "error": f"{name} mock failure",
                }
            else:
                results[name] = FetchResult(
                    data=records,
                    fetched_at=datetime.now(
                        timezone.utc
                    ).isoformat(),
                    source=name,
                )

        return results


def make_service(fail=None):
    fetcher = FakeFetcher(fail=fail)

    service = MarketDataService.__new__(MarketDataService)
    service.fetcher = fetcher
    service.health = HealthMonitor()
    service._lock = __import__("threading").Lock()
    service._snapshot_counter = 0
    service._latest_snapshot = None
    service.snapshot_underlying = None
    service._latest_persisted_id = None
    service._latest_persistence_error = None
    service._latest_success = {
        name: None
        for name in service.DATASETS
    }
    service._latest_errors = {
        name: None
        for name in service.DATASETS
    }

    return service, fetcher


def test_all_datasets_successful():
    service, _ = make_service()

    snapshot = service.fetch_once()

    assert snapshot.all_successful is True
    assert snapshot.quotes[0]["symbol"] == "NIFTY"
    assert snapshot.option_chain is not None
    assert snapshot.positions is not None


def test_partial_failure_preserves_successful_data():
    service, _ = make_service(fail={"option_chain"})

    snapshot = service.fetch_once()

    assert snapshot.all_successful is False
    assert snapshot.quotes is not None
    assert snapshot.option_chain is None
    assert snapshot.positions is not None
    assert snapshot.dataset_status["option_chain"].success is False


def test_snapshot_id_increments():
    service, _ = make_service()

    first = service.fetch_once()
    second = service.fetch_once()

    assert first.snapshot_id == 1
    assert second.snapshot_id == 2


def test_latest_snapshot_retained():
    service, _ = make_service()

    snapshot = service.fetch_once()

    assert service.get_latest_snapshot() is snapshot


def test_service_status_contains_datasets():
    service, _ = make_service()

    service.fetch_once()
    status = service.get_service_status()

    assert "quotes" in status["datasets"]
    assert "option_chain" in status["datasets"]
    assert "positions" in status["datasets"]


def test_health_healthy_when_all_succeed():
    service, _ = make_service()

    service.fetch_once()

    assert service.get_service_status()["health"].state == "HEALTHY"


def test_health_degraded_on_partial_failure():
    service, _ = make_service(fail={"quotes"})

    service.fetch_once()

    status = service.get_service_status()

    assert status["health"].state == "DEGRADED"
    assert service.health._partial_failure is True
    assert service.health._consecutive_failures == 0
    assert service.health._connected is True


def test_dataset_error_is_retained():
    service, _ = make_service(fail={"positions"})

    service.fetch_once()

    status = service.get_service_status()

    assert "positions mock failure" in status["datasets"]["positions"]["last_error"]


def test_success_clears_previous_dataset_error():
    service, _ = make_service(fail={"quotes"})

    service.fetch_once()

    service.fetcher.fail.clear()
    service.fetch_once()

    status = service.get_service_status()

    assert status["datasets"]["quotes"]["last_error"] is None


def test_no_snapshot_before_first_fetch():
    service, _ = make_service()

    assert service.get_latest_snapshot() is None


def test_repeated_fetch_calls_fetcher():
    service, fetcher = make_service()

    service.fetch_once()
    service.fetch_once()

    assert fetcher.calls == 2


def test_persists_complete_snapshot_when_configured(monkeypatch):
    import core.market_data_service as service_module

    calls = []

    def fake_save(**kwargs):
        calls.append(kwargs)
        return 501

    monkeypatch.setattr(
        service_module,
        "save_market_snapshot",
        fake_save,
    )

    service, _ = make_service()
    service.snapshot_underlying = "NIFTY"

    snapshot = service.fetch_once()

    assert len(calls) == 1
    assert calls[0]["underlying"] == "NIFTY"
    assert calls[0]["spot_price"] is None
    assert calls[0]["market_data"]["snapshot_id"] == snapshot.snapshot_id
    assert service._latest_persisted_id == 501
    assert service._latest_persistence_error is None


def test_partial_snapshot_is_not_persisted(monkeypatch):
    import core.market_data_service as service_module

    calls = []

    monkeypatch.setattr(
        service_module,
        "save_market_snapshot",
        lambda **kwargs: calls.append(kwargs),
    )

    service, _ = make_service(fail={"option_chain"})
    service.snapshot_underlying = "NIFTY"

    service.fetch_once()

    assert calls == []


def test_persistence_error_does_not_interrupt_fetch(monkeypatch):
    import core.market_data_service as service_module

    def failed_save(**kwargs):
        raise OSError("Mock database failure")

    monkeypatch.setattr(
        service_module,
        "save_market_snapshot",
        failed_save,
    )

    service, _ = make_service()
    service.snapshot_underlying = "NIFTY"

    snapshot = service.fetch_once()

    assert snapshot is not None
    assert service.get_latest_snapshot() is snapshot
    assert service._latest_persisted_id is None
    assert service._latest_persistence_error == (
        "Snapshot persistence failed: OSError"
    )


def test_positions_retained_after_later_fetch_failure():
    service, _ = make_service()

    first = service.fetch_once()
    assert first.positions == [{"symbol": "NIFTY", "quantity": 50}]

    service.fetcher.fail.add("positions")
    second = service.fetch_once()

    assert second.positions == first.positions
    assert second.dataset_status["positions"].success is False
    assert "positions mock failure" in second.dataset_status["positions"].error


def test_positions_unavailable_when_first_fetch_fails():
    service, _ = make_service(fail={"positions"})

    snapshot = service.fetch_once()

    assert snapshot.positions is None
    assert snapshot.dataset_status["positions"].success is False


def test_service_accepts_normalized_position_records():
    from core.data_parser import PositionRecord

    service, fetcher = make_service()

    normalized = PositionRecord(
        trading_symbol="NIFTY26DEC25000CE",
        symbol="NIFTY",
        exchange_segment="nse_fo",
        option_type="CE",
        strike=25000,
        intraday_buy_qty=65,
        lot_size=65,
    )

    original_fetch_all = fetcher.fetch_all

    def fetch_normalized(**kwargs):
        results = original_fetch_all(**kwargs)
        results["positions"] = FetchResult(
            data=[normalized],
            fetched_at=datetime.now(timezone.utc).isoformat(),
            source="positions",
        )
        return results

    fetcher.fetch_all = fetch_normalized

    snapshot = service.fetch_once()

    assert isinstance(snapshot.positions[0], PositionRecord)
    assert snapshot.positions[0].trading_symbol == "NIFTY26DEC25000CE"
    assert snapshot.positions[0].intraday_buy_qty == 65

    safe = service._json_safe(snapshot.positions)

    assert isinstance(safe, list)
    assert isinstance(safe[0], dict)
    assert safe[0]["trading_symbol"] == "NIFTY26DEC25000CE"
    assert "actId" not in safe[0]
