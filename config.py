import os
import logging
from pathlib import Path
from dataclasses import dataclass
from logging.handlers import RotatingFileHandler

from dotenv import load_dotenv


# --------------------------------------------------
# 1. PROJECT PATHS
# --------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent

load_dotenv(BASE_DIR / ".env")


# --------------------------------------------------
# 2. ENVIRONMENT PARSERS
# --------------------------------------------------

def get_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)

    if value is None:
        return default

    value = value.strip().lower()

    if value in {"true", "1", "yes", "on"}:
        return True

    if value in {"false", "0", "no", "off"}:
        return False

    raise ValueError(f"Invalid boolean value for {name}")


def get_int(name: str, default: int) -> int:
    return int(os.getenv(name, str(default)))


def get_float(name: str, default: float) -> float:
    return float(os.getenv(name, str(default)))


def get_str(name: str, default: str) -> str:
    return os.getenv(name, default).strip()


# --------------------------------------------------
# 3. APPLICATION SETTINGS
# --------------------------------------------------

@dataclass
class Settings:

    app_name: str
    host: str
    port: int
    log_level: str

    broker: str

    nifty_canonical_symbol: str
    nifty_symbol_aliases: tuple[str, ...]

    neo_consumer_key: str
    neo_mobile_number: str
    neo_ucc: str
    neo_mpin: str

    trading_mode: str

    default_refresh_interval: int
    market_poll_interval: float
    snapshot_interval: int

    window_1: int
    window_2: int
    window_3: int

    paper_initial_capital: float
    paper_include_charges: bool

    enable_live_execution: bool
    max_order_lots: int

    enable_pnl_watchdog: bool
    daily_loss_limit: float
    pnl_check_interval: int

    enable_auto_kill_switch: bool
    cancel_pending_orders: bool
    square_off_positions: bool
    verify_square_off: bool
    lock_until_next_session: bool

    enable_android_alert: bool
    enable_android_vibration: bool

    database_file: Path

    @property
    def is_live_execution_authorized(self) -> bool:
        return (
            self.trading_mode == "LIVE_EXECUTION"
            and self.enable_live_execution is True
        )

    def validate(self) -> None:

        valid_modes = {
            "OFFLINE",
            "LIVE_DATA",
            "PAPER",
            "LIVE_MONITOR",
            "LIVE_EXECUTION",
        }

        if self.trading_mode not in valid_modes:
            raise ValueError(
                f"Invalid trading mode: {self.trading_mode}"
            )

        if self.default_refresh_interval not in {
            1, 2, 3, 5, 10, 30, 60
        }:
            raise ValueError("Invalid dashboard refresh interval")

        if self.port < 1 or self.port > 65535:
            raise ValueError("Invalid server port")

        if self.market_poll_interval < 1:
            raise ValueError("Market poll interval must be >= 1 second")

        if not self.nifty_canonical_symbol.strip():
            raise ValueError("NIFTY canonical symbol must not be empty")

        if not self.nifty_symbol_aliases:
            raise ValueError("At least one NIFTY symbol alias is required")

        if self.nifty_canonical_symbol.casefold() not in {
            symbol.strip().casefold() for symbol in self.nifty_symbol_aliases
        }:
            raise ValueError("NIFTY aliases must include the canonical symbol")

        if self.snapshot_interval <= 0:
            raise ValueError("Snapshot interval must be positive")

        if self.max_order_lots <= 0:
            raise ValueError("Maximum order lots must be positive")

        if self.paper_initial_capital <= 0:
            raise ValueError("Paper capital must be positive")

        if self.daily_loss_limit >= 0:
            raise ValueError("Daily loss limit must be negative")

        if self.pnl_check_interval <= 0:
            raise ValueError("P&L check interval must be positive")

        if not (
            0 < self.window_1 < self.window_2 < self.window_3
        ):
            raise ValueError("Momentum windows must be increasing")

        if self.enable_auto_kill_switch and not self.enable_pnl_watchdog:
            raise ValueError(
                "Kill switch requires P&L watchdog"
            )

        if self.trading_mode in {
            "LIVE_DATA",
            "LIVE_MONITOR",
            "LIVE_EXECUTION",
        }:
            if not self.neo_consumer_key:
                logging.warning(
                    "Kotak API credentials are not configured"
                )

        if self.trading_mode == "LIVE_EXECUTION":
            if not self.enable_live_execution:
                logging.warning(
                    "LIVE_EXECUTION requested but authorization is disabled"
                )


# --------------------------------------------------
# 4. LOAD SETTINGS
# --------------------------------------------------

def load_settings() -> Settings:

    settings = Settings(

        app_name=get_str("APP_NAME", "MARKET_BRAIN"),
        host=get_str("HOST", "127.0.0.1"),
        port=get_int("PORT", 8080),
        log_level=get_str("LOG_LEVEL", "INFO").upper(),

        broker=get_str("BROKER", "KOTAK_NEO"),

        nifty_canonical_symbol=get_str("NIFTY_CANONICAL_SYMBOL", "NIFTY 50"),
        nifty_symbol_aliases=tuple(
            alias.strip()
            for alias in get_str(
                "NIFTY_SYMBOL_ALIASES", "NIFTY,NIFTY 50,Nifty 50-IN"
            ).split(",")
            if alias.strip()
        ),

        neo_consumer_key=get_str("NEO_CONSUMER_KEY", ""),
        neo_mobile_number=get_str("NEO_MOBILE_NUMBER", ""),
        neo_ucc=get_str("NEO_UCC", ""),
        neo_mpin=get_str("NEO_MPIN", ""),

        trading_mode=get_str("TRADING_MODE", "PAPER").upper(),

        default_refresh_interval=get_int(
            "DEFAULT_REFRESH_INTERVAL", 1
        ),
        market_poll_interval=get_float(
            "MARKET_POLL_INTERVAL", 2.5
        ),
        snapshot_interval=get_int("SNAPSHOT_INTERVAL", 30),

        window_1=get_int("WINDOW_1", 3),
        window_2=get_int("WINDOW_2", 5),
        window_3=get_int("WINDOW_3", 10),

        paper_initial_capital=get_float(
            "PAPER_INITIAL_CAPITAL", 100000
        ),
        paper_include_charges=get_bool(
            "PAPER_INCLUDE_CHARGES", True
        ),

        enable_live_execution=get_bool(
            "ENABLE_LIVE_EXECUTION", False
        ),
        max_order_lots=get_int("MAX_ORDER_LOTS", 1),

        enable_pnl_watchdog=get_bool(
            "ENABLE_PNL_WATCHDOG", False
        ),
        daily_loss_limit=get_float(
            "DAILY_LOSS_LIMIT", -3000
        ),
        pnl_check_interval=get_int(
            "PNL_CHECK_INTERVAL", 5
        ),

        enable_auto_kill_switch=get_bool(
            "ENABLE_AUTO_KILL_SWITCH", False
        ),
        cancel_pending_orders=get_bool(
            "CANCEL_PENDING_ORDERS", True
        ),
        square_off_positions=get_bool(
            "SQUARE_OFF_POSITIONS", True
        ),
        verify_square_off=get_bool(
            "VERIFY_SQUARE_OFF", True
        ),
        lock_until_next_session=get_bool(
            "LOCK_UNTIL_NEXT_SESSION", True
        ),

        enable_android_alert=get_bool(
            "ENABLE_ANDROID_ALERT", True
        ),
        enable_android_vibration=get_bool(
            "ENABLE_ANDROID_VIBRATION", True
        ),

        database_file=BASE_DIR / get_str(
            "DATABASE_FILE", "market_brain.db"
        ),
    )

    settings.validate()

    return settings


# --------------------------------------------------
# 5. GLOBAL SETTINGS INSTANCE
# --------------------------------------------------

settings = load_settings()


# --------------------------------------------------
# 6. LOGGING CONFIGURATION
# --------------------------------------------------

def setup_logging() -> logging.Logger:

    log_dir = BASE_DIR / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)

    log_level = getattr(
        logging,
        settings.log_level,
        None
    )

    if not isinstance(log_level, int):
        raise ValueError("Invalid logging level")

    logger = logging.getLogger("MARKET_BRAIN")
    logger.setLevel(log_level)
    logger.propagate = False

    if logger.handlers:
        return logger

    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)s | %(name)s | %(message)s"
    )

    file_handler = RotatingFileHandler(
        log_dir / "market_brain.log",
        maxBytes=5 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8"
    )

    console_handler = logging.StreamHandler()

    file_handler.setFormatter(formatter)
    console_handler.setFormatter(formatter)

    logger.addHandler(file_handler)
    logger.addHandler(console_handler)

    return logger


logger = setup_logging()
