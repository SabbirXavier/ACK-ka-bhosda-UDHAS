"""Pytest global fixtures — keeps all tests fast and isolated from live market_brain.db."""

import pytest

import database.db as db


@pytest.fixture(autouse=True)
def _isolate_sqlite_database(tmp_path, monkeypatch):
    """Redirect database.db.DATABASE_PATH to a tiny per-test SQLite file.

    Prevents TestClient / init_database calls from running PRAGMA quick_check
    against the multi-GB production market_brain.db during unit tests.
    """
    monkeypatch.setattr(db, "DATABASE_PATH", tmp_path / "pytest_isolated.db")
