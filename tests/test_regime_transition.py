"""Focused unit tests for Step 10: Regime Transition Detection & event archive."""

import json
from datetime import datetime, timezone

from intelligence.regime_transition import (
    analyze_timeframes_transitions,
    append_transition_events_jsonl,
    detect_regime_transitions,
)
from intelligence.timeframe_aggregator import aggregate_timeframes


def _cls(
    start: str,
    end: str,
    label: str,
    *,
    bias: str = "NEUTRAL",
    quality: str = "NEUTRAL",
    is_complete: bool = True,
    window_minutes: int = 1,
):
    return {
        "status": "DATA_DEGRADED" if label == "DATA_DEGRADED" else "OK",
        "bucket_start": start,
        "bucket_end": end,
        "window_minutes": window_minutes,
        "is_complete": is_complete,
        "delta_basis": "bar",
        "atm": 25350.0,
        "regime": {
            "label": label,
            "sub_state": label,
            "directional_bias": bias,
            "structure_quality": quality,
            "invalidation_conditions": ["COND_A"],
            "reasons": ["REASON_A"],
        },
        "evidence": {"spot_close": 25350.0, "spot_change": 5.0},
        "shadow_oi": {"status": "PROVISIONAL", "used_in_classification": False, "context": None},
    }


def test_empty_and_forming_only_ignored():
    empty = detect_regime_transitions([])
    assert empty["status"] == "INSUFFICIENT_DATA"
    assert empty["transitions"] == []
    assert empty["oi_analytics_enabled"] is False
    assert empty["execution_enabled"] is False

    forming_only = detect_regime_transitions(
        [_cls("2026-12-28T09:30:00+00:00", "2026-12-28T09:31:00+00:00", "BULLISH_EXPANSION", is_complete=False)]
    )
    assert forming_only["status"] == "INSUFFICIENT_COMPLETED_BUCKETS"


def test_transitions_persistence_and_transition_types():
    seq = [
        _cls("2026-12-28T09:30:00+00:00", "2026-12-28T09:31:00+00:00", "RANGE_COMPRESSION"),
        _cls("2026-12-28T09:31:00+00:00", "2026-12-28T09:32:00+00:00", "RANGE_COMPRESSION"),
        _cls("2026-12-28T09:32:00+00:00", "2026-12-28T09:33:00+00:00", "BULLISH_EXPANSION", bias="BULLISH", quality="CLEAN"),
        _cls("2026-12-28T09:33:00+00:00", "2026-12-28T09:34:00+00:00", "SPOT_PREMIUM_DIVERGENCE", bias="NEUTRAL", quality="DIVERGENT"),
        _cls("2026-12-28T09:34:00+00:00", "2026-12-28T09:35:00+00:00", "BEARISH_EXPANSION", bias="BEARISH", quality="CLEAN"),
        _cls("2026-12-28T09:35:00+00:00", "2026-12-28T09:36:00+00:00", "BULLISH_EXPANSION", bias="BULLISH", quality="CLEAN"),
        # Forming bar at the end must be ignored
        _cls("2026-12-28T09:36:00+00:00", "2026-12-28T09:37:00+00:00", "DATA_DEGRADED", is_complete=False),
    ]

    res = detect_regime_transitions(seq, completed_only=True)
    assert res["status"] == "OK"
    assert res["evaluated_buckets"] == 6
    assert res["continuity_breaks"] == 0
    assert res["transition_count"] == 4
    assert res["current_regime"]["label"] == "BULLISH_EXPANSION"
    assert res["current_persistence_buckets"] == 1

    t0, t1, t2, t3 = res["transitions"]
    assert t0["transition_type"] == "COMPRESSION_BREAKOUT"
    assert t0["previous_persistence_buckets"] == 2
    assert t0["is_contiguous_transition"] is True

    assert t1["transition_type"] == "DIVERGENCE_ONSET"
    assert t2["transition_type"] == "DIVERGENCE_RESOLUTION"
    assert t3["transition_type"] == "DIRECTIONAL_REVERSAL"
    assert t3["from_bias"] == "BEARISH"
    assert t3["to_bias"] == "BULLISH"
    assert t3["oi_analytics_enabled"] is False
    assert t3["directional_verdict_enabled"] is False
    assert t3["execution_enabled"] is False


def test_gap_resets_persistence_and_flags_non_contiguous_transition():
    seq = [
        _cls("2026-12-28T09:30:00+00:00", "2026-12-28T09:31:00+00:00", "BULLISH_EXPANSION", bias="BULLISH"),
        _cls("2026-12-28T09:31:00+00:00", "2026-12-28T09:32:00+00:00", "BULLISH_EXPANSION", bias="BULLISH"),
        # 09:32-09:33 missing -> same label after gap resets persistence to 1
        _cls("2026-12-28T09:33:00+00:00", "2026-12-28T09:34:00+00:00", "BULLISH_EXPANSION", bias="BULLISH"),
        # 09:34-09:35 missing -> transition across gap marked non-contiguous
        _cls("2026-12-28T09:35:00+00:00", "2026-12-28T09:36:00+00:00", "NO_CLEAR_EDGE", bias="NEUTRAL"),
    ]

    res = detect_regime_transitions(seq)
    assert res["continuity_breaks"] == 2
    assert res["timeline"][1]["persistence_buckets"] == 2
    assert res["timeline"][2]["persistence_buckets"] == 1
    assert res["transition_count"] == 1

    ev = res["transitions"][0]
    assert ev["transition_type"] == "TREND_EXHAUSTION_TO_NEUTRAL"
    assert ev["is_contiguous_transition"] is False
    assert ev["previous_persistence_buckets"] == 1


def test_append_jsonl_is_immutable_and_deduplicated(tmp_path):
    seq = [
        _cls("2026-12-28T09:30:00+00:00", "2026-12-28T09:31:00+00:00", "NO_CLEAR_EDGE"),
        _cls("2026-12-28T09:31:00+00:00", "2026-12-28T09:32:00+00:00", "BULLISH_EXPANSION", bias="BULLISH"),
    ]
    res = detect_regime_transitions(seq)
    log_file = tmp_path / "transitions.jsonl"

    first_write = append_transition_events_jsonl(res["transitions"], log_file)
    second_write = append_transition_events_jsonl(res["transitions"], log_file)

    assert first_write == 1
    assert second_write == 0

    lines = log_file.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    parsed = json.loads(lines[0])
    assert parsed["event_id"] == res["transitions"][0]["event_id"]
    assert parsed["shadow_oi"]["used_in_classification"] is False


def test_end_to_end_timeframes_transitions_from_snapshots():
    strikes = [25250.0, 25300.0, 25350.0, 25400.0, 25450.0]
    snaps = []

    # Minute 09:20: clean bullish move; Minute 09:21: clean bearish reversal
    configs = [
        (20, 25340.0, 25352.0, 6.0, -5.0),
        (21, 25352.0, 25340.0, -6.0, 6.5),
    ]
    for minute, s_open, s_close, ce_d, pe_d in configs:
        for sec, is_end in ((10, False), (50, True)):
            contracts = []
            for idx, strike in enumerate(strikes):
                ce_base = 150.0 - idx * 25.0
                pe_base = 30.0 + idx * 20.0
                contracts.append({
                    "strike": strike,
                    "option_type": "CE",
                    "expiry": "2026-12-29",
                    "ltp": round(ce_base + (ce_d if is_end else 0.0), 2),
                })
                contracts.append({
                    "strike": strike,
                    "option_type": "PE",
                    "expiry": "2026-12-29",
                    "ltp": round(pe_base + (pe_d if is_end else 0.0), 2),
                })
            snaps.append({
                "timestamp": f"2026-12-28T09:{minute:02d}:{sec:02d}+00:00",
                "underlying": "NIFTY",
                "spot": s_close if is_end else s_open,
                "contracts": contracts,
            })

    as_of = datetime(2026, 12, 28, 9, 22, 0, tzinfo=timezone.utc)
    agg = aggregate_timeframes(snaps, windows_minutes=(1,), as_of=as_of, enforce_freshness=False)
    tr = analyze_timeframes_transitions(agg, delta_basis="bar")

    assert tr["status"] == "OK"
    tf1 = tr["timeframes"]["1m"]
    assert tf1["status"] == "OK"
    assert tf1["transition_count"] == 1
    assert tf1["transitions"][0]["from_regime"] == "BULLISH_EXPANSION"
    assert tf1["transitions"][0]["to_regime"] == "BEARISH_EXPANSION"
    assert tf1["transitions"][0]["transition_type"] == "DIRECTIONAL_REVERSAL"
