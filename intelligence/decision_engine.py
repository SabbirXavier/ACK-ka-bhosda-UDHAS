"""Stateless, read-only market research calculations.

OI-based decisions are deliberately suspended until provider OI cadence
and reference-period semantics are independently verified.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any


ENGINE_VERSION = "0.1.0"
LOOKBACKS_SECONDS = (300, 600)
OI_STATUS = "UNVERIFIED"
OI_VERDICT = "OI UNVERIFIED — OI-BASED VERDICT SUSPENDED"


def _timestamp(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str):
        raise ValueError("Timestamp must be a datetime or ISO-8601 string.")
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if result == result and abs(result) != float("inf") else None


def _select_lookback(
    snapshots: list[dict],
    current_time: datetime,
    seconds: int,
    tolerance_seconds: float,
) -> dict | None:
    target = current_time.timestamp() - seconds
    candidates = []

    for snapshot in snapshots:
        try:
            stamp = _timestamp(snapshot["timestamp"]).timestamp()
        except (KeyError, TypeError, ValueError):
            continue

        if stamp <= target:
            candidates.append((stamp, snapshot))

    if not candidates:
        return None

    stamp, selected = max(candidates, key=lambda item: item[0])
    age = target - stamp

    if age > tolerance_seconds:
        return None

    return selected


def calculate_rolling_changes(
    snapshots: list[dict],
    *,
    tolerance_seconds: float = 30.0,
    max_current_age_seconds: float = 5.0,
    as_of: datetime | None = None,
) -> dict:
    """Calculate spot and per-contract LTP deltas against prior snapshots.

    Expected normalized snapshot:
      {
        "timestamp": ISO-8601 timestamp,
        "spot": number,
        "contracts": [
          {"strike": number, "option_type": "CE"|"PE", "ltp": number}
        ]
      }

    Input must contain chronological observations. No interpolation,
    forward filling, or use of provider-level OI change is performed.
    """
    if not snapshots:
        return {
            "status": "INSUFFICIENT_DATA",
            "oi_status": OI_STATUS,
            "oi_verdict": OI_VERDICT,
            "lookbacks": {},
        }

    ordered = sorted(snapshots, key=lambda s: _timestamp(s["timestamp"]))
    current = ordered[-1]
    snapshot_time = _timestamp(current["timestamp"])
    evaluation_time = as_of or datetime.now(snapshot_time.tzinfo)
    age = (evaluation_time - snapshot_time).total_seconds()
    if age < -1 or age > max_current_age_seconds:
        return {
            "status": "STALE_CURRENT_OBSERVATION",
            "oi_status": OI_STATUS,
            "oi_verdict": OI_VERDICT,
            "lookbacks": {},
        }

    current_spot = _number(current.get("spot"))
    current_contracts = {
        (c.get("strike"), str(c.get("option_type", "")).upper()): _number(c.get("ltp"))
        for c in current.get("contracts", [])
    }

    results = {}

    for seconds in LOOKBACKS_SECONDS:
        prior = _select_lookback(
            ordered, snapshot_time, seconds, tolerance_seconds
        )

        if prior is None:
            results[f"{seconds // 60}m"] = {
                "status": "INSUFFICIENT_LOOKBACK",
                "spot_change": None,
                "premium_changes": {},
            }
            continue

        prior_spot = _number(prior.get("spot"))
        spot_change = (
            current_spot - prior_spot
            if current_spot is not None and prior_spot is not None
            else None
        )

        prior_contracts = {
            (c.get("strike"), str(c.get("option_type", "")).upper()): _number(c.get("ltp"))
            for c in prior.get("contracts", [])
        }

        premium_changes = {}
        for key, latest_ltp in current_contracts.items():
            earlier_ltp = prior_contracts.get(key)
            if latest_ltp is None or earlier_ltp is None:
                continue
            premium_changes[f"{key[0]}_{key[1]}"] = round(
                latest_ltp - earlier_ltp, 6
            )

        results[f"{seconds // 60}m"] = {
            "status": "OK",
            "reference_timestamp": prior["timestamp"],
            "spot_change": (
                round(spot_change, 6) if spot_change is not None else None
            ),
            "premium_changes": premium_changes,
        }

    return {
        "status": "OK",
        "engine_version": ENGINE_VERSION,
        "current_timestamp": current["timestamp"],
        "oi_status": OI_STATUS,
        "oi_verdict": OI_VERDICT,
        "oi_analytics_enabled": False,
        "lookbacks": results,
    }
