"""Read-only Market Regime Classification engine (Step 9).

Combines Step 7 (5-strike breadth & ATM straddle) and Step 8 (Spot-Premium
divergence) through deterministic Gates 1-3 to emit descriptive market regimes.
Provisional OI is never used in classification and no directional trading
signals are emitted.
"""

from __future__ import annotations

from typing import Any

ENGINE_VERSION = "0.2.0"
OI_STATUS = "PROVISIONAL"
THRESHOLDS_STATUS = "PROVISIONAL_HYPOTHESIS"


def _safety_flags() -> dict[str, Any]:
    return {
        "engine_version": ENGINE_VERSION,
        "thresholds_status": THRESHOLDS_STATUS,
        "oi_status": OI_STATUS,
        "oi_analytics_enabled": False,
        "directional_verdict_enabled": False,
        "execution_enabled": False,
    }


def _shadow_oi_block(shadow_oi_context: dict[str, Any] | None) -> dict[str, Any]:
    return {
        "status": OI_STATUS,
        "used_in_classification": False,
        "context": dict(shadow_oi_context) if isinstance(shadow_oi_context, dict) else None,
    }


def _degraded_payload(
    *,
    reason: str,
    breadth_result: dict[str, Any] | None,
    divergence_result: dict[str, Any] | None,
    shadow_oi_context: dict[str, Any] | None,
) -> dict[str, Any]:
    ref = breadth_result if isinstance(breadth_result, dict) else (
        divergence_result if isinstance(divergence_result, dict) else {}
    )
    return {
        "status": "DATA_DEGRADED",
        "bucket_start": ref.get("bucket_start"),
        "bucket_end": ref.get("bucket_end"),
        "window_minutes": ref.get("window_minutes"),
        "is_complete": ref.get("is_complete"),
        "delta_basis": ref.get("delta_basis"),
        "atm": ref.get("atm"),
        "regime": {
            "label": "DATA_DEGRADED",
            "sub_state": reason,
            "directional_bias": "NEUTRAL",
            "structure_quality": "DEGRADED",
            "gate_triggered": "GATE_1_DATA_INTEGRITY",
            "invalidation_conditions": ["RESTORE_FRESH_PAIRED_FIVE_STRIKE_DATA"],
            "reasons": [reason],
        },
        "evidence": None,
        "shadow_oi": _shadow_oi_block(shadow_oi_context),
        **_safety_flags(),
    }


def classify_bucket_regime(
    breadth_result: dict[str, Any] | None,
    divergence_result: dict[str, Any] | None,
    *,
    shadow_oi_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Classify one bucket into a descriptive market regime using Gates 1-3."""
    # Gate 1: Data integrity and alignment between Step 7 and Step 8 inputs
    if not isinstance(breadth_result, dict) or not isinstance(divergence_result, dict):
        return _degraded_payload(
            reason="MISSING_UPSTREAM_INPUT",
            breadth_result=breadth_result,
            divergence_result=divergence_result,
            shadow_oi_context=shadow_oi_context,
        )

    if breadth_result.get("status") != "OK":
        return _degraded_payload(
            reason=f"BREADTH_{breadth_result.get('status', 'ERROR')}",
            breadth_result=breadth_result,
            divergence_result=divergence_result,
            shadow_oi_context=shadow_oi_context,
        )

    if divergence_result.get("status") != "OK":
        return _degraded_payload(
            reason=f"DIVERGENCE_{divergence_result.get('status', 'ERROR')}",
            breadth_result=breadth_result,
            divergence_result=divergence_result,
            shadow_oi_context=shadow_oi_context,
        )

    if (
        breadth_result.get("bucket_start") != divergence_result.get("bucket_start")
        or breadth_result.get("window_minutes") != divergence_result.get("window_minutes")
    ):
        return _degraded_payload(
            reason="MISMATCHED_BUCKET_INPUTS",
            breadth_result=breadth_result,
            divergence_result=divergence_result,
            shadow_oi_context=shadow_oi_context,
        )

    spot = breadth_result.get("spot") or {}
    breadth = breadth_result.get("breadth") or {}
    strength = breadth_result.get("strength") or {}
    straddle = breadth_result.get("atm_straddle") or {}
    div = divergence_result.get("divergence") or {}
    div_metrics = divergence_result.get("metrics") or {}

    cluster_state = breadth.get("cluster_state")
    straddle_state = straddle.get("state")
    div_type = div.get("type")
    is_divergent = bool(div.get("is_divergent"))
    div_severity = div.get("severity")
    div_reasons = list(div.get("reasons") or [])

    # Gate 2: Volatility spike or seller-dominated range compression
    if cluster_state == "BROAD_BOTH_UP" or div_type == "VOLATILITY_EXPANSION_UNCONFIRMED_BY_SPOT":
        label = "VOLATILITY_EXPANSION"
        sub_state = "BROAD_BOTH_UP_PREMIUM_SURGE"
        directional_bias = "NEUTRAL"
        structure_quality = "UNSTABLE"
        gate_triggered = "GATE_2_VOLATILITY_EXTREME"
        invalidation = [
            "ATM_STRADDLE_STOPS_EXPANDING",
            "BREADTH_RESOLVES_TO_CLEAN_DIRECTIONAL_CLUSTER",
        ]
        reasons = ["BROAD_BOTH_UP_DETECTED", *div_reasons]

    elif (
        cluster_state == "BROAD_BOTH_DOWN"
        and div_type == "PREMIUM_DECAY_COMPRESSION"
        and straddle_state == "CONTRACTING"
    ):
        label = "RANGE_COMPRESSION"
        sub_state = "BROAD_BOTH_DOWN_DECAY"
        directional_bias = "NEUTRAL"
        structure_quality = "COMPRESSED"
        gate_triggered = "GATE_2_DECAY_COMPRESSION"
        invalidation = [
            "ATM_STRADDLE_TURNS_EXPANDING",
            "SPOT_BREAKS_THRESHOLD_WITH_BROAD_4_OF_5_BREADTH",
        ]
        reasons = ["FLAT_SPOT_BROAD_DECAY", "ATM_STRADDLE_CONTRACTING", *div_reasons]

    # Gate 3: Divergence vs. confirmed directional expansion
    elif is_divergent and div_type in ("SPOT_UP_CE_LAGGING", "SPOT_DOWN_PE_LAGGING"):
        label = "SPOT_PREMIUM_DIVERGENCE"
        sub_state = f"{div_type}_{div_severity}"
        directional_bias = "NEUTRAL"
        structure_quality = "DIVERGENT"
        gate_triggered = "GATE_3_SPOT_PREMIUM_DIVERGENCE"
        invalidation = [
            "FAVORED_OPTION_LEG_CATCHES_UP_TO_4_OF_5_STRIKES",
            "BASIS_GAP_RETURNS_WITHIN_THRESHOLD",
        ]
        reasons = [div_type, f"SEVERITY_{div_severity}", *div_reasons]

    elif is_divergent and div_type == "OPTIONS_LEADING_BULLISH":
        label = "OPTIONS_LEADING_PRESSURE"
        sub_state = f"OPTIONS_LEADING_BULLISH_{div_severity}"
        directional_bias = "BULLISH"
        structure_quality = "DIVERGENT"
        gate_triggered = "GATE_3_OPTIONS_LEADING"
        invalidation = [
            "OPTIONS_BASIS_GAP_COLLAPSES_WITHOUT_SPOT_FOLLOW_THROUGH",
            "BREADTH_DROPS_BELOW_4_OF_5_CE_UP_PE_DOWN",
        ]
        reasons = [div_type, f"SEVERITY_{div_severity}", *div_reasons]

    elif is_divergent and div_type == "OPTIONS_LEADING_BEARISH":
        label = "OPTIONS_LEADING_PRESSURE"
        sub_state = f"OPTIONS_LEADING_BEARISH_{div_severity}"
        directional_bias = "BEARISH"
        structure_quality = "DIVERGENT"
        gate_triggered = "GATE_3_OPTIONS_LEADING"
        invalidation = [
            "OPTIONS_BASIS_GAP_COLLAPSES_WITHOUT_SPOT_FOLLOW_THROUGH",
            "BREADTH_DROPS_BELOW_4_OF_5_CE_DOWN_PE_UP",
        ]
        reasons = [div_type, f"SEVERITY_{div_severity}", *div_reasons]

    elif div_type == "CONFIRMED_BULLISH_ALIGNMENT" and cluster_state == "BROAD_CE_UP_PE_DOWN":
        directional_bias = "BULLISH"
        gate_triggered = "GATE_3_CONFIRMED_DIRECTIONAL"
        if straddle_state == "CONTRACTING":
            label = "BULLISH_DRIFT_DECAY"
            sub_state = "CONFIRMED_UP_WITH_STRADDLE_DECAY"
            structure_quality = "DECAY_DRAGGED"
            reasons = ["CONFIRMED_BULLISH_ALIGNMENT", "BROAD_CE_UP_PE_DOWN", "STRADDLE_CONTRACTING"]
        else:
            label = "BULLISH_EXPANSION"
            sub_state = f"CONFIRMED_UP_STRADDLE_{straddle_state}"
            structure_quality = "CLEAN"
            reasons = ["CONFIRMED_BULLISH_ALIGNMENT", "BROAD_CE_UP_PE_DOWN", f"STRADDLE_{straddle_state}"]
        invalidation = [
            "BREADTH_DROPS_BELOW_4_OF_5_CE_UP_PE_DOWN",
            "SPOT_UP_CE_LAGGING_DIVERGENCE_APPEARS",
            "SPOT_CHANGE_REVERSES_NEGATIVE",
        ]

    elif div_type == "CONFIRMED_BEARISH_ALIGNMENT" and cluster_state == "BROAD_CE_DOWN_PE_UP":
        directional_bias = "BEARISH"
        gate_triggered = "GATE_3_CONFIRMED_DIRECTIONAL"
        if straddle_state == "CONTRACTING":
            label = "BEARISH_DRIFT_DECAY"
            sub_state = "CONFIRMED_DOWN_WITH_STRADDLE_DECAY"
            structure_quality = "DECAY_DRAGGED"
            reasons = ["CONFIRMED_BEARISH_ALIGNMENT", "BROAD_CE_DOWN_PE_UP", "STRADDLE_CONTRACTING"]
        else:
            label = "BEARISH_EXPANSION"
            sub_state = f"CONFIRMED_DOWN_STRADDLE_{straddle_state}"
            structure_quality = "CLEAN"
            reasons = ["CONFIRMED_BEARISH_ALIGNMENT", "BROAD_CE_DOWN_PE_UP", f"STRADDLE_{straddle_state}"]
        invalidation = [
            "BREADTH_DROPS_BELOW_4_OF_5_CE_DOWN_PE_UP",
            "SPOT_DOWN_PE_LAGGING_DIVERGENCE_APPEARS",
            "SPOT_CHANGE_REVERSES_POSITIVE",
        ]

    else:
        label = "NO_CLEAR_EDGE"
        sub_state = f"{cluster_state}__{div_type}"
        directional_bias = "NEUTRAL"
        structure_quality = "NEUTRAL"
        gate_triggered = "GATE_3_DEFAULT_STAND_ASIDE"
        invalidation = ["CLEAN_RESOLUTION_THROUGH_GATES_2_OR_3"]
        reasons = [str(cluster_state), str(div_type), *div_reasons]

    return {
        "status": "OK",
        "bucket_start": breadth_result.get("bucket_start"),
        "bucket_end": breadth_result.get("bucket_end"),
        "window_minutes": breadth_result.get("window_minutes"),
        "is_complete": breadth_result.get("is_complete"),
        "delta_basis": breadth_result.get("delta_basis"),
        "atm": breadth_result.get("atm"),
        "regime": {
            "label": label,
            "sub_state": sub_state,
            "directional_bias": directional_bias,
            "structure_quality": structure_quality,
            "gate_triggered": gate_triggered,
            "invalidation_conditions": invalidation,
            "reasons": reasons,
        },
        "evidence": {
            "spot_close": spot.get("close"),
            "spot_change": spot.get("change"),
            "avg_synthetic_forward_change": strength.get("avg_synthetic_forward_change"),
            "basis_gap": div_metrics.get("basis_gap"),
            "cluster_state": cluster_state,
            "net_breadth_score": breadth.get("net_breadth_score"),
            "atm_straddle_close": straddle.get("close"),
            "atm_straddle_change": straddle.get("change"),
            "atm_straddle_state": straddle_state,
            "divergence_type": div_type,
            "divergence_severity": div_severity,
        },
        "shadow_oi": _shadow_oi_block(shadow_oi_context),
        **_safety_flags(),
    }


def classify_timeframes_regime(
    breadth_timeframes: dict[str, Any],
    divergence_timeframes: dict[str, Any],
    *,
    shadow_oi_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Classify regimes across all timeframes from Steps 7 and 8 outputs."""
    if (
        not isinstance(breadth_timeframes, dict)
        or not isinstance(divergence_timeframes, dict)
        or breadth_timeframes.get("status") != "OK"
        or divergence_timeframes.get("status") != "OK"
    ):
        upstream_status = (
            breadth_timeframes.get("status")
            if isinstance(breadth_timeframes, dict) and breadth_timeframes.get("status") != "OK"
            else (
                divergence_timeframes.get("status")
                if isinstance(divergence_timeframes, dict)
                else "INSUFFICIENT_DATA"
            )
        )
        return {
            "status": upstream_status or "DATA_DEGRADED",
            "timeframes": {},
            "shadow_oi": _shadow_oi_block(shadow_oi_context),
            **_safety_flags(),
        }

    b_tfs = breadth_timeframes.get("timeframes") or {}
    d_tfs = divergence_timeframes.get("timeframes") or {}

    tf_results: dict[str, Any] = {}
    for label in b_tfs:
        b_pair = b_tfs.get(label) or {}
        d_pair = d_tfs.get(label) or {}
        tf_results[label] = {
            "latest_completed": classify_bucket_regime(
                b_pair.get("latest_completed"),
                d_pair.get("latest_completed"),
                shadow_oi_context=shadow_oi_context,
            ),
            "current_forming": classify_bucket_regime(
                b_pair.get("current_forming"),
                d_pair.get("current_forming"),
                shadow_oi_context=shadow_oi_context,
            ),
        }

    return {
        "status": "OK",
        "selected_expiry": breadth_timeframes.get("selected_expiry"),
        "latest_timestamp": breadth_timeframes.get("latest_timestamp"),
        "snapshots_used": breadth_timeframes.get("snapshots_used"),
        "delta_basis": breadth_timeframes.get("delta_basis"),
        "timeframes": tf_results,
        "shadow_oi": _shadow_oi_block(shadow_oi_context),
        **_safety_flags(),
    }
