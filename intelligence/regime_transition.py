"""Read-only Regime Transition Detection and immutable event builder (Step 10).

Evaluates completed buckets chronologically through Steps 7-9 to detect
regime transitions, track regime persistence, handle data gaps explicitly,
and emit immutable, replayable research events for Sprint 3.
Provisional OI is never used and no directional trading signals are emitted.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from intelligence.threshold_profiles import get_threshold_profile, get_timeframe_thresholds

from intelligence.breadth_engine import analyze_bucket_breadth
from intelligence.divergence_engine import analyze_bucket_divergence
from intelligence.regime_engine import classify_bucket_regime

ENGINE_VERSION = "0.2.0"
OI_STATUS = "PROVISIONAL"
THRESHOLDS_STATUS = "PROVISIONAL_HYPOTHESIS"

DIRECTIONAL_REGIMES = {
    "BULLISH_EXPANSION",
    "BULLISH_DRIFT_DECAY",
    "BEARISH_EXPANSION",
    "BEARISH_DRIFT_DECAY",
}


def _safety_flags() -> dict[str, Any]:
    return {
        "engine_version": ENGINE_VERSION,
        "thresholds_status": THRESHOLDS_STATUS,
        "oi_status": OI_STATUS,
        "oi_analytics_enabled": False,
        "directional_verdict_enabled": False,
        "execution_enabled": False,
    }


def _classify_transition_type(
    from_label: str,
    to_label: str,
    from_bias: str,
    to_bias: str,
) -> str:
    if to_label == "DATA_DEGRADED":
        return "DATA_DEGRADATION"
    if from_label == "DATA_DEGRADED":
        return "DATA_RECOVERY"
    if (
        from_bias in ("BULLISH", "BEARISH")
        and to_bias in ("BULLISH", "BEARISH")
        and from_bias != to_bias
    ):
        return "DIRECTIONAL_REVERSAL"
    if from_label == "RANGE_COMPRESSION" and to_label in DIRECTIONAL_REGIMES:
        return "COMPRESSION_BREAKOUT"
    if to_label == "SPOT_PREMIUM_DIVERGENCE":
        return "DIVERGENCE_ONSET"
    if from_label == "SPOT_PREMIUM_DIVERGENCE":
        return "DIVERGENCE_RESOLUTION"
    if from_label == "NO_CLEAR_EDGE" and to_label in DIRECTIONAL_REGIMES:
        return "DIRECTIONAL_EMERGENCE"
    if from_label in DIRECTIONAL_REGIMES and to_label == "NO_CLEAR_EDGE":
        return "TREND_EXHAUSTION_TO_NEUTRAL"
    return "REGIME_SHIFT"


def _is_contiguous(prev_cls: dict[str, Any], curr_cls: dict[str, Any]) -> bool:
    prev_end = prev_cls.get("bucket_end")
    curr_start = curr_cls.get("bucket_start")
    if prev_end and curr_start:
        return prev_end == curr_start
    return False


def _build_transition_event(
    *,
    prev_cls: dict[str, Any],
    curr_cls: dict[str, Any],
    previous_persistence_buckets: int,
    is_contiguous_transition: bool,
) -> dict[str, Any]:
    prev_reg = prev_cls.get("regime") or {}
    curr_reg = curr_cls.get("regime") or {}

    from_label = str(prev_reg.get("label") or "UNKNOWN")
    to_label = str(curr_reg.get("label") or "UNKNOWN")
    from_bias = str(prev_reg.get("directional_bias") or "NEUTRAL")
    to_bias = str(curr_reg.get("directional_bias") or "NEUTRAL")
    window_minutes = curr_cls.get("window_minutes")
    window_label = f"{window_minutes}m" if window_minutes is not None else "unknown"
    bucket_start = curr_cls.get("bucket_start")

    transition_type = _classify_transition_type(
        from_label, to_label, from_bias, to_bias
    )

    return {
        "event_id": f"{window_label}|{bucket_start}|{from_label}->{to_label}",
        "window_minutes": window_minutes,
        "window_label": window_label,
        "timestamp": bucket_start,
        "bucket_start": bucket_start,
        "bucket_end": curr_cls.get("bucket_end"),
        "previous_bucket_start": prev_cls.get("bucket_start"),
        "delta_basis": curr_cls.get("delta_basis"),
        "from_regime": from_label,
        "to_regime": to_label,
        "from_sub_state": prev_reg.get("sub_state"),
        "to_sub_state": curr_reg.get("sub_state"),
        "from_bias": from_bias,
        "to_bias": to_bias,
        "from_quality": prev_reg.get("structure_quality"),
        "to_quality": curr_reg.get("structure_quality"),
        "transition_type": transition_type,
        "previous_persistence_buckets": previous_persistence_buckets,
        "is_contiguous_transition": is_contiguous_transition,
        "atm": curr_cls.get("atm"),
        "evidence": curr_cls.get("evidence"),
        "invalidation_conditions": list(curr_reg.get("invalidation_conditions") or []),
        "reasons": list(curr_reg.get("reasons") or []),
        "shadow_oi": curr_cls.get("shadow_oi")
        or {"status": OI_STATUS, "used_in_classification": False, "context": None},
        **_safety_flags(),
    }


def detect_regime_transitions(
    classifications: list[dict[str, Any]],
    *,
    completed_only: bool = True,
) -> dict[str, Any]:
    """Detect regime transitions and persistence across chronological classifications."""
    if not isinstance(classifications, list) or not classifications:
        return {
            "status": "INSUFFICIENT_DATA",
            "evaluated_buckets": 0,
            "continuity_breaks": 0,
            "transition_count": 0,
            "initial_regime": None,
            "current_regime": None,
            "current_persistence_buckets": 0,
            "latest_transition": None,
            "regime_counts": {},
            "transitions": [],
            "timeline": [],
            **_safety_flags(),
        }

    filtered = [
        c
        for c in classifications
        if isinstance(c, dict)
        and isinstance(c.get("regime"), dict)
        and (not completed_only or c.get("is_complete") is True)
    ]

    if not filtered:
        return {
            "status": "INSUFFICIENT_COMPLETED_BUCKETS",
            "evaluated_buckets": 0,
            "continuity_breaks": 0,
            "transition_count": 0,
            "initial_regime": None,
            "current_regime": None,
            "current_persistence_buckets": 0,
            "latest_transition": None,
            "regime_counts": {},
            "transitions": [],
            "timeline": [],
            **_safety_flags(),
        }

    filtered.sort(key=lambda item: str(item.get("bucket_start") or ""))

    transitions: list[dict[str, Any]] = []
    timeline: list[dict[str, Any]] = []
    regime_counts: dict[str, int] = {}
    continuity_breaks = 0

    prev_cls: dict[str, Any] | None = None
    persistence = 0

    for curr_cls in filtered:
        curr_reg = curr_cls["regime"]
        curr_label = str(curr_reg.get("label") or "UNKNOWN")
        regime_counts[curr_label] = regime_counts.get(curr_label, 0) + 1

        if prev_cls is None:
            persistence = 1
            contiguous = False
        else:
            prev_label = str((prev_cls.get("regime") or {}).get("label") or "UNKNOWN")
            contiguous = _is_contiguous(prev_cls, curr_cls)
            if not contiguous:
                continuity_breaks += 1

            if curr_label != prev_label:
                transitions.append(
                    _build_transition_event(
                        prev_cls=prev_cls,
                        curr_cls=curr_cls,
                        previous_persistence_buckets=persistence,
                        is_contiguous_transition=contiguous,
                    )
                )
                persistence = 1
            else:
                persistence = (persistence + 1) if contiguous else 1

        timeline.append(
            {
                "bucket_start": curr_cls.get("bucket_start"),
                "bucket_end": curr_cls.get("bucket_end"),
                "label": curr_label,
                "directional_bias": curr_reg.get("directional_bias"),
                "structure_quality": curr_reg.get("structure_quality"),
                "persistence_buckets": persistence,
                "is_contiguous_with_prev": contiguous if prev_cls is not None else False,
            }
        )
        prev_cls = curr_cls

    first_cls = filtered[0]
    last_cls = filtered[-1]

    return {
        "status": "OK",
        "window_minutes": last_cls.get("window_minutes"),
        "window_label": (
            f"{last_cls.get('window_minutes')}m"
            if last_cls.get("window_minutes") is not None
            else None
        ),
        "evaluated_buckets": len(filtered),
        "continuity_breaks": continuity_breaks,
        "transition_count": len(transitions),
        "initial_regime": {
            "bucket_start": first_cls.get("bucket_start"),
            "label": first_cls["regime"].get("label"),
            "directional_bias": first_cls["regime"].get("directional_bias"),
        },
        "current_regime": {
            "bucket_start": last_cls.get("bucket_start"),
            "bucket_end": last_cls.get("bucket_end"),
            "label": last_cls["regime"].get("label"),
            "sub_state": last_cls["regime"].get("sub_state"),
            "directional_bias": last_cls["regime"].get("directional_bias"),
            "structure_quality": last_cls["regime"].get("structure_quality"),
            "invalidation_conditions": list(
                last_cls["regime"].get("invalidation_conditions") or []
            ),
        },
        "current_persistence_buckets": persistence,
        "latest_transition": transitions[-1] if transitions else None,
        "regime_counts": regime_counts,
        "transitions": transitions,
        "timeline": timeline,
        **_safety_flags(),
    }


def analyze_window_transitions(
    window_data: dict[str, Any] | None,
    *,
    delta_basis: str = "bar",
    completed_only: bool = True,
    breadth_kwargs: dict[str, Any] | None = None,
    divergence_kwargs: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run Steps 7-10 across every completed bucket in one aggregated timeframe."""
    if not isinstance(window_data, dict):
        return detect_regime_transitions([], completed_only=completed_only)

    buckets = window_data.get("buckets") or []
    b_kw = dict(breadth_kwargs or {})
    d_kw = dict(divergence_kwargs or {})

    classifications: list[dict[str, Any]] = []
    for bucket in buckets:
        if completed_only and bucket.get("is_complete") is not True:
            continue
        breadth = analyze_bucket_breadth(bucket, delta_basis=delta_basis, **b_kw)
        divergence = analyze_bucket_divergence(breadth, **d_kw)
        regime = classify_bucket_regime(breadth, divergence)
        classifications.append(regime)

    result = detect_regime_transitions(classifications, completed_only=completed_only)
    result["delta_basis"] = delta_basis
    return result


def analyze_timeframes_transitions(
    aggregated: dict[str, Any] | None,
    *,
    delta_basis: str = "bar",
    completed_only: bool = True,
    breadth_kwargs: dict[str, Any] | None = None,
    divergence_kwargs: dict[str, Any] | None = None,
    threshold_profile: str | None = None,
) -> dict[str, Any]:
    """Run Step 10 transition detection across all timeframes in aggregate_timeframes."""
    if not isinstance(aggregated, dict) or aggregated.get("status") != "OK":
        return {
            "status": (
                aggregated.get("status", "INSUFFICIENT_DATA")
                if isinstance(aggregated, dict)
                else "INSUFFICIENT_DATA"
            ),
            "timeframes": {},
            **_safety_flags(),
        }

    profile_name = get_threshold_profile(threshold_profile)["name"] if threshold_profile is not None else None
    tf_results: dict[str, Any] = {}
    for label, tf_data in (aggregated.get("timeframes") or {}).items():
        tf_b_kw = dict(breadth_kwargs or {})
        tf_d_kw = dict(divergence_kwargs or {})
        if profile_name is not None:
            t = get_timeframe_thresholds(label, profile_name)
            tf_b_kw.setdefault("straddle_flat_pts", t["straddle_flat_pts"])
            tf_d_kw.setdefault("spot_move_threshold_pts", t["spot_move_threshold_pts"])
            tf_d_kw.setdefault("basis_lag_threshold_pts", t["basis_lag_threshold_pts"])
            tf_d_kw.setdefault("strong_basis_gap_pts", t["strong_basis_gap_pts"])
        tf_results[label] = analyze_window_transitions(
            tf_data,
            delta_basis=delta_basis,
            completed_only=completed_only,
            breadth_kwargs=tf_b_kw or None,
            divergence_kwargs=tf_d_kw or None,
        )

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


def append_transition_events_jsonl(
    events: list[dict[str, Any]],
    log_path: str | Path,
) -> int:
    """Append immutable transition events to a JSONL archive, deduplicated by event_id."""
    path = Path(log_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    existing_ids: set[str] = set()
    if path.exists():
        with path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                    eid = rec.get("event_id")
                    if isinstance(eid, str):
                        existing_ids.add(eid)
                except json.JSONDecodeError:
                    continue

    written = 0
    with path.open("a", encoding="utf-8") as fh:
        for ev in events:
            eid = ev.get("event_id")
            if not isinstance(eid, str) or eid in existing_ids:
                continue
            fh.write(json.dumps(ev, sort_keys=True) + "\n")
            existing_ids.add(eid)
            written += 1

    return written
