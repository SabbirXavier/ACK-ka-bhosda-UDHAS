"""Read-only Step 14 Historical Replay & Threshold Calibration engine.

Replays stored 1-minute Spot and option OHLC candles (e.g., 2026-12-23)
through Steps 7-11 with exact 1m/3m/5m OHLC roll-up, zero look-ahead MTF
evaluation, forward Spot follow-through checks, and empirical threshold
distribution diagnostics. Provisional OI is excluded and execution is locked.
"""

from __future__ import annotations

import json
import math
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from intelligence.breadth_engine import analyze_bucket_breadth
from intelligence.divergence_engine import analyze_bucket_divergence
from intelligence.mtf_alignment import analyze_mtf_alignment
from intelligence.regime_engine import classify_bucket_regime
from intelligence.regime_transition import detect_regime_transitions

ENGINE_VERSION = "0.2.0"
OI_STATUS = "PROVISIONAL"
THRESHOLDS_STATUS = "PROVISIONAL_HYPOTHESIS"

_STRIKE_RE = re.compile(r"(\d+(?:\.\d+)?)(CE|PE)$", re.IGNORECASE)


def _safety_flags() -> dict[str, Any]:
    return {
        "engine_version": ENGINE_VERSION,
        "thresholds_status": THRESHOLDS_STATUS,
        "oi_status": OI_STATUS,
        "oi_analytics_enabled": False,
        "directional_verdict_enabled": False,
        "execution_enabled": False,
    }


def _parse_utc(value: Any) -> datetime:
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str) and value.strip():
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    else:
        raise ValueError("Invalid timestamp.")
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if num == num and abs(num) != float("inf") else None


def extract_strike_from_symbol(symbol: Any) -> float | None:
    """Extract numeric strike from trading_symbol such as NIFTY26DEC23550CE."""
    if not isinstance(symbol, str):
        return None
    m = _STRIKE_RE.search(symbol.strip())
    if not m:
        return None
    return _number(m.group(1))


def _pct_change(current: float | None, reference: float | None) -> float | None:
    if current is None or reference is None or reference == 0:
        return None
    return round(((current - reference) / reference) * 100.0, 6)


def _percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = (len(ordered) - 1) * q
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return round(ordered[lo], 4)
    weight = idx - lo
    return round(ordered[lo] * (1.0 - weight) + ordered[hi] * weight, 4)


def _distribution_summary(values: list[float]) -> dict[str, Any]:
    if not values:
        return {"count": 0, "p50": None, "p75": None, "p90": None, "max": None}
    return {
        "count": len(values),
        "p50": _percentile(values, 0.50),
        "p75": _percentile(values, 0.75),
        "p90": _percentile(values, 0.90),
        "max": round(max(values), 4),
    }


def load_historical_session(
    db_path: str | Path = "market_brain.db",
    *,
    trade_date: str = "2026-12-23",
    interval: str = "1min",
    expiry: str | None = None,
) -> dict[str, Any]:
    """Load 1-minute historical Spot and REGULAR_SESSION option candles read-only."""
    path = Path(db_path).resolve()
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        spot_rows = [
            dict(r)
            for r in conn.execute(
                """
                SELECT candle_timestamp, open, high, low, close
                FROM historical_spot_candles
                WHERE trade_date = ? AND interval = ?
                ORDER BY candle_timestamp ASC
                """,
                (trade_date, interval),
            ).fetchall()
        ]

        if expiry is not None:
            opt_rows = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT trading_symbol, option_type, expiry, candle_timestamp, open, high, low, close
                    FROM historical_option_candles
                    WHERE trade_date = ? AND interval = ? AND session_class = 'REGULAR_SESSION' AND expiry = ?
                    ORDER BY candle_timestamp ASC
                    """,
                    (trade_date, interval, expiry),
                ).fetchall()
            ]
        else:
            opt_rows = [
                dict(r)
                for r in conn.execute(
                    """
                    SELECT trading_symbol, option_type, expiry, candle_timestamp, open, high, low, close
                    FROM historical_option_candles
                    WHERE trade_date = ? AND interval = ? AND session_class = 'REGULAR_SESSION'
                    ORDER BY candle_timestamp ASC
                    """,
                    (trade_date, interval),
                ).fetchall()
            ]
    finally:
        conn.close()

    expiries = sorted({str(r["expiry"]).strip() for r in opt_rows if r.get("expiry")})
    if expiry is None and len(expiries) > 1:
        return {
            "status": "AMBIGUOUS_EXPIRY",
            "trade_date": trade_date,
            "expiries_found": expiries,
            "spot_candles": [],
            "option_candles": [],
            **_safety_flags(),
        }

    selected_expiry = expiry or (expiries[0] if expiries else None)
    return {
        "status": "OK" if spot_rows else "INSUFFICIENT_DATA",
        "trade_date": trade_date,
        "interval": interval,
        "selected_expiry": selected_expiry,
        "spot_candles": spot_rows,
        "option_candles": opt_rows,
        **_safety_flags(),
    }


def _update_ohlc(acc: dict[str, Any], o: float, h: float, l: float, c: float) -> None:
    if acc["observations"] == 0:
        acc["open"] = o
        acc["high"] = h
        acc["low"] = l
        acc["close"] = c
        acc["observations"] = 1
        acc["distinct_changes"] = 1 if c != o else 0
        return
    if c != acc["close"]:
        acc["distinct_changes"] += 1
    if h > acc["high"]:
        acc["high"] = h
    if l < acc["low"]:
        acc["low"] = l
    acc["close"] = c
    acc["observations"] += 1


def _finalize_ohlc(acc: dict[str, Any], prev_close: float | None, is_contiguous: bool) -> dict[str, Any]:
    if acc["observations"] == 0:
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
    o, h, l, c = acc["open"], acc["high"], acc["low"], acc["close"]
    change = c - o
    prev_change = (c - prev_close) if (is_contiguous and prev_close is not None) else None
    return {
        "open": round(o, 6),
        "high": round(h, 6),
        "low": round(l, 6),
        "close": round(c, 6),
        "change": round(change, 6),
        "change_pct": _pct_change(c, o),
        "range": round(h - l, 6),
        "prev_close_change": round(prev_change, 6) if prev_change is not None else None,
        "prev_close_change_pct": _pct_change(c, prev_close) if is_contiguous else None,
        "observations": acc["observations"],
        "distinct_changes": acc["distinct_changes"],
    }


def build_historical_timeframes(
    spot_candles: list[dict[str, Any]],
    option_candles: list[dict[str, Any]],
    *,
    windows_minutes: Iterable[int] = (1, 3, 5),
    selected_expiry: str | None = None,
) -> dict[str, Any]:
    """Roll up 1-minute exchange OHLC candles into exact 1m/3m/5m buckets."""
    if not spot_candles:
        return {"status": "INSUFFICIENT_DATA", "timeframes": {}, **_safety_flags()}

    parsed_spot: dict[int, tuple[str, float, float, float, float]] = {}
    for row in spot_candles:
        o = _number(row.get("open"))
        h = _number(row.get("high"))
        l = _number(row.get("low"))
        c = _number(row.get("close"))
        if None in (o, h, l, c):
            continue
        dt = _parse_utc(row["candle_timestamp"])
        epoch = int(dt.timestamp())
        parsed_spot[epoch] = (dt.isoformat(), o, h, l, c)

    if not parsed_spot:
        return {"status": "INSUFFICIENT_DATA", "timeframes": {}, **_safety_flags()}

    valid_epochs = set(parsed_spot.keys())
    parsed_opts: dict[int, list[tuple[float, str, float, float, float, float]]] = {}
    for row in option_candles:
        dt = _parse_utc(row["candle_timestamp"])
        epoch = int(dt.timestamp())
        if epoch not in valid_epochs:
            continue
        strike = _number(row.get("strike"))
        if strike is None:
            strike = extract_strike_from_symbol(row.get("trading_symbol"))
        opt_type = str(row.get("option_type") or "").strip().upper()
        o = _number(row.get("open"))
        h = _number(row.get("high"))
        l = _number(row.get("low"))
        c = _number(row.get("close"))
        if strike is None or opt_type not in ("CE", "PE") or None in (o, h, l, c):
            continue
        parsed_opts.setdefault(epoch, []).append((strike, opt_type, o, h, l, c))

    sorted_epochs = sorted(parsed_spot.keys())
    timeframes: dict[str, Any] = {}

    for minutes in windows_minutes:
        window_sec = minutes * 60
        grouped: dict[int, dict[str, Any]] = {}
        ordered_starts: list[int] = []

        for epoch in sorted_epochs:
            bucket_start = (epoch // window_sec) * window_sec
            raw = grouped.get(bucket_start)
            if raw is None:
                raw = {
                    "start_epoch": bucket_start,
                    "end_epoch": bucket_start + window_sec,
                    "first_ts": parsed_spot[epoch][0],
                    "last_ts": parsed_spot[epoch][0],
                    "snapshot_count": 0,
                    "spot": {"observations": 0},
                    "contracts": {},
                }
                grouped[bucket_start] = raw
                ordered_starts.append(bucket_start)

            ts_iso, so, sh, sl, sc = parsed_spot[epoch]
            raw["last_ts"] = ts_iso
            raw["snapshot_count"] += 1
            _update_ohlc(raw["spot"], so, sh, sl, sc)

            for strike, opt_type, co, ch, cl, cc in parsed_opts.get(epoch, ()):
                key = f"{strike}_{opt_type}"
                c_acc = raw["contracts"].get(key)
                if c_acc is None:
                    c_acc = {"strike": strike, "option_type": opt_type, "observations": 0}
                    raw["contracts"][key] = c_acc
                _update_ohlc(c_acc, co, ch, cl, cc)

        buckets: list[dict[str, Any]] = []
        gaps_detected = 0
        prev_start: int | None = None
        prev_bucket: dict[str, Any] | None = None

        for start_epoch in ordered_starts:
            raw = grouped[start_epoch]
            if prev_start is None:
                is_contiguous = False
            else:
                slot_diff = (start_epoch - prev_start) // window_sec
                if slot_diff == 1:
                    is_contiguous = True
                else:
                    is_contiguous = False
                    if slot_diff > 1:
                        gaps_detected += slot_diff - 1

            prev_spot_close = (
                prev_bucket["spot"]["close"] if (is_contiguous and prev_bucket is not None) else None
            )
            spot_summary = _finalize_ohlc(raw["spot"], prev_spot_close, is_contiguous)

            prev_contracts = (
                prev_bucket["contracts"] if (is_contiguous and prev_bucket is not None) else {}
            )
            contracts_summary: dict[str, Any] = {}
            for key, c_acc in raw["contracts"].items():
                prev_c_close = prev_contracts.get(key, {}).get("close")
                contracts_summary[key] = {
                    "strike": c_acc["strike"],
                    "option_type": c_acc["option_type"],
                    **_finalize_ohlc(c_acc, prev_c_close, is_contiguous),
                }

            bucket = {
                "window_minutes": minutes,
                "bucket_start": datetime.fromtimestamp(start_epoch, tz=timezone.utc).isoformat(),
                "bucket_end": datetime.fromtimestamp(raw["end_epoch"], tz=timezone.utc).isoformat(),
                "bucket_start_epoch": start_epoch,
                "bucket_end_epoch": raw["end_epoch"],
                "first_timestamp": raw["first_ts"],
                "last_timestamp": raw["last_ts"],
                "snapshot_count": raw["snapshot_count"],
                "is_complete": True,
                "is_contiguous_with_prev": is_contiguous,
                "spot": spot_summary,
                "contracts": contracts_summary,
            }
            buckets.append(bucket)
            prev_start = start_epoch
            prev_bucket = bucket

        timeframes[f"{minutes}m"] = {
            "window_minutes": minutes,
            "window_label": f"{minutes}m",
            "bucket_count": len(buckets),
            "completed_bucket_count": len(buckets),
            "gaps_detected": gaps_detected,
            "current_bucket": buckets[-1] if buckets else None,
            "latest_completed_bucket": buckets[-1] if buckets else None,
            "buckets": buckets,
        }

    return {
        "status": "OK",
        "selected_expiry": selected_expiry,
        "spot_candles_used": len(sorted_epochs),
        "timeframes": timeframes,
        **_safety_flags(),
    }


def _forward_stats(records: list[tuple[str, float | None, float | None]]) -> dict[str, Any]:
    grouped: dict[str, dict[str, Any]] = {}
    for label, fwd5, fwd10 in records:
        g = grouped.setdefault(label, {"count": 0, "fwd5": [], "fwd10": []})
        g["count"] += 1
        if fwd5 is not None:
            g["fwd5"].append(fwd5)
        if fwd10 is not None:
            g["fwd10"].append(fwd10)

    summary: dict[str, Any] = {}
    for label, g in sorted(grouped.items(), key=lambda kv: (-kv[1]["count"], kv[0])):
        f5, f10 = g["fwd5"], g["fwd10"]
        summary[label] = {
            "count": g["count"],
            "fwd_5m_n": len(f5),
            "fwd_5m_mean_pts": round(sum(f5) / len(f5), 3) if f5 else None,
            "fwd_5m_up_pct": round((sum(1 for x in f5 if x > 0) / len(f5)) * 100.0, 1) if f5 else None,
            "fwd_10m_n": len(f10),
            "fwd_10m_mean_pts": round(sum(f10) / len(f10), 3) if f10 else None,
            "fwd_10m_up_pct": round((sum(1 for x in f10 if x > 0) / len(f10)) * 100.0, 1) if f10 else None,
        }
    return summary


def run_historical_replay(
    *,
    db_path: str | Path = "market_brain.db",
    trade_date: str = "2026-12-23",
    delta_basis: str = "bar",
    expiry: str | None = None,
    breadth_kwargs: dict[str, Any] | None = None,
    divergence_kwargs: dict[str, Any] | None = None,
    output_path: str | Path | None = None,
    preloaded_session: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run Steps 4-11 across a historical session with zero-lookahead MTF checks."""
    session = (
        preloaded_session
        if preloaded_session is not None
        else load_historical_session(db_path=db_path, trade_date=trade_date, expiry=expiry)
    )
    if session.get("status") != "OK":
        return {
            "status": session.get("status", "INSUFFICIENT_DATA"),
            "trade_date": trade_date,
            "delta_basis": delta_basis,
            **_safety_flags(),
        }

    built = build_historical_timeframes(
        session["spot_candles"],
        session["option_candles"],
        windows_minutes=(1, 3, 5),
        selected_expiry=session.get("selected_expiry"),
    )
    if built.get("status") != "OK":
        return {
            "status": built.get("status", "INSUFFICIENT_DATA"),
            "trade_date": trade_date,
            "delta_basis": delta_basis,
            **_safety_flags(),
        }

    b_kw = dict(breadth_kwargs or {})
    d_kw = dict(divergence_kwargs or {})

    # Index 1m closes by bucket_end_epoch for exact forward Spot follow-through
    spot_close_by_end: dict[int, float] = {}
    for b1 in built["timeframes"]["1m"]["buckets"]:
        sc = b1["spot"]["close"]
        if sc is not None:
            spot_close_by_end[b1["bucket_end_epoch"]] = sc

    per_tf_reports: dict[str, Any] = {}
    classified_by_tf: dict[str, list[tuple[int, dict[str, Any]]]] = {}

    for tf_label in ("1m", "3m", "5m"):
        tf_data = built["timeframes"][tf_label]
        classifications: list[dict[str, Any]] = []
        classified_with_end: list[tuple[int, dict[str, Any]]] = []

        abs_spot_deltas: list[float] = []
        abs_basis_gaps: list[float] = []
        abs_straddle_deltas: list[float] = []
        div_counts: dict[str, int] = {}
        breadth_counts: dict[str, int] = {}
        regime_fwd_records: list[tuple[str, float | None, float | None]] = []

        for bucket in tf_data["buckets"]:
            breadth = analyze_bucket_breadth(bucket, delta_basis=delta_basis, **b_kw)
            divergence = analyze_bucket_divergence(breadth, **d_kw)
            regime = classify_bucket_regime(breadth, divergence)

            classifications.append(regime)
            end_epoch = bucket["bucket_end_epoch"]
            classified_with_end.append((end_epoch, regime))

            if breadth.get("status") == "OK":
                sc_delta = (breadth.get("spot") or {}).get("change")
                if sc_delta is not None:
                    abs_spot_deltas.append(abs(sc_delta))
                c_state = (breadth.get("breadth") or {}).get("cluster_state")
                if c_state:
                    breadth_counts[c_state] = breadth_counts.get(c_state, 0) + 1
                st_delta = (breadth.get("atm_straddle") or {}).get("change")
                if st_delta is not None:
                    abs_straddle_deltas.append(abs(st_delta))

            if divergence.get("status") == "OK":
                gap = (divergence.get("metrics") or {}).get("basis_gap")
                if gap is not None:
                    abs_basis_gaps.append(abs(gap))
                d_type = (divergence.get("divergence") or {}).get("type")
                if d_type:
                    div_counts[d_type] = div_counts.get(d_type, 0) + 1

            reg_label = (regime.get("regime") or {}).get("label") or "UNKNOWN"
            base_spot = spot_close_by_end.get(end_epoch)
            fwd5 = (
                round(spot_close_by_end[end_epoch + 300] - base_spot, 4)
                if (base_spot is not None and (end_epoch + 300) in spot_close_by_end)
                else None
            )
            fwd10 = (
                round(spot_close_by_end[end_epoch + 600] - base_spot, 4)
                if (base_spot is not None and (end_epoch + 600) in spot_close_by_end)
                else None
            )
            regime_fwd_records.append((reg_label, fwd5, fwd10))

        transitions = detect_regime_transitions(classifications, completed_only=True)
        classified_by_tf[tf_label] = classified_with_end

        per_tf_reports[tf_label] = {
            "buckets": tf_data["bucket_count"],
            "gaps_detected": tf_data["gaps_detected"],
            "transition_count": transitions.get("transition_count", 0),
            "continuity_breaks": transitions.get("continuity_breaks", 0),
            "regime_counts": transitions.get("regime_counts") or {},
            "divergence_counts": div_counts,
            "breadth_cluster_counts": breadth_counts,
            "empirical_distributions": {
                "abs_spot_change_pts": _distribution_summary(abs_spot_deltas),
                "abs_basis_gap_pts": _distribution_summary(abs_basis_gaps),
                "abs_atm_straddle_change_pts": _distribution_summary(abs_straddle_deltas),
            },
            "regime_forward_spot": _forward_stats(regime_fwd_records),
        }

    # Point-in-time zero-lookahead Gate 4 MTF alignment at every 1m bar close
    idx_3m = 0
    idx_5m = 0
    list_3m = classified_by_tf["3m"]
    list_5m = classified_by_tf["5m"]
    latest_3m: dict[str, Any] | None = None
    latest_5m: dict[str, Any] | None = None

    mtf_fwd_records: list[tuple[str, float | None, float | None]] = []
    mtf_evaluated = 0
    mtf_warmup_skipped = 0

    for end_epoch, cls_1m in classified_by_tf["1m"]:
        while idx_3m < len(list_3m) and list_3m[idx_3m][0] <= end_epoch:
            latest_3m = list_3m[idx_3m][1]
            idx_3m += 1
        while idx_5m < len(list_5m) and list_5m[idx_5m][0] <= end_epoch:
            latest_5m = list_5m[idx_5m][1]
            idx_5m += 1

        if latest_3m is None or latest_5m is None:
            mtf_warmup_skipped += 1
            continue

        wrapped = {
            "status": "OK",
            "selected_expiry": built.get("selected_expiry"),
            "latest_timestamp": cls_1m.get("bucket_end"),
            "snapshots_used": built.get("spot_candles_used"),
            "delta_basis": delta_basis,
            "timeframes": {
                "5m": {"latest_completed": latest_5m, "current_forming": latest_5m},
                "3m": {"latest_completed": latest_3m, "current_forming": latest_3m},
                "1m": {"latest_completed": cls_1m, "current_forming": cls_1m},
            },
            "shadow_oi": {"status": OI_STATUS, "used_in_classification": False, "context": None},
        }
        mtf = analyze_mtf_alignment(wrapped, bucket_scope="latest_completed")
        state = (mtf.get("alignment") or {}).get("state") or "UNKNOWN"
        mtf_evaluated += 1

        base_spot = spot_close_by_end.get(end_epoch)
        fwd5 = (
            round(spot_close_by_end[end_epoch + 300] - base_spot, 4)
            if (base_spot is not None and (end_epoch + 300) in spot_close_by_end)
            else None
        )
        fwd10 = (
            round(spot_close_by_end[end_epoch + 600] - base_spot, 4)
            if (base_spot is not None and (end_epoch + 600) in spot_close_by_end)
            else None
        )
        mtf_fwd_records.append((state, fwd5, fwd10))

    report = {
        "status": "OK",
        "trade_date": trade_date,
        "selected_expiry": built.get("selected_expiry"),
        "delta_basis": delta_basis,
        "spot_candles_used": built.get("spot_candles_used"),
        "mtf_evaluated_minutes": mtf_evaluated,
        "mtf_warmup_skipped_minutes": mtf_warmup_skipped,
        "timeframes": per_tf_reports,
        "mtf_alignment_forward_spot": _forward_stats(mtf_fwd_records),
        **_safety_flags(),
    }

    if output_path is not None:
        out = Path(output_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")

    return report
