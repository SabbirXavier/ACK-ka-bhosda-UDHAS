"""Master Options Dashboard backend support for NSE & BSE indices.

Provides index metadata, TradingView symbol mappings, Black-Scholes Greeks
estimation, Indian F&O charges calculation, and clearly-labeled read-only
fallback preview snapshots when live broker data is offline.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any


@dataclass(frozen=True)
class IndexConfig:
    id: str
    exchange: str  # "NSE" or "BSE"
    name: str
    short_name: str
    tv_symbol: str
    tv_vix_symbol: str
    spot_base: float
    strike_step: int
    lot_size: int
    expiry_day: str
    freeze_qty: int
    heavyweights: tuple[dict[str, Any], ...]


INDEX_REGISTRY: dict[str, IndexConfig] = {
    "NIFTY": IndexConfig(
        id="NIFTY",
        exchange="NSE",
        name="NIFTY 50",
        short_name="NIFTY",
        tv_symbol="NSE:NIFTY",
        tv_vix_symbol="NSE:INDIAVIX",
        spot_base=24250.0,
        strike_step=50,
        lot_size=65,
        expiry_day="Tuesday",
        freeze_qty=1800,
        heavyweights=(
            {"symbol": "HDFCBANK", "tv": "NSE:HDFCBANK", "weight": 11.8},
            {"symbol": "RELIANCE", "tv": "NSE:RELIANCE", "weight": 8.9},
            {"symbol": "ICICIBANK", "tv": "NSE:ICICIBANK", "weight": 8.2},
            {"symbol": "INFY", "tv": "NSE:INFY", "weight": 5.9},
            {"symbol": "ITC", "tv": "NSE:ITC", "weight": 4.2},
            {"symbol": "TCS", "tv": "NSE:TCS", "weight": 4.0},
            {"symbol": "LT", "tv": "NSE:LT", "weight": 3.8},
            {"symbol": "BHARTIARTL", "tv": "NSE:BHARTIARTL", "weight": 3.7},
        ),
    ),
    "BANKNIFTY": IndexConfig(
        id="BANKNIFTY",
        exchange="NSE",
        name="NIFTY BANK",
        short_name="BANKNIFTY",
        tv_symbol="NSE:BANKNIFTY",
        tv_vix_symbol="NSE:INDIAVIX",
        spot_base=51800.0,
        strike_step=100,
        lot_size=30,
        expiry_day="Wednesday",
        freeze_qty=900,
        heavyweights=(
            {"symbol": "HDFCBANK", "tv": "NSE:HDFCBANK", "weight": 28.4},
            {"symbol": "ICICIBANK", "tv": "NSE:ICICIBANK", "weight": 23.1},
            {"symbol": "SBIN", "tv": "NSE:SBIN", "weight": 10.6},
            {"symbol": "KOTAKBANK", "tv": "NSE:KOTAKBANK", "weight": 9.8},
            {"symbol": "AXISBANK", "tv": "NSE:AXISBANK", "weight": 9.2},
            {"symbol": "INDUSINDBK", "tv": "NSE:INDUSINDBK", "weight": 5.1},
        ),
    ),
    "FINNIFTY": IndexConfig(
        id="FINNIFTY",
        exchange="NSE",
        name="NIFTY FIN SERVICE",
        short_name="FINNIFTY",
        tv_symbol="NSE:CNXFINANCE",
        tv_vix_symbol="NSE:INDIAVIX",
        spot_base=23900.0,
        strike_step=50,
        lot_size=60,
        expiry_day="Tuesday",
        freeze_qty=1800,
        heavyweights=(
            {"symbol": "HDFCBANK", "tv": "NSE:HDFCBANK", "weight": 31.2},
            {"symbol": "ICICIBANK", "tv": "NSE:ICICIBANK", "weight": 20.5},
            {"symbol": "BAJFINANCE", "tv": "NSE:BAJFINANCE", "weight": 9.1},
            {"symbol": "SBIN", "tv": "NSE:SBIN", "weight": 7.8},
            {"symbol": "AXISBANK", "tv": "NSE:AXISBANK", "weight": 6.9},
            {"symbol": "KOTAKBANK", "tv": "NSE:KOTAKBANK", "weight": 6.4},
        ),
    ),
    "MIDCPNIFTY": IndexConfig(
        id="MIDCPNIFTY",
        exchange="NSE",
        name="NIFTY MIDCAP SELECT",
        short_name="MIDCPNIFTY",
        tv_symbol="NSE:MIDCPNIFTY",
        tv_vix_symbol="NSE:INDIAVIX",
        spot_base=12650.0,
        strike_step=25,
        lot_size=120,
        expiry_day="Monday",
        freeze_qty=2800,
        heavyweights=(
            {"symbol": "PERSISTENT", "tv": "NSE:PERSISTENT", "weight": 6.8},
            {"symbol": "COFORGE", "tv": "NSE:COFORGE", "weight": 5.9},
            {"symbol": "DIXON", "tv": "NSE:DIXON", "weight": 5.4},
            {"symbol": "CUMMINSIND", "tv": "NSE:CUMMINSIND", "weight": 5.1},
            {"symbol": "LUPIN", "tv": "NSE:LUPIN", "weight": 4.9},
            {"symbol": "INDIANHOTELS", "tv": "NSE:INDHOTEL", "weight": 4.7},
        ),
    ),
    "SENSEX": IndexConfig(
        id="SENSEX",
        exchange="BSE",
        name="BSE SENSEX",
        short_name="SENSEX",
        tv_symbol="BSE:SENSEX",
        tv_vix_symbol="NSE:INDIAVIX",
        spot_base=79800.0,
        strike_step=100,
        lot_size=20,
        expiry_day="Thursday",
        freeze_qty=1000,
        heavyweights=(
            {"symbol": "HDFCBANK", "tv": "BSE:HDFCBANK", "weight": 13.5},
            {"symbol": "RELIANCE", "tv": "BSE:RELIANCE", "weight": 11.2},
            {"symbol": "ICICIBANK", "tv": "BSE:ICICIBANK", "weight": 9.4},
            {"symbol": "INFY", "tv": "BSE:INFY", "weight": 6.8},
            {"symbol": "ITC", "tv": "BSE:ITC", "weight": 4.9},
            {"symbol": "TCS", "tv": "BSE:TCS", "weight": 4.5},
        ),
    ),
    "BANKEX": IndexConfig(
        id="BANKEX",
        exchange="BSE",
        name="BSE BANKEX",
        short_name="BANKEX",
        tv_symbol="BSE:BANKEX",
        tv_vix_symbol="NSE:INDIAVIX",
        spot_base=59200.0,
        strike_step=100,
        lot_size=30,
        expiry_day="Monday",
        freeze_qty=900,
        heavyweights=(
            {"symbol": "HDFCBANK", "tv": "BSE:HDFCBANK", "weight": 26.8},
            {"symbol": "ICICIBANK", "tv": "BSE:ICICIBANK", "weight": 24.0},
            {"symbol": "SBIN", "tv": "BSE:SBIN", "weight": 11.5},
            {"symbol": "AXISBANK", "tv": "BSE:AXISBANK", "weight": 10.1},
            {"symbol": "KOTAKBANK", "tv": "BSE:KOTAKBANK", "weight": 9.3},
            {"symbol": "INDUSINDBK", "tv": "BSE:INDUSINDBK", "weight": 4.8},
        ),
    ),
}


def list_indices(exchange: str | None = None) -> list[dict[str, Any]]:
    ex = exchange.strip().upper() if exchange else None
    items = []
    for cfg in INDEX_REGISTRY.values():
        if ex and ex != "ALL" and cfg.exchange != ex:
            continue
        items.append({
            "id": cfg.id,
            "exchange": cfg.exchange,
            "name": cfg.name,
            "short_name": cfg.short_name,
            "tv_symbol": cfg.tv_symbol,
            "tv_vix_symbol": cfg.tv_vix_symbol,
            "strike_step": cfg.strike_step,
            "lot_size": cfg.lot_size,
            "expiry_day": cfg.expiry_day,
            "freeze_qty": cfg.freeze_qty,
            "heavyweights": list(cfg.heavyweights),
        })
    return items


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _norm_pdf(x: float) -> float:
    return math.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)


def black_scholes_greeks(
    spot: float,
    strike: float,
    dte_days: float,
    iv_pct: float,
    option_type: str,
    risk_free_rate: float = 0.068,
) -> dict[str, float]:
    """Compute option theoretical price and Greeks (CE or PE)."""
    t = max(dte_days, 0.05) / 365.0
    sigma = max(iv_pct, 1.0) / 100.0
    s = max(spot, 1.0)
    k = max(strike, 1.0)
    r = risk_free_rate

    sqrt_t = math.sqrt(t)
    d1 = (math.log(s / k) + (r + 0.5 * sigma * sigma) * t) / (sigma * sqrt_t)
    d2 = d1 - sigma * sqrt_t

    pdf_d1 = _norm_pdf(d1)
    if option_type.upper() == "CE":
        price = s * _norm_cdf(d1) - k * math.exp(-r * t) * _norm_cdf(d2)
        delta = _norm_cdf(d1)
        theta_annual = (
            -(s * pdf_d1 * sigma) / (2.0 * sqrt_t)
            - r * k * math.exp(-r * t) * _norm_cdf(d2)
        )
    else:
        price = k * math.exp(-r * t) * _norm_cdf(-d2) - s * _norm_cdf(-d1)
        delta = _norm_cdf(d1) - 1.0
        theta_annual = (
            -(s * pdf_d1 * sigma) / (2.0 * sqrt_t)
            + r * k * math.exp(-r * t) * _norm_cdf(-d2)
        )

    gamma = pdf_d1 / (s * sigma * sqrt_t)
    vega = (s * pdf_d1 * sqrt_t) / 100.0  # per 1% IV move
    theta_day = theta_annual / 365.0

    return {
        "price": round(max(price, 0.05), 2),
        "delta": round(delta, 3),
        "gamma": round(gamma, 5),
        "theta": round(theta_day, 2),
        "vega": round(vega, 2),
    }


def calculate_indian_fno_charges(
    buy_price: float,
    sell_price: float,
    quantity: int,
    exchange: str = "NSE",
    brokerage_per_order: float = 20.0,
) -> dict[str, float]:
    """Estimate round-trip Indian index option charges (buy + sell)."""
    qty = max(int(quantity), 0)
    buy_value = max(buy_price, 0.0) * qty
    sell_value = max(sell_price, 0.0) * qty
    turnover = buy_value + sell_value

    brokerage = brokerage_per_order * 2.0
    stt = sell_value * 0.001  # 0.1% on sell premium (post-Oct 2024 index options)
    ex_rate = 0.0003503 if exchange.upper() == "NSE" else 0.000325
    exchange_txn = turnover * ex_rate
    sebi = turnover * 0.000001  # Rs 10 per crore
    stamp_duty = buy_value * 0.00003  # 0.003% on buy side
    gst = (brokerage + exchange_txn + sebi) * 0.18

    total_charges = brokerage + stt + exchange_txn + sebi + stamp_duty + gst
    gross_pnl = sell_value - buy_value
    net_pnl = gross_pnl - total_charges
    breakeven_pts = (total_charges / qty) if qty > 0 else 0.0

    return {
        "turnover": round(turnover, 2),
        "brokerage": round(brokerage, 2),
        "stt": round(stt, 2),
        "exchange_txn": round(exchange_txn, 2),
        "sebi": round(sebi, 2),
        "stamp_duty": round(stamp_duty, 2),
        "gst": round(gst, 2),
        "total_charges": round(total_charges, 2),
        "gross_pnl": round(gross_pnl, 2),
        "net_pnl": round(net_pnl, 2),
        "breakeven_pts": round(breakeven_pts, 2),
    }


def get_master_overview(index_id: str = "NIFTY") -> dict[str, Any]:
    """Return index config and metadata for the Master Options Dashboard."""
    key = (index_id or "NIFTY").strip().upper()
    if key not in INDEX_REGISTRY:
        raise ValueError(f"Unknown index '{index_id}'. Valid: {', '.join(INDEX_REGISTRY)}")
    cfg = INDEX_REGISTRY[key]
    return {
        "status": "OK",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "selected_index": {
            "id": cfg.id,
            "exchange": cfg.exchange,
            "name": cfg.name,
            "short_name": cfg.short_name,
            "tv_symbol": cfg.tv_symbol,
            "tv_vix_symbol": cfg.tv_vix_symbol,
            "spot_base": cfg.spot_base,
            "strike_step": cfg.strike_step,
            "lot_size": cfg.lot_size,
            "expiry_day": cfg.expiry_day,
            "freeze_qty": cfg.freeze_qty,
            "heavyweights": list(cfg.heavyweights),
        },
        "indices": list_indices(),
        "execution_enabled": False,
        "trading_mode": "PAPER",
    }
