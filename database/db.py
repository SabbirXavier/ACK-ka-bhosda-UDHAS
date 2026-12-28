import sqlite3
import json

from contextlib import contextmanager

from config import settings, logger


# --------------------------------------------------
# 1. DATABASE PATH
# --------------------------------------------------

DATABASE_PATH = settings.database_file


# --------------------------------------------------
# 2. DATABASE SCHEMA
# --------------------------------------------------

SCHEMA_SQL = """

CREATE TABLE IF NOT EXISTS market_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    underlying TEXT NOT NULL,
    spot_price REAL,
    expiry TEXT,
    market_data TEXT NOT NULL
);


CREATE TABLE IF NOT EXISTS historical_spot_candles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trade_date TEXT NOT NULL,
    symbol TEXT NOT NULL,
    interval TEXT NOT NULL,
    candle_timestamp TEXT NOT NULL,
    open REAL NOT NULL,
    high REAL NOT NULL,
    low REAL NOT NULL,
    close REAL NOT NULL,
    volume REAL NOT NULL,
    source TEXT NOT NULL,
    raw_candle TEXT NOT NULL,
    UNIQUE(trade_date, symbol, interval, candle_timestamp)
);

CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id TEXT UNIQUE,
    mode TEXT NOT NULL,
    symbol TEXT NOT NULL,
    underlying TEXT,
    option_type TEXT,
    strike REAL,
    side TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    order_type TEXT,
    price REAL,
    status TEXT NOT NULL,
    filled_quantity INTEGER DEFAULT 0,
    average_price REAL,
    created_at TEXT NOT NULL,
    updated_at TEXT
);


CREATE TABLE IF NOT EXISTS positions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL,
    underlying TEXT,
    option_type TEXT,
    strike REAL,
    quantity INTEGER NOT NULL DEFAULT 0,
    average_price REAL DEFAULT 0,
    ltp REAL DEFAULT 0,
    realized_pnl REAL DEFAULT 0,
    unrealized_pnl REAL DEFAULT 0,
    mode TEXT NOT NULL,
    updated_at TEXT NOT NULL
);


CREATE TABLE IF NOT EXISTS pnl_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    mode TEXT NOT NULL,
    realized_pnl REAL DEFAULT 0,
    unrealized_pnl REAL DEFAULT 0,
    charges REAL DEFAULT 0,
    net_pnl REAL DEFAULT 0
);


CREATE TABLE IF NOT EXISTS trade_journal (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    mode TEXT NOT NULL,
    underlying TEXT,
    symbol TEXT,
    direction TEXT,
    entry_price REAL,
    exit_price REAL,
    quantity INTEGER,
    gross_pnl REAL,
    charges REAL DEFAULT 0,
    net_pnl REAL,
    entry_reason TEXT,
    exit_reason TEXT,
    notes TEXT
);


CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    event_type TEXT NOT NULL,
    severity TEXT DEFAULT 'INFO',
    mode TEXT,
    message TEXT NOT NULL,
    details TEXT
);


CREATE TABLE IF NOT EXISTS system_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

"""


# --------------------------------------------------
# 3. INITIALIZE SQLITE WAL
# --------------------------------------------------

def initialize_wal():

    conn = sqlite3.connect(
        DATABASE_PATH,
        timeout=15
    )

    try:

        result = conn.execute(
            "PRAGMA journal_mode=WAL;"
        ).fetchone()

        journal_mode = result[0].lower()

        conn.execute(
            "PRAGMA synchronous=NORMAL;"
        )

        conn.execute(
            "PRAGMA foreign_keys=ON;"
        )

        conn.execute(
            "PRAGMA busy_timeout=15000;"
        )

        if journal_mode != "wal":
            raise RuntimeError(
                f"Failed to enable WAL mode: {journal_mode}"
            )

        logger.info(
            "SQLite WAL mode enabled"
        )

        return journal_mode

    finally:

        conn.close()


# --------------------------------------------------
# 4. DATABASE CONNECTION
# --------------------------------------------------

@contextmanager
def get_connection():

    conn = sqlite3.connect(
        DATABASE_PATH,
        timeout=15,
        check_same_thread=True
    )

    conn.row_factory = sqlite3.Row

    try:

        conn.execute(
            "PRAGMA synchronous=NORMAL;"
        )

        conn.execute(
            "PRAGMA foreign_keys=ON;"
        )

        conn.execute(
            "PRAGMA busy_timeout=15000;"
        )

        yield conn

        conn.commit()

    except Exception:

        conn.rollback()
        raise

    finally:

        conn.close()


# --------------------------------------------------
# 5. INITIALIZE DATABASE
def init_database():
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)

    initialize_wal()

    with get_connection() as conn:
        conn.executescript(SCHEMA_SQL)

        result = conn.execute("PRAGMA quick_check;").fetchone()
        integrity = result[0]

        if integrity != "ok":
            raise RuntimeError(
                f"Database quick_check failed: {integrity}"
            )

        result = conn.execute("""
            SELECT name
            FROM sqlite_master
            WHERE type='table'
            AND name NOT LIKE 'sqlite_%'
            ORDER BY name
        """).fetchall()

        tables = [row["name"] for row in result]

    logger.info(
        "Database initialized with %s tables; quick_check=%s",
        len(tables),
        integrity
    )

    return tables


# 6. LIGHTWEIGHT DATABASE HEALTH CHECK
def check_database():
    with get_connection() as conn:
        conn.execute("SELECT 1").fetchone()

    return {
        "connected": True,
        "journal_mode": "wal"
    }


# --------------------------------------------------
# 7. SAVE MARKET SNAPSHOT
# --------------------------------------------------

def save_market_snapshot(
    underlying,
    spot_price,
    expiry,
    market_data,
    timestamp=None,
):
    """Persist one normalized market-data snapshot."""

    if not isinstance(underlying, str) or not underlying.strip():
        raise ValueError("Underlying is required.")

    if not isinstance(market_data, dict):
        raise ValueError("Market data must be a dictionary.")

    if timestamp is None:
        from datetime import datetime, timezone
        timestamp = datetime.now(timezone.utc).isoformat()

    payload = json.dumps(
        market_data,
        separators=(",", ":"),
        allow_nan=False,
    )

    with get_connection() as conn:
        cursor = conn.execute(
            """
            INSERT INTO market_snapshots (
                timestamp,
                underlying,
                spot_price,
                expiry,
                market_data
            )
            VALUES (?, ?, ?, ?, ?)
            """,
            (
                timestamp,
                underlying.strip(),
                spot_price,
                expiry,
                payload,
            ),
        )

        snapshot_id = cursor.lastrowid

    logger.info(
        "Market snapshot saved | ID=%s | Underlying=%s",
        snapshot_id,
        underlying,
    )

    return snapshot_id

# --------------------------------------------------
# 8. RETRIEVE HISTORICAL MARKET SNAPSHOTS
# --------------------------------------------------

def get_market_snapshots(
    underlying,
    limit=100,
    ascending=True,
):
    """Retrieve decoded historical snapshots for one underlying."""

    if not isinstance(underlying, str) or not underlying.strip():
        raise ValueError("Underlying is required.")

    if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
        raise ValueError("Limit must be a positive integer.")

    if not isinstance(ascending, bool):
        raise ValueError("Ascending must be a boolean.")

    order = "ASC" if ascending else "DESC"

    with get_connection() as conn:
        rows = conn.execute(
            f"""
            SELECT
                id,
                timestamp,
                underlying,
                spot_price,
                expiry,
                market_data
            FROM market_snapshots
            WHERE underlying = ?
            ORDER BY timestamp {order}, id {order}
            LIMIT ?
            """,
            (underlying.strip(), limit),
        ).fetchall()

    snapshots = []

    for row in rows:
        try:
            market_data = json.loads(row["market_data"])
        except (TypeError, json.JSONDecodeError) as exc:
            raise ValueError(
                f"Invalid market data JSON in snapshot {row['id']}."
            ) from exc

        snapshots.append({
            "id": row["id"],
            "timestamp": row["timestamp"],
            "underlying": row["underlying"],
            "spot_price": row["spot_price"],
            "expiry": row["expiry"],
            "market_data": market_data,
        })

    return snapshots



# --------------------------------------------------
# 9. HISTORICAL NIFTY SPOT CANDLES
# --------------------------------------------------

def save_historical_spot_candles(
    candles,
    trade_date,
    symbol="Nifty 50",
    interval="1min",
    source="KOTAK_NEO_REST",
):
    """Validate and persist historical spot candles."""

    from datetime import date, datetime
    import math

    if not isinstance(candles, list):
        raise ValueError("Candles must be a list.")

    if not candles:
        return 0

    if not isinstance(trade_date, str):
        raise ValueError("Trade date must be a string.")

    try:
        date.fromisoformat(trade_date)
    except ValueError as exc:
        raise ValueError("Invalid trade date.") from exc

    if not isinstance(symbol, str) or not symbol.strip():
        raise ValueError("Symbol is required.")

    if not isinstance(interval, str) or not interval.strip():
        raise ValueError("Interval is required.")

    if not isinstance(source, str) or not source.strip():
        raise ValueError("Source is required.")

    prepared = []
    seen = set()

    for candle in candles:
        if not isinstance(candle, (list, tuple)) or len(candle) != 6:
            raise ValueError("Each candle must contain exactly six values.")

        timestamp = candle[0]

        if not isinstance(timestamp, str):
            raise ValueError("Candle timestamp must be a string.")

        try:
            parsed = datetime.fromisoformat(
                timestamp.replace("Z", "+00:00")
            )
        except ValueError as exc:
            raise ValueError("Invalid candle timestamp.") from exc

        if parsed.date().isoformat() != trade_date:
            raise ValueError("Candle timestamp does not match trade date.")

        values = candle[1:]

        numeric = []
        for value in values:
            if isinstance(value, bool):
                raise ValueError("Boolean candle values are invalid.")

            try:
                number = float(value)
            except (TypeError, ValueError) as exc:
                raise ValueError("Candle values must be numeric.") from exc

            if not math.isfinite(number):
                raise ValueError("Non-finite candle value.")

            numeric.append(number)

        open_price, high, low, close, volume = numeric

        if min(open_price, high, low, close) < 0:
            raise ValueError("OHLC prices cannot be negative.")

        if high < max(open_price, close, low):
            raise ValueError("Invalid candle high.")

        if low > min(open_price, close, high):
            raise ValueError("Invalid candle low.")

        if volume < 0:
            raise ValueError("Volume cannot be negative.")

        if timestamp in seen:
            raise ValueError("Duplicate timestamp within input candles.")

        seen.add(timestamp)

        prepared.append((
            trade_date,
            symbol.strip(),
            interval.strip(),
            timestamp,
            open_price,
            high,
            low,
            close,
            volume,
            source.strip(),
            json.dumps(candle, separators=(",", ":"), allow_nan=False),
        ))

    with get_connection() as conn:
        before = conn.total_changes

        conn.executemany(
            """
            INSERT OR IGNORE INTO historical_spot_candles (
                trade_date, symbol, interval, candle_timestamp,
                open, high, low, close, volume, source, raw_candle
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            prepared,
        )

        inserted = conn.total_changes - before

    logger.info(
        "Historical spot candles saved | Date=%s | Inserted=%s | Received=%s",
        trade_date,
        inserted,
        len(prepared),
    )

    return inserted


def get_historical_spot_candles(
    trade_date,
    symbol="Nifty 50",
    interval="1min",
):
    """Retrieve historical spot candles chronologically."""

    from datetime import date

    if not isinstance(trade_date, str):
        raise ValueError("Trade date must be a string.")

    try:
        date.fromisoformat(trade_date)
    except ValueError as exc:
        raise ValueError("Invalid trade date.") from exc

    if not isinstance(symbol, str) or not symbol.strip():
        raise ValueError("Symbol is required.")

    if not isinstance(interval, str) or not interval.strip():
        raise ValueError("Interval is required.")

    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT *
            FROM historical_spot_candles
            WHERE trade_date = ?
              AND symbol = ?
              AND interval = ?
            ORDER BY candle_timestamp ASC, id ASC
            """,
            (trade_date, symbol.strip(), interval.strip()),
        ).fetchall()

    return [dict(row) for row in rows]


def get_market_snapshots_after_id(underlying, last_id):
    """Retrieve snapshots newer than last_id for one underlying."""
    if not isinstance(underlying, str) or not underlying.strip():
        raise ValueError("Underlying is required.")

    if isinstance(last_id, bool) or not isinstance(last_id, int) or last_id < 0:
        raise ValueError("last_id must be a non-negative integer.")

    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT
                id,
                timestamp,
                underlying,
                spot_price,
                expiry,
                market_data
            FROM market_snapshots
            WHERE underlying = ? AND id > ?
            ORDER BY id ASC
            """,
            (underlying.strip(), last_id),
        ).fetchall()

    snapshots = []

    for row in rows:
        try:
            market_data = json.loads(row["market_data"])
        except (TypeError, json.JSONDecodeError) as exc:
            raise ValueError(
                f"Invalid market data JSON in snapshot {row['id']}."
            ) from exc

        snapshots.append({
            "id": row["id"],
            "timestamp": row["timestamp"],
            "underlying": row["underlying"],
            "spot_price": row["spot_price"],
            "expiry": row["expiry"],
            "market_data": market_data,
        })

    return snapshots


def get_latest_market_snapshot_id(underlying):
    """Return the highest persisted snapshot ID for one underlying."""
    if not isinstance(underlying, str) or not underlying.strip():
        raise ValueError("Underlying is required.")

    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT id
            FROM market_snapshots
            WHERE underlying = ?
            ORDER BY id DESC
            LIMIT 1
            """,
            (underlying.strip(),),
        ).fetchone()

    return row["id"] if row else 0
