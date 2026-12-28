"""Read-only Multi-Timeframe Alignment engine (Step 11 — Gate 4).

Synthesizes completed 5m (anchor), 3m (confirmation), and 1m (impulse)
regimes from Steps 4-10 into a single descriptive alignment state.
Provisional OI is never used and no directional trading signals are emitted.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from intelligence.threshold_profiles import DEFAULT_PROFILE_NAME, get_threshold_profile

from intelligence.breadth_engine import analyze_timeframes_breadth
from intelligence.divergence_engine import analyze_timeframes_divergence
from intelligence.regime_engine import classify_timeframes_regime
from intelligence.regime_transition import analyze_timeframes_transitions
from intelligence.timeframe_aggregator import aggregate_timeframes

ENGINE_VERSION = "0.2.0"
OI_STATUS = "PROVISIONAL"
THRESHOLDS_STATUS = "PROVISIONAL_HYPOTHESIS"

REQUIRED_TIMEFRAMES = ("1m", "3m", "5m")
DEFAULT_TF_WEIGHTS = {"5m": 0.50, "3m": 0.30, "1m": 0.20}
BIAS_NUMERIC = {"BULLISH": 1.0, "BEARISH": -1.0, "NEUTRAL": 0.0}


def _safety_flags() -> dict[str, Any]:
    return {
        "engine_version": ENGINE_VERSION,
        "thresholds_status": THRESHOLDS_STATUS,
        "oi_status": OI_STATUS,
        "oi_analytics_enabled": False,
        "directional_verdict_enabled": False,
        "execution_enabled": False,
    }


def _summarize_tf(tf_cls: dict[str, Any] | None) -> dict[str, Any]:
    if not isinstance(tf_cls, dict):
        return {
            "status": "MISSING",
            "bucket_start": None,
            "bucket_end": None,
            "label": "DATA_DEGRADED",
            "sub_state": "MISSING_TIMEFRAME",
            "directional_bias": "NEUTRAL",
            "structure_quality": "DEGRADED",
            "spot_change": None,
            "basis_gap": None,
        }
    reg = tf_cls.get("regime") or {}
    ev = tf_cls.get("evidence") or {}
    return {
        "status": tf_cls.get("status"),
        "bucket_start": tf_cls.get("bucket_start"),
        "bucket_end": tf_cls.get("bucket_end"),
        "label": reg.get("label"),
        "sub_state": reg.get("sub_state"),
        "directional_bias": reg.get("directional_bias"),
        "structure_quality": reg.get("structure_quality"),
        "spot_change": ev.get("spot_change"),
        "basis_gap": ev.get("basis_gap"),
    }


def analyze_mtf_alignment(
    regime_timeframes: dict[str, Any] | None,
    *,
    bucket_scope: str = "latest_completed",
    shadow_oi_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate Gate 4 multi-timeframe alignment across 5m, 3m, and 1m regimes."""
    if bucket_scope not in ("latest_completed", "current_forming"):
        raise ValueError("bucket_scope must be 'latest_completed' or 'current_forming'.")

    shadow_oi = {
        "status": OI_STATUS,
        "used_in_alignment": False,
        "context": (
            dict(shadow_oi_context)
            if isinstance(shadow_oi_context, dict)
            else (
                (regime_timeframes.get("shadow_oi") or {}).get("context")
                if isinstance(regime_timeframes, dict)
                else None
            )
        ),
    }

    if not isinstance(regime_timeframes, dict) or regime_timeframes.get("status") != "OK":
        upstream = (
            regime_timeframes.get("status", "INSUFFICIENT_DATA")
            if isinstance(regime_timeframes, dict)
            else "INSUFFICIENT_DATA"
        )
        return {
            "status": "DATA_DEGRADED",
            "bucket_scope": bucket_scope,
            "alignment": {
                "state": "DEGRADED_TIMEFRAME_DATA",
                "dominant_bias": "NEUTRAL",
                "clarity": "NONE",
                "alignment_score": 0.0,
                "research_posture": "STAND_ASIDE_DATA_DEGRADED",
                "reasons": [f"UPSTREAM_{upstream}"],
                "invalidation_conditions": ["RESTORE_VALID_1M_3M_5M_REGIMES"],
            },
            "per_timeframe": {},
            "shadow_oi": shadow_oi,
            **_safety_flags(),
        }

    tfs = regime_timeframes.get("timeframes") or {}
    selected: dict[str, dict[str, Any] | None] = {
        tf: (tfs.get(tf) or {}).get(bucket_scope) for tf in REQUIRED_TIMEFRAMES
    }
    summaries = {tf: _summarize_tf(selected[tf]) for tf in REQUIRED_TIMEFRAMES}

    degraded_tfs = [
        tf
        for tf in REQUIRED_TIMEFRAMES
        if summaries[tf]["status"] != "OK" or summaries[tf]["label"] == "DATA_DEGRADED"
    ]
    if degraded_tfs:
        return {
            "status": "DATA_DEGRADED",
            "selected_expiry": regime_timeframes.get("selected_expiry"),
            "latest_timestamp": regime_timeframes.get("latest_timestamp"),
            "snapshots_used": regime_timeframes.get("snapshots_used"),
            "delta_basis": regime_timeframes.get("delta_basis"),
            "bucket_scope": bucket_scope,
            "alignment": {
                "state": "DEGRADED_TIMEFRAME_DATA",
                "dominant_bias": "NEUTRAL",
                "clarity": "NONE",
                "alignment_score": 0.0,
                "research_posture": "STAND_ASIDE_DATA_DEGRADED",
                "reasons": [f"DEGRADED_{tf.upper()}" for tf in degraded_tfs],
                "invalidation_conditions": ["RESTORE_ALL_REQUIRED_TIMEFRAMES"],
            },
            "per_timeframe": summaries,
            "shadow_oi": shadow_oi,
            **_safety_flags(),
        }

    s5, s3, s1 = summaries["5m"], summaries["3m"], summaries["1m"]
    b5, b3, b1 = s5["directional_bias"], s3["directional_bias"], s1["directional_bias"]
    l5, l3, l1 = s5["label"], s3["label"], s1["label"]
    q5, q3, q1 = s5["structure_quality"], s3["structure_quality"], s1["structure_quality"]

    alignment_score = round(
        DEFAULT_TF_WEIGHTS["5m"] * BIAS_NUMERIC.get(b5, 0.0)
        + DEFAULT_TF_WEIGHTS["3m"] * BIAS_NUMERIC.get(b3, 0.0)
        + DEFAULT_TF_WEIGHTS["1m"] * BIAS_NUMERIC.get(b1, 0.0),
        6,
    )

    vol_count = sum(1 for lbl in (l5, l3, l1) if lbl == "VOLATILITY_EXPANSION")
    reasons: list[str] = [f"5M_{l5}", f"3M_{l3}", f"1M_{l1}"]

    # 1. Volatility instability override
    if l5 == "VOLATILITY_EXPANSION" or vol_count >= 2:
        state = "VOLATILITY_EXPANSION_UNSTABLE"
        dominant_bias = "NEUTRAL"
        clarity = "NONE"
        posture = "STAND_ASIDE_VOLATILITY_UNSTABLE"
        invalidation = ["VOLATILITY_EXPANSION_SUBSIDES_ON_5M_AND_3M"]

    # 2. Full 3-timeframe directional alignment
    elif b5 in ("BULLISH", "BEARISH") and b3 == b5 and b1 == b5:
        dominant_bias = b5
        qualities = (q5, q3, q1)
        if "DIVERGENT" in qualities:
            state = f"{b5}_PRESSURE_WITH_DIVERGENCE"
            clarity = "MODERATE"
            posture = "OBSERVE_WITH_CAUTION_DIVERGENT_LEG"
        elif "DECAY_DRAGGED" in qualities:
            state = f"FULL_{b5}_ALIGNMENT_DECAY_DRAGGED"
            clarity = "MODERATE"
            posture = "OBSERVE_ALIGNED_WITH_DECAY_DRAG"
        else:
            state = f"FULL_{b5}_ALIGNMENT"
            clarity = "HIGH"
            posture = "OBSERVE_ALIGNED_STRUCTURE"
        invalidation = [
            f"1M_OR_3M_FLIPS_AWAY_FROM_{b5}",
            "SPOT_PREMIUM_DIVERGENCE_APPEARS_ON_3M_OR_5M",
        ]

    # 3. 5m + 3m aligned, 1m differs (pause vs pullback)
    elif b5 in ("BULLISH", "BEARISH") and b3 == b5 and b1 != b5:
        dominant_bias = b5
        if b1 == "NEUTRAL":
            state = f"HIGHER_TF_{b5}_1M_PAUSE"
            clarity = "MODERATE"
            posture = "OBSERVE_HIGHER_TF_ANCHOR_1M_PAUSING"
            invalidation = [f"3M_LOSES_{b5}_CONFIRMATION", f"1M_REVERSES_AGAINST_{b5}"]
        else:
            state = f"HIGHER_TF_{b5}_1M_PULLBACK"
            clarity = "LOW"
            posture = "OBSERVE_PULLBACK_WAIT_FOR_1M_RESOLUTION"
            invalidation = [f"3M_FOLLOWS_1M_AGAINST_{b5}", f"1M_REJOINS_{b5}"]

    # 4. Anchor is directional, 3m flags Spot-Premium Divergence friction
    elif b5 in ("BULLISH", "BEARISH") and l3 == "SPOT_PREMIUM_DIVERGENCE":
        dominant_bias = b5
        state = "ANCHOR_WITH_3M_DIVERGENCE_FRICTION"
        clarity = "LOW"
        posture = "OBSERVE_WITH_CAUTION_3M_DIVERGENCE"
        invalidation = ["3M_DIVERGENCE_RESOLVES_INTO_CONFIRMED_REGIME"]

    # 5. Anchor itself is Spot-Premium Divergence
    elif l5 == "SPOT_PREMIUM_DIVERGENCE":
        dominant_bias = "NEUTRAL"
        state = "HIGHER_TF_DIVERGENCE_CAUTION"
        clarity = "LOW"
        posture = "STAND_ASIDE_5M_DIVERGENCE"
        invalidation = ["5M_DIVERGENCE_RESOLVES_WITH_BROAD_BREADTH"]

    # 6. 5m and 3m directly oppose each other
    elif b5 in ("BULLISH", "BEARISH") and b3 in ("BULLISH", "BEARISH") and b3 != b5:
        dominant_bias = "NEUTRAL"
        state = "CONFLICTING_HIGHER_TIMEFRAMES"
        clarity = "NONE"
        posture = "STAND_ASIDE_HIGHER_TF_CONFLICT"
        invalidation = ["5M_AND_3M_RECONVERGE_ON_SAME_BIAS"]

    # 7. 5m directional, 3m neutral, 1m agrees with 5m
    elif b5 in ("BULLISH", "BEARISH") and b3 == "NEUTRAL" and b1 == b5:
        dominant_bias = b5
        state = f"PARTIAL_{b5}_ALIGNMENT"
        clarity = "MODERATE"
        posture = "OBSERVE_WAIT_FOR_3M_CONFIRMATION"
        invalidation = [f"1M_LOSES_{b5}_ALIGNMENT", f"5M_LOSES_{b5}_ANCHOR"]

    # 8. 5m compressed, lower timeframes neutral/compressed
    elif l5 == "RANGE_COMPRESSION" and b3 == "NEUTRAL" and b1 == "NEUTRAL":
        dominant_bias = "NEUTRAL"
        state = "MULTI_TF_RANGE_COMPRESSION"
        clarity = "MODERATE"
        posture = "STAND_ASIDE_DECAY_COMPRESSION"
        invalidation = ["ATM_STRADDLE_EXPANDS_WITH_3M_AND_1M_BREAKOUT"]

    # 9. 5m neutral, but 3m and 1m both push the same direction
    elif b5 == "NEUTRAL" and b3 in ("BULLISH", "BEARISH") and b1 == b3:
        dominant_bias = b3
        state = f"EARLY_{b3}_IMPULSE_UNCONFIRMED_5M"
        clarity = "LOW"
        posture = "OBSERVE_EARLY_IMPULSE_AWAIT_5M"
        invalidation = [f"3M_OR_1M_STALLS_BEFORE_5M_CONFIRMS_{b3}"]

    # 10. Default safe stand-aside state
    else:
        dominant_bias = "NEUTRAL"
        state = "CHOPPY_NO_CLEAR_ALIGNMENT"
        clarity = "NONE"
        posture = "STAND_ASIDE_NO_CLEAR_EDGE"
        invalidation = ["CLEAN_ALIGNMENT_FORMS_ACROSS_5M_3M_1M"]

    return {
        "status": "OK",
        "selected_expiry": regime_timeframes.get("selected_expiry"),
        "latest_timestamp": regime_timeframes.get("latest_timestamp"),
        "snapshots_used": regime_timeframes.get("snapshots_used"),
        "delta_basis": regime_timeframes.get("delta_basis"),
        "bucket_scope": bucket_scope,
        "alignment": {
            "state": state,
            "dominant_bias": dominant_bias,
            "clarity": clarity,
            "alignment_score": alignment_score,
            "research_posture": posture,
            "reasons": reasons,
            "invalidation_conditions": invalidation,
        },
        "per_timeframe": summaries,
        "shadow_oi": shadow_oi,
        **_safety_flags(),
    }


def run_sprint2_intelligence_pipeline(
    snapshots: list[dict[str, Any]],
    *,
    delta_basis: str = "bar",
    expiry: str | None = None,
    max_current_age_seconds: float = 5.0,
    as_of: datetime | None = None,
    enforce_freshness: bool = True,
    shadow_oi_context: dict[str, Any] | None = None,
    threshold_profile: str = DEFAULT_PROFILE_NAME,
) -> dict[str, Any]:
    """Run Steps 4-11 end-to-end (1m/3m/5m aggregation -> breadth -> divergence -> regime -> transitions -> MTF)."""
    profile = get_threshold_profile(threshold_profile)
    profile_name = profile["name"]
    profile_meta = {
        "name": profile_name,
        "status": profile["status"],
        "hinglish_tag": profile["hinglish_tag"],
    }
    aggregated = aggregate_timeframes(
        snapshots,
        windows_minutes=(1, 3, 5),
        expiry=expiry,
        max_current_age_seconds=max_current_age_seconds,
        as_of=as_of,
        enforce_freshness=enforce_freshness,
    )
    if aggregated.get("status") != "OK":
        return {
            "status": aggregated.get("status", "INSUFFICIENT_DATA"),
            "aggregated": aggregated,
            "breadth": None,
            "divergence": None,
            "regime": None,
            "transitions": None,
            "mtf_alignment": analyze_mtf_alignment(None, shadow_oi_context=shadow_oi_context),
            **_safety_flags(),
        }

    breadth = analyze_timeframes_breadth(
        aggregated, delta_basis=delta_basis, threshold_profile=profile_name
    )
    divergence = analyze_timeframes_divergence(breadth, threshold_profile=profile_name)
    regime = classify_timeframes_regime(breadth, divergence, shadow_oi_context=shadow_oi_context)
    transitions = analyze_timeframes_transitions(
        aggregated, delta_basis=delta_basis, threshold_profile=profile_name
    )
    mtf = analyze_mtf_alignment(regime, bucket_scope="latest_completed", shadow_oi_context=shadow_oi_context)

    return {
        "status": "OK",
        "selected_expiry": aggregated.get("selected_expiry"),
        "latest_timestamp": aggregated.get("latest_timestamp"),
        "snapshots_used": aggregated.get("snapshots_used"),
        "delta_basis": delta_basis,
        "threshold_profile": profile_meta,
        "aggregated": aggregated,
        "breadth": breadth,
        "divergence": divergence,
        "regime": regime,
        "transitions": transitions,
        "mtf_alignment": mtf,
        **_safety_flags(),
    }
