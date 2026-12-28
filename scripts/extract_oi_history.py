#!/usr/bin/env python3
"""Read-only 1-minute OI and LTP extractor from a Market Brain SQLite backup."""

from __future__ import annotations

import argparse
import json
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

IST = timezone(timedelta(hours=5, minutes=30))
LOT_SIZE = 65


def parse_iso_utc(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(str(ts).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def to_float(val: Any) -> float | None:
    if val is None:
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num if num == num else None


def extract_spot(spot_col: Any, md: dict[str, Any]) -> float | None:
    col_val = to_float(spot_col)
    if col_val is not None and col_val > 0:
        return col_val
    quotes = md.get("quotes")
    items = (
        list(quotes.values())
        if isinstance(quotes, dict)
        else (quotes if isinstance(quotes, list) else [])
    )
    for item in items:
        if not isinstance(item, dict):
            continue
        for key in ("ltp", "last_price", "spot", "close", "price"):
            num = to_float(item.get(key))
            if num is not None and num > 0:
                return num
    return None


def extract_oi(contract: dict[str, Any]) -> float | None:
    for key in ("open_interest", "oi", "current_oi", "openInterest"):
        num = to_float(contract.get(key))
        if num is not None:
            return num
    return None


def normalize_option_type(raw: Any) -> str | None:
    val = str(raw or "").strip().upper()
    if val in ("CE", "CALL"):
        return "CE"
    if val in ("PE", "PUT"):
        return "PE"
    return None


def init_target_db(out_db: Path) -> sqlite3.Connection:
    out_db.parent.mkdir(parents=True, exist_ok=True)
    if out_db.exists():
        out_db.unlink()
    conn = sqlite3.connect(out_db)
    conn.execute("PRAGMA journal_mode=DELETE;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute(
        """
        CREATE TABLE oi_minute_bars (
            trade_date_ist TEXT NOT NULL,
            bucket_start_utc TEXT NOT NULL,
            bucket_start_ist TEXT NOT NULL,
            underlying TEXT NOT NULL,
            expiry TEXT NOT NULL,
            strike REAL NOT NULL,
            option_type TEXT NOT NULL,
            snapshots_in_bucket INTEGER NOT NULL,
            spot_open REAL,
            spot_high REAL,
            spot_low REAL,
            spot_close REAL,
            ltp_open REAL,
            ltp_high REAL,
            ltp_low REAL,
            ltp_close REAL,
            oi_open_shares REAL,
            oi_close_shares REAL,
            oi_delta_shares REAL,
            oi_delta_lots REAL,
            oi_updates_in_bucket INTEGER NOT NULL,
            PRIMARY KEY (underlying, expiry, bucket_start_utc, strike, option_type)
        )
        """
    )
    conn.execute(
        "CREATE INDEX idx_oi_bars_date_strike ON oi_minute_bars (trade_date_ist, strike, option_type)"
    )
    conn.commit()
    return conn


def extract_day(
    *,
    source_db: Path,
    trade_date: str,
    underlying: str,
    out_dir: Path,
    lot_size: int = LOT_SIZE,
) -> dict[str, Any]:
    started = time.perf_counter()
    start_ist = datetime.strptime(f"{trade_date} 09:15:00", "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST)
    end_ist = datetime.strptime(f"{trade_date} 15:30:00", "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST)
    start_utc = start_ist.astimezone(timezone.utc)
    end_utc = end_ist.astimezone(timezone.utc)

    src_conn = sqlite3.connect(f"file:{source_db.resolve()}?mode=ro", uri=True)
    out_db = out_dir / f"oi_history_{trade_date}.sqlite"
    manifest_path = out_dir / f"oi_history_{trade_date}.manifest.json"
    dst_conn = init_target_db(out_db)

    # bucket_epoch -> {"spot_open", "spot_high", "spot_low", "spot_close", "snaps", "contracts": {key: rec}}
    buckets: dict[int, dict[str, Any]] = {}
    snapshots_read = 0
    malformed_rows = 0
    contracts_seen = 0

    query = """
        SELECT timestamp, spot_price, expiry, market_data
        FROM market_snapshots
        WHERE underlying = ?
        ORDER BY id ASC
    """
    try:
        for ts_str, spot_col, row_expiry, raw_md in src_conn.execute(query, (underlying,)):
            dt = parse_iso_utc(ts_str)
            if dt is None or dt < start_utc or dt > end_utc:
                continue
            try:
                md = json.loads(raw_md) if isinstance(raw_md, str) else (raw_md or {})
            except json.JSONDecodeError:
                malformed_rows += 1
                continue
            if not isinstance(md, dict):
                malformed_rows += 1
                continue

            snapshots_read += 1
            epoch = int(dt.timestamp())
            bucket_epoch = (epoch // 60) * 60
            bucket = buckets.get(bucket_epoch)
            if bucket is None:
                bucket = {
                    "bucket_dt_utc": datetime.fromtimestamp(bucket_epoch, tz=timezone.utc),
                    "snaps": 0,
                    "spot_open": None,
                    "spot_high": None,
                    "spot_low": None,
                    "spot_close": None,
                    "contracts": {},
                }
                buckets[bucket_epoch] = bucket

            bucket["snaps"] += 1
            spot = extract_spot(spot_col, md)
            if spot is not None:
                if bucket["spot_open"] is None:
                    bucket["spot_open"] = spot
                    bucket["spot_high"] = spot
                    bucket["spot_low"] = spot
                else:
                    if spot > bucket["spot_high"]:
                        bucket["spot_high"] = spot
                    if spot < bucket["spot_low"]:
                        bucket["spot_low"] = spot
                bucket["spot_close"] = spot

            oc = md.get("option_chain")
            raw_contracts = (
                list(oc.values())
                if isinstance(oc, dict)
                else (oc if isinstance(oc, list) else [])
            )
            c_map = bucket["contracts"]
            for c in raw_contracts:
                if not isinstance(c, dict):
                    continue
                opt_type = normalize_option_type(c.get("option_type"))
                strike = to_float(c.get("strike"))
                ltp = to_float(c.get("ltp"))
                if opt_type is None or strike is None or ltp is None:
                    continue
                expiry = str(c.get("expiry") or row_expiry or "").strip() or "UNKNOWN"
                oi = extract_oi(c)
                contracts_seen += 1

                key = (expiry, round(strike, 2), opt_type)
                rec = c_map.get(key)
                if rec is None:
                    c_map[key] = {
                        "ltp_open": ltp,
                        "ltp_high": ltp,
                        "ltp_low": ltp,
                        "ltp_close": ltp,
                        "oi_open": oi,
                        "oi_close": oi,
                        "oi_updates": 0,
                    }
                else:
                    if ltp > rec["ltp_high"]:
                        rec["ltp_high"] = ltp
                    if ltp < rec["ltp_low"]:
                        rec["ltp_low"] = ltp
                    rec["ltp_close"] = ltp
                    if oi is not None:
                        if rec["oi_open"] is None:
                            rec["oi_open"] = oi
                        elif rec["oi_close"] is not None and oi != rec["oi_close"]:
                            rec["oi_updates"] += 1
                        rec["oi_close"] = oi
    finally:
        src_conn.close()

    rows_to_insert: list[tuple[Any, ...]] = []
    expiries_seen: set[str] = set()
    for bucket_epoch in sorted(buckets.keys()):
        b = buckets[bucket_epoch]
        b_utc = b["bucket_dt_utc"]
        b_ist = b_utc.astimezone(IST)
        b_utc_iso = b_utc.isoformat()
        b_ist_iso = b_ist.strftime("%Y-%m-%d %H:%M:%S IST")

        for (expiry, strike, opt_type), rec in b["contracts"].items():
            expiries_seen.add(expiry)
            oi_open = rec["oi_open"]
            oi_close = rec["oi_close"]
            if oi_open is not None and oi_close is not None:
                oi_delta_shares = round(oi_close - oi_open, 2)
                oi_delta_lots = round(oi_delta_shares / lot_size, 2)
            else:
                oi_delta_shares = None
                oi_delta_lots = None

            rows_to_insert.append(
                (
                    trade_date,
                    b_utc_iso,
                    b_ist_iso,
                    underlying,
                    expiry,
                    strike,
                    opt_type,
                    b["snaps"],
                    b["spot_open"],
                    b["spot_high"],
                    b["spot_low"],
                    b["spot_close"],
                    rec["ltp_open"],
                    rec["ltp_high"],
                    rec["ltp_low"],
                    rec["ltp_close"],
                    oi_open,
                    oi_close,
                    oi_delta_shares,
                    oi_delta_lots,
                    rec["oi_updates"],
                )
            )

    with dst_conn:
        dst_conn.executemany(
            """
            INSERT OR REPLACE INTO oi_minute_bars VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
            )
            """,
            rows_to_insert,
        )
    dst_conn.close()

    elapsed_s = round(time.perf_counter() - started, 2)
    source_bytes = source_db.stat().st_size if source_db.exists() else 0
    out_bytes = out_db.stat().st_size if out_db.exists() else 0

    manifest = {
        "trade_date": trade_date,
        "underlying": underlying,
        "source_db": str(source_db),
        "source_size_bytes": source_bytes,
        "output_sqlite": str(out_db),
        "output_size_bytes": out_bytes,
        "compression_ratio": round(source_bytes / out_bytes, 1) if out_bytes else None,
        "lot_size": lot_size,
        "snapshots_in_session": snapshots_read,
        "malformed_snapshots_skipped": malformed_rows,
        "contract_ticks_processed": contracts_seen,
        "minute_buckets": len(buckets),
        "bars_written": len(rows_to_insert),
        "expiries": sorted(expiries_seen),
        "elapsed_seconds": elapsed_s,
    }
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract compact 1m OI + LTP archive (read-only)")
    parser.add_argument(
        "--source-db",
        type=Path,
        default=Path("backups/market_brain_2026-12-28.db"),
        help="Path to read-only source SQLite DB",
    )
    parser.add_argument("--date", default="2026-12-28", help="IST trade date (YYYY-MM-DD)")
    parser.add_argument("--underlying", default="NIFTY", help="Underlying symbol")
    parser.add_argument("--out-dir", type=Path, default=Path("data/oi_history"), help="Output directory")
    parser.add_argument("--lot-size", type=int, default=LOT_SIZE, help="Lot size for delta_lots")
    args = parser.parse_args()

    manifest = extract_day(
        source_db=args.source_db,
        trade_date=args.date,
        underlying=args.underlying,
        out_dir=args.out_dir,
        lot_size=args.lot_size,
    )
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
