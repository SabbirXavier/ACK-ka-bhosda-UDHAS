"""Step 18A tests: Point-in-time binary search, zero-lookahead guarantee, and Price+OI+LTP verdict."""

import json
import sqlite3
from datetime import datetime, timedelta, timezone

from intelligence.at_time import (
    IST,
    evaluate_at_time,
    list_available_dates,
)
from intelligence.oi_context_engine import NIFTY_LOT_SIZE


def _build_temp_market_db(db_path):
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE market_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            underlying TEXT NOT NULL,
            spot_price REAL,
            expiry TEXT,
            market_data TEXT NOT NULL
        )
        """
    )
    strikes = [25200.0, 25250.0, 25300.0, 25350.0, 25400.0, 25450.0, 25500.0, 25550.0, 25600.0]
    base_ist = datetime(2026, 12, 28, 11, 15, 0, tzinfo=IST)

    # 11:15 to 11:25 IST: clean bullish move (CE buying + PE writing)
    # 11:26 to 11:28 IST (FUTURE): huge crash — must NOT leak when querying 11:25 IST!
    for minute in range(0, 14):
        is_future_crash = minute >= 11
        for sec in (10, 50):
            ts_utc = (base_ist + timedelta(minutes=minute, seconds=sec)).astimezone(timezone.utc)
            if not is_future_crash:
                tick = minute + (0.6 if sec == 50 else 0.0)
                spot = round(25340.0 + tick * 10.0, 2)
                ce_shift = tick * 6.0
                pe_shift = -tick * 5.0
                ce_oi_step = int(tick * 30)
                pe_oi_step = int(tick * 45)
            else:
                spot = 24900.0
                ce_shift = -100.0
                pe_shift = 200.0
                ce_oi_step = 5000
                pe_oi_step = -5000

            chain = []
            for idx, s in enumerate(strikes):
                chain.append({
                    "strike": s,
                    "option_type": "CE",
                    "expiry": "2026-12-29",
                    "ltp": round(300.0 - idx * 25.0 + ce_shift, 2),
                    "open_interest": (2000 + ce_oi_step) * NIFTY_LOT_SIZE,
                })
                chain.append({
                    "strike": s,
                    "option_type": "PE",
                    "expiry": "2026-12-29",
                    "ltp": round(80.0 + idx * 20.0 + pe_shift, 2),
                    "open_interest": (2500 + pe_oi_step) * NIFTY_LOT_SIZE,
                })

            md = {"quotes": [{"ltp": spot}], "option_chain": chain}
            conn.execute(
                "INSERT INTO market_snapshots (timestamp, underlying, spot_price, expiry, market_data) "
                "VALUES (?, 'NIFTY', NULL, '2026-12-29', ?)",
                (ts_utc.isoformat(), json.dumps(md)),
            )
    conn.commit()
    conn.close()


def test_at_time_zero_lookahead_and_combined_price_oi_ltp(tmp_path):
    db_file = tmp_path / "test_live.db"
    _build_temp_market_db(db_file)

    dates = list_available_dates(primary_db=db_file, backups_dir=tmp_path)
    assert [d["date"] for d in dates] == ["2026-12-28"]

    res = evaluate_at_time(
        trade_date="2026-12-28",
        ist_time="11:25",
        primary_db=db_file,
        backups_dir=tmp_path,
    )
    assert res["status"] == "OK"
    assert res["mode"] == "TIME_SELECT"
    assert res["strike_matrix"]["spot"] > 25400.0  # future 24900 crash MUST NOT leak!
    assert len(res["strike_matrix"]["rows"]) == 5
    assert res["strike_matrix"]["pcr_atm5"] > 1.0

    # Bar date + IST time range attached to all 3 timeframes
    assert "28 Dec 2026" in res["timeframes"]["5m"]["latest_completed"]["bar_range_ist"]
    assert "11:20–11:25 IST" in res["timeframes"]["5m"]["latest_completed"]["bar_range_ist"]
    assert "11:21–11:24 IST" in res["timeframes"]["3m"]["latest_completed"]["bar_range_ist"]

    # Combined Price + OI verdict
    ms = res["moment_summary"]
    assert ms["badge"] == "UP"
    assert ms["sync_status"] == "SYNCED"
    assert ms["price_bias"] == "BULLISH"
    assert ms["oi_bias"] == "BULLISH"
    assert ms["execution_enabled"] is False


def test_at_time_returns_no_data_for_missing_date(tmp_path):
    db_file = tmp_path / "empty_test.db"
    _build_temp_market_db(db_file)
    res = evaluate_at_time(
        trade_date="2026-12-20",
        ist_time="11:25",
        primary_db=db_file,
        backups_dir=tmp_path,
    )
    assert res["status"] == "NO_DATA_AT_TIME"
