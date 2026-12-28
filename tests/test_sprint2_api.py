"""Focused unit & endpoint tests for Step 12-13: Sprint 2 API & Dashboard integration."""

from datetime import datetime, timezone
from pathlib import Path

import pytest

from intelligence.sprint2_api import build_sprint2_intelligence


def _build_live_like_snapshots():
    strikes = [25200.0, 25250.0, 25300.0, 25350.0, 25400.0, 25450.0, 25500.0, 25550.0]
    snaps = []
    snap_id = 1
    for minute in range(20, 26):
        step = minute - 20
        for sec in (10, 50):
            tick = step + (0.6 if sec == 50 else 0.0)
            contracts = []
            for idx, strike in enumerate(strikes):
                contracts.append({
                    "strike": strike,
                    "option_type": "CE",
                    "expiry": "2026-12-29",
                    "ltp": round(250.0 - idx * 25.0 + tick * 6.0, 2),
                })
                contracts.append({
                    "strike": strike,
                    "option_type": "PE",
                    "expiry": "2026-12-29",
                    "ltp": round(40.0 + idx * 20.0 - tick * 5.0, 2),
                })
            snaps.append({
                "id": snap_id,
                "timestamp": f"2026-12-28T09:{minute:02d}:{sec:02d}+00:00",
                "underlying": "NIFTY",
                "spot": round(25340.0 + tick * 10.0, 2),
                "contracts": contracts,
            })
            snap_id += 1
    return snaps


def test_sprint2_api_waiting_and_invalid_args():
    res = build_sprint2_intelligence(snapshots_override=[])
    assert res["status"] == "WAITING_FOR_DATA"
    assert res["oi_analytics_enabled"] is False
    assert res["directional_verdict_enabled"] is False
    assert res["execution_enabled"] is False

    with pytest.raises(ValueError):
        build_sprint2_intelligence(limit=0, snapshots_override=[])
    with pytest.raises(ValueError):
        build_sprint2_intelligence(delta_basis="bad", snapshots_override=[])


def test_sprint2_api_strict_freshness_and_explicit_stale_preview():
    snaps = _build_live_like_snapshots()
    stale_as_of = datetime(2026, 12, 28, 9, 26, 5, tzinfo=timezone.utc)

    strict = build_sprint2_intelligence(
        snapshots_override=snaps,
        as_of=stale_as_of,
        allow_stale=False,
    )
    assert strict["status"] == "STALE_CURRENT_OBSERVATION"
    assert strict["is_stale_preview"] is False
    assert strict["mtf_alignment"] is None

    preview = build_sprint2_intelligence(
        snapshots_override=snaps,
        as_of=stale_as_of,
        allow_stale=True,
    )
    assert preview["status"] == "OK"
    assert preview["is_stale_preview"] is True
    assert preview["oi_analytics_enabled"] is False
    assert preview["directional_verdict_enabled"] is False
    assert preview["execution_enabled"] is False
    assert preview["shadow_oi"]["used_in_classification"] is False
    assert preview["mtf_alignment"]["alignment"]["state"] == "FULL_BULLISH_ALIGNMENT"
    assert set(preview["timeframes"].keys()) == {"5m", "3m", "1m"}


def test_sprint2_api_fresh_live_payload():
    snaps = _build_live_like_snapshots()
    fresh_as_of = datetime(2026, 12, 28, 9, 25, 52, tzinfo=timezone.utc)

    res = build_sprint2_intelligence(
        snapshots_override=snaps,
        as_of=fresh_as_of,
        allow_stale=False,
    )
    assert res["status"] == "OK"
    assert res["is_stale_preview"] is False
    assert res["data_age_seconds"] == 2.0
    assert res["timeframes"]["5m"]["latest_completed"]["status"] == "OK"


def test_dashboard_contains_sprint2_and_combined_research_hooks():
    html = Path("web/templates/dashboard.html").read_text(encoding="utf-8")
    js = Path("web/static/dashboard.js").read_text(encoding="utf-8")

    for dom_id in (
        "sprint2Panel",
        "s2Status",
        "s2AlignState",
        "s2Card5m",
        "s2Card3m",
        "s2Card1m",
        "s2TransitionRows",
        "combinedResearchPanel",
        "crMatrixRows",
    ):
        assert f'id="{dom_id}"' in html, f"Missing DOM id {dom_id}"

    assert "/api/sprint2-intelligence" in js
    assert "/api/combined-research?limit=1200" in js
