"""Step 15: Daily Hinglish Session Report & Transition JSONL Summary Generator.

Strictly read-only. Summarizes a trading session from:
- a Sprint 2 replay JSON (e.g., logs/sprint2_replay_YYYY-MM-DD.json), and/or
- an append-only transition JSONL archive (logs/transitions_YYYY-MM-DD.jsonl).

Outputs both structured JSON and a clean plain-text Hinglish summary ready for
terminal viewing or daily trade-journal notes.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from intelligence.hinglish_tags import (
    tag_alignment,
    tag_regime,
    tag_transition,
)
from intelligence.threshold_profiles import DEFAULT_PROFILE_NAME

_IST = timezone(timedelta(hours=5, minutes=30))


def _fmt_ist(ts: str | None) -> str:
    if not ts:
        return "--:--"
    try:
        dt = datetime.fromisoformat(str(ts).strip().replace("Z", "+00:00"))
        dt = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(_IST)
        return dt.strftime("%H:%M")
    except ValueError:
        return str(ts)


def load_transitions_jsonl(log_path: str | Path) -> list[dict[str, Any]]:
    """Read immutable JSONL transition events safely (skips malformed lines)."""
    path = Path(log_path)
    if not path.exists():
        return []
    events: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
                if isinstance(rec, dict):
                    events.append(rec)
            except json.JSONDecodeError:
                continue
    events.sort(key=lambda e: str(e.get("timestamp") or ""))
    return events


def _summarize_transitions(events: list[dict[str, Any]]) -> dict[str, Any]:
    by_tf: Counter[str] = Counter()
    by_type: Counter[str] = Counter()
    by_to_regime: Counter[str] = Counter()
    non_contiguous = 0

    for ev in events:
        by_tf[str(ev.get("window_label") or "unknown")] += 1
        by_type[str(ev.get("transition_type") or "UNKNOWN")] += 1
        by_to_regime[str(ev.get("to_regime") or "UNKNOWN")] += 1
        if ev.get("is_contiguous_transition") is False:
            non_contiguous += 1

    timeline = [
        {
            "ist_time": _fmt_ist(ev.get("timestamp")),
            "tf": ev.get("window_label") or "--",
            "from": tag_regime(ev.get("from_regime")),
            "to": tag_regime(ev.get("to_regime")),
            "type": tag_transition(ev.get("transition_type")),
            "prev_bars": ev.get("previous_persistence_buckets"),
        }
        for ev in events[-10:]
    ]

    return {
        "total_events": len(events),
        "non_contiguous_count": non_contiguous,
        "by_timeframe": dict(by_tf),
        "by_transition_type": [
            {"code": k, "hinglish": tag_transition(k), "count": v}
            for k, v in by_type.most_common()
        ],
        "top_destination_regimes": [
            {"code": k, "hinglish": tag_regime(k), "count": v}
            for k, v in by_to_regime.most_common(5)
        ],
        "recent_timeline": timeline,
    }


def _classify_session_mood(side_raho_pct: float | None, div5_count: int) -> str:
    if side_raho_pct is None:
        return "Transition Log Only · Replay Data Available Nahi"
    if side_raho_pct >= 65.0:
        mood = "Mostly Choppy / Sideways Din (Patience Zaroori Tha)"
    elif side_raho_pct >= 45.0:
        mood = "Mixed Din · Selective Moves Only"
    else:
        mood = "Active Directional Din · Clean Trends Mile"
    if div5_count >= 10:
        mood += " · 5m Trap/Divergence Risk High Raha"
    return mood


def build_daily_session_report(
    *,
    trade_date: str,
    replay_data: dict[str, Any] | None = None,
    transitions: list[dict[str, Any]] | None = None,
    profile_name: str = DEFAULT_PROFILE_NAME,
) -> dict[str, Any]:
    """Build structured Daily Hinglish Session Report from replay data and/or JSONL events."""
    events = list(transitions or [])
    tr_summary = _summarize_transitions(events)

    tf_rows: dict[str, Any] = {}
    mtf_top: list[dict[str, Any]] = []
    side_raho_pct: float | None = None
    div5_count = 0
    selected_expiry = None

    if isinstance(replay_data, dict) and replay_data.get("status") == "OK":
        selected_expiry = replay_data.get("selected_expiry")
        tfs = replay_data.get("timeframes") or {}
        for tf in ("1m", "3m", "5m"):
            t = tfs.get(tf) or {}
            bars = int(t.get("buckets") or 0)
            trans = int(t.get("transition_count") or 0)
            gaps = int(t.get("gaps_detected") or 0)
            churn_pct = round((trans / bars * 100.0), 1) if bars else 0.0
            avg_hold = round((bars / (trans + 1)), 2) if bars else 0.0
            dist = t.get("empirical_distributions") or {}

            reg_map = t.get("regime_forward_spot") or {}
            top_reg_code = max(reg_map, key=lambda k: reg_map[k].get("count", 0)) if reg_map else None
            top_reg_n = reg_map[top_reg_code]["count"] if top_reg_code else 0

            tf_rows[tf] = {
                "bars": bars,
                "gaps": gaps,
                "transitions": trans,
                "churn_pct": churn_pct,
                "avg_hold_bars": avg_hold,
                "spot_p50": (dist.get("abs_spot_change_pts") or {}).get("p50"),
                "gap_p75": (dist.get("abs_basis_gap_pts") or {}).get("p75"),
                "straddle_p50": (dist.get("abs_atm_straddle_change_pts") or {}).get("p50"),
                "top_regime_code": top_reg_code,
                "top_regime_hinglish": tag_regime(top_reg_code),
                "top_regime_count": top_reg_n,
            }

        mtf_map = replay_data.get("mtf_alignment_forward_spot") or {}
        total_mtf = sum(int(v.get("count") or 0) for v in mtf_map.values())
        side_raho_n = int((mtf_map.get("CHOPPY_NO_CLEAR_ALIGNMENT") or {}).get("count") or 0) + int(
            (mtf_map.get("CONFLICTING_HIGHER_TIMEFRAMES") or {}).get("count") or 0
        )
        side_raho_pct = round((side_raho_n / total_mtf * 100.0), 1) if total_mtf else None
        div5_count = int((mtf_map.get("HIGHER_TF_DIVERGENCE_CAUTION") or {}).get("count") or 0)

        for state, stats in sorted(mtf_map.items(), key=lambda kv: -int(kv[1].get("count") or 0))[:8]:
            cnt = int(stats.get("count") or 0)
            mtf_top.append(
                {
                    "state": state,
                    "hinglish": tag_alignment(state),
                    "count": cnt,
                    "share_pct": round((cnt / total_mtf * 100.0), 1) if total_mtf else 0.0,
                    "fwd_5m_mean_pts": stats.get("fwd_5m_mean_pts"),
                    "fwd_5m_up_pct": stats.get("fwd_5m_up_pct"),
                    "fwd_10m_mean_pts": stats.get("fwd_10m_mean_pts"),
                }
            )
    elif events:
        selected_expiry = events[-1].get("selected_expiry")

    mood = _classify_session_mood(side_raho_pct, div5_count)

    report = {
        "status": "OK" if (tf_rows or events) else "NO_DATA",
        "trade_date": trade_date,
        "selected_expiry": selected_expiry,
        "threshold_profile": profile_name,
        "session_mood_hinglish": mood,
        "side_raho_pct": side_raho_pct,
        "divergence_5m_minutes": div5_count,
        "timeframes": tf_rows,
        "top_mtf_states": mtf_top,
        "transitions_archive": tr_summary,
        "execution_enabled": False,
        "directional_verdict_enabled": False,
        "oi_analytics_enabled": False,
    }
    report["text_summary"] = render_hinglish_report_text(report)
    return report


def render_hinglish_report_text(report: dict[str, Any]) -> str:
    """Format report dict as clean plain-text Hinglish summary."""
    lines = [
        f"MARKET BRAIN — DAILY HINGLISH SESSION REPORT ({report.get('trade_date')})",
        "=" * 68,
        f"Expiry:   {report.get('selected_expiry') or '--'} | Profile: {report.get('threshold_profile') or '--'}",
        f"Safety:   Read-Only · OI Excluded · No Buy/Sell Signals",
        f"Din Mood: {report.get('session_mood_hinglish')}",
    ]
    if report.get("side_raho_pct") is not None:
        lines.append(
            f"Filter:   Side Raho = {report['side_raho_pct']}% of session | "
            f"5m Divergence Caution = {report.get('divergence_5m_minutes', 0)} mins"
        )

    tfs = report.get("timeframes") or {}
    if tfs:
        lines.append("\n[1] TIMEFRAME HEALTH (1M / 3M / 5M)")
        lines.append("-" * 68)
        for tf in ("1m", "3m", "5m"):
            r = tfs.get(tf)
            if not r:
                continue
            lines.append(
                f"  {tf.upper()} | Bars={r['bars']:>3} | Gaps={r['gaps']:>2} | "
                f"Flips={r['transitions']:>3} ({r['churn_pct']:4.1f}%) | "
                f"AvgHold={r['avg_hold_bars']:.2f} bar | Spot p50={r['spot_p50']}"
            )
            lines.append(
                f"       Top Haalat: {r['top_regime_hinglish']} (n={r['top_regime_count']})"
            )

    mtf = report.get("top_mtf_states") or []
    if mtf:
        lines.append("\n[2] GATE 4 MTF ALIGNMENT (TOP STATES · HINGLISH)")
        lines.append("-" * 68)
        for item in mtf:
            f5 = item.get("fwd_5m_mean_pts")
            f5_str = f"{f5:+6.2f}" if isinstance(f5, (int, float)) else "   --"
            up5 = item.get("fwd_5m_up_pct")
            up5_str = f"{up5:5.1f}%" if isinstance(up5, (int, float)) else "  --%"
            lines.append(
                f"  {item['hinglish']:<36} n={item['count']:>3} ({item['share_pct']:4.1f}%) | "
                f"+5m: {f5_str} pts ({up5_str} up)"
            )

    tr = report.get("transitions_archive") or {}
    lines.append("\n[3] TRANSITION ARCHIVE SUMMARY (JSONL)")
    lines.append("-" * 68)
    lines.append(
        f"  Total Logged Flips: {tr.get('total_events', 0)} | "
        f"By TF: {tr.get('by_timeframe', {})} | "
        f"Non-Contiguous (Gaps): {tr.get('non_contiguous_count', 0)}"
    )
    for item in (tr.get("by_transition_type") or [])[:5]:
        lines.append(f"    - {item['hinglish']:<28} : {item['count']}")

    tl = tr.get("recent_timeline") or []
    if tl:
        lines.append("\n  Last Logged Transitions (IST):")
        for row in tl[-5:]:
            lines.append(
                f"    {row['ist_time']} IST [{row['tf']:>2}] {row['from']} -> {row['to']} ({row['type']})"
            )

    return "\n".join(lines)


def generate_and_save_daily_report(
    *,
    trade_date: str,
    logs_dir: str | Path = "logs",
    profile_name: str = DEFAULT_PROFILE_NAME,
) -> dict[str, Any]:
    """Load available replay JSON & transitions JSONL for trade_date and write txt + json reports."""
    base = Path(logs_dir)
    replay_path = base / f"sprint2_replay_{trade_date}.json"
    jsonl_path = base / f"transitions_{trade_date}.jsonl"

    replay_data = json.loads(replay_path.read_text(encoding="utf-8")) if replay_path.exists() else None
    transitions = load_transitions_jsonl(jsonl_path)

    report = build_daily_session_report(
        trade_date=trade_date,
        replay_data=replay_data,
        transitions=transitions,
        profile_name=profile_name,
    )
    base.mkdir(parents=True, exist_ok=True)
    (base / f"daily_report_{trade_date}.txt").write_text(report["text_summary"] + "\n", encoding="utf-8")
    (base / f"daily_report_{trade_date}.json").write_text(
        json.dumps({k: v for k, v in report.items() if k != "text_summary"}, indent=2),
        encoding="utf-8",
    )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Daily Hinglish Session Report")
    parser.add_argument("--date", required=True, help="Trade date YYYY-MM-DD")
    parser.add_argument("--logs-dir", default="logs", help="Directory containing replay/transition logs")
    args = parser.parse_args()
    rep = generate_and_save_daily_report(trade_date=args.date, logs_dir=args.logs_dir)
    print(rep["text_summary"])


if __name__ == "__main__":
    main()
