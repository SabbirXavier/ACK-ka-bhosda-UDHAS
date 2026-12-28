"""Thread-safe incremental cache of normalized market snapshots."""

from __future__ import annotations

import threading
from datetime import datetime
from typing import Any

from database.db import (
    get_market_snapshots,
    get_market_snapshots_after_id,
    get_latest_market_snapshot_id,
)

MAX_SNAPSHOTS = 1200


def _timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _normalize(row: dict) -> dict:
    data = row["market_data"]
    quotes = data.get("quotes") or []

    spot = row.get("spot_price")
    if spot is None and quotes:
        spot = quotes[0].get("ltp")

    contracts = [
        {
            "strike": c.get("strike"),
            "option_type": c.get("option_type"),
            "expiry": c.get("expiry"),
            "ltp": c.get("ltp"),
            "open_interest": c.get("open_interest"),
        }
        for c in data.get("option_chain") or []
    ]

    return {
        "id": row["id"],
        "timestamp": row["timestamp"],
        "underlying": row["underlying"],
        "spot": spot,
        "contracts": contracts,
    }


class SnapshotCache:
    def __init__(self, max_snapshots: int = MAX_SNAPSHOTS):
        if (
            isinstance(max_snapshots, bool)
            or not isinstance(max_snapshots, int)
            or max_snapshots < 1
        ):
            raise ValueError("max_snapshots must be a positive integer.")

        self.max_snapshots = max_snapshots
        self._lock = threading.RLock()
        self._entries: dict[str, dict[str, Any]] = {}

    def _rebuild(self, underlying: str, limit: int) -> list[dict]:
        rows = get_market_snapshots(
            underlying,
            limit=limit,
            ascending=False,
        )

        normalized = [_normalize(row) for row in rows]
        normalized.sort(key=lambda item: _timestamp(item["timestamp"]))

        last_id = max(
            (item["id"] for item in normalized),
            default=0,
        )

        self._entries[underlying] = {
            "snapshots": normalized[-limit:],
            "last_id": last_id,
            "limit": limit,
        }

        return list(self._entries[underlying]["snapshots"])

    def get_snapshots(
        self,
        underlying: str = "NIFTY",
        limit: int = MAX_SNAPSHOTS,
    ) -> list[dict]:
        if not isinstance(underlying, str) or not underlying.strip():
            raise ValueError("Underlying is required.")

        if (
            isinstance(limit, bool)
            or not isinstance(limit, int)
            or not 1 <= limit <= self.max_snapshots
        ):
            raise ValueError(
                f"Limit must be between 1 and {self.max_snapshots}."
            )

        underlying = underlying.strip()

        with self._lock:
            entry = self._entries.get(underlying)

            if entry is None or entry["limit"] != limit:
                snapshots = self._rebuild(underlying, limit)
                return list(snapshots)

            database_latest_id = get_latest_market_snapshot_id(underlying)

            if database_latest_id < entry["last_id"]:
                snapshots = self._rebuild(underlying, limit)
                return list(snapshots)

            new_rows = get_market_snapshots_after_id(
                underlying,
                entry["last_id"],
            )

            if new_rows:
                additions = [_normalize(row) for row in new_rows]

                entry["snapshots"].extend(additions)
                entry["last_id"] = max(
                    entry["last_id"],
                    *(item["id"] for item in additions),
                )

                entry["snapshots"].sort(
                    key=lambda item: _timestamp(item["timestamp"])
                )

                entry["snapshots"] = entry["snapshots"][-limit:]

            return list(entry["snapshots"])


snapshot_cache = SnapshotCache()
