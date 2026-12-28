import csv
import json
import sqlite3
import time
import getpass
from datetime import datetime, time as dt_time
from pathlib import Path
from zoneinfo import ZoneInfo

from config import load_settings
from core.authentication import KotakAuthenticator
from core.api_client import KotakAPIClient
from core.rate_limiter import RateLimiter


DB_PATH = Path("market_brain.db")
MASTER_PATH = Path("data/raw/nse_fo_scripmaster.csv")

TRADE_DATE = "2026-12-23"
INTERVAL = "1min"
IST = ZoneInfo("Asia/Kolkata")


def clean_row(row):
    return {
        str(k).strip().rstrip(";"): str(v or "").strip()
        for k, v in row.items()
        if k is not None
    }


def load_master():
    result = {}

    with MASTER_PATH.open(
        encoding="utf-8-sig", newline=""
    ) as f:
        for raw in csv.DictReader(f):
            r = clean_row(raw)

            if (
                r.get("pSymbolName") == "NIFTY"
                and r.get("pInstType") == "OPTIDX"
                and r.get("pOptionType") in ("CE", "PE")
            ):
                key = (
                    r.get("pTrdSymbol"),
                    r.get("pOptionType"),
                )
                result[key] = r

    return result


def initialise_db(db):
    db.execute("""
        CREATE TABLE IF NOT EXISTS historical_option_candles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            trade_date TEXT NOT NULL,
            instrument_token TEXT NOT NULL,
            trading_symbol TEXT NOT NULL,
            option_type TEXT NOT NULL,
            expiry TEXT,
            interval TEXT NOT NULL,
            candle_timestamp TEXT NOT NULL,
            open REAL,
            high REAL,
            low REAL,
            close REAL,
            volume REAL,
            oi REAL,
            oi_status TEXT NOT NULL,
            session_class TEXT NOT NULL,
            raw_candle TEXT NOT NULL,
            UNIQUE(
                trade_date,
                instrument_token,
                interval,
                candle_timestamp
            )
        )
    """)

    db.execute("""
        CREATE TABLE IF NOT EXISTS historical_recovery_status (
            trade_date TEXT NOT NULL,
            instrument_token TEXT NOT NULL,
            trading_symbol TEXT NOT NULL,
            option_type TEXT NOT NULL,
            expiry TEXT,
            status TEXT NOT NULL,
            candle_count INTEGER NOT NULL DEFAULT 0,
            error TEXT,
            updated_at TEXT NOT NULL,
            PRIMARY KEY(trade_date, instrument_token, interval_placeholder)
        )
    """.replace(
        "PRIMARY KEY(trade_date, instrument_token, interval_placeholder)",
        "PRIMARY KEY(trade_date, instrument_token)"
    ))

    db.commit()


def is_regular_session(dt):
    t = dt.astimezone(IST).time()
    return dt_time(9, 15) <= t < dt_time(15, 30)


def save_candles(db, contract, token, candles):
    saved = 0
    regular = 0
    outside = 0

    for candle in candles:
        if not isinstance(candle, list) or len(candle) != 6:
            continue

        timestamp = str(candle[0])

        try:
            dt = datetime.fromisoformat(timestamp)
            values = [float(x) for x in candle[1:6]]
        except (ValueError, TypeError):
            continue

        session_class = (
            "REGULAR_SESSION"
            if is_regular_session(dt)
            else "OUTSIDE_SESSION"
        )

        if session_class == "REGULAR_SESSION":
            regular += 1
        else:
            outside += 1

        db.execute("""
            INSERT OR IGNORE INTO historical_option_candles (
                trade_date, instrument_token, trading_symbol,
                option_type, expiry, interval, candle_timestamp,
                open, high, low, close, volume, oi,
                oi_status, session_class, raw_candle
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                      ?, ?, ?)
        """, (
            TRADE_DATE,
            token,
            contract["symbol"],
            contract["option_type"],
            contract.get("expiry"),
            INTERVAL,
            timestamp,
            *values,
            None,
            "NOT_RETURNED_BY_PROVIDER",
            session_class,
            json.dumps(candle, separators=(",", ":")),
        ))

        saved += 1

    return saved, regular, outside


def main():
    settings = load_settings()

    auth = None
    api = None
    db = sqlite3.connect(DB_PATH)

    try:
        initialise_db(db)

        market = db.execute("""
            SELECT market_data
            FROM market_snapshots
            WHERE underlying = 'NIFTY'
            ORDER BY id DESC
            LIMIT 1
        """).fetchone()

        if not market:
            raise RuntimeError("No saved NIFTY option chain found.")

        market_data = json.loads(market[0])
        contracts = market_data.get("option_chain", [])

        if not contracts:
            raise RuntimeError("Saved option chain is empty.")

        master = load_master()

        work = []
        missing = []

        for c in contracts:
            symbol = c.get("symbol")
            option_type = c.get("option_type")
            m = master.get((symbol, option_type))

            if not m or not m.get("pSymbol"):
                missing.append(symbol)
                continue

            work.append({
                "symbol": symbol,
                "option_type": option_type,
                "expiry": c.get("expiry"),
                "token": m["pSymbol"],
            })

        print("TRADE DATE:", TRADE_DATE)
        print("CONTRACTS IN SNAPSHOT:", len(contracts))
        print("MATCHED TOKENS:", len(work))
        print("UNMATCHED:", len(missing))

        if missing:
            print("UNMATCHED SAMPLE:", missing[:10])

        completed = {
            row[0]
            for row in db.execute("""
                SELECT instrument_token
                FROM historical_recovery_status
                WHERE trade_date = ?
                  AND status = 'SUCCESS'
            """, (TRADE_DATE,))
        }

        remaining = [
            c for c in work if c["token"] not in completed
        ]

        print("ALREADY COMPLETED:", len(completed))
        print("REMAINING:", len(remaining))

        if not remaining:
            print("Nothing to recover.")
            return

        mpin = getpass.getpass("Enter Kotak MPIN (hidden): ")
        totp = getpass.getpass("Enter current TOTP (hidden): ")

        auth = KotakAuthenticator(
            consumer_key=settings.neo_consumer_key,
            mobile_number=settings.neo_mobile_number,
            ucc=settings.neo_ucc,
            mpin=mpin,
        )

        print("\nAuthenticating...")
        session = auth.authenticate(totp)
        print("Authentication successful.")

        api = KotakAPIClient(
            access_token=settings.neo_consumer_key,
            session=session,
            access_base_url=session.base_url,
            rate_limiter=RateLimiter(requests_per_second=1),
            timeout=(5, 20),
        )

        totals = {
            "success": 0,
            "empty": 0,
            "failed": 0,
            "candles": 0,
            "regular": 0,
            "outside": 0,
        }

        for index, c in enumerate(remaining, 1):
            token = c["token"]
            error = None
            candles = None

            for attempt in range(1, 3):
                try:
                    result = api.get(
                        "market-data/1.0/historical/details",
                        auth_type="access",
                        params={
                            "neosymbol": f"nse_fo|{token}",
                            "fromdate": TRADE_DATE,
                            "todate": TRADE_DATE,
                            "interval": INTERVAL,
                        },
                    )

                    candles = (
                        result.get("data", {}).get("candles", [])
                        if isinstance(result, dict)
                        else []
                    )

                    error = None
                    break

                except Exception as exc:
                    error = type(exc).__name__ + ": " + str(exc)

                    if attempt < 2:
                        time.sleep(3 * attempt)

            now = datetime.now(IST).isoformat()

            if error is not None:
                status = "FAILED"
                count = 0
                totals["failed"] += 1

            elif not candles:
                status = "EMPTY"
                count = 0
                totals["empty"] += 1

            else:
                count, regular, outside = save_candles(
                    db, c, token, candles
                )

                status = "SUCCESS"
                totals["success"] += 1
                totals["candles"] += count
                totals["regular"] += regular
                totals["outside"] += outside

            db.execute("""
                INSERT OR REPLACE INTO historical_recovery_status (
                    trade_date, instrument_token, trading_symbol,
                    option_type, expiry, status, candle_count,
                    error, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                TRADE_DATE,
                token,
                c["symbol"],
                c["option_type"],
                c["expiry"],
                status,
                count,
                error,
                now,
            ))

            db.commit()

            print(
                f"[{index}/{len(remaining)}] "
                f"{c['symbol']} token={token} "
                f"{status} candles={count}"
            )

        print("\nRECOVERY SUMMARY")
        for key, value in totals.items():
            print(f"{key.upper()}: {value}")

        print("\nOI STATUS: NOT_RETURNED_BY_PROVIDER")
        print("Database: market_brain.db")
        print("Checkpoint: historical_recovery_status")

    finally:
        db.close()

        if api:
            api.http.close()

        if auth:
            auth.clear_session()
            auth.mpin = ""
            auth.http.close()


if __name__ == "__main__":
    main()
