from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from config import settings
from database.db import init_database, check_database
from web.server import app


def test_live_execution_disabled():
    test_settings = replace(
        settings,
        trading_mode="LIVE_EXECUTION",
        enable_live_execution=False
    )

    assert test_settings.is_live_execution_authorized is False


@pytest.mark.parametrize("loss_limit", [0, 100, 3000])
def test_daily_loss_limit_must_be_negative(loss_limit):
    test_settings = replace(
        settings,
        daily_loss_limit=loss_limit
    )

    with pytest.raises(ValueError, match="Daily loss limit"):
        test_settings.validate()


def test_database_integrity_and_wal():
    tables = init_database()
    health = check_database()

    assert len(tables) >= 7
    assert health["connected"] is True
    assert health["journal_mode"].lower() == "wal"

    expected_tables = {
        "market_snapshots",
        "orders",
        "positions",
        "pnl_snapshots",
        "trade_journal",
        "audit_logs",
        "system_state"
    }

    assert expected_tables.issubset(set(tables))


def test_api_endpoints():
    with TestClient(app) as client:

        home = client.get("/")
        assert home.status_code == 200
        assert "text/html" in home.headers["content-type"]
        assert "MARKET BRAIN" in home.text

        health = client.get("/health")
        assert health.status_code == 200

        health_data = health.json()

        assert health_data["status"] == "ok"
        assert health_data["database_connected"] is True
        assert health_data["database_journal_mode"] == "wal"
        assert health_data["database_tables"] >= 7

        status = client.get("/api/status")
        assert status.status_code == 200

        status_data = status.json()

        assert status_data["trading_mode"] == settings.trading_mode
        assert status_data["live_execution_authorized"] is False
        assert status_data["paper_capital"] == settings.paper_initial_capital
