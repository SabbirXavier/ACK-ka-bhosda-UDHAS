"""Step 18B API tests: /api/available-dates and /api/sprint2-at-time."""

from fastapi.testclient import TestClient

import database.db as db
from tests.test_at_time import _build_temp_market_db
from web.server import app


def test_available_dates_and_at_time_endpoints(tmp_path, monkeypatch):
    db_file = tmp_path / "api_test_market.db"
    _build_temp_market_db(db_file)
    monkeypatch.setattr(db, "DATABASE_PATH", db_file)

    client = TestClient(app)

    r_dates = client.get("/api/available-dates")
    assert r_dates.status_code == 200
    body = r_dates.json()
    assert body["status"] == "OK"
    assert any(d["date"] == "2026-12-28" for d in body["dates"])

    r_at = client.get("/api/sprint2-at-time?date=2026-12-28&time=11:25")
    assert r_at.status_code == 200
    payload = r_at.json()
    assert payload["status"] == "OK"
    assert payload["mode"] == "TIME_SELECT"
    assert payload["moment_summary"]["badge"] == "UP"
    assert "28 Dec 2026 · 11:20–11:25 IST" == payload["timeframes"]["5m"]["latest_completed"]["bar_range_ist"]
    assert len(payload["strike_matrix"]["rows"]) == 5

    r_bad = client.get("/api/sprint2-at-time?date=bad-date&time=99:99")
    assert r_bad.status_code == 400
