"""Read-only CE/PE strength, 5-strike breadth, and ATM straddle engine (Step 7).

Operates strictly on validated Spot and option LTP buckets from
timeframe_aggregator.py. Provisional OI is excluded and no directional
trading signals are emitted.
"""

from __future__ import annotations

from typing import Any

from intelligence.threshold_profiles import get_threshold_profile, get_timeframe_thresholds

ENGINE_VERSION = "0.2.0"
OI_STATUS = "PROVISIONAL"
THRESHOLDS_STATUS = "PROVISIONAL_HYPOTHESIS"

DEFAULT_STRIKE_STEP = 50.0
DEFAULT_STRIKE_RADIUS = 2
DEFAULT_FLAT_THRESHOLD_PTS = 0.05
DEFAULT_BROAD_MIN_STRIKES = 4
DEFAULT_STRADDLE_FLAT_PTS = 0.50

CLASSIFICATION_KEYS = (
    "CE_UP_PE_DOWN",
    "CE_DOWN_PE_UP",
    "BOTH_UP",
    "BOTH_DOWN",
    "MIXED",
    "BOTH_FLAT",
)


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if result == result and abs(result) != float("inf") else None


def _round_or_none(value: float | None, digits: int = 6) -> float | None:
    return round(value, digits) if value is not None else None


def _mean(values: list[float]) -> float | None:
    if not values:
        return None
    return round(sum(values) / len(values), 6)


def _safety_flags() -> dict[str, Any]:
    return {
        "engine_version": ENGINE_VERSION,
        "thresholds_status": THRESHOLDS_STATUS,
        "oi_status": OI_STATUS,
        "oi_analytics_enabled": False,
        "directional_verdict_enabled": False,
        "execution_enabled": False,
    }


def _sign(delta: float, flat_threshold_pts: float) -> int:
    if delta > flat_threshold_pts:
        return 1
    if delta < -flat_threshold_pts:
        return -1
    return 0


def _classify_pair(ce_delta: float, pe_delta: float, flat_threshold_pts: float) -> str:
    ce_dir = _sign(ce_delta, flat_threshold_pts)
    pe_dir = _sign(pe_delta, flat_threshold_pts)

    if ce_dir > 0 and pe_dir < 0:
        return "CE_UP_PE_DOWN"
    if ce_dir < 0 and pe_dir > 0:
        return "CE_DOWN_PE_UP"
    if ce_dir > 0 and pe_dir > 0:
        return "BOTH_UP"
    if ce_dir < 0 and pe_dir < 0:
        return "BOTH_DOWN"
    if ce_dir == 0 and pe_dir == 0:
        return "BOTH_FLAT"
    return "MIXED"


def _extract_delta(series: dict[str, Any], delta_basis: str) -> tuple[float | None, float | None]:
    if delta_basis == "bar":
        return _number(series.get("change")), _number(series.get("change_pct"))
    if delta_basis == "prev_close":
        return _number(series.get("prev_close_change")), _number(series.get("prev_close_change_pct"))
    raise ValueError("delta_basis must be 'bar' or 'prev_close'.")


def analyze_bucket_breadth(
    bucket: dict[str, Any] | None,
    *,
    delta_basis: str = "bar",
    strike_step: float = DEFAULT_STRIKE_STEP,
    strike_radius: int = DEFAULT_STRIKE_RADIUS,
    flat_threshold_pts: float = DEFAULT_FLAT_THRESHOLD_PTS,
    broad_min_strikes: int = DEFAULT_BROAD_MIN_STRIKES,
    straddle_flat_pts: float = DEFAULT_STRADDLE_FLAT_PTS,
) -> dict[str, Any]:
    """Compute 5-strike CE/PE breadth, relative strength, and ATM straddle state."""
    if delta_basis not in ("bar", "prev_close"):
        raise ValueError("delta_basis must be 'bar' or 'prev_close'.")
    if strike_step <= 0:
        raise ValueError("strike_step must be positive.")
    if isinstance(strike_radius, bool) or not isinstance(strike_radius, int) or strike_radius < 0:
        raise ValueError("strike_radius must be a non-negative integer.")

    expected_strikes = (2 * strike_radius) + 1
    base_meta = {
        "delta_basis": delta_basis,
        "expected_strikes": expected_strikes,
        "config": {
            "strike_step": strike_step,
            "strike_radius": strike_radius,
            "flat_threshold_pts": flat_threshold_pts,
            "broad_min_strikes": broad_min_strikes,
            "straddle_flat_pts": straddle_flat_pts,
        },
        **_safety_flags(),
    }

    if not isinstance(bucket, dict):
        return {"status": "INSUFFICIENT_DATA", **base_meta}

    if delta_basis == "prev_close" and not bucket.get("is_contiguous_with_prev", False):
        return {
            "status": "INSUFFICIENT_CONTIGUOUS_HISTORY",
            "bucket_start": bucket.get("bucket_start"),
            "bucket_end": bucket.get("bucket_end"),
            "window_minutes": bucket.get("window_minutes"),
            "is_complete": bucket.get("is_complete"),
            **base_meta,
        }

    spot = bucket.get("spot") or {}
    spot_close = _number(spot.get("close"))
    spot_delta, spot_delta_pct = _extract_delta(spot, delta_basis)

    if spot_close is None or spot_delta is None:
        return {
            "status": "MISSING_SPOT_DATA",
            "bucket_start": bucket.get("bucket_start"),
            "bucket_end": bucket.get("bucket_end"),
            "window_minutes": bucket.get("window_minutes"),
            "is_complete": bucket.get("is_complete"),
            **base_meta,
        }

    atm = float(round(spot_close / strike_step) * strike_step)
    target_strikes = [float(atm + offset * strike_step) for offset in range(-strike_radius, strike_radius + 1)]
    contracts = bucket.get("contracts") or {}

    classification_counts = {k: 0 for k in CLASSIFICATION_KEYS}
    strike_rows: list[dict[str, Any]] = []
    missing_contracts: list[str] = []

    ce_deltas: list[float] = []
    pe_deltas: list[float] = []
    ce_pcts: list[float] = []
    pe_pcts: list[float] = []
    syn_fwd_changes: list[float] = []

    ce_up = ce_down = ce_flat = 0
    pe_up = pe_down = pe_flat = 0
    atm_straddle: dict[str, Any] | None = None

    for strike in target_strikes:
        ce_key = f"{strike}_CE"
        pe_key = f"{strike}_PE"
        ce = contracts.get(ce_key)
        pe = contracts.get(pe_key)

        ce_close = _number(ce.get("close")) if isinstance(ce, dict) else None
        pe_close = _number(pe.get("close")) if isinstance(pe, dict) else None
        ce_d, ce_pct = _extract_delta(ce, delta_basis) if isinstance(ce, dict) else (None, None)
        pe_d, pe_pct = _extract_delta(pe, delta_basis) if isinstance(pe, dict) else (None, None)

        row_missing = []
        if ce_close is None or ce_d is None:
            missing_contracts.append(ce_key)
            row_missing.append(ce_key)
        if pe_close is None or pe_d is None:
            missing_contracts.append(pe_key)
            row_missing.append(pe_key)

        if row_missing:
            strike_rows.append({
                "strike": strike,
                "is_atm": strike == atm,
                "paired": False,
                "missing": row_missing,
                "classification": None,
            })
            continue

        ce_dir = _sign(ce_d, flat_threshold_pts)
        pe_dir = _sign(pe_d, flat_threshold_pts)
        if ce_dir > 0:
            ce_up += 1
        elif ce_dir < 0:
            ce_down += 1
        else:
            ce_flat += 1

        if pe_dir > 0:
            pe_up += 1
        elif pe_dir < 0:
            pe_down += 1
        else:
            pe_flat += 1

        label = _classify_pair(ce_d, pe_d, flat_threshold_pts)
        classification_counts[label] += 1

        syn_delta = round(ce_d - pe_d, 6)
        straddle_close = round(ce_close + pe_close, 6)
        straddle_delta = round(ce_d + pe_d, 6)

        ce_deltas.append(ce_d)
        pe_deltas.append(pe_d)
        if ce_pct is not None:
            ce_pcts.append(ce_pct)
        if pe_pct is not None:
            pe_pcts.append(pe_pct)
        syn_fwd_changes.append(syn_delta)

        strike_rows.append({
            "strike": strike,
            "is_atm": strike == atm,
            "paired": True,
            "ce_close": ce_close,
            "ce_change": ce_d,
            "ce_change_pct": ce_pct,
            "pe_close": pe_close,
            "pe_change": pe_d,
            "pe_change_pct": pe_pct,
            "synthetic_forward_change": syn_delta,
            "straddle_close": straddle_close,
            "straddle_change": straddle_delta,
            "classification": label,
        })

        if strike == atm:
            if delta_basis == "bar":
                ce_ref = _number(ce.get("open"))
                pe_ref = _number(pe.get("open"))
                straddle_ref = (ce_ref + pe_ref) if (ce_ref is not None and pe_ref is not None) else None
            else:
                straddle_ref = (ce_close - ce_d) + (pe_close - pe_d)

            straddle_pct = (
                round((straddle_delta / straddle_ref) * 100.0, 6)
                if (straddle_ref is not None and straddle_ref > 0)
                else None
            )
            if straddle_delta > straddle_flat_pts:
                straddle_state = "EXPANDING"
            elif straddle_delta < -straddle_flat_pts:
                straddle_state = "CONTRACTING"
            else:
                straddle_state = "FLAT"

            atm_straddle = {
                "strike": atm,
                "close": straddle_close,
                "change": straddle_delta,
                "change_pct": straddle_pct,
                "state": straddle_state,
            }

    paired_count = sum(1 for r in strike_rows if r["paired"])
    if paired_count < expected_strikes:
        return {
            "status": "INCOMPLETE_FIVE_STRIKE_CLUSTER",
            "bucket_start": bucket.get("bucket_start"),
            "bucket_end": bucket.get("bucket_end"),
            "window_minutes": bucket.get("window_minutes"),
            "is_complete": bucket.get("is_complete"),
            "atm": atm,
            "paired_strikes_count": paired_count,
            "missing_contracts": missing_contracts,
            "strikes": strike_rows,
            **base_meta,
        }

    bullish_count = classification_counts["CE_UP_PE_DOWN"]
    bearish_count = classification_counts["CE_DOWN_PE_UP"]
    both_down_count = classification_counts["BOTH_DOWN"]
    both_up_count = classification_counts["BOTH_UP"]

    if bullish_count >= broad_min_strikes:
        cluster_state = "BROAD_CE_UP_PE_DOWN"
    elif bearish_count >= broad_min_strikes:
        cluster_state = "BROAD_CE_DOWN_PE_UP"
    elif both_down_count >= broad_min_strikes:
        cluster_state = "BROAD_BOTH_DOWN"
    elif both_up_count >= broad_min_strikes:
        cluster_state = "BROAD_BOTH_UP"
    else:
        cluster_state = "MIXED_BREADTH"

    avg_ce_pct = _mean(ce_pcts)
    avg_pe_pct = _mean(pe_pcts)
    rel_pct_spread = (
        round(avg_ce_pct - avg_pe_pct, 6)
        if (avg_ce_pct is not None and avg_pe_pct is not None)
        else None
    )

    return {
        "status": "OK",
        "bucket_start": bucket.get("bucket_start"),
        "bucket_end": bucket.get("bucket_end"),
        "window_minutes": bucket.get("window_minutes"),
        "is_complete": bucket.get("is_complete"),
        "atm": atm,
        "paired_strikes_count": paired_count,
        "missing_contracts": [],
        "spot": {
            "close": spot_close,
            "change": spot_delta,
            "change_pct": spot_delta_pct,
        },
        "breadth": {
            "cluster_state": cluster_state,
            "bullish_breadth_count": bullish_count,
            "bearish_breadth_count": bearish_count,
            "bullish_breadth_ratio": round(bullish_count / paired_count, 6),
            "bearish_breadth_ratio": round(bearish_count / paired_count, 6),
            "net_breadth_score": round((bullish_count - bearish_count) / paired_count, 6),
            "ce_counts": {"up": ce_up, "down": ce_down, "flat": ce_flat},
            "pe_counts": {"up": pe_up, "down": pe_down, "flat": pe_flat},
            "classification_counts": classification_counts,
        },
        "strength": {
            "avg_ce_change": _mean(ce_deltas),
            "avg_pe_change": _mean(pe_deltas),
            "avg_ce_change_pct": avg_ce_pct,
            "avg_pe_change_pct": avg_pe_pct,
            "relative_strength_pct_spread": rel_pct_spread,
            "avg_synthetic_forward_change": _mean(syn_fwd_changes),
        },
        "atm_straddle": atm_straddle,
        "strikes": strike_rows,
        **base_meta,
    }


def analyze_timeframes_breadth(
    aggregated: dict[str, Any],
    *,
    delta_basis: str = "bar",
    strike_step: float = DEFAULT_STRIKE_STEP,
    strike_radius: int = DEFAULT_STRIKE_RADIUS,
    flat_threshold_pts: float = DEFAULT_FLAT_THRESHOLD_PTS,
    broad_min_strikes: int = DEFAULT_BROAD_MIN_STRIKES,
    straddle_flat_pts: float = DEFAULT_STRADDLE_FLAT_PTS,
    threshold_profile: str | None = None,
) -> dict[str, Any]:
    """Run Step 7 breadth analysis across each timeframe in aggregate_timeframes output."""
    if not isinstance(aggregated, dict) or aggregated.get("status") != "OK":
        return {
            "status": aggregated.get("status", "INSUFFICIENT_DATA") if isinstance(aggregated, dict) else "INSUFFICIENT_DATA",
            "timeframes": {},
            **_safety_flags(),
        }

    kwargs = {
        "delta_basis": delta_basis,
        "strike_step": strike_step,
        "strike_radius": strike_radius,
        "flat_threshold_pts": flat_threshold_pts,
        "broad_min_strikes": broad_min_strikes,
        "straddle_flat_pts": straddle_flat_pts,
    }

    profile_name = get_threshold_profile(threshold_profile)["name"] if threshold_profile is not None else None
    tf_results: dict[str, Any] = {}
    for label, tf_data in (aggregated.get("timeframes") or {}).items():
        tf_kwargs = dict(kwargs)
        if profile_name is not None:
            tf_kwargs["straddle_flat_pts"] = get_timeframe_thresholds(label, profile_name)["straddle_flat_pts"]
        latest_completed = tf_data.get("latest_completed_bucket")
        current_bucket = tf_data.get("current_bucket")
        tf_results[label] = {
            "latest_completed": analyze_bucket_breadth(latest_completed, **tf_kwargs),
            "current_forming": analyze_bucket_breadth(current_bucket, **tf_kwargs),
        }

    return {
        "status": "OK",
        "selected_expiry": aggregated.get("selected_expiry"),
        "latest_timestamp": aggregated.get("latest_timestamp"),
        "snapshots_used": aggregated.get("snapshots_used"),
        "delta_basis": delta_basis,
        "threshold_profile": profile_name,
        "timeframes": tf_results,
        **_safety_flags(),
    }
