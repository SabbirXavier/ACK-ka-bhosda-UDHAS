"""Per-contract OI tracking using the latest option chain as authority."""

from __future__ import annotations

from bisect import bisect_right
from datetime import datetime
from typing import Any

ENGINE_VERSION = "0.3.0"

FRESH_SECONDS = 120.0
DELAYED_SECONDS = 180.0
LOOKBACKS_SECONDS = (300, 600)
REFERENCE_TOLERANCE_SECONDS = 180.0


def _time(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str):
        raise ValueError("Timestamp must be datetime or ISO-8601 string.")
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    if result != result or abs(result) == float("inf") or result < 0:
        return None
    return result


def _contract_key(contract: dict) -> tuple | None:
    strike = _number(contract.get("strike"))
    side = str(contract.get("option_type", "")).upper()
    expiry = contract.get("expiry")

    if strike is None or side not in ("CE", "PE") or not expiry:
        return None

    return strike, side, str(expiry)


def _freshness(age: float) -> str:
    if age < 0:
        return "UNAVAILABLE"
    if age <= FRESH_SECONDS:
        return "FRESH"
    if age <= DELAYED_SECONDS:
        return "DELAYED"
    return "STALE"


def analyze_oi(
    snapshots: list[dict],
    *,
    current_time: str | datetime | None = None,
    reference_tolerance_seconds: float = REFERENCE_TOLERANCE_SECONDS,
) -> dict:
    """Analyze OI only for contracts in the latest supplied snapshot."""

    if reference_tolerance_seconds < 0:
        raise ValueError("Reference tolerance cannot be negative.")

    if not snapshots:
        return {
            "status": "INSUFFICIENT_DATA",
            "engine_version": ENGINE_VERSION,
            "contracts": {},
        }

    parsed = [
        (_time(snapshot["timestamp"]), snapshot)
        for snapshot in snapshots
    ]
    parsed.sort(key=lambda item: item[0])

    latest_time, latest_snapshot = parsed[-1]
    now = _time(current_time) if current_time is not None else latest_time

    if now < latest_time:
        raise ValueError("Current time precedes the latest snapshot.")

    # Each contract stores only distinct OI events and its latest valid
    # observation timestamp. Epoch values are calculated once.
    histories: dict[tuple, list[tuple[float, datetime, float]]] = {}
    last_observed: dict[tuple, datetime] = {}

    for stamp, snapshot in parsed:
        epoch = stamp.timestamp()

        for contract in snapshot.get("contracts", []):
            key = _contract_key(contract)
            if key is None:
                continue

            oi = _number(contract.get("open_interest"))
            if oi is None:
                continue

            last_observed[key] = stamp
            events = histories.setdefault(key, [])

            if not events or events[-1][2] != oi:
                events.append((epoch, stamp, oi))

    results = {}

    # The latest chain, not historical history, defines current contracts.
    for contract in latest_snapshot.get("contracts", []):
        key = _contract_key(contract)
        if key is None:
            continue

        name = f"{key[0]}_{key[1]}_{key[2]}"
        latest_oi = _number(contract.get("open_interest"))
        events = histories.get(key, [])

        if latest_oi is None:
            results[name] = {
                "strike": key[0],
                "option_type": key[1],
                "expiry": key[2],
                "current_oi": None,
                "last_observed_at": None,
                "last_value_changed_at": None,
                "last_observed_age_seconds": None,
                "last_value_change_age_seconds": None,
                "freshness": "UNAVAILABLE",
                "observation_state": "MISSING_CURRENT_OI",
                "distinct_oi_updates": len(events),
                "lookbacks": {
                    "5m": {"status": "NO_CURRENT_OI", "oi_delta": None},
                    "10m": {"status": "NO_CURRENT_OI", "oi_delta": None},
                },
            }
            continue

        if not events or key not in last_observed:
            continue

        last_observed_time = last_observed[key]
        last_changed_time = events[-1][1]

        observed_age = (now - last_observed_time).total_seconds()
        changed_age = (now - last_changed_time).total_seconds()

        event_epochs = [event[0] for event in events]
        lookbacks = {}
        now_epoch = now.timestamp()

        for seconds in LOOKBACKS_SECONDS:
            label = f"{seconds // 60}m"
            target = now_epoch - seconds

            # Find the last distinct OI event at or before the target.
            index = bisect_right(event_epochs, target) - 1

            if index < 0:
                lookbacks[label] = {
                    "status": "NO_REFERENCE",
                    "oi_delta": None,
                    "reference_timestamp": None,
                }
                continue

            reference_epoch, reference_time, reference_oi = events[index]
            reference_age = target - reference_epoch

            if reference_age > reference_tolerance_seconds:
                lookbacks[label] = {
                    "status": "REFERENCE_TOO_OLD",
                    "oi_delta": None,
                    "reference_timestamp": reference_time.isoformat(),
                }
                continue

            lookbacks[label] = {
                "status": "OK",
                "oi_delta": latest_oi - reference_oi,
                "reference_timestamp": reference_time.isoformat(),
            }

        results[name] = {
            "strike": key[0],
            "option_type": key[1],
            "expiry": key[2],
            "current_oi": latest_oi,
            "last_observed_at": last_observed_time.isoformat(),
            "last_value_changed_at": last_changed_time.isoformat(),
            "last_observed_age_seconds": round(observed_age, 3),
            "last_value_change_age_seconds": round(changed_age, 3),
            "freshness": _freshness(changed_age),
            "observation_state": (
                "VALUE_CHANGED"
                if last_changed_time == last_observed_time
                else "VALUE_UNCHANGED"
            ),
            "distinct_oi_updates": len(events),
            "lookbacks": lookbacks,
        }

    return {
        "status": "OK" if results else "NO_VALID_OI",
        "engine_version": ENGINE_VERSION,
        "current_timestamp": now.isoformat(),
        "oi_status": "PROVISIONAL",
        "oi_analytics_enabled": False,
        "contracts": results,
    }
