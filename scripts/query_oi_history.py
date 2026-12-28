#!/usr/bin/env python3
"""Read-only point-in-time OI & buildup reviewer over data/oi_history/*.sqlite."""

from __future__ import annotations

import argparse
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

IST = timezone(timedelta(hours=5, minutes=30))
LOT_SIZE = 65


def parse_target_ist(trade_date: str, ist_time: str) -> datetime:
    t_str = ist_time.strip()
    if len(t_str.split(":")) == 2:
        t_str = f"{t_str}:00"
    return datetime.strptime(f"{trade_date.strip()} {t_str}", "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST)


def classify_buildup(
    opt_type: str,
    ltp_chg: float | None,
    oi_chg_lots: float | None,
    *,
    min_lots: float = 150.0,
    min_ltp: float = 0.5,
) -> tuple[str, str]:
    if ltp_chg is None or oi_chg_lots is None or abs(oi_chg_lots) < min_lots or abs(ltp_chg) < min_ltp:
        return "OI_FLAT", "OI Shant"
    if ltp_chg > 0 and oi_chg_lots > 0:
        return "LONG_BUILDUP", "Long Buildup (Fresh Buying)"
    if ltp_chg < 0 and oi_chg_lots > 0:
        return "SHORT_BUILDUP", "Short Buildup (Fresh Writing)"
    if ltp_chg > 0 and oi_chg_lots < 0:
        return "SHORT_COVERING", "Short Covering (Writers Exit)"
    return "LONG_UNWINDING", "Long Unwinding (Exit)"


def _delta_bar(conn: sqlite3.Connection, expiry: str, bucket_ist: str, lookback_min: int) -> dict[tuple[float, str], tuple[float | None, float | None]]:
    target_dt = datetime.strptime(bucket_ist[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST)
    ref_dt = target_dt - timedelta(minutes=lookback_min)
    ref_str = ref_dt.strftime("%Y-%m-%d %H:%M:%S IST")

    row = conn.execute(
        """
        SELECT bucket_start_ist
        FROM oi_minute_bars
        WHERE expiry = ? AND bucket_start_ist <= ?
        ORDER BY bucket_start_ist DESC
        LIMIT 1
        """,
        (expiry, ref_str),
    ).fetchone()
    if not row:
        return {}
    matched_ref = row[0]
    rows = conn.execute(
        """
        SELECT strike, option_type, ltp_close, oi_close_shares
        FROM oi_minute_bars
        WHERE expiry = ? AND bucket_start_ist = ?
        """,
        (expiry, matched_ref),
    ).fetchall()
    return {
        (float(strike), str(opt_type)): (
            float(ltp_close) if ltp_close is not None else None,
            float(oi_close_shares) if oi_close_shares is not None else None,
        )
        for strike, opt_type, ltp_close, oi_close_shares in rows
    }


def review_at_time(
    *,
    db_path: Path,
    trade_date: str,
    ist_time: str,
    expiry: str | None = None,
    strikes_around_atm: int = 3,
    show_timeline: bool = False,
) -> str:
    target_dt = parse_target_ist(trade_date, ist_time)
    cutoff_str = target_dt.strftime("%Y-%m-%d %H:%M:%S IST")

    conn = sqlite3.connect(f"file:{db_path.resolve()}?mode=ro", uri=True)
    try:
        if expiry is None:
            exp_row = conn.execute(
                """
                SELECT expiry
                FROM oi_minute_bars
                WHERE trade_date_ist = ? AND bucket_start_ist <= ?
                GROUP BY expiry
                ORDER BY COUNT(*) DESC, expiry ASC
                LIMIT 1
                """,
                (trade_date, cutoff_str),
            ).fetchone()
            if not exp_row:
                return f"No OI data found on {trade_date} at or before {cutoff_str}."
            expiry = str(exp_row[0])

        bucket_row = conn.execute(
            """
            SELECT bucket_start_ist, MAX(spot_close)
            FROM oi_minute_bars
            WHERE trade_date_ist = ? AND expiry = ? AND bucket_start_ist <= ?
            GROUP BY bucket_start_ist
            ORDER BY bucket_start_ist DESC
            LIMIT 1
            """,
            (trade_date, expiry, cutoff_str),
        ).fetchone()
        if not bucket_row:
            return f"No bucket for expiry {expiry} at or before {cutoff_str}."

        matched_bucket, spot_close = str(bucket_row[0]), bucket_row[1]
        spot_val = float(spot_close) if spot_close is not None else None
        atm = round(spot_val / 50.0) * 50.0 if spot_val is not None else None

        bars = conn.execute(
            """
            SELECT strike, option_type, ltp_close, oi_close_shares, oi_delta_lots
            FROM oi_minute_bars
            WHERE trade_date_ist = ? AND expiry = ? AND bucket_start_ist = ?
            ORDER BY strike ASC, option_type ASC
            """,
            (trade_date, expiry, matched_bucket),
        ).fetchall()

        ref_3m = _delta_bar(conn, expiry, matched_bucket, 3)
        ref_5m = _delta_bar(conn, expiry, matched_bucket, 5)

        timeline_rows: list[tuple[Any, ...]] = []
        if show_timeline:
            timeline_rows = conn.execute(
                """
                SELECT
                    bucket_start_ist,
                    ROUND(MAX(spot_close), 1) AS spot,
                    ROUND(SUM(CASE WHEN option_type='CE' THEN oi_close_shares ELSE 0 END) / ?, 0) AS ce_lots,
                    ROUND(SUM(CASE WHEN option_type='PE' THEN oi_close_shares ELSE 0 END) / ?, 0) AS pe_lots,
                    ROUND(SUM(CASE WHEN option_type='CE' THEN COALESCE(oi_delta_lots, 0) ELSE 0 END), 0) AS ce_1m_lots,
                    ROUND(SUM(CASE WHEN option_type='PE' THEN COALESCE(oi_delta_lots, 0) ELSE 0 END), 0) AS pe_1m_lots
                FROM oi_minute_bars
                WHERE trade_date_ist = ? AND expiry = ? AND bucket_start_ist <= ?
                GROUP BY bucket_start_ist
                ORDER BY bucket_start_ist DESC
                LIMIT 12
                """,
                (LOT_SIZE, LOT_SIZE, trade_date, expiry, matched_bucket),
            ).fetchall()
    finally:
        conn.close()

    by_strike: dict[float, dict[str, tuple[float | None, float | None, float | None]]] = {}
    tot_ce_oi = 0.0
    tot_pe_oi = 0.0
    max_ce_wall = (None, -1.0)
    max_pe_wall = (None, -1.0)

    for strike, opt_type, ltp, oi_sh, d_1m in bars:
        s = float(strike)
        ot = str(opt_type)
        ltp_v = float(ltp) if ltp is not None else None
        oi_v = float(oi_sh) if oi_sh is not None else None
        d1_v = float(d_1m) if d_1m is not None else None
        by_strike.setdefault(s, {})[ot] = (ltp_v, oi_v, d1_v)

        if oi_v is not None:
            lots = oi_v / LOT_SIZE
            if ot == "CE":
                tot_ce_oi += lots
                if lots > max_ce_wall[1]:
                    max_ce_wall = (s, lots)
            elif ot == "PE":
                tot_pe_oi += lots
                if lots > max_pe_wall[1]:
                    max_pe_wall = (s, lots)

    pcr = (tot_pe_oi / tot_ce_oi) if tot_ce_oi > 0 else None
    lines = [
        f"OI REVIEW · {matched_bucket} (Requested: {cutoff_str}) · Expiry: {expiry}",
        f"Spot: {spot_val if spot_val is not None else '--'} | ATM: {int(atm) if atm is not None else '--'} | "
        f"Total CE/PE Lots: {tot_ce_oi:,.0f} / {tot_pe_oi:,.0f} | PCR: {f'{pcr:.2f}' if pcr else '--'}",
        f"Walls: Max PE (Support) = {int(max_pe_wall[0]) if max_pe_wall[0] else '--'} ({max_pe_wall[1]:,.0f} lots) | "
        f"Max CE (Resistance) = {int(max_ce_wall[0]) if max_ce_wall[0] else '--'} ({max_ce_wall[1]:,.0f} lots)",
        "",
        f"{'STRIKE':>7} | {'CE LTP':>7} {'CE OI(L)':>9} {'5mΔ(L)':>8} {'CE Buildup':<26} | "
        f"{'PE LTP':>7} {'PE OI(L)':>9} {'5mΔ(L)':>8} {'PE Buildup':<26}",
        "-" * 124,
    ]

    candidate_strikes = sorted(by_strike.keys())
    if atm is not None:
        lo = atm - strikes_around_atm * 50.0
        hi = atm + strikes_around_atm * 50.0
        candidate_strikes = [s for s in candidate_strikes if lo <= s <= hi]

    for s in candidate_strikes:
        ce_ltp, ce_oi, _ = by_strike[s].get("CE", (None, None, None))
        pe_ltp, pe_oi, _ = by_strike[s].get("PE", (None, None, None))

        def fmt_side(side: str, ltp_v: float | None, oi_v: float | None) -> str:
            ref5_ltp, ref5_oi = ref_5m.get((s, side), (None, None))
            ref3_ltp, ref3_oi = ref_3m.get((s, side), (None, None))
            oi_lots = (oi_v / LOT_SIZE) if oi_v is not None else None
            d5_lots = ((oi_v - ref5_oi) / LOT_SIZE) if (oi_v is not None and ref5_oi is not None) else None
            ltp5 = (ltp_v - ref5_ltp) if (ltp_v is not None and ref5_ltp is not None) else None
            _, tag = classify_buildup(side, ltp5, d5_lots)
            if ltp5 is None and ref3_ltp is not None and ltp_v is not None:
                d3_lots = ((oi_v - ref3_oi) / LOT_SIZE) if (oi_v is not None and ref3_oi is not None) else None
                _, tag = classify_buildup(side, ltp_v - ref3_ltp, d3_lots)
            ltp_s = f"{ltp_v:7.2f}" if ltp_v is not None else "     --"
            oi_s = f"{oi_lots:9,.0f}" if oi_lots is not None else "       --"
            d5_s = f"{d5_lots:+8,.0f}" if d5_lots is not None else "      --"
            return f"{ltp_s} {oi_s} {d5_s} {tag:<26}"

        mark = "*" if atm is not None and s == atm else " "
        lines.append(
            f"{mark}{int(s):6d} | {fmt_side('CE', ce_ltp, ce_oi)} | {fmt_side('PE', pe_ltp, pe_oi)}"
        )

    if timeline_rows:
        lines.extend([
            "",
            "Last 12 Minutes (Newest -> Oldest, Total Chain Lots):",
            f"{'TIME (IST)':<23} | {'SPOT':>8} | {'CE LOTS':>9} | {'PE LOTS':>9} | {'1m CEΔ':>8} | {'1m PEΔ':>8}",
            "-" * 79,
        ])
        for b_ist, sp, ce_l, pe_l, d_ce, d_pe in timeline_rows:
            lines.append(
                f"{str(b_ist):<23} | {float(sp or 0):8.1f} | {float(ce_l or 0):9,.0f} | "
                f"{float(pe_l or 0):9,.0f} | {float(d_ce or 0):+8,.0f} | {float(d_pe or 0):+8,.0f}"
            )

    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Review OI & buildup at any IST time from compact archive")
    parser.add_argument("--date", default="2026-12-28", help="Trade date YYYY-MM-DD")
    parser.add_argument("--time", required=True, help="IST time HH:MM or HH:MM:SS")
    parser.add_argument("--expiry", default=None, help="Optional expiry override")
    parser.add_argument("--strikes", type=int, default=3, help="Strikes around ATM to display")
    parser.add_argument("--timeline", action="store_true", help="Show last 12 minutes OI progression")
    parser.add_argument("--db", type=Path, default=None, help="Explicit archive SQLite path")
    args = parser.parse_args()

    db_path = args.db or Path(f"data/oi_history/oi_history_{args.date}.sqlite")
    print(
        review_at_time(
            db_path=db_path,
            trade_date=args.date,
            ist_time=args.time,
            expiry=args.expiry,
            strikes_around_atm=args.strikes,
            show_timeline=args.timeline,
        )
    )


if __name__ == "__main__":
    main()
