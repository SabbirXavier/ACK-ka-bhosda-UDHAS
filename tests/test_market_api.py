from fastapi.testclient import TestClient

from web.server import app


def test_home_endpoint():
    with TestClient(app) as client:
        response = client.get("/")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "MARKET BRAIN" in response.text


def test_dashboard_static_css():
    with TestClient(app) as client:
        response = client.get("/static/dashboard.css")

    assert response.status_code == 200
    assert "text/css" in response.headers["content-type"]


def test_dashboard_static_js():
    with TestClient(app) as client:
        response = client.get("/static/dashboard.js")

    assert response.status_code == 200
    assert "refresh()" in response.text


def test_health_endpoint():
    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["database_connected"] is True


def test_api_status_endpoint():
    with TestClient(app) as client:
        response = client.get("/api/status")

    assert response.status_code == 200
    assert response.json()["market_data_configured"] is False


def test_market_data_unconfigured():
    with TestClient(app) as client:
        response = client.get("/api/market-data")

    assert response.status_code == 503


def test_market_health_unconfigured():
    with TestClient(app) as client:
        response = client.get("/api/market-health")

    assert response.status_code == 200
    assert response.json()["configured"] is False
    assert response.json()["state"] == "OFFLINE"


def test_no_order_endpoint():
    with TestClient(app) as client:
        response = client.post("/api/orders")

    assert response.status_code == 404


def test_market_session_endpoint():
    with TestClient(app) as client:
        response = client.get("/api/market-session")

    assert response.status_code == 200

    data = response.json()

    assert data["state"] in {
        "PRE_MARKET",
        "OPEN",
        "CLOSED",
        "HOLIDAY",
    }

    assert isinstance(data["is_open"], bool)
    assert data["timezone"] == "Asia/Kolkata"
    assert data["opens_at"] == "09:15"
    assert data["closes_at"] == "15:30"
    assert "current_time" in data
    assert "trading_date" in data


def test_market_session_independent_of_broker_connection():
    with TestClient(app) as client:
        session = client.get("/api/market-session")
        health = client.get("/api/market-health")

    assert session.status_code == 200
    assert health.status_code == 200
    assert health.json()["configured"] is False


def test_market_calendar_2026():
    with TestClient(app) as client:
        response = client.get("/api/market-calendar?year=2026")

    assert response.status_code == 200

    data = response.json()

    assert data["year"] == 2026
    assert data["exchange"] == "NSE"
    assert data["verified_count"] == 15
    assert data["provisional_count"] == 0


def test_market_calendar_2027():
    with TestClient(app) as client:
        response = client.get("/api/market-calendar?year=2027")

    assert response.status_code == 200

    data = response.json()

    assert data["verified_count"] == 0
    assert data["provisional_count"] == 10
    assert all(
        item["status"] == "PROVISIONAL"
        for item in data["provisional_holidays"]
    )


def test_market_calendar_invalid_year():
    with TestClient(app) as client:
        response = client.get("/api/market-calendar?year=1900")

    assert response.status_code == 400


def test_lifespan_preserves_injected_market_data_service():
    sentinel = object()
    previous = getattr(app.state, "market_data_service", None)

    try:
        app.state.market_data_service = sentinel

        with TestClient(app):
            assert app.state.market_data_service is sentinel

    finally:
        app.state.market_data_service = previous


def make_position_api_service(last_success=None, last_error=None):
    import threading
    from core.market_data_service import MarketDataService
    from core.health_monitor import HealthMonitor

    service = MarketDataService.__new__(MarketDataService)
    service._lock = threading.Lock()
    service.health = HealthMonitor()
    service.datasets = service.DATASETS
    service._latest_snapshot = None
    service._latest_positions = (
        [{"symbol": "NIFTY", "quantity": 50}]
        if last_success is not None else None
    )
    service._latest_success = {
        name: None for name in service.DATASETS
    }
    service._latest_errors = {
        name: None for name in service.DATASETS
    }
    service._latest_success["positions"] = last_success
    service._latest_errors["positions"] = last_error
    service.snapshot_underlying = None
    service._latest_persisted_id = None
    service._latest_persistence_error = None

    return service


def test_position_api_monitor_live():
    previous = getattr(app.state, "market_data_service", None)

    try:
        app.state.market_data_service = make_position_api_service(
            last_success="2026-12-23T09:30:00+05:30"
        )
        with TestClient(app) as client:
            data = client.get("/api/market-health").json()

        monitor = data["position_monitor"]
        assert monitor["state"] == "LIVE"
        assert monitor["positions_available"] is True
        assert monitor["last_error"] is None
    finally:
        app.state.market_data_service = previous


def test_position_api_monitor_stale():
    previous = getattr(app.state, "market_data_service", None)

    try:
        app.state.market_data_service = make_position_api_service(
            last_success="2026-12-23T09:30:00+05:30",
            last_error="Position API unavailable"
        )
        with TestClient(app) as client:
            data = client.get("/api/market-health").json()

        monitor = data["position_monitor"]
        assert monitor["state"] == "STALE"
        assert monitor["positions_available"] is True
        assert monitor["last_error"] == "Position API unavailable"
    finally:
        app.state.market_data_service = previous


def test_position_api_monitor_unavailable():
    previous = getattr(app.state, "market_data_service", None)

    try:
        app.state.market_data_service = make_position_api_service()
        with TestClient(app) as client:
            data = client.get("/api/market-health").json()

        monitor = data["position_monitor"]
        assert monitor["state"] == "UNAVAILABLE"
        assert monitor["positions_available"] is False
        assert monitor["last_success"] is None
    finally:
        app.state.market_data_service = previous


def test_polling_status_unconfigured():
    previous = getattr(app.state, "polling_worker", None)
    app.state.polling_worker = None

    try:
        with TestClient(app) as client:
            response = client.get("/api/polling-status")

        assert response.status_code == 200
        data = response.json()
        assert data["configured"] is False
        assert data["running"] is False
    finally:
        app.state.polling_worker = previous


def test_polling_status_configured():
    class FakeWorker:
        def start(self):
            return True

        def stop(self, timeout=10.0):
            return True

        def get_status(self):
            return {
                "running": True,
                "cycles_completed": 4,
                "cycles_failed": 0,
            }

    previous = getattr(app.state, "polling_worker", None)
    app.state.polling_worker = FakeWorker()

    try:
        with TestClient(app) as client:
            response = client.get("/api/polling-status")

        assert response.status_code == 200
        data = response.json()
        assert data["configured"] is True
        assert data["running"] is True
        assert data["cycles_completed"] == 4
    finally:
        app.state.polling_worker = previous


def test_lifespan_starts_and_stops_polling_worker():
    class FakeWorker:
        def __init__(self):
            self.started = 0
            self.stopped = 0

        def start(self):
            self.started += 1
            return True

        def stop(self, timeout=10.0):
            self.stopped += 1
            return True

        def get_status(self):
            return {"running": True}

    previous = getattr(app.state, "polling_worker", None)
    worker = FakeWorker()
    app.state.polling_worker = worker

    try:
        with TestClient(app):
            assert worker.started == 1
            assert worker.stopped == 0

        assert worker.stopped == 1
    finally:
        app.state.polling_worker = previous


def test_live_research_api_unconfigured():
    previous = getattr(app.state, "live_research_engine", None)

    try:
        app.state.live_research_engine = None

        with TestClient(app) as client:
            response = client.get("/api/live-research")

        assert response.status_code == 200
        data = response.json()
        assert data["configured"] is False
        assert data["status"] == "WAITING_FOR_DATA"
        assert data["execution_enabled"] is False

    finally:
        app.state.live_research_engine = previous


def test_live_research_api_configured():
    from core.live_research_engine import LiveResearchEngine

    previous = getattr(app.state, "live_research_engine", None)

    try:
        engine = LiveResearchEngine(api_poll_interval_seconds=2.5)
        app.state.live_research_engine = engine

        with TestClient(app) as client:
            response = client.get("/api/live-research")

        assert response.status_code == 200
        data = response.json()
        assert data["configured"] is True
        assert data["status"] == "WAITING_FOR_DATA"
        assert data["execution_enabled"] is False

    finally:
        app.state.live_research_engine = previous
