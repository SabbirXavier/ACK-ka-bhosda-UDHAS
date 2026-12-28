"""Parameterized, read-only timeframe aggregation for NIFTY Spot and option LTP.

Supports 1m, 3m, 5m (or any positive integer minute window) in a single pass
without interpolation, forward-filling, zero-coercion, or OI usage.
"""

from __future__ import annotations

from datetime import datetime, timezone
from math import isfinite
from typing import Any, Iterable

ENGINE_VERSION = "0.2.0"
OI_STATUS = "PROVISIONAL"


def _timestamp(value: Any) -> datetime:
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str) and value.strip():
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    else:
        raise ValueError("Timestamp must be a datetime or ISO-8601 string.")

    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if result == result and abs(result) != float("inf") else None


def _validate_window_minutes(window_minutes: Any) -> int:
    if (
        isinstance(window_minutes, bool)
        or not isinstance(window_minutes, int)
        or window_minutes < 1
    ):
        raise ValueError("window_minutes must be a positive integer.")
    return window_minutes


def _round_or_none(value: float | None, digits: int = 6) -> float | None:
    return round(value, digits) if value is not None else None


def _pct_change(current: float | None, reference: float | None) -> float | None:
    if current is None or reference is None or reference == 0:
        return None
    return round(((current - reference) / reference) * 100.0, 6)


def _safety_flags() -> dict[str, Any]:
    return {
        "engine_version": ENGINE_VERSION,
        "oi_status": OI_STATUS,
        "oi_analytics_enabled": False,
        "directional_verdict_enabled": False,
        "execution_enabled": False,
    }


def _prepare_snapshots(
    snapshots: list[dict],
    *,
    expiry: str | None = None,
    max_current_age_seconds: float = 5.0,
    as_of: datetime | None = None,
    enforce_freshness: bool = True,
    scan_expiries: bool = True,
) -> tuple[str, dict[str, Any]]:
    if not snapshots:
        return "INSUFFICIENT_DATA", {"error_payload": {"status": "INSUFFICIENT_DATA", **_safety_flags()}}

    parsed: list[tuple[datetime, float, dict]] = []
    for snap in snapshots:
        if not isinstance(snap, dict):
            continue
        try:
            dt = _timestamp(snap["timestamp"])
        except (KeyError, TypeError, ValueError):
            continue
        parsed.append((dt, dt.timestamp(), snap))

    if not parsed:
        return "INSUFFICIENT_DATA", {"error_payload": {"status": "INSUFFICIENT_DATA", **_safety_flags()}}

    parsed.sort(key=lambda item: item[1])
    latest_dt, latest_epoch, latest_snap = parsed[-1]

    evaluation_dt = _timestamp(as_of) if as_of is not None else (
        datetime.now(timezone.utc) if enforce_freshness else latest_dt
    )
    evaluation_epoch = evaluation_dt.timestamp()

    if enforce_freshness:
        age = evaluation_epoch - latest_epoch
        if age < -1.0 or age > max_current_age_seconds:
            return "STALE_CURRENT_OBSERVATION", {
                "error_payload": {
                    "status": "STALE_CURRENT_OBSERVATION",
                    "latest_timestamp": latest_snap.get("timestamp"),
                    "data_age_seconds": round(age, 6),
                    **_safety_flags(),
                }
            }

    requested_expiry = expiry.strip() if isinstance(expiry, str) and expiry.strip() else None
    unique_expiries: set[str] = set()
    if requested_expiry is None and scan_expiries:
        for _, _, snap in parsed:
            for c in snap.get("contracts") or []:
                if not isinstance(c, dict):
                    continue
                exp = c.get("expiry")
                if isinstance(exp, str) and exp.strip():
                    unique_expiries.add(exp.strip())
        if len(unique_expiries) > 1:
            return "AMBIGUOUS_EXPIRY", {
                "error_payload": {
                    "status": "AMBIGUOUS_EXPIRY",
                    "expiries_found": sorted(unique_expiries),
                    "latest_timestamp": latest_snap.get("timestamp"),
                    **_safety_flags(),
                }
            }
        selected_expiry = next(iter(unique_expiries)) if unique_expiries else None
    else:
        selected_expiry = requested_expiry

    return "OK", {
        "parsed": parsed,
        "latest_timestamp": latest_snap.get("timestamp"),
        "latest_epoch": latest_epoch,
        "evaluation_epoch": evaluation_epoch,
        "selected_expiry": selected_expiry,
        "filter_expiry": requested_expiry,
    }


def _update_series_stats(stats: dict[str, Any], value: float) -> None:
    if stats["observations"] == 0:
        stats["open"] = value
        stats["high"] = value
        stats["low"] = value
        stats["close"] = value
        stats["observations"] = 1
        stats["distinct_changes"] = 0
        return

    if value != stats["close"]:
        stats["distinct_changes"] += 1
    if value > stats["high"]:
        stats["high"] = value
    if value < stats["low"]:
        stats["low"] = value
    stats["close"] = value
    stats["observations"] += 1


def _finalize_series(
    stats: dict[str, Any],
    prev_close: float | None,
    is_contiguous: bool,
) -> dict[str, Any]:
    if stats["observations"] == 0:
        return {
            "open": None,
            "high": None,
            "low": None,
            "close": None,
            "change": None,
            "change_pct": None,
            "range": None,
            "prev_close_change": None,
            "prev_close_change_pct": None,
            "observations": 0,
            "distinct_changes": 0,
        }

    open_val = stats["open"]
    high_val = stats["high"]
    low_val = stats["low"]
    close_val = stats["close"]
    change = close_val - open_val
    prev_change = (close_val - prev_close) if (is_contiguous and prev_close is not None) else None

    return {
        "open": round(open_val, 6),
        "high": round(high_val, 6),
        "low": round(low_val, 6),
        "close": round(close_val, 6),
        "change": round(change, 6),
        "change_pct": _pct_change(close_val, open_val),
        "range": round(high_val - low_val, 6),
        "prev_close_change": _round_or_none(prev_change),
        "prev_close_change_pct": _pct_change(close_val, prev_close) if is_contiguous else None,
        "observations": stats["observations"],
        "distinct_changes": stats["distinct_changes"],
    }


def _aggregate_parsed_window(
    prepared: dict[str, Any],
    window_minutes: int,
) -> dict[str, Any]:
    window_seconds = window_minutes * 60
    parsed = prepared["parsed"]
    evaluation_epoch = prepared["evaluation_epoch"]
    filter_expiry = prepared["filter_expiry"]

    grouped: dict[int, dict[str, Any]] = {}
    ordered_starts: list[int] = []

    for dt, epoch, snap in parsed:
        bucket_start = (int(epoch) // window_seconds) * window_seconds
        bucket = grouped.get(bucket_start)
        if bucket is None:
            bucket = {
                "bucket_start_epoch": bucket_start,
                "bucket_end_epoch": bucket_start + window_seconds,
                "first_timestamp": snap.get("timestamp"),
                "last_timestamp": snap.get("timestamp"),
                "snapshot_count": 0,
                "spot": {"observations": 0},
                "contracts": {},
            }
            grouped[bucket_start] = bucket
            ordered_starts.append(bucket_start)

        bucket["last_timestamp"] = snap.get("timestamp")
        bucket["snapshot_count"] += 1

        spot_val = _number(snap.get("spot"))
        if spot_val is not None:
            _update_series_stats(bucket["spot"], spot_val)

        for c in snap.get("contracts") or []:
            if not isinstance(c, dict):
                continue
            if filter_expiry is not None:
                c_exp = c.get("expiry")
                if not isinstance(c_exp, str) or c_exp.strip() != filter_expiry:
                    continue

            strike = _number(c.get("strike"))
            opt_type = str(c.get("option_type") or "").strip().upper()
            ltp = _number(c.get("ltp"))
            if strike is None or opt_type not in ("CE", "PE") or ltp is None:
                continue

            key = f"{strike}_{opt_type}"
            c_stats = bucket["contracts"].get(key)
            if c_stats is None:
                c_stats = {
                    "strike": strike,
                    "option_type": opt_type,
                    "observations": 0,
                }
                bucket["contracts"][key] = c_stats
            _update_series_stats(c_stats, ltp)

    buckets: list[dict[str, Any]] = []
    gaps_detected = 0
    prev_bucket_start: int | None = None
    prev_finalized: dict[str, Any] | None = None

    for idx, start_epoch in enumerate(ordered_starts):
        raw_b = grouped[start_epoch]
        end_epoch = raw_b["bucket_end_epoch"]

        if prev_bucket_start is None:
            is_contiguous = False
        else:
            slot_diff = (start_epoch - prev_bucket_start) // window_seconds
            if slot_diff == 1:
                is_contiguous = True
            else:
                is_contiguous = False
                if slot_diff > 1:
                    gaps_detected += slot_diff - 1

        is_complete = (idx < len(ordered_starts) - 1) or (evaluation_epoch >= end_epoch)

        prev_spot_close = (
            prev_finalized["spot"]["close"]
            if (is_contiguous and prev_finalized is not None)
            else None
        )
        spot_summary = _finalize_series(raw_b["spot"], prev_spot_close, is_contiguous)

        prev_contracts = (
            prev_finalized["contracts"]
            if (is_contiguous and prev_finalized is not None)
            else {}
        )
        contracts_summary: dict[str, Any] = {}
        for key, c_stats in raw_b["contracts"].items():
            prev_c_close = prev_contracts.get(key, {}).get("close")
            series = _finalize_series(c_stats, prev_c_close, is_contiguous)
            contracts_summary[key] = {
                "strike": c_stats["strike"],
                "option_type": c_stats["option_type"],
                **series,
            }

        finalized = {
            "window_minutes": window_minutes,
            "bucket_start": datetime.fromtimestamp(start_epoch, tz=timezone.utc).isoformat(),
            "bucket_end": datetime.fromtimestamp(end_epoch, tz=timezone.utc).isoformat(),
            "first_timestamp": raw_b["first_timestamp"],
            "last_timestamp": raw_b["last_timestamp"],
            "snapshot_count": raw_b["snapshot_count"],
            "is_complete": is_complete,
            "is_contiguous_with_prev": is_contiguous,
            "spot": spot_summary,
            "contracts": contracts_summary,
        }
        buckets.append(finalized)
        prev_bucket_start = start_epoch
        prev_finalized = finalized

    completed = [b for b in buckets if b["is_complete"]]
    latest_completed = completed[-1] if completed else None
    previous_completed = (
        completed[-2]
        if len(completed) >= 2 and latest_completed is not None and latest_completed["is_contiguous_with_prev"]
        else None
    )

    return {
        "window_minutes": window_minutes,
        "window_label": f"{window_minutes}m",
        "bucket_count": len(buckets),
        "completed_bucket_count": len(completed),
        "gaps_detected": gaps_detected,
        "current_bucket": buckets[-1] if buckets else None,
        "latest_completed_bucket": latest_completed,
        "previous_completed_bucket": previous_completed,
        "buckets": buckets,
    }


def aggregate_window(
    snapshots: list[dict],
    *,
    window_minutes: int = 1,
    expiry: str | None = None,
    max_current_age_seconds: float = 5.0,
    as_of: datetime | None = None,
    enforce_freshness: bool = True,
) -> dict[str, Any]:
    """Aggregate chronological Spot and option LTP observations into one timeframe."""
    valid_minutes = _validate_window_minutes(window_minutes)
    status, ctx = _prepare_snapshots(
        snapshots,
        expiry=expiry,
        max_current_age_seconds=max_current_age_seconds,
        as_of=as_of,
        enforce_freshness=enforce_freshness,
    )
    if status != "OK":
        return {
            **ctx["error_payload"],
            "window_minutes": valid_minutes,
            "window_label": f"{valid_minutes}m",
            "buckets": [],
        }

    window_data = _aggregate_parsed_window(ctx, valid_minutes)
    return {
        "status": "OK",
        "selected_expiry": ctx["selected_expiry"],
        "latest_timestamp": ctx["latest_timestamp"],
        "snapshots_used": len(ctx["parsed"]),
        **_safety_flags(),
        **window_data,
    }


def _merge_series_stats(dst: dict[str, Any], src: dict[str, Any]) -> None:
    """Merge chronological raw OHLC stats with exact distinct_changes preservation."""
    src_obs = src["observations"]
    if src_obs == 0:
        return
    if dst["observations"] == 0:
        dst["open"] = src["open"]
        dst["high"] = src["high"]
        dst["low"] = src["low"]
        dst["close"] = src["close"]
        dst["observations"] = src_obs
        dst["distinct_changes"] = src["distinct_changes"]
        return
    if src["open"] != dst["close"]:
        dst["distinct_changes"] += 1
    dst["distinct_changes"] += src["distinct_changes"]
    if src["high"] > dst["high"]:
        dst["high"] = src["high"]
    if src["low"] < dst["low"]:
        dst["low"] = src["low"]
    dst["close"] = src["close"]
    dst["observations"] += src_obs


def _build_1m_raw_and_expiries(
    prepared: dict[str, Any],
) -> tuple[dict[int, dict[str, Any]], list[int], set[str]]:
    """Build raw 1m buckets and collect unique expiries in a single fast pass."""
    parsed = prepared["parsed"]
    filter_expiry = prepared["filter_expiry"]

    grouped: dict[int, dict[str, Any]] = {}
    ordered_starts: list[int] = []
    unique_expiries: set[str] = set()
    seen_raw_exp: set[Any] = set()
    key_cache: dict[tuple[float, str], str] = {}

    for _, epoch, snap in parsed:
        bucket_start = (int(epoch) // 60) * 60
        bucket = grouped.get(bucket_start)
        ts_val = snap.get("timestamp")
        if bucket is None:
            bucket = {
                "bucket_start_epoch": bucket_start,
                "bucket_end_epoch": bucket_start + 60,
                "first_timestamp": ts_val,
                "last_timestamp": ts_val,
                "snapshot_count": 0,
                "spot": {"observations": 0},
                "contracts": {},
            }
            grouped[bucket_start] = bucket
            ordered_starts.append(bucket_start)

        bucket["last_timestamp"] = ts_val
        bucket["snapshot_count"] += 1

        spot_raw = snap.get("spot")
        t_spot = type(spot_raw)
        if t_spot is float:
            spot_val = spot_raw if isfinite(spot_raw) else None
        elif t_spot is int:
            spot_val = float(spot_raw)
        else:
            spot_val = _number(spot_raw)
        if spot_val is not None:
            _update_series_stats(bucket["spot"], spot_val)

        contracts_map = bucket["contracts"]
        contracts = snap.get("contracts")
        if not contracts:
            continue

        for c in contracts:
            if type(c) is not dict and not isinstance(c, dict):
                continue

            c_exp = c.get("expiry")
            if filter_expiry is None:
                if c_exp is not None and c_exp not in seen_raw_exp:
                    seen_raw_exp.add(c_exp)
                    if isinstance(c_exp, str):
                        exp_clean = c_exp.strip()
                        if exp_clean:
                            unique_expiries.add(exp_clean)
            else:
                if not isinstance(c_exp, str) or c_exp.strip() != filter_expiry:
                    continue

            s_raw = c.get("strike")
            t_s = type(s_raw)
            if t_s is float:
                if not isfinite(s_raw):
                    continue
                strike = s_raw
            elif t_s is int:
                strike = float(s_raw)
            else:
                strike = _number(s_raw)
                if strike is None:
                    continue

            ot_raw = c.get("option_type")
            if ot_raw == "CE" or ot_raw == "PE":
                opt_type = ot_raw
            else:
                opt_type = str(ot_raw or "").strip().upper()
                if opt_type not in ("CE", "PE"):
                    continue

            ltp_raw = c.get("ltp")
            t_l = type(ltp_raw)
            if t_l is float:
                if not isfinite(ltp_raw):
                    continue
                ltp = ltp_raw
            elif t_l is int:
                ltp = float(ltp_raw)
            else:
                ltp = _number(ltp_raw)
                if ltp is None:
                    continue

            pair = (strike, opt_type)
            key = key_cache.get(pair)
            if key is None:
                key = f"{strike}_{opt_type}"
                key_cache[pair] = key

            c_stats = contracts_map.get(key)
            if c_stats is None:
                contracts_map[key] = {
                    "strike": strike,
                    "option_type": opt_type,
                    "open": ltp,
                    "high": ltp,
                    "low": ltp,
                    "close": ltp,
                    "observations": 1,
                    "distinct_changes": 0,
                }
            else:
                if ltp != c_stats["close"]:
                    c_stats["distinct_changes"] += 1
                if ltp > c_stats["high"]:
                    c_stats["high"] = ltp
                if ltp < c_stats["low"]:
                    c_stats["low"] = ltp
                c_stats["close"] = ltp
                c_stats["observations"] += 1

    return grouped, ordered_starts, unique_expiries


def _rollup_1m_buckets(
    raw_1m: dict[int, dict[str, Any]],
    starts_1m: list[int],
    window_minutes: int,
) -> tuple[dict[int, dict[str, Any]], list[int]]:
    """Roll up raw 1m buckets into any integer-minute timeframe with exact parity."""
    if window_minutes == 1:
        return raw_1m, starts_1m

    window_seconds = window_minutes * 60
    grouped: dict[int, dict[str, Any]] = {}
    ordered_starts: list[int] = []

    for m_start in starts_1m:
        src_b = raw_1m[m_start]
        w_start = (m_start // window_seconds) * window_seconds
        dst_b = grouped.get(w_start)
        if dst_b is None:
            dst_b = {
                "bucket_start_epoch": w_start,
                "bucket_end_epoch": w_start + window_seconds,
                "first_timestamp": src_b["first_timestamp"],
                "last_timestamp": src_b["last_timestamp"],
                "snapshot_count": 0,
                "spot": {"observations": 0},
                "contracts": {},
            }
            grouped[w_start] = dst_b
            ordered_starts.append(w_start)

        dst_b["last_timestamp"] = src_b["last_timestamp"]
        dst_b["snapshot_count"] += src_b["snapshot_count"]
        _merge_series_stats(dst_b["spot"], src_b["spot"])

        dst_contracts = dst_b["contracts"]
        for key, c_src in src_b["contracts"].items():
            c_dst = dst_contracts.get(key)
            if c_dst is None:
                dst_contracts[key] = {
                    "strike": c_src["strike"],
                    "option_type": c_src["option_type"],
                    "open": c_src["open"],
                    "high": c_src["high"],
                    "low": c_src["low"],
                    "close": c_src["close"],
                    "observations": c_src["observations"],
                    "distinct_changes": c_src["distinct_changes"],
                }
            else:
                _merge_series_stats(c_dst, c_src)

    return grouped, ordered_starts


def _finalize_raw_buckets(
    grouped: dict[int, dict[str, Any]],
    ordered_starts: list[int],
    window_minutes: int,
    evaluation_epoch: float,
) -> dict[str, Any]:
    window_seconds = window_minutes * 60
    buckets: list[dict[str, Any]] = []
    gaps_detected = 0
    prev_bucket_start: int | None = None
    prev_finalized: dict[str, Any] | None = None

    for idx, start_epoch in enumerate(ordered_starts):
        raw_b = grouped[start_epoch]
        end_epoch = raw_b["bucket_end_epoch"]

        if prev_bucket_start is None:
            is_contiguous = False
        else:
            slot_diff = (start_epoch - prev_bucket_start) // window_seconds
            if slot_diff == 1:
                is_contiguous = True
            else:
                is_contiguous = False
                if slot_diff > 1:
                    gaps_detected += slot_diff - 1

        is_complete = (idx < len(ordered_starts) - 1) or (evaluation_epoch >= end_epoch)

        prev_spot_close = (
            prev_finalized["spot"]["close"]
            if (is_contiguous and prev_finalized is not None)
            else None
        )
        spot_summary = _finalize_series(raw_b["spot"], prev_spot_close, is_contiguous)

        prev_contracts = (
            prev_finalized["contracts"]
            if (is_contiguous and prev_finalized is not None)
            else {}
        )
        contracts_summary: dict[str, Any] = {}
        for key, c_stats in raw_b["contracts"].items():
            prev_c_close = prev_contracts.get(key, {}).get("close")
            series = _finalize_series(c_stats, prev_c_close, is_contiguous)
            contracts_summary[key] = {
                "strike": c_stats["strike"],
                "option_type": c_stats["option_type"],
                **series,
            }

        finalized = {
            "window_minutes": window_minutes,
            "bucket_start": datetime.fromtimestamp(start_epoch, tz=timezone.utc).isoformat(),
            "bucket_end": datetime.fromtimestamp(end_epoch, tz=timezone.utc).isoformat(),
            "first_timestamp": raw_b["first_timestamp"],
            "last_timestamp": raw_b["last_timestamp"],
            "snapshot_count": raw_b["snapshot_count"],
            "is_complete": is_complete,
            "is_contiguous_with_prev": is_contiguous,
            "spot": spot_summary,
            "contracts": contracts_summary,
        }
        buckets.append(finalized)
        prev_bucket_start = start_epoch
        prev_finalized = finalized

    completed = [b for b in buckets if b["is_complete"]]
    latest_completed = completed[-1] if completed else None
    previous_completed = (
        completed[-2]
        if len(completed) >= 2 and latest_completed is not None and latest_completed["is_contiguous_with_prev"]
        else None
    )

    return {
        "window_minutes": window_minutes,
        "window_label": f"{window_minutes}m",
        "bucket_count": len(buckets),
        "completed_bucket_count": len(completed),
        "gaps_detected": gaps_detected,
        "current_bucket": buckets[-1] if buckets else None,
        "latest_completed_bucket": latest_completed,
        "previous_completed_bucket": previous_completed,
        "buckets": buckets,
    }


def aggregate_timeframes(
    snapshots: list[dict],
    *,
    windows_minutes: Iterable[int] = (1, 3, 5),
    expiry: str | None = None,
    max_current_age_seconds: float = 5.0,
    as_of: datetime | None = None,
    enforce_freshness: bool = True,
) -> dict[str, Any]:
    """Aggregate Spot and option LTP across multiple timeframes via single-pass 1m + roll-up."""
    validated = [_validate_window_minutes(w) for w in windows_minutes]
    if not validated:
        raise ValueError("windows_minutes must contain at least one window.")

    status, ctx = _prepare_snapshots(
        snapshots,
        expiry=expiry,
        max_current_age_seconds=max_current_age_seconds,
        as_of=as_of,
        enforce_freshness=enforce_freshness,
        scan_expiries=False,
    )
    if status != "OK":
        return {
            **ctx["error_payload"],
            "timeframes": {},
        }

    raw_1m, starts_1m, unique_expiries = _build_1m_raw_and_expiries(ctx)

    if ctx["filter_expiry"] is None:
        if len(unique_expiries) > 1:
            return {
                "status": "AMBIGUOUS_EXPIRY",
                "expiries_found": sorted(unique_expiries),
                "latest_timestamp": ctx["latest_timestamp"],
                **_safety_flags(),
                "timeframes": {},
            }
        selected_expiry = next(iter(unique_expiries)) if unique_expiries else None
    else:
        selected_expiry = ctx["selected_expiry"]

    eval_epoch = ctx["evaluation_epoch"]
    timeframes = {}
    for minutes in validated:
        w_grouped, w_starts = _rollup_1m_buckets(raw_1m, starts_1m, minutes)
        timeframes[f"{minutes}m"] = _finalize_raw_buckets(w_grouped, w_starts, minutes, eval_epoch)

    return {
        "status": "OK",
        "selected_expiry": selected_expiry,
        "latest_timestamp": ctx["latest_timestamp"],
        "snapshots_used": len(ctx["parsed"]),
        **_safety_flags(),
        "timeframes": timeframes,
    }
