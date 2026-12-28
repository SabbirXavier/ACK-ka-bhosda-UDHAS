"""Step 18A: Fast Point-in-Time Direction Inspector (Price Brain + OI + OI Change + LTP).

- Zero future lookahead: strictly loads snapshots <= selected IST timestamp.
- Fast on multi-GB SQLite DBs via O(log N) primary-key binary search on id.
- Auto-routes between live market_brain.db and backups/market_brain_YYYY-MM-DD.db.
- Strictly read-only (no execution, no DB writes).
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import database.db as db
from intelligence.oi_context_engine import NIFTY_LOT_SIZE
from intelligence.sprint2_api import build_sprint2_intelligence

IST = timezone(timedelta(hours=5, minutes=30))
_BACKUP_DB_RE = re.compile(r"market_brain_(\d{4}-\d{2}-\d{2})\.db$")


def _parse_iso_utc(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(str(ts).strip().replace("Z", "+00:00"))
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    except ValueError:
        return None


def _num(val: Any) -> float | None:
    if val is None:
        return None
    try:
        v = float(val)
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def format_ist_moment(ts: str | datetime | None) -> str:
    dt = ts if isinstance(ts, datetime) else _parse_iso_utc(ts)
    if dt is None:
        return "--"
    return dt.astimezone(IST).strftime("%d %b %Y · %H:%M:%S IST")


def format_bar_range_ist(start_iso: str | None, end_iso: str | None) -> str:
    s_dt = _parse_iso_utc(start_iso)
    e_dt = _parse_iso_utc(end_iso)
    if s_dt is None or e_dt is None:
        return "--"
    s_ist = s_dt.astimezone(IST)
    e_ist = e_dt.astimezone(IST)
    return f"{s_ist.strftime('%d %b %Y')} · {s_ist.strftime('%H:%M')}–{e_ist.strftime('%H:%M')} IST"


def parse_ist_datetime(trade_date: str, ist_time: str) -> datetime:
    """Parse YYYY-MM-DD + HH:MM[:SS] (IST) into timezone-aware UTC datetime."""
    d_str = str(trade_date).strip()
    t_str = str(ist_time).strip()
    if len(t_str.split(":")) == 2:
        t_str = f"{t_str}:00"
    dt_ist = datetime.strptime(f"{d_str} {t_str}", "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST)
    return dt_ist.astimezone(timezone.utc)


def _extract_spot(spot_col: Any, md: dict[str, Any]) -> float | None:
    v = _num(spot_col)
    if v is not None and v > 0:
        return v
    quotes = md.get("quotes") if isinstance(md, dict) else None
    items = list(quotes.values()) if isinstance(quotes, dict) else (quotes if isinstance(quotes, list) else [])
    for q in items:
        if not isinstance(q, dict):
            continue
        for k in ("ltp", "last_price", "spot", "close", "price"):
            num = _num(q.get(k))
            if num is not None and num > 0:
                return num
    return None


def _normalize_db_row(rid: int, ts_str: str, spot_col: Any, row_expiry: Any, raw_md: str) -> dict[str, Any] | None:
    try:
        md = json.loads(raw_md) if isinstance(raw_md, str) else (raw_md or {})
    except json.JSONDecodeError:
        return None
    if not isinstance(md, dict):
        return None

    spot = _extract_spot(spot_col, md)
    oc = md.get("option_chain") or []
    raw_contracts = list(oc.values()) if isinstance(oc, dict) else (oc if isinstance(oc, list) else [])

    contracts: list[dict[str, Any]] = []
    for c in raw_contracts:
        if not isinstance(c, dict):
            continue
        ot = str(c.get("option_type") or "").strip().upper()
        ot = "CE" if ot == "CALL" else ("PE" if ot == "PUT" else ot)
        if ot not in ("CE", "PE"):
            continue
        strike = _num(c.get("strike"))
        ltp = _num(c.get("ltp"))
        if strike is None or ltp is None:
            continue
        oi = None
        for ok in ("open_interest", "oi", "current_oi", "openInterest"):
            oi = _num(c.get(ok))
            if oi is not None:
                break
        contracts.append({
            "strike": strike,
            "option_type": ot,
            "expiry": c.get("expiry") or row_expiry,
            "ltp": ltp,
            "open_interest": oi,
        })

    return {
        "id": rid,
        "timestamp": ts_str,
        "underlying": "NIFTY",
        "spot": spot,
        "contracts": contracts,
    }


def _open_ro(db_path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{db_path.resolve()}?mode=ro", uri=True)


def _row_at_or_after(conn: sqlite3.Connection, underlying: str, start_id: int) -> tuple[int, float, str] | None:
    row = conn.execute(
        "SELECT id, timestamp FROM market_snapshots WHERE underlying = ? AND id >= ? ORDER BY id ASC LIMIT 1",
        (underlying, start_id),
    ).fetchone()
    if not row:
        return None
    dt = _parse_iso_utc(row[1])
    if dt is None:
        return None
    return int(row[0]), dt.timestamp(), str(row[1])


def _binary_search_id_le(
    conn: sqlite3.Connection,
    underlying: str,
    target_epoch: float,
) -> int | None:
    """Find largest snapshot id with timestamp <= target_epoch in O(log N) PK lookups."""
    bounds = conn.execute(
        "SELECT MIN(id), MAX(id) FROM market_snapshots WHERE underlying = ?",
        (underlying,),
    ).fetchone()
    if not bounds or bounds[0] is None or bounds[1] is None:
        return None

    lo, hi = int(bounds[0]), int(bounds[1])
    first = _row_at_or_after(conn, underlying, lo)
    if first is None or first[1] > target_epoch:
        return None

    best_id = first[0]
    while lo <= hi:
        mid = (lo + hi) // 2
        probe = _row_at_or_after(conn, underlying, mid)
        if probe is None:
            hi = mid - 1
            continue
        pid, p_ep, _ = probe
        if p_ep <= target_epoch:
            best_id = pid
            lo = pid + 1
        else:
            hi = mid - 1
    return best_id


def _discover_dates_in_db(db_path: Path, underlying: str = "NIFTY") -> list[str]:
    """Discover distinct IST trade dates in a DB using O(D log N) jumps (fast on GB DBs)."""
    if not db_path.exists():
        return []
    dates: list[str] = []
    try:
        conn = _open_ro(db_path)
    except sqlite3.Error:
        return []

    try:
        bounds = conn.execute(
            "SELECT MIN(id), MAX(id) FROM market_snapshots WHERE underlying = ?",
            (underlying,),
        ).fetchone()
        if not bounds or bounds[0] is None:
            return []
        cur_id, max_id = int(bounds[0]), int(bounds[1])
        guard = 0
        while cur_id <= max_id and guard < 120:
            guard += 1
            probe = _row_at_or_after(conn, underlying, cur_id)
            if probe is None:
                break
            pid, p_ep, _ = probe
            ist_day = datetime.fromtimestamp(p_ep, tz=timezone.utc).astimezone(IST).strftime("%Y-%m-%d")
            if ist_day not in dates:
                dates.append(ist_day)
            # Jump past end of this IST day (23:59:59 IST)
            day_end_utc = parse_ist_datetime(ist_day, "23:59:59").timestamp()
            last_of_day = _binary_search_id_le(conn, underlying, day_end_utc)
            if last_of_day is None or last_of_day < pid:
                break
            cur_id = last_of_day + 1
    finally:
        conn.close()
    return dates


def list_available_dates(
    *,
    primary_db: str | Path | None = None,
    backups_dir: str | Path = "backups",
    underlying: str = "NIFTY",
) -> list[dict[str, str]]:
    """List available trade dates across live DB and backup DBs (newest first)."""
    date_sources: dict[str, str] = {}
    p_db = Path(primary_db) if primary_db is not None else Path(db.DATABASE_PATH)

    for d in _discover_dates_in_db(p_db, underlying=underlying):
        date_sources[d] = str(p_db)

    b_dir = Path(backups_dir)
    if b_dir.exists():
        for f in sorted(b_dir.glob("market_brain_*.db")):
            m = _BACKUP_DB_RE.match(f.name)
            if m and m.group(1) not in date_sources:
                date_sources[m.group(1)] = str(f)

    return [
        {"date": d, "source_db": date_sources[d]}
        for d in sorted(date_sources.keys(), reverse=True)
    ]


def _candidate_dbs_for_date(
    trade_date: str,
    primary_db: str | Path | None = None,
    backups_dir: str | Path = "backups",
) -> list[Path]:
    cands: list[Path] = []
    p_db = Path(primary_db) if primary_db is not None else Path(db.DATABASE_PATH)
    if p_db.exists():
        cands.append(p_db)
    b_db = Path(backups_dir) / f"market_brain_{trade_date}.db"
    if b_db.exists() and b_db.resolve() != (p_db.resolve() if p_db.exists() else None):
        cands.append(b_db)
    return cands


def load_snapshots_at_time(
    *,
    trade_date: str,
    ist_time: str,
    underlying: str = "NIFTY",
    lookback_minutes: int = 30,
    max_rows: int = 1500,
    primary_db: str | Path | None = None,
    backups_dir: str | Path = "backups",
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Load strictly <= target_utc snapshots for trade_date & ist_time (zero lookahead)."""
    target_utc = parse_ist_datetime(trade_date, ist_time)
    target_epoch = target_utc.timestamp()
    day_start_epoch = parse_ist_datetime(trade_date, "09:00:00").timestamp()
    window_start_epoch = max(day_start_epoch, target_epoch - lookback_minutes * 60)

    for db_path in _candidate_dbs_for_date(trade_date, primary_db=primary_db, backups_dir=backups_dir):
        conn = _open_ro(db_path)
        try:
            target_id = _binary_search_id_le(conn, underlying, target_epoch)
            if target_id is None:
                continue
            rows = conn.execute(
                """
                SELECT id, timestamp, spot_price, expiry, market_data
                FROM market_snapshots
                WHERE underlying = ? AND id <= ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (underlying, target_id, max_rows),
            ).fetchall()
        finally:
            conn.close()

        snaps: list[dict[str, Any]] = []
        for rid, ts_str, spot_col, row_exp, raw_md in rows:
            dt = _parse_iso_utc(ts_str)
            if dt is None:
                continue
            ep = dt.timestamp()
            if ep > target_epoch:
                continue
            if ep < window_start_epoch:
                break
            norm = _normalize_db_row(int(rid), str(ts_str), spot_col, row_exp, raw_md)
            if norm is not None:
                snaps.append(norm)

        snaps.reverse()
        if snaps:
            last_dt = _parse_iso_utc(snaps[-1]["timestamp"])
            gap_s = round(target_epoch - last_dt.timestamp(), 2) if last_dt else None
            # Only accept this DB if its latest snapshot is on the requested trade_date
            if last_dt and last_dt.astimezone(IST).strftime("%Y-%m-%d") == trade_date:
                return snaps, {
                    "source_db": str(db_path),
                    "target_utc": target_utc,
                    "target_ist_label": format_ist_moment(target_utc),
                    "matched_timestamp": snaps[-1]["timestamp"],
                    "matched_ist_label": format_ist_moment(snaps[-1]["timestamp"]),
                    "snapshot_gap_seconds": gap_s,
                    "snapshots_loaded": len(snaps),
                }

    return [], {
        "source_db": None,
        "target_utc": target_utc,
        "target_ist_label": format_ist_moment(target_utc),
        "matched_timestamp": None,
        "matched_ist_label": "--",
        "snapshot_gap_seconds": None,
        "snapshots_loaded": 0,
    }


def _find_reference_snapshot(
    snaps: list[dict[str, Any]],
    target_epoch: float,
    lookback_sec: int,
    tolerance_sec: int = 75,
) -> dict[str, Any] | None:
    ideal = target_epoch - lookback_sec
    best_snap = None
    best_diff = tolerance_sec + 1.0
    for s in snaps:
        dt = _parse_iso_utc(s.get("timestamp"))
        if dt is None:
            continue
        diff = abs(dt.timestamp() - ideal)
        if diff < best_diff:
            best_diff = diff
            best_snap = s
    return best_snap


def _index_contracts(snap: dict[str, Any] | None, selected_expiry: str | None) -> dict[tuple[float, str], dict[str, Any]]:
    if not snap:
        return {}
    out: dict[tuple[float, str], dict[str, Any]] = {}
    for c in snap.get("contracts") or []:
        if selected_expiry:
            exp = str(c.get("expiry") or "").strip()
            if exp and exp != selected_expiry:
                continue
        strike = _num(c.get("strike"))
        ot = str(c.get("option_type") or "").upper()
        if strike is None or ot not in ("CE", "PE"):
            continue
        out[(round(strike, 2), ot)] = c
    return out


def build_moment_strike_matrix(
    snaps: list[dict[str, Any]],
    *,
    selected_expiry: str | None = None,
    strike_step: float = 50.0,
    strike_radius: int = 2,
) -> dict[str, Any]:
    """Build exact ATM +/- 2 LTP, Total OI (Lots), and 3m/5m OI+LTP Change at the moment."""
    if not snaps:
        return {"status": "NO_DATA", "rows": []}

    latest = snaps[-1]
    latest_dt = _parse_iso_utc(latest.get("timestamp"))
    spot = _num(latest.get("spot"))
    if latest_dt is None or spot is None:
        return {"status": "NO_DATA", "rows": []}

    atm = round(spot / strike_step) * strike_step
    strikes = [round(atm + i * strike_step, 2) for i in range(-strike_radius, strike_radius + 1)]

    ref_5m = _find_reference_snapshot(snaps, latest_dt.timestamp(), 300)
    ref_3m = _find_reference_snapshot(snaps, latest_dt.timestamp(), 180)

    cur_map = _index_contracts(latest, selected_expiry)
    m5_map = _index_contracts(ref_5m, selected_expiry)
    m3_map = _index_contracts(ref_3m, selected_expiry)

    rows: list[dict[str, Any]] = []
    tot_ce_lots = 0.0
    tot_pe_lots = 0.0
    chg5_ce_lots = 0.0
    chg5_pe_lots = 0.0
    chg3_ce_lots = 0.0
    chg3_pe_lots = 0.0
    max_ce = (None, -1.0)
    max_pe = (None, -1.0)

    for st in strikes:
        row: dict[str, Any] = {"strike": st, "is_atm": st == atm}
        for side in ("CE", "PE"):
            cur = cur_map.get((st, side))
            r5 = m5_map.get((st, side))
            r3 = m3_map.get((st, side))
            if not cur:
                row[side] = None
                continue

            ltp = _num(cur.get("ltp"))
            oi_sh = _num(cur.get("open_interest"))
            oi_lots = round(oi_sh / NIFTY_LOT_SIZE, 1) if oi_sh is not None else None

            ltp_5m = round(ltp - _num(r5.get("ltp")), 2) if (ltp is not None and r5 and _num(r5.get("ltp")) is not None) else None
            ltp_3m = round(ltp - _num(r3.get("ltp")), 2) if (ltp is not None and r3 and _num(r3.get("ltp")) is not None) else None

            oi5_lots = (
                round((oi_sh - _num(r5.get("open_interest"))) / NIFTY_LOT_SIZE, 1)
                if (oi_sh is not None and r5 and _num(r5.get("open_interest")) is not None)
                else None
            )
            oi3_lots = (
                round((oi_sh - _num(r3.get("open_interest"))) / NIFTY_LOT_SIZE, 1)
                if (oi_sh is not None and r3 and _num(r3.get("open_interest")) is not None)
                else None
            )

            row[side] = {
                "ltp": ltp,
                "ltp_chg_3m": ltp_3m,
                "ltp_chg_5m": ltp_5m,
                "oi_lots": oi_lots,
                "oi_chg_3m_lots": oi3_lots,
                "oi_chg_5m_lots": oi5_lots,
            }

            if oi_lots is not None:
                if side == "CE":
                    tot_ce_lots += oi_lots
                    if oi_lots > max_ce[1]:
                        max_ce = (st, oi_lots)
                else:
                    tot_pe_lots += oi_lots
                    if oi_lots > max_pe[1]:
                        max_pe = (st, oi_lots)

            if oi5_lots is not None:
                if side == "CE":
                    chg5_ce_lots += oi5_lots
                else:
                    chg5_pe_lots += oi5_lots

            if oi3_lots is not None:
                if side == "CE":
                    chg3_ce_lots += oi3_lots
                else:
                    chg3_pe_lots += oi3_lots

        rows.append(row)

    spot_5m = round(spot - _num(ref_5m.get("spot")), 2) if (ref_5m and _num(ref_5m.get("spot")) is not None) else None
    spot_3m = round(spot - _num(ref_3m.get("spot")), 2) if (ref_3m and _num(ref_3m.get("spot")) is not None) else None
    pcr_atm5 = round(tot_pe_lots / tot_ce_lots, 2) if tot_ce_lots > 0 else None

    return {
        "status": "OK",
        "spot": round(spot, 2),
        "spot_chg_3m": spot_3m,
        "spot_chg_5m": spot_5m,
        "atm": atm,
        "total_ce_oi_lots": round(tot_ce_lots, 1),
        "total_pe_oi_lots": round(tot_pe_lots, 1),
        "pcr_atm5": pcr_atm5,
        "oi_chg_5m_ce_lots": round(chg5_ce_lots, 1),
        "oi_chg_5m_pe_lots": round(chg5_pe_lots, 1),
        "oi_chg_3m_ce_lots": round(chg3_ce_lots, 1),
        "oi_chg_3m_pe_lots": round(chg3_pe_lots, 1),
        "max_ce_oi_strike": max_ce[0],
        "max_pe_oi_strike": max_pe[0],
        "rows": rows,
    }


def build_combined_moment_read(
    mtf_alignment: dict[str, Any] | None,
    timeframes: dict[str, Any],
    strike_matrix: dict[str, Any],
) -> dict[str, Any]:
    """Combine Market Brain MTF price logic + 5m/3m OI & OI Change + LTP into one easy Hinglish read."""
    al = (mtf_alignment or {}).get("alignment") or {}
    state = str(al.get("state") or "")
    price_bias = str(al.get("dominant_bias") or "NEUTRAL").upper()
    mtf_hinglish = al.get("hinglish_state") or state or "--"

    oi5 = ((timeframes.get("5m") or {}).get("latest_completed") or {}).get("oi_context") or {}
    oi3 = ((timeframes.get("3m") or {}).get("latest_completed") or {}).get("oi_context") or {}

    oi5_bias = str(oi5.get("bias") or "NEUTRAL").upper() if oi5.get("status") == "OK" else "NEUTRAL"
    oi3_bias = str(oi3.get("bias") or "NEUTRAL").upper() if oi3.get("status") == "OK" else "NEUTRAL"
    oi_bias = oi5_bias if oi5_bias != "NEUTRAL" else oi3_bias
    oi_text = oi5.get("hinglish_scenario") if oi5.get("status") == "OK" else (oi3.get("hinglish_scenario") or "OI Shant Hai")

    is_trap = "DIVERGENCE" in state
    is_range = state == "MULTI_TF_RANGE_COMPRESSION" or oi5.get("scenario") == "RANGE_WRITING_BOTH_SIDES"

    if is_trap:
        badge, sync = "TRAP", "TRAP"
        headline = "Trap Risk · Price Aur Option Sath Nahi Chal Rahe (Savdhaan)"
    elif price_bias == "BULLISH":
        if oi_bias == "BULLISH":
            badge, sync = "UP", "SYNCED"
            headline = "Tezi Strong · Price Brain Aur OI Dono Upar Hain"
        elif oi_bias == "BEARISH":
            badge, sync = "MIXED", "CONFLICT"
            headline = "Savdhaan Tezi · Price Upar Par OI Dabav Ban Raha"
        else:
            badge, sync = "UP", "PRICE_ONLY"
            headline = "Tezi (Price Lead) · Price Upar Hai, OI Abhi Shant"
    elif price_bias == "BEARISH":
        if oi_bias == "BEARISH":
            badge, sync = "DOWN", "SYNCED"
            headline = "Mandi Strong · Price Brain Aur OI Dono Neeche Hain"
        elif oi_bias == "BULLISH":
            badge, sync = "MIXED", "CONFLICT"
            headline = "Savdhaan Mandi · Price Neeche Par OI Support Ban Raha"
        else:
            badge, sync = "DOWN", "PRICE_ONLY"
            headline = "Mandi (Price Lead) · Price Neeche Hai, OI Abhi Shant"
    elif is_range:
        badge, sync = "SIDEWAYS", "NEUTRAL"
        headline = "Sideways / Phasega · Dono Side Selling Ya Option Gal Raha"
    elif oi_bias == "BULLISH":
        badge, sync = "MIXED", "OI_EARLY"
        headline = "Price Abhi Ruka Hai · Par OI Me Neeche Support Ban Raha"
    elif oi_bias == "BEARISH":
        badge, sync = "MIXED", "OI_EARLY"
        headline = "Price Abhi Ruka Hai · Par OI Me Upar Rukawat Ban Rahi"
    else:
        badge, sync = "SIDEWAYS", "NEUTRAL"
        headline = "Koi Pakki Disha Nahi · Side Raho"

    pcr = strike_matrix.get("pcr_atm5")
    sup = strike_matrix.get("max_pe_oi_strike")
    res = strike_matrix.get("max_ce_oi_strike")
    sup_txt = str(int(sup)) if sup is not None else "--"
    res_txt = str(int(res)) if res is not None else "--"
    pcr_txt = f"{pcr:.2f}" if isinstance(pcr, (int, float)) else "--"

    return {
        "badge": badge,
        "sync_status": sync,
        "price_bias": price_bias,
        "oi_bias": oi_bias,
        "hinglish_headline": headline,
        "hinglish_mtf": mtf_hinglish,
        "hinglish_oi": oi_text,
        "levels_summary": f"Support Wall (Max PE OI): {sup_txt} · Resistance Wall (Max CE OI): {res_txt} · ATM5 PCR: {pcr_txt}",
        "execution_enabled": False,
        "directional_verdict_enabled": False,
    }


def _fmt_indian_oi(oi_shares: float | None) -> str:
    if oi_shares is None:
        return "--"
    if oi_shares >= 1e7:
        return f"{oi_shares / 1e7:.2f} Cr"
    if oi_shares >= 1e5:
        return f"{oi_shares / 1e5:.2f} L"
    return f"{oi_shares / NIFTY_LOT_SIZE:,.0f} lots"


def _side_buildup_label(side: str, oi_pct: float | None, ltp_chg: float | None) -> str:
    if oi_pct is None or ltp_chg is None or abs(oi_pct) < 0.5:
        return "OI Flat / Wait"
    if side == "CE":
        if oi_pct > 0 and ltp_chg > 0:
            return "Call Long Buildup"
        if oi_pct > 0 and ltp_chg <= 0:
            return "Call Short Buildup (Wall)"
        if oi_pct < 0 and ltp_chg > 0:
            return "Call Short Covering (Bullish Fuel)"
        return "Call Long Unwinding"
    else:
        if oi_pct > 0 and ltp_chg > 0:
            return "Put Long Buildup"
        if oi_pct > 0 and ltp_chg <= 0:
            return "Put Short Buildup (Floor)"
        if oi_pct < 0 and ltp_chg > 0:
            return "Put Short Covering (Bearish Fuel)"
        return "Put Long Unwinding"


def build_oi_guide_ladder(
    snaps: list[dict[str, Any]],
    *,
    selected_expiry: str | None = None,
    strike_step: float = 50.0,
    strike_radius: int = 3,
) -> dict[str, Any]:
    """Build screenshot-style ATM +/- 3 OI % ladder + Price-confirms-OI Decision Guide."""
    if not snaps:
        return {"status": "NO_DATA", "rows": [], "logic": []}

    latest = snaps[-1]
    latest_dt = _parse_iso_utc(latest.get("timestamp"))
    spot = _num(latest.get("spot"))
    if latest_dt is None or spot is None:
        return {"status": "NO_DATA", "rows": [], "logic": []}

    atm = round(spot / strike_step) * strike_step
    strikes = [round(atm + i * strike_step, 2) for i in range(-strike_radius, strike_radius + 1)]

    # Use session baseline (earliest snapshot in window) + 5m reference for OI % change
    baseline = snaps[0]
    ref_5m = _find_reference_snapshot(snaps, latest_dt.timestamp(), 300) or baseline

    cur_map = _index_contracts(latest, selected_expiry)
    base_map = _index_contracts(baseline, selected_expiry)
    m5_map = _index_contracts(ref_5m, selected_expiry)

    base_spot = _num(baseline.get("spot"))
    spot_chg = round(spot - base_spot, 2) if base_spot is not None else None
    spot_chg_pct = round((spot_chg / base_spot) * 100.0, 2) if (spot_chg is not None and base_spot) else None

    rows: list[dict[str, Any]] = []
    max_abs_pct = 1.0
    ce_chg_sum = 0.0
    pe_chg_sum = 0.0
    notes: list[str] = []

    for st in strikes:
        entry: dict[str, Any] = {
            "strike": int(st),
            "is_atm": st == atm,
            "position": "ABOVE_SPOT" if st > spot else ("BELOW_SPOT" if st < spot else "ATM"),
        }
        for side in ("CE", "PE"):
            cur = cur_map.get((st, side)) or {}
            base = base_map.get((st, side)) or {}
            r5 = m5_map.get((st, side)) or {}

            oi_cur = _num(cur.get("open_interest"))
            oi_base = _num(base.get("open_interest"))
            ltp_cur = _num(cur.get("ltp"))
            ltp_ref = _num(r5.get("ltp")) if _num(r5.get("ltp")) is not None else _num(base.get("ltp"))

            oi_pct = None
            if oi_cur is not None and oi_base is not None and oi_base > 0:
                oi_pct = round(((oi_cur - oi_base) / oi_base) * 100.0, 2)
                max_abs_pct = max(max_abs_pct, abs(oi_pct))
                if side == "CE":
                    ce_chg_sum += oi_pct
                else:
                    pe_chg_sum += oi_pct

            ltp_chg = round(ltp_cur - ltp_ref, 2) if (ltp_cur is not None and ltp_ref is not None) else None
            tag = _side_buildup_label(side, oi_pct, ltp_chg)

            entry[side] = {
                "oi_shares": oi_cur,
                "oi_display": _fmt_indian_oi(oi_cur),
                "oi_chg_pct": oi_pct,
                "ltp": ltp_cur,
                "tag": tag,
            }

            # Priority rule: flag when old wall is collapsing while opposite side surges
            if side == "CE" and oi_pct is not None and oi_pct <= -12.0 and abs(st - atm) <= 100:
                notes.append(f"{int(st)} CE wall collapsing ({oi_pct:+.1f}%) — upside breakout fuel.")
            if side == "PE" and oi_pct is not None and oi_pct <= -12.0 and abs(st - atm) <= 100:
                notes.append(f"{int(st)} PE floor collapsing ({oi_pct:+.1f}%) — downside breakdown fuel.")

        rows.append(entry)

    # Decision matrix from My Decision Making Guide.pdf
    if pe_chg_sum > 25.0 and ce_chg_sum <= 5.0:
        verdict = "Strong Bullish · Call Writers Trapped / Put Floor Building"
        action = "Look for breakout/pullback CE setups only with price confirmation; avoid fighting Put support."
    elif ce_chg_sum > 25.0 and pe_chg_sum <= 5.0:
        verdict = "Strong Bearish · Put Writers Trapped / Call Ceiling Building"
        action = "Look for breakdown/retest PE setups only with price confirmation; avoid fighting Call resistance."
    elif ce_chg_sum > 20.0 and pe_chg_sum > 20.0:
        verdict = "Sideways / Chop · Both Sides Writing"
        action = "No Trade / Stay Out: sellers are defending both sides; wait for wall collapse."
    elif ce_chg_sum < -10.0 and pe_chg_sum < -10.0:
        verdict = "Neutral / Unwinding · De-risking Ahead of Move"
        action = "Stay Out: big players are exiting exposure; wait for fresh OI + LTP confirmation."
    else:
        verdict = "Mixed / Selective · Price Confirms OI Direction"
        action = "Verify LTP direction on ATM +/- 1 before acting; prefer negative OI % + rising LTP for speed."

    logic_steps = [
        f"1. Price Confirms OI: Spot {spot:.2f} ({f'{spot_chg:+.2f}' if spot_chg is not None else '--'}, {f'{spot_chg_pct:+.2f}%' if spot_chg_pct is not None else '--'}).",
        f"2. Live Fight (Change in OI): ATM+/-3 CE % sum = {ce_chg_sum:+.1f}% vs PE % sum = {pe_chg_sum:+.1f}%.",
        f"3. Actionable Logic: {action}",
    ] + [f"4. Wall Alert: {n}" for n in notes[:3]]

    return {
        "status": "OK",
        "spot": round(spot, 2),
        "spot_chg": spot_chg,
        "spot_chg_pct": spot_chg_pct,
        "atm": int(atm),
        "max_abs_pct": round(max_abs_pct, 2),
        "rows": rows,
        "verdict": verdict,
        "logic": logic_steps,
    }


def evaluate_at_time(
    *,
    trade_date: str,
    ist_time: str,
    underlying: str = "NIFTY",
    lookback_minutes: int = 30,
    max_rows: int = 1500,
    primary_db: str | Path | None = None,
    backups_dir: str | Path = "backups",
) -> dict[str, Any]:
    """Evaluate exact Market Brain + OI + OI Change + LTP state at trade_date + ist_time."""
    snaps, meta = load_snapshots_at_time(
        trade_date=trade_date,
        ist_time=ist_time,
        underlying=underlying,
        lookback_minutes=lookback_minutes,
        max_rows=max_rows,
        primary_db=primary_db,
        backups_dir=backups_dir,
    )
    if not snaps:
        return {
            "status": "NO_DATA_AT_TIME",
            "mode": "TIME_SELECT",
            "trade_date": trade_date,
            "requested_ist_time": ist_time,
            "requested_ist_label": meta["target_ist_label"],
            "message": f"{meta['target_ist_label']} tak koi NIFTY snapshot data nahi mila.",
            "moment_summary": None,
            "strike_matrix": None,
            "timeframes": {},
            "recent_transitions": [],
            "execution_enabled": False,
            "directional_verdict_enabled": False,
        }

    s2 = build_sprint2_intelligence(
        underlying=underlying,
        snapshots_override=snaps,
        as_of=meta["target_utc"],
        allow_stale=True,
        archive_transitions=False,
    )

    tfs = s2.get("timeframes") or {}
    for tf_label, tf_obj in tfs.items():
        lc = (tf_obj or {}).get("latest_completed")
        if isinstance(lc, dict):
            lc["bar_range_ist"] = format_bar_range_ist(lc.get("bucket_start"), lc.get("bucket_end"))

    for ev in s2.get("recent_transitions") or []:
        ev["ist_label"] = format_ist_moment(ev.get("timestamp"))

    strike_matrix = build_moment_strike_matrix(
        snaps,
        selected_expiry=s2.get("selected_expiry"),
    )
    moment_summary = build_combined_moment_read(
        s2.get("mtf_alignment"),
        tfs,
        strike_matrix,
    )

    return {
        **s2,
        "mode": "TIME_SELECT",
        "trade_date": trade_date,
        "requested_ist_time": ist_time,
        "requested_ist_label": meta["target_ist_label"],
        "matched_ist_label": meta["matched_ist_label"],
        "snapshot_gap_seconds": meta["snapshot_gap_seconds"],
        "source_db": meta["source_db"],
        "moment_summary": moment_summary,
        "strike_matrix": strike_matrix,
        "oi_guide_ladder": build_oi_guide_ladder(snaps, selected_expiry=s2.get("selected_expiry")),
    }


def render_at_time_text(res: dict[str, Any]) -> str:
    if res.get("status") != "OK":
        return f"MARKET BRAIN AT-TIME ({res.get('requested_ist_label')})\nStatus: {res.get('status')} | {res.get('message')}"

    ms = res.get("moment_summary") or {}
    sm = res.get("strike_matrix") or {}
    lines = [
        f"MARKET BRAIN — TIME CHECK ({res.get('requested_ist_label')})",
        "=" * 74,
        f"Matched Data : {res.get('matched_ist_label')} (gap {res.get('snapshot_gap_seconds')}s) | Expiry: {res.get('selected_expiry')}",
        f"Spot LTP     : {sm.get('spot')} (3m: {sm.get('spot_chg_3m')} | 5m: {sm.get('spot_chg_5m')}) | ATM: {int(sm['atm']) if sm.get('atm') else '--'}",
        f"DIRECTION    : [{ms.get('badge')}] {ms.get('hinglish_headline')}",
        f"Price Brain  : {ms.get('hinglish_mtf')}",
        f"OI Context   : {ms.get('hinglish_oi')}",
        f"OI Walls     : {ms.get('levels_summary')}",
        "",
        "[1] TIMEFRAME BARS (DATE + BAR RANGE · PRICE + OI)",
        "-" * 74,
    ]

    for tf in ("5m", "3m", "1m"):
        lc = ((res.get("timeframes") or {}).get(tf) or {}).get("latest_completed") or {}
        hi = lc.get("hinglish") or {}
        oi = lc.get("oi_context") or {}
        lines.append(f"  {tf.upper()} | Bar: {lc.get('bar_range_ist', '--')}")
        lines.append(f"       Price: {hi.get('regime', '--')} | Sync: {hi.get('divergence', '--')}")
        if oi.get("status") == "OK":
            lines.append(
                f"       OI   : {oi.get('hinglish_scenario')} "
                f"(CE {oi['ce']['delta_oi_lots']:+.1f} / PE {oi['pe']['delta_oi_lots']:+.1f} lots)"
            )
        else:
            lines.append(f"       OI   : {oi.get('hinglish_scenario', '--')}")

    lines.append("\n[2] ATM +/- 2 LTP, TOTAL OI & 5M OI CHANGE (LOTS)")
    lines.append("-" * 74)
    lines.append(f"  {'CE LTP (5mΔ)':>15} | {'CE OI (5mΔ)':>17} || {'STRIKE':^9} || {'PE OI (5mΔ)':>17} | {'PE LTP (5mΔ)':>15}")
    for row in sm.get("rows") or []:
        ce = row.get("CE") or {}
        pe = row.get("PE") or {}
        ce_ltp = f"{ce.get('ltp', '--')} ({ce.get('ltp_chg_5m', '--')})"
        pe_ltp = f"{pe.get('ltp', '--')} ({pe.get('ltp_chg_5m', '--')})"
        ce_oi = f"{ce.get('oi_lots', '--')} ({ce.get('oi_chg_5m_lots', '--')})"
        pe_oi = f"{pe.get('oi_lots', '--')} ({pe.get('oi_chg_5m_lots', '--')})"
        st_lbl = f"{int(row['strike'])}{'*' if row.get('is_atm') else ''}"
        lines.append(f"  {ce_ltp:>15} | {ce_oi:>17} || {st_lbl:^9} || {pe_oi:>17} | {pe_ltp:>15}")

    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="Check Market Brain direction (Price + OI + LTP) at any IST time")
    parser.add_argument("--date", required=True, help="Trade date YYYY-MM-DD (IST)")
    parser.add_argument("--time", required=True, help="Time HH:MM or HH:MM:SS (IST)")
    args = parser.parse_args()
    res = evaluate_at_time(trade_date=args.date, ist_time=args.time)
    print(render_at_time_text(res))


if __name__ == "__main__":
    main()
