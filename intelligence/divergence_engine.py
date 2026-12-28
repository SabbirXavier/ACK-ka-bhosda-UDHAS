"""Read-only Spot-Premium Divergence engine (Step 8).

Evaluates structural agreement or contradiction between NIFTY Spot movement
and 5-strike CE/PE option premium behaviour from breadth_engine.py.
Provisional OI is excluded and no directional trading signals are emitted.
"""

from __future__ import annotations

from typing import Any

from intelligence.threshold_profiles import get_threshold_profile, get_timeframe_thresholds

ENGINE_VERSION = "0.2.0"
OI_STATUS = "PROVISIONAL"
THRESHOLDS_STATUS = "PROVISIONAL_HYPOTHESIS"

DEFAULT_SPOT_MOVE_THRESHOLD_PTS = 5.0
DEFAULT_BASIS_LAG_THRESHOLD_PTS = 4.0
DEFAULT_STRONG_BASIS_GAP_PTS = 8.0
DEFAULT_MIN_CONFIRMING_BREADTH = 0.60
DEFAULT_MIN_FAVORED_LEG_UP_STRIKES = 4


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if result == result and abs(result) != float("inf") else None


def _safety_flags() -> dict[str, Any]:
    return {
        "engine_version": ENGINE_VERSION,
        "thresholds_status": THRESHOLDS_STATUS,
        "oi_status": OI_STATUS,
        "oi_analytics_enabled": False,
        "directional_verdict_enabled": False,
        "execution_enabled": False,
    }


def _validate_config(
    spot_move_threshold_pts: float,
    basis_lag_threshold_pts: float,
    strong_basis_gap_pts: float,
    min_confirming_breadth: float,
    min_favored_leg_up_strikes: int,
) -> None:
    if spot_move_threshold_pts <= 0:
        raise ValueError("spot_move_threshold_pts must be positive.")
    if basis_lag_threshold_pts <= 0:
        raise ValueError("basis_lag_threshold_pts must be positive.")
    if strong_basis_gap_pts < basis_lag_threshold_pts:
        raise ValueError("strong_basis_gap_pts must be >= basis_lag_threshold_pts.")
    if not 0.0 < min_confirming_breadth <= 1.0:
        raise ValueError("min_confirming_breadth must be in (0, 1].")
    if (
        isinstance(min_favored_leg_up_strikes, bool)
        or not isinstance(min_favored_leg_up_strikes, int)
        or min_favored_leg_up_strikes < 1
    ):
        raise ValueError("min_favored_leg_up_strikes must be a positive integer.")


def analyze_bucket_divergence(
    breadth_result: dict[str, Any] | None,
    *,
    spot_move_threshold_pts: float = DEFAULT_SPOT_MOVE_THRESHOLD_PTS,
    basis_lag_threshold_pts: float = DEFAULT_BASIS_LAG_THRESHOLD_PTS,
    strong_basis_gap_pts: float = DEFAULT_STRONG_BASIS_GAP_PTS,
    min_confirming_breadth: float = DEFAULT_MIN_CONFIRMING_BREADTH,
    min_favored_leg_up_strikes: int = DEFAULT_MIN_FAVORED_LEG_UP_STRIKES,
) -> dict[str, Any]:
    """Classify Spot-Premium alignment or divergence for one breadth bucket."""
    _validate_config(
        spot_move_threshold_pts,
        basis_lag_threshold_pts,
        strong_basis_gap_pts,
        min_confirming_breadth,
        min_favored_leg_up_strikes,
    )

    config = {
        "spot_move_threshold_pts": spot_move_threshold_pts,
        "basis_lag_threshold_pts": basis_lag_threshold_pts,
        "strong_basis_gap_pts": strong_basis_gap_pts,
        "min_confirming_breadth": min_confirming_breadth,
        "min_favored_leg_up_strikes": min_favored_leg_up_strikes,
    }

    if not isinstance(breadth_result, dict):
        return {
            "status": "INSUFFICIENT_DATA",
            "config": config,
            **_safety_flags(),
        }

    upstream_status = breadth_result.get("status")
    if upstream_status != "OK":
        return {
            "status": upstream_status or "INSUFFICIENT_DATA",
            "bucket_start": breadth_result.get("bucket_start"),
            "bucket_end": breadth_result.get("bucket_end"),
            "window_minutes": breadth_result.get("window_minutes"),
            "is_complete": breadth_result.get("is_complete"),
            "delta_basis": breadth_result.get("delta_basis"),
            "config": config,
            **_safety_flags(),
        }

    spot = breadth_result.get("spot") or {}
    breadth = breadth_result.get("breadth") or {}
    strength = breadth_result.get("strength") or {}
    straddle = breadth_result.get("atm_straddle") or {}

    spot_change = _number(spot.get("change"))
    syn_fwd_change = _number(strength.get("avg_synthetic_forward_change"))
    avg_ce_change = _number(strength.get("avg_ce_change"))
    avg_pe_change = _number(strength.get("avg_pe_change"))
    net_breadth = _number(breadth.get("net_breadth_score"))
    cluster_state = breadth.get("cluster_state")
    ce_up = (breadth.get("ce_counts") or {}).get("up")
    pe_up = (breadth.get("pe_counts") or {}).get("up")
    straddle_change = _number(straddle.get("change"))
    straddle_state = straddle.get("state")

    required_values = (
        spot_change,
        syn_fwd_change,
        avg_ce_change,
        avg_pe_change,
        net_breadth,
        ce_up,
        pe_up,
    )
    if any(v is None for v in required_values):
        return {
            "status": "INCOMPLETE_BREADTH_METRICS",
            "bucket_start": breadth_result.get("bucket_start"),
            "bucket_end": breadth_result.get("bucket_end"),
            "window_minutes": breadth_result.get("window_minutes"),
            "is_complete": breadth_result.get("is_complete"),
            "delta_basis": breadth_result.get("delta_basis"),
            "config": config,
            **_safety_flags(),
        }

    basis_gap = round(syn_fwd_change - spot_change, 6)
    reasons: list[str] = []
    is_divergent = False
    severity = "NONE"

    # Case 1: Meaningful Spot UP move
    if spot_change >= spot_move_threshold_pts:
        if avg_ce_change <= 0:
            reasons.append("CE_AVG_NON_EXPANDING")
        if ce_up < min_favored_leg_up_strikes:
            reasons.append("CE_NARROW_PARTICIPATION")
        if net_breadth < min_confirming_breadth:
            reasons.append("BREADTH_NOT_CONFIRMING_UP")
        if basis_gap <= -basis_lag_threshold_pts:
            reasons.append("SYNTHETIC_LAGGING_SPOT_UP")

        if reasons:
            is_divergent = True
            divergence_type = "SPOT_UP_CE_LAGGING"
            if straddle_state == "CONTRACTING":
                reasons.append("STRADDLE_DECAY_ABSORPTION")
            if (
                avg_ce_change <= 0
                or net_breadth <= 0
                or basis_gap <= -strong_basis_gap_pts
            ):
                severity = "STRONG"
            else:
                severity = "MODERATE"
        else:
            divergence_type = "CONFIRMED_BULLISH_ALIGNMENT"
            reasons.append("SPOT_AND_OPTIONS_ALIGNED_UP")

    # Case 2: Meaningful Spot DOWN move
    elif spot_change <= -spot_move_threshold_pts:
        if avg_pe_change <= 0:
            reasons.append("PE_AVG_NON_EXPANDING")
        if pe_up < min_favored_leg_up_strikes:
            reasons.append("PE_NARROW_PARTICIPATION")
        if net_breadth > -min_confirming_breadth:
            reasons.append("BREADTH_NOT_CONFIRMING_DOWN")
        if basis_gap >= basis_lag_threshold_pts:
            reasons.append("SYNTHETIC_ABSORBING_SPOT_DOWN")

        if reasons:
            is_divergent = True
            divergence_type = "SPOT_DOWN_PE_LAGGING"
            if straddle_state == "CONTRACTING":
                reasons.append("STRADDLE_DECAY_ABSORPTION")
            if (
                avg_pe_change <= 0
                or net_breadth >= 0
                or basis_gap >= strong_basis_gap_pts
            ):
                severity = "STRONG"
            else:
                severity = "MODERATE"
        else:
            divergence_type = "CONFIRMED_BEARISH_ALIGNMENT"
            reasons.append("SPOT_AND_OPTIONS_ALIGNED_DOWN")

    # Case 3: Flat / small Spot move
    else:
        if cluster_state == "BROAD_CE_UP_PE_DOWN" and basis_gap >= basis_lag_threshold_pts:
            is_divergent = True
            divergence_type = "OPTIONS_LEADING_BULLISH"
            reasons.extend(["FLAT_SPOT", "BROAD_BULLISH_OPTIONS_REPRICING", "POSITIVE_BASIS_GAP"])
            severity = "STRONG" if basis_gap >= strong_basis_gap_pts else "MODERATE"
        elif cluster_state == "BROAD_CE_DOWN_PE_UP" and basis_gap <= -basis_lag_threshold_pts:
            is_divergent = True
            divergence_type = "OPTIONS_LEADING_BEARISH"
            reasons.extend(["FLAT_SPOT", "BROAD_BEARISH_OPTIONS_REPRICING", "NEGATIVE_BASIS_GAP"])
            severity = "STRONG" if basis_gap <= -strong_basis_gap_pts else "MODERATE"
        elif cluster_state == "BROAD_BOTH_UP":
            is_divergent = True
            divergence_type = "VOLATILITY_EXPANSION_UNCONFIRMED_BY_SPOT"
            reasons.extend(["FLAT_SPOT", "BROAD_BOTH_UP_PREMIUM_EXPANSION"])
            severity = "MODERATE"
        elif cluster_state == "BROAD_BOTH_DOWN":
            divergence_type = "PREMIUM_DECAY_COMPRESSION"
            reasons.extend(["FLAT_SPOT", "BROAD_BOTH_DOWN_DECAY"])
        else:
            divergence_type = "NEUTRAL_NO_DIVERGENCE"
            reasons.append("NO_MEANINGFUL_SPOT_OR_OPTIONS_DIVERGENCE")

    return {
        "status": "OK",
        "bucket_start": breadth_result.get("bucket_start"),
        "bucket_end": breadth_result.get("bucket_end"),
        "window_minutes": breadth_result.get("window_minutes"),
        "is_complete": breadth_result.get("is_complete"),
        "delta_basis": breadth_result.get("delta_basis"),
        "atm": breadth_result.get("atm"),
        "divergence": {
            "is_divergent": is_divergent,
            "type": divergence_type,
            "severity": severity,
            "reasons": reasons,
        },
        "metrics": {
            "spot_change": spot_change,
            "avg_synthetic_forward_change": syn_fwd_change,
            "basis_gap": basis_gap,
            "avg_ce_change": avg_ce_change,
            "avg_pe_change": avg_pe_change,
            "net_breadth_score": net_breadth,
            "cluster_state": cluster_state,
            "ce_up_strikes": ce_up,
            "pe_up_strikes": pe_up,
            "atm_straddle_change": straddle_change,
            "atm_straddle_state": straddle_state,
        },
        "config": config,
        **_safety_flags(),
    }


def analyze_timeframes_divergence(
    breadth_timeframes: dict[str, Any],
    *,
    spot_move_threshold_pts: float = DEFAULT_SPOT_MOVE_THRESHOLD_PTS,
    basis_lag_threshold_pts: float = DEFAULT_BASIS_LAG_THRESHOLD_PTS,
    strong_basis_gap_pts: float = DEFAULT_STRONG_BASIS_GAP_PTS,
    min_confirming_breadth: float = DEFAULT_MIN_CONFIRMING_BREADTH,
    min_favored_leg_up_strikes: int = DEFAULT_MIN_FAVORED_LEG_UP_STRIKES,
    threshold_profile: str | None = None,
) -> dict[str, Any]:
    """Run Step 8 divergence analysis across all timeframes from analyze_timeframes_breadth."""
    _validate_config(
        spot_move_threshold_pts,
        basis_lag_threshold_pts,
        strong_basis_gap_pts,
        min_confirming_breadth,
        min_favored_leg_up_strikes,
    )

    if not isinstance(breadth_timeframes, dict) or breadth_timeframes.get("status") != "OK":
        return {
            "status": (
                breadth_timeframes.get("status", "INSUFFICIENT_DATA")
                if isinstance(breadth_timeframes, dict)
                else "INSUFFICIENT_DATA"
            ),
            "timeframes": {},
            **_safety_flags(),
        }

    kwargs = {
        "spot_move_threshold_pts": spot_move_threshold_pts,
        "basis_lag_threshold_pts": basis_lag_threshold_pts,
        "strong_basis_gap_pts": strong_basis_gap_pts,
        "min_confirming_breadth": min_confirming_breadth,
        "min_favored_leg_up_strikes": min_favored_leg_up_strikes,
    }

    profile_name = get_threshold_profile(threshold_profile)["name"] if threshold_profile is not None else None
    tf_results: dict[str, Any] = {}
    for label, pair in (breadth_timeframes.get("timeframes") or {}).items():
        tf_kwargs = dict(kwargs)
        if profile_name is not None:
            t = get_timeframe_thresholds(label, profile_name)
            tf_kwargs["spot_move_threshold_pts"] = t["spot_move_threshold_pts"]
            tf_kwargs["basis_lag_threshold_pts"] = t["basis_lag_threshold_pts"]
            tf_kwargs["strong_basis_gap_pts"] = t["strong_basis_gap_pts"]
        tf_results[label] = {
            "latest_completed": analyze_bucket_divergence(pair.get("latest_completed"), **tf_kwargs),
            "current_forming": analyze_bucket_divergence(pair.get("current_forming"), **tf_kwargs),
        }

    return {
        "status": "OK",
        "selected_expiry": breadth_timeframes.get("selected_expiry"),
        "latest_timestamp": breadth_timeframes.get("latest_timestamp"),
        "snapshots_used": breadth_timeframes.get("snapshots_used"),
        "delta_basis": breadth_timeframes.get("delta_basis"),
        "threshold_profile": profile_name,
        "timeframes": tf_results,
        **_safety_flags(),
    }
