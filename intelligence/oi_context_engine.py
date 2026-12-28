"""Step 16: Read-Only 3m / 5m OI Buildup Context Engine (Lots + Easy Hinglish).

Empirically calibrated from 2026-12-28 Kotak feed audit:
- Kotak open_interest updates every ~60 seconds (p50 = 60.24s on ATM +/- 2).
- open_interest is reported in share quantity (99.67% intraday deltas divisible by 65).

Safety contract:
- 1m is explicitly excluded (60s OI cadence mismatches 1m price bars).
- 3m and 5m OI context is DISPLAY / CONFIRMATION CONTEXT ONLY.
- Never modifies Gate 3 regime classification or Gate 4 MTF alignment.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from intelligence.hinglish_tags import tag_oi_leg, tag_oi_scenario

NIFTY_LOT_SIZE = 65
DEFAULT_STRIKE_STEP = 50.0
DEFAULT_STRIKE_RADIUS = 2
DEFAULT_MIN_OI_LOTS = 150.0
DEFAULT_MIN_LTP_CHANGE_PTS = 0.50
OI_CONTEXT_STATUS = "CONTEXT_ONLY_3M_5M"


def _parse_iso(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
    try:
        dt = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _num(value: Any) -> float | None:
    if value is None:
        return None
    try:
        v = float(value)
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def _extract_oi(contract: dict[str, Any]) -> float | None:
    for key in ("open_interest", "oi", "current_oi", "openInterest"):
        val = _num(contract.get(key))
        if val is not None:
            return val
    return None


def _classify_leg(
    delta_ltp: float | None,
    delta_oi_lots: float,
    *,
    min_oi_lots: float,
    min_ltp_pts: float,
) -> str:
    if delta_ltp is None or abs(delta_oi_lots) < min_oi_lots:
        return "OI_FLAT"
    if abs(delta_ltp) < min_ltp_pts:
        return "OI_FLAT"
    if delta_ltp > 0 and delta_oi_lots > 0:
        return "LONG_BUILDUP"
    if delta_ltp < 0 and delta_oi_lots > 0:
        return "SHORT_BUILDUP"
    if delta_ltp > 0 and delta_oi_lots < 0:
        return "SHORT_COVERING"
    return "LONG_UNWINDING"


def _classify_scenario(ce_state: str, pe_state: str) -> tuple[str, str]:
    """Map CE + PE 5-strike leg states to (scenario_code, bias)."""
    if ce_state == "OI_FLAT" and pe_state == "OI_FLAT":
        return "OI_QUIET", "NEUTRAL"

    if ce_state == "SHORT_BUILDUP" and pe_state == "SHORT_BUILDUP":
        return "RANGE_WRITING_BOTH_SIDES", "NEUTRAL"

    if ce_state in ("LONG_BUILDUP", "SHORT_COVERING") and pe_state in ("LONG_BUILDUP", "SHORT_COVERING"):
        return "VOLATILE_BOTH_SIDES_ACTIVE", "NEUTRAL"

    if ce_state == "LONG_UNWINDING" and pe_state == "LONG_UNWINDING":
        return "UNWINDING_COOLOFF", "NEUTRAL"

    ce_bull = ce_state in ("LONG_BUILDUP", "SHORT_COVERING")
    pe_bull = pe_state in ("SHORT_BUILDUP", "LONG_UNWINDING")
    ce_bear = ce_state in ("SHORT_BUILDUP", "LONG_UNWINDING")
    pe_bear = pe_state in ("LONG_BUILDUP", "SHORT_COVERING")

    if ce_bull and pe_bull:
        if ce_state == "SHORT_COVERING":
            return "BULLISH_OI_SHORT_COVERING", "BULLISH"
        return "BULLISH_OI_SUPPORT", "BULLISH"
    if pe_state == "SHORT_BUILDUP" and ce_state == "OI_FLAT":
        return "BULLISH_OI_WRITER_SUPPORT", "BULLISH"
    if ce_state == "SHORT_COVERING" and pe_state == "OI_FLAT":
        return "BULLISH_OI_SHORT_COVERING", "BULLISH"
    if ce_state == "LONG_BUILDUP" and pe_state == "OI_FLAT":
        return "BULLISH_OI_SUPPORT", "BULLISH"

    if ce_bear and pe_bear:
        if pe_state == "SHORT_COVERING":
            return "BEARISH_OI_SHORT_COVERING", "BEARISH"
        return "BEARISH_OI_PRESSURE", "BEARISH"
    if ce_state == "SHORT_BUILDUP" and pe_state == "OI_FLAT":
        return "BEARISH_OI_WRITER_RESISTANCE", "BEARISH"
    if pe_state == "SHORT_COVERING" and ce_state == "OI_FLAT":
        return "BEARISH_OI_SHORT_COVERING", "BEARISH"
    if pe_state == "LONG_BUILDUP" and ce_state == "OI_FLAT":
        return "BEARISH_OI_PRESSURE", "BEARISH"

    return "MIXED_OI_CONTEXT", "NEUTRAL"


def _safety_flags() -> dict[str, Any]:
    return {
        "oi_context_status": OI_CONTEXT_STATUS,
        "lot_size_used": NIFTY_LOT_SIZE,
        "used_in_classification": False,
        "used_in_alignment": False,
        "execution_enabled": False,
        "directional_verdict_enabled": False,
    }


def analyze_window_oi_context(
    snapshots: list[dict[str, Any]],
    *,
    tf_label: str,
    bucket_start: str | None,
    bucket_end: str | None,
    atm: float | None,
    selected_expiry: str | None = None,
    strike_step: float = DEFAULT_STRIKE_STEP,
    strike_radius: int = DEFAULT_STRIKE_RADIUS,
    min_oi_lots: float = DEFAULT_MIN_OI_LOTS,
    min_ltp_change_pts: float = DEFAULT_MIN_LTP_CHANGE_PTS,
) -> dict[str, Any]:
    """Compute 5-strike ATM +/- 2 OI buildup context for one completed 3m or 5m bucket."""
    if tf_label == "1m":
        return {
            "status": "EXCLUDED_1M_CADENCE",
            "window_label": tf_label,
            "scenario": "EXCLUDED_1M_CADENCE",
            "bias": "NEUTRAL",
            "hinglish_scenario": tag_oi_scenario("EXCLUDED_1M_CADENCE"),
            **_safety_flags(),
        }

    start_dt = _parse_iso(bucket_start)
    end_dt = _parse_iso(bucket_end)
    atm_val = _num(atm)
    if start_dt is None or end_dt is None or atm_val is None:
        return {
            "status": "NO_OI_DATA",
            "window_label": tf_label,
            "scenario": "NO_OI_DATA",
            "bias": "NEUTRAL",
            "hinglish_scenario": tag_oi_scenario("NO_OI_DATA"),
            **_safety_flags(),
        }

    target_strikes = {
        round(atm_val + offset * strike_step, 2)
        for offset in range(-strike_radius, strike_radius + 1)
    }

    series: dict[tuple[float, str], dict[str, Any]] = {}
    snaps_matched = 0

    for snap in snapshots or []:
        dt = _parse_iso(snap.get("timestamp"))
        if dt is None or dt < start_dt or dt >= end_dt:
            continue
        snaps_matched += 1
        for c in snap.get("contracts") or []:
            if not isinstance(c, dict):
                continue
            if selected_expiry:
                exp = str(c.get("expiry") or "").strip()
                if exp and exp != selected_expiry:
                    continue
            ot = str(c.get("option_type") or "").strip().upper()
            ot = "CE" if ot == "CALL" else ("PE" if ot == "PUT" else ot)
            if ot not in ("CE", "PE"):
                continue
            strike = _num(c.get("strike"))
            if strike is None or round(strike, 2) not in target_strikes:
                continue
            ltp = _num(c.get("ltp"))
            oi = _extract_oi(c)
            if ltp is None or oi is None:
                continue

            key = (round(strike, 2), ot)
            rec = series.get(key)
            if rec is None:
                series[key] = {
                    "first_ltp": ltp,
                    "last_ltp": ltp,
                    "first_oi": oi,
                    "last_oi": oi,
                    "oi_updates": 0,
                }
            else:
                if oi != rec["last_oi"]:
                    rec["oi_updates"] += 1
                rec["last_ltp"] = ltp
                rec["last_oi"] = oi

    if not series:
        return {
            "status": "NO_OI_DATA",
            "window_label": tf_label,
            "bucket_start": bucket_start,
            "bucket_end": bucket_end,
            "atm": atm_val,
            "snapshots_in_bucket": snaps_matched,
            "scenario": "NO_OI_DATA",
            "bias": "NEUTRAL",
            "hinglish_scenario": tag_oi_scenario("NO_OI_DATA"),
            **_safety_flags(),
        }

    leg_summary: dict[str, dict[str, Any]] = {}
    total_oi_updates = 0

    for side in ("CE", "PE"):
        side_recs = [rec for (_, ot), rec in series.items() if ot == side]
        if not side_recs:
            leg_summary[side] = {
                "strikes_covered": 0,
                "delta_oi_shares": 0.0,
                "delta_oi_lots": 0.0,
                "avg_ltp_change": None,
                "oi_updates_seen": 0,
                "state": "OI_FLAT",
                "hinglish": tag_oi_leg("OI_FLAT"),
            }
            continue

        d_oi_shares = sum(r["last_oi"] - r["first_oi"] for r in side_recs)
        d_oi_lots = round(d_oi_shares / NIFTY_LOT_SIZE, 1)
        avg_ltp_d = round(sum(r["last_ltp"] - r["first_ltp"] for r in side_recs) / len(side_recs), 2)
        updates = sum(r["oi_updates"] for r in side_recs)
        total_oi_updates += updates

        leg_state = _classify_leg(
            avg_ltp_d,
            d_oi_lots,
            min_oi_lots=min_oi_lots,
            min_ltp_pts=min_ltp_change_pts,
        )
        leg_summary[side] = {
            "strikes_covered": len(side_recs),
            "delta_oi_shares": round(d_oi_shares, 2),
            "delta_oi_lots": d_oi_lots,
            "avg_ltp_change": avg_ltp_d,
            "oi_updates_seen": updates,
            "state": leg_state,
            "hinglish": tag_oi_leg(leg_state),
        }

    scenario, bias = _classify_scenario(leg_summary["CE"]["state"], leg_summary["PE"]["state"])
    net_pe_minus_ce_lots = round(
        leg_summary["PE"]["delta_oi_lots"] - leg_summary["CE"]["delta_oi_lots"], 1
    )

    return {
        "status": "OK",
        "window_label": tf_label,
        "bucket_start": bucket_start,
        "bucket_end": bucket_end,
        "atm": atm_val,
        "snapshots_in_bucket": snaps_matched,
        "oi_updates_seen": total_oi_updates,
        "ce": leg_summary["CE"],
        "pe": leg_summary["PE"],
        "net_pe_minus_ce_lots": net_pe_minus_ce_lots,
        "scenario": scenario,
        "bias": bias,
        "hinglish_scenario": tag_oi_scenario(scenario),
        **_safety_flags(),
    }


def analyze_timeframes_oi_context(
    snapshots: list[dict[str, Any]],
    *,
    aggregated_timeframes: dict[str, Any],
    breadth_timeframes: dict[str, Any],
    selected_expiry: str | None = None,
) -> dict[str, Any]:
    """Run read-only OI context across 5m, 3m (active) and 1m (explicitly excluded)."""
    # Pre-slice snapshots once to the union of 5m & 3m completed bucket ranges
    active_bounds: list[tuple[datetime, datetime]] = []
    for tf in ("5m", "3m"):
        agg_lc = (aggregated_timeframes.get(tf) or {}).get("latest_completed_bucket") or {}
        s_dt = _parse_iso(agg_lc.get("bucket_start"))
        e_dt = _parse_iso(agg_lc.get("bucket_end"))
        if s_dt is not None and e_dt is not None:
            active_bounds.append((s_dt, e_dt))

    if active_bounds and snapshots:
        min_start = min(b[0] for b in active_bounds)
        max_end = max(b[1] for b in active_bounds)
        sliced_snaps = [
            snap
            for snap in snapshots
            if (dt := _parse_iso(snap.get("timestamp"))) is not None and min_start <= dt < max_end
        ]
    else:
        sliced_snaps = []

    tf_results: dict[str, Any] = {}
    for tf in ("5m", "3m", "1m"):
        agg_lc = (aggregated_timeframes.get(tf) or {}).get("latest_completed_bucket") or {}
        br_lc = (breadth_timeframes.get(tf) or {}).get("latest_completed") or {}
        atm = br_lc.get("atm")
        if atm is None:
            spot_close = _num((agg_lc.get("spot") or {}).get("close"))
            if spot_close is not None:
                atm = round(spot_close / DEFAULT_STRIKE_STEP) * DEFAULT_STRIKE_STEP

        tf_results[tf] = analyze_window_oi_context(
            sliced_snaps if tf != "1m" else [],
            tf_label=tf,
            bucket_start=agg_lc.get("bucket_start"),
            bucket_end=agg_lc.get("bucket_end"),
            atm=atm,
            selected_expiry=selected_expiry,
        )

    return {
        "status": "OK",
        "selected_expiry": selected_expiry,
        "timeframes": tf_results,
        **_safety_flags(),
    }
