"""Step 15 tests: live JSONL transition archiving & Daily Hinglish Session Report."""

import json
from datetime import datetime, timezone

from intelligence.session_report import (
    build_daily_session_report,
    generate_and_save_daily_report,
    load_transitions_jsonl,
)
from intelligence.sprint2_api import build_sprint2_intelligence


def _reversal_snapshots():
    """6 minutes: bullish first 4m, sharp bearish reversal in last 2m -> triggers completed transitions."""
    strikes = [25200.0, 25250.0, 25300.0, 25350.0, 25400.0, 25450.0, 25500.0, 25550.0]
    snaps = []
    snap_id = 1
    # (minute, spot_open, spot_close, ce_delta, pe_delta)
    bars = [
        (20, 25340.0, 25352.0, 6.5, -5.5),
        (21, 25352.0, 25365.0, 7.0, -6.0),
        (22, 25365.0, 25350.0, -7.5, 8.0),
        (23, 25350.0, 25336.0, -7.0, 7.5),
        (24, 25336.0, 25350.0, 7.5, -6.5),
        (25, 25350.0, 25351.0, 0.2, -0.2),
    ]
    for minute, s_o, s_c, ce_d, pe_d in bars:
        for sec, is_end in ((10, False), (50, True)):
            contracts = []
            for idx, strike in enumerate(strikes):
                ce_base = 240.0 - idx * 25.0
                pe_base = 40.0 + idx * 20.0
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
                "id": snap_id,
                "timestamp": f"2026-12-28T09:{minute:02d}:{sec:02d}+00:00",
                "underlying": "NIFTY",
                "spot": s_c if is_end else s_o,
                "contracts": contracts,
            })
            snap_id += 1
    return snaps


def test_live_transition_jsonl_archiving_deduplicates_and_skips_stale(tmp_path):
    snaps = _reversal_snapshots()
    fresh_as_of = datetime(2026, 12, 28, 9, 25, 52, tzinfo=timezone.utc)

    first = build_sprint2_intelligence(
        snapshots_override=snaps,
        as_of=fresh_as_of,
        allow_stale=False,
        archive_transitions=True,
        archive_dir=tmp_path,
    )
    assert first["status"] == "OK"
    arc = first["transition_archive"]
    assert arc["enabled"] is True
    assert arc["written_this_call"] >= 1
    log_path = tmp_path / "transitions_2026-12-28.jsonl"
    assert log_path.exists()

    events = load_transitions_jsonl(log_path)
    assert len(events) == arc["written_this_call"]
    assert events[0]["threshold_profile"] == "SCALED_STRICT"
    assert events[0]["hinglish"]["transition_type"]

    # Second call with identical snapshots writes 0 duplicates
    second = build_sprint2_intelligence(
        snapshots_override=snaps,
        as_of=fresh_as_of,
        allow_stale=False,
        archive_transitions=True,
        archive_dir=tmp_path,
    )
    assert second["transition_archive"]["written_this_call"] == 0
    assert len(load_transitions_jsonl(log_path)) == len(events)

    # Stale preview call must never write to archive
    stale_dir = tmp_path / "stale_check"
    stale_as_of = datetime(2026, 12, 28, 9, 30, 0, tzinfo=timezone.utc)
    stale = build_sprint2_intelligence(
        snapshots_override=snaps,
        as_of=stale_as_of,
        allow_stale=True,
        archive_transitions=True,
        archive_dir=stale_dir,
    )
    assert stale["status"] == "OK"
    assert stale["transition_archive"]["written_this_call"] == 0
    assert not stale_dir.exists()


def test_daily_hinglish_session_report_generation(tmp_path):
    replay_stub = {
        "status": "OK",
        "selected_expiry": "2026-12-29",
        "timeframes": {
            "1m": {
                "buckets": 100,
                "gaps_detected": 1,
                "transition_count": 55,
                "empirical_distributions": {
                    "abs_spot_change_pts": {"p50": 4.5},
                    "abs_basis_gap_pts": {"p75": 3.4},
                    "abs_atm_straddle_change_pts": {"p50": 0.75},
                },
                "regime_forward_spot": {
                    "NO_CLEAR_EDGE": {"count": 55},
                    "BULLISH_EXPANSION": {"count": 25},
                },
            }
        },
        "mtf_alignment_forward_spot": {
            "CHOPPY_NO_CLEAR_ALIGNMENT": {"count": 70, "fwd_5m_mean_pts": 0.5, "fwd_5m_up_pct": 52.0},
            "HIGHER_TF_DIVERGENCE_CAUTION": {"count": 12, "fwd_5m_mean_pts": -8.2, "fwd_5m_up_pct": 25.0},
            "FULL_BULLISH_ALIGNMENT": {"count": 18, "fwd_5m_mean_pts": 3.1, "fwd_5m_up_pct": 66.7},
        },
    }
    (tmp_path / "sprint2_replay_2026-12-28.json").write_text(json.dumps(replay_stub), encoding="utf-8")
    (tmp_path / "transitions_2026-12-28.jsonl").write_text(
        json.dumps({
            "event_id": "5m|2026-12-28T04:00:00+00:00|NO_CLEAR_EDGE->BULLISH_EXPANSION",
            "window_label": "5m",
            "timestamp": "2026-12-28T04:00:00+00:00",
            "from_regime": "NO_CLEAR_EDGE",
            "to_regime": "BULLISH_EXPANSION",
            "transition_type": "DIRECTIONAL_EMERGENCE",
            "previous_persistence_buckets": 2,
            "is_contiguous_transition": True,
        }) + "\n",
        encoding="utf-8",
    )

    rep = generate_and_save_daily_report(trade_date="2026-12-28", logs_dir=tmp_path)
    assert rep["status"] == "OK"
    assert rep["side_raho_pct"] == 70.0
    assert "Choppy / Sideways" in rep["session_mood_hinglish"]
    assert "Naya Trend Shuru" in rep["text_summary"]
    assert (tmp_path / "daily_report_2026-12-28.txt").exists()
    assert (tmp_path / "daily_report_2026-12-28.json").exists()

    empty_rep = build_daily_session_report(trade_date="2026-12-31")
    assert empty_rep["status"] == "NO_DATA"
