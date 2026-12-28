"""Read-only Sprint 2 Multi-Timeframe Intelligence API builder (Step 12).

Packages Steps 4-11 (1m/3m/5m aggregation, 5-strike breadth, Spot-Premium
divergence, regime classification, regime transitions, and Gate 4 MTF
alignment) into a compact, dashboard-ready JSON payload.
Provisional OI is never used and all execution/verdict flags stay locked False.
"""

from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from intelligence.mtf_alignment import run_sprint2_intelligence_pipeline
from intelligence.oi_context_engine import analyze_timeframes_oi_context
from intelligence.regime_transition import append_transition_events_jsonl
from intelligence.hinglish_tags import (
    tag_alignment,
    tag_breadth,
    tag_divergence,
    tag_posture,
    tag_regime,
    tag_transition,
)
from intelligence.snapshot_cache import MAX_SNAPSHOTS, snapshot_cache

ENGINE_VERSION = "0.2.0"
OI_STATUS = "PROVISIONAL"
THRESHOLDS_STATUS = "PROVISIONAL_HYPOTHESIS"

_cache_lock = threading.RLock()
_payload_cache: dict[tuple[str, int, int, str, bool], dict[str, Any]] = {}


def _safety_flags() -> dict[str, Any]:
    return {
        "engine_version": ENGINE_VERSION,
        "thresholds_status": THRESHOLDS_STATUS,
        "oi_status": OI_STATUS,
        "oi_analytics_enabled": False,
        "directional_verdict_enabled": False,
        "alerts_enabled": False,
        "execution_enabled": False,
    }


def _parse_iso_utc(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


_IST = timezone(timedelta(hours=5, minutes=30))
_archived_event_keys: set[tuple[str, str]] = set()


def _ist_trade_date(ts_iso: str | None) -> str:
    if ts_iso:
        try:
            dt = datetime.fromisoformat(str(ts_iso).strip().replace("Z", "+00:00"))
            dt = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(_IST)
            return dt.strftime("%Y-%m-%d")
        except ValueError:
            pass
    return datetime.now(_IST).strftime("%Y-%m-%d")


def _archive_live_transitions(
    raw_events: list[dict[str, Any]],
    *,
    latest_timestamp: str | None,
    archive_dir: str | Path,
) -> tuple[int, str | None]:
    if not raw_events:
        return 0, None
    trade_date = _ist_trade_date(latest_timestamp)
    log_path = Path(archive_dir) / f"transitions_{trade_date}.jsonl"
    resolved = str(log_path.resolve())

    unseen: list[dict[str, Any]] = []
    with _cache_lock:
        for ev in raw_events:
            eid = ev.get("event_id")
            if isinstance(eid, str) and (resolved, eid) not in _archived_event_keys:
                unseen.append(ev)

    if not unseen:
        return 0, str(log_path)

    written = append_transition_events_jsonl(unseen, log_path)
    with _cache_lock:
        for ev in unseen:
            eid = ev.get("event_id")
            if isinstance(eid, str):
                _archived_event_keys.add((resolved, eid))
    return written, str(log_path)


def _attach_mtf_hinglish(mtf: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(mtf, dict):
        return mtf
    al = mtf.get("alignment")
    if not isinstance(al, dict):
        return mtf
    return {
        **mtf,
        "alignment": {
            **al,
            "hinglish_state": tag_alignment(al.get("state")),
            "hinglish_posture": tag_posture(al.get("research_posture")),
        },
    }


def _compact_timeframe(
    tf_label: str,
    agg_tf: dict[str, Any],
    breadth_tf: dict[str, Any],
    div_tf: dict[str, Any],
    reg_tf: dict[str, Any],
    trans_tf: dict[str, Any],
    oi_ctx: dict[str, Any] | None = None,
) -> dict[str, Any]:
    b_lc = (breadth_tf or {}).get("latest_completed") or {}
    d_lc = (div_tf or {}).get("latest_completed") or {}
    r_lc = (reg_tf or {}).get("latest_completed") or {}

    return {
        "window_label": tf_label,
        "bucket_count": (agg_tf or {}).get("bucket_count", 0),
        "completed_bucket_count": (agg_tf or {}).get("completed_bucket_count", 0),
        "gaps_detected": (agg_tf or {}).get("gaps_detected", 0),
        "transition_count": (trans_tf or {}).get("transition_count", 0),
        "continuity_breaks": (trans_tf or {}).get("continuity_breaks", 0),
        "persistence_buckets": (trans_tf or {}).get("current_persistence_buckets", 0),
        "regime_counts": (trans_tf or {}).get("regime_counts") or {},
        "latest_completed": {
            "status": r_lc.get("status") or b_lc.get("status") or "INSUFFICIENT_DATA",
            "bucket_start": r_lc.get("bucket_start") or b_lc.get("bucket_start"),
            "bucket_end": r_lc.get("bucket_end") or b_lc.get("bucket_end"),
            "atm": b_lc.get("atm"),
            "spot": b_lc.get("spot"),
            "breadth": b_lc.get("breadth"),
            "strength": b_lc.get("strength"),
            "atm_straddle": b_lc.get("atm_straddle"),
            "divergence": d_lc.get("divergence"),
            "divergence_metrics": d_lc.get("metrics"),
            "regime": r_lc.get("regime"),
            "hinglish": {
                "regime": tag_regime((r_lc.get("regime") or {}).get("label")),
                "divergence": tag_divergence((d_lc.get("divergence") or {}).get("type")),
                "breadth": tag_breadth((b_lc.get("breadth") or {}).get("cluster_state")),
            },
            "oi_context": oi_ctx,
        },
    }


def build_sprint2_intelligence(
    underlying: str = "NIFTY",
    limit: int = MAX_SNAPSHOTS,
    *,
    delta_basis: str = "bar",
    allow_stale: bool = False,
    max_current_age_seconds: float = 5.0,
    as_of: datetime | None = None,
    snapshots_override: list[dict[str, Any]] | None = None,
    archive_transitions: bool | None = None,
    archive_dir: str | Path = "logs",
) -> dict[str, Any]:
    """Build compact Sprint 2 MTF intelligence payload for the dashboard API."""
    if not isinstance(underlying, str) or not underlying.strip():
        raise ValueError("Underlying is required.")
    if (
        isinstance(limit, bool)
        or not isinstance(limit, int)
        or not 1 <= limit <= MAX_SNAPSHOTS
    ):
        raise ValueError(f"Limit must be between 1 and {MAX_SNAPSHOTS}.")
    if delta_basis not in ("bar", "prev_close"):
        raise ValueError("delta_basis must be 'bar' or 'prev_close'.")

    underlying = underlying.strip()
    snapshots = (
        list(snapshots_override)
        if snapshots_override is not None
        else snapshot_cache.get_snapshots(underlying=underlying, limit=limit)
    )

    if not snapshots:
        return {
            "status": "WAITING_FOR_DATA",
            "configured": True,
            "underlying": underlying,
            "snapshots_used": 0,
            "is_stale_preview": False,
            "data_age_seconds": None,
            "delta_basis": delta_basis,
            "message": "Waiting for live market snapshots.",
            "mtf_alignment": None,
            "timeframes": {},
            "recent_transitions": [],
            "shadow_oi": {
                "status": OI_STATUS,
                "used_in_classification": False,
                "used_in_alignment": False,
            },
            **_safety_flags(),
        }

    latest_snap = snapshots[-1]
    latest_id = latest_snap.get("id")
    latest_dt = _parse_iso_utc(latest_snap.get("timestamp"))
    eval_dt = (
        as_of.astimezone(timezone.utc)
        if isinstance(as_of, datetime) and as_of.tzinfo is not None
        else (
            as_of.replace(tzinfo=timezone.utc)
            if isinstance(as_of, datetime)
            else datetime.now(timezone.utc)
        )
    )
    data_age_seconds = (
        round((eval_dt - latest_dt).total_seconds(), 3)
        if latest_dt is not None
        else None
    )

    is_stale = (
        data_age_seconds is not None
        and (data_age_seconds < -1.0 or data_age_seconds > max_current_age_seconds)
    )

    if is_stale and not allow_stale:
        return {
            "status": "STALE_CURRENT_OBSERVATION",
            "configured": True,
            "underlying": underlying,
            "latest_timestamp": latest_snap.get("timestamp"),
            "snapshots_used": len(snapshots),
            "is_stale_preview": False,
            "data_age_seconds": data_age_seconds,
            "max_current_age_seconds": max_current_age_seconds,
            "delta_basis": delta_basis,
            "message": "Latest snapshot exceeds 5s freshness limit. Live intelligence paused.",
            "mtf_alignment": None,
            "timeframes": {},
            "recent_transitions": [],
            "shadow_oi": {
                "status": OI_STATUS,
                "used_in_classification": False,
                "used_in_alignment": False,
            },
            **_safety_flags(),
        }

    cache_key = None
    if snapshots_override is None and as_of is None and isinstance(latest_id, int):
        cache_key = (underlying, limit, latest_id, delta_basis, bool(allow_stale))
        with _cache_lock:
            cached = _payload_cache.get(cache_key)
            if cached is not None:
                return {
                    **cached,
                    "data_age_seconds": data_age_seconds,
                    "is_stale_preview": bool(is_stale and allow_stale),
                }

    pipeline = run_sprint2_intelligence_pipeline(
        snapshots,
        delta_basis=delta_basis,
        max_current_age_seconds=max_current_age_seconds,
        as_of=eval_dt,
        enforce_freshness=not allow_stale,
    )

    if pipeline.get("status") != "OK":
        return {
            "status": pipeline.get("status", "DATA_DEGRADED"),
            "configured": True,
            "underlying": underlying,
            "latest_timestamp": latest_snap.get("timestamp"),
            "snapshots_used": len(snapshots),
            "is_stale_preview": bool(is_stale and allow_stale),
            "data_age_seconds": data_age_seconds,
            "delta_basis": delta_basis,
            "message": f"Sprint 2 pipeline status: {pipeline.get('status')}",
            "mtf_alignment": _attach_mtf_hinglish(pipeline.get("mtf_alignment")),
            "timeframes": {},
            "recent_transitions": [],
            "shadow_oi": {
                "status": OI_STATUS,
                "used_in_classification": False,
                "used_in_alignment": False,
            },
            **_safety_flags(),
        }

    agg_tfs = (pipeline.get("aggregated") or {}).get("timeframes") or {}
    breadth_tfs = (pipeline.get("breadth") or {}).get("timeframes") or {}
    div_tfs = (pipeline.get("divergence") or {}).get("timeframes") or {}
    reg_tfs = (pipeline.get("regime") or {}).get("timeframes") or {}
    trans_tfs = (pipeline.get("transitions") or {}).get("timeframes") or {}

    oi_ctx_bundle = analyze_timeframes_oi_context(
        snapshots,
        aggregated_timeframes=agg_tfs,
        breadth_timeframes=breadth_tfs,
        selected_expiry=pipeline.get("selected_expiry"),
    )
    oi_ctx_tfs = oi_ctx_bundle.get("timeframes") or {}

    compact_tfs = {
        tf: _compact_timeframe(
            tf,
            agg_tfs.get(tf),
            breadth_tfs.get(tf),
            div_tfs.get(tf),
            reg_tfs.get(tf),
            trans_tfs.get(tf),
            oi_ctx=oi_ctx_tfs.get(tf),
        )
        for tf in ("5m", "3m", "1m")
    }

    all_transitions: list[dict[str, Any]] = []
    archive_candidates: list[dict[str, Any]] = []
    profile_name = (pipeline.get("threshold_profile") or {}).get("name")
    for tf in ("5m", "3m", "1m"):
        for ev in (trans_tfs.get(tf) or {}).get("transitions") or []:
            hi_ev = {
                "from_regime": tag_regime(ev.get("from_regime")),
                "to_regime": tag_regime(ev.get("to_regime")),
                "transition_type": tag_transition(ev.get("transition_type")),
            }
            all_transitions.append(
                {
                    "event_id": ev.get("event_id"),
                    "window_label": ev.get("window_label"),
                    "timestamp": ev.get("timestamp"),
                    "from_regime": ev.get("from_regime"),
                    "to_regime": ev.get("to_regime"),
                    "transition_type": ev.get("transition_type"),
                    "previous_persistence_buckets": ev.get("previous_persistence_buckets"),
                    "is_contiguous_transition": ev.get("is_contiguous_transition"),
                    "hinglish": hi_ev,
                }
            )
            archive_candidates.append(
                {
                    **ev,
                    "selected_expiry": pipeline.get("selected_expiry"),
                    "threshold_profile": profile_name,
                    "hinglish": hi_ev,
                }
            )
    all_transitions.sort(key=lambda item: str(item.get("timestamp") or ""), reverse=True)
    archive_candidates.sort(key=lambda item: str(item.get("timestamp") or ""))

    should_archive = (
        bool(archive_transitions)
        if archive_transitions is not None
        else (snapshots_override is None and not is_stale and not allow_stale)
    )
    archived_written = 0
    transitions_log_path = None
    if should_archive and not is_stale:
        archived_written, transitions_log_path = _archive_live_transitions(
            archive_candidates,
            latest_timestamp=pipeline.get("latest_timestamp"),
            archive_dir=archive_dir,
        )

    from intelligence.at_time import (
        build_combined_moment_read,
        build_moment_strike_matrix,
        format_bar_range_ist,
        format_ist_moment,
    )

    for tf_obj in compact_tfs.values():
        lc = (tf_obj or {}).get("latest_completed")
        if isinstance(lc, dict):
            lc["bar_range_ist"] = format_bar_range_ist(lc.get("bucket_start"), lc.get("bucket_end"))

    for ev in all_transitions:
        ev["ist_label"] = format_ist_moment(ev.get("timestamp"))

    live_mtf = _attach_mtf_hinglish(pipeline.get("mtf_alignment"))
    strike_matrix = build_moment_strike_matrix(
        snapshots,
        selected_expiry=pipeline.get("selected_expiry"),
    )
    moment_summary = build_combined_moment_read(live_mtf, compact_tfs, strike_matrix)

    payload = {
        "status": "OK",
        "mode": "LIVE",
        "matched_ist_label": format_ist_moment(pipeline.get("latest_timestamp")),
        "moment_summary": moment_summary,
        "strike_matrix": strike_matrix,
        "configured": True,
        "underlying": underlying,
        "selected_expiry": pipeline.get("selected_expiry"),
        "latest_timestamp": pipeline.get("latest_timestamp"),
        "snapshots_used": pipeline.get("snapshots_used"),
        "is_stale_preview": bool(is_stale and allow_stale),
        "data_age_seconds": data_age_seconds,
        "delta_basis": delta_basis,
        "message": (
            "STALE PREVIEW (NOT LIVE) — Research display only · OI excluded · No directional signals."
            if (is_stale and allow_stale)
            else "Live Sprint 2 MTF intelligence · Provisional thresholds · OI excluded · No directional signals."
        ),
        "threshold_profile": pipeline.get("threshold_profile"),
        "mtf_alignment": _attach_mtf_hinglish(pipeline.get("mtf_alignment")),
        "timeframes": compact_tfs,
        "recent_transitions": all_transitions[:10],
        "transition_archive": {
            "enabled": should_archive,
            "written_this_call": archived_written,
            "log_path": transitions_log_path,
        },
        "shadow_oi": {
            "status": OI_STATUS,
            "used_in_classification": False,
            "used_in_alignment": False,
        },
        **_safety_flags(),
    }

    if cache_key is not None:
        with _cache_lock:
            if len(_payload_cache) > 16:
                _payload_cache.clear()
            _payload_cache[cache_key] = payload

    return payload
