from dataclasses import dataclass
from typing import Any, Optional


class DataParserError(Exception):
    """Raised when market data cannot be parsed safely."""


@dataclass(frozen=True)
class MarketQuote:
    symbol: str
    ltp: Optional[float] = None
    previous_close: Optional[float] = None
    change: Optional[float] = None
    change_pct: Optional[float] = None
    volume: Optional[float] = None
    open_interest: Optional[float] = None
    oi_change: Optional[float] = None
    bid: Optional[float] = None
    ask: Optional[float] = None


@dataclass(frozen=True)
class OptionContract:
    symbol: str
    strike: float
    option_type: str
    expiry: Optional[str] = None
    ltp: Optional[float] = None
    previous_close: Optional[float] = None
    price_change: Optional[float] = None
    price_change_pct: Optional[float] = None
    volume: Optional[float] = None
    open_interest: Optional[float] = None
    previous_open_interest: Optional[float] = None
    oi_change: Optional[float] = None
    oi_change_pct: Optional[float] = None
    bid: Optional[float] = None
    ask: Optional[float] = None


def _number(value, field_name):
    """Convert a numeric API value safely."""

    if value is None or value == "":
        return None

    if isinstance(value, bool):
        raise DataParserError(
            f"Invalid numeric value for {field_name}."
        )

    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        raise DataParserError(
            f"Invalid numeric value for {field_name}."
        ) from None

    if result != result or result in (float("inf"), float("-inf")):
        raise DataParserError(
            f"Non-finite numeric value for {field_name}."
        )

    return result


def _first(record, *keys):
    """Return the first present, non-null alias."""

    for key in keys:
        if key in record and record[key] is not None:
            return record[key]

    return None


def unwrap_data(payload):
    """
    Unwrap common API response envelopes.

    Does not assume a particular Kotak endpoint schema.
    """

    if isinstance(payload, list):
        return payload

    if not isinstance(payload, dict):
        raise DataParserError("API response must be an object or list.")

    current = payload

    for _ in range(3):
        if not isinstance(current, dict):
            break

        if "data" not in current:
            break

        current = current["data"]

    if not isinstance(current, (dict, list)):
        raise DataParserError("Unexpected API response data structure.")

    return current


def parse_quote(record, symbol=None):
    """Normalize one quote record."""

    if not isinstance(record, dict):
        raise DataParserError("Quote record must be an object.")

    resolved_symbol = symbol or _first(
        record, "symbol", "tradingSymbol", "instrumentName", "display_symbol"
    )

    if not isinstance(resolved_symbol, str) or not resolved_symbol.strip():
        raise DataParserError("Quote symbol is missing.")

    ohlc = record.get("ohlc")
    if not isinstance(ohlc, dict):
        ohlc = {}

    return MarketQuote(
        symbol=resolved_symbol.strip(),
        ltp=_number(
            _first(record, "ltp", "lastPrice", "last_price"),
            "ltp",
        ),
        previous_close=_number(
            _first(
                record,
                "previousClose",
                "prevClose",
                "previous_close",
            ) if _first(
                record, "previousClose", "prevClose", "previous_close"
            ) is not None else ohlc.get("close"),
            "previous_close",
        ),
        change=_number(
            _first(record, "change", "netChange"),
            "change",
        ),
        change_pct=_number(
            _first(
                record,
                "changePct",
                "changePercent",
                "percentChange",
                "per_change",
            ),
            "change_pct",
        ),
        volume=_number(
            _first(record, "volume", "tradedVolume", "last_volume"),
            "volume",
        ),
        open_interest=_number(
            _first(record, "openInterest", "oi", "open_int"),
            "open_interest",
        ),
        oi_change=_number(
            _first(record, "oiChange", "changeInOI"),
            "oi_change",
        ),
        bid=_number(
            _first(record, "bid", "bestBid"),
            "bid",
        ),
        ask=_number(
            _first(record, "ask", "bestAsk"),
            "ask",
        ),
    )


def parse_quotes(payload):
    """Normalize a collection of quote records."""

    data = unwrap_data(payload)

    if isinstance(data, dict):
        if "quotes" in data:
            data = data["quotes"]
        elif "records" in data:
            data = data["records"]
        else:
            data = [data]

    if not isinstance(data, list):
        raise DataParserError("Quote collection must be a list.")

    return [parse_quote(item) for item in data]


def parse_option_contract(record):
    """Normalize one option contract."""

    if not isinstance(record, dict):
        raise DataParserError("Option record must be an object.")

    symbol = _first(
        record, "symbol", "tradingSymbol", "instrumentName", "display_symbol"
    )

    strike = _number(
        _first(record, "strike", "strikePrice", "strike_price"),
        "strike",
    )

    option_type = _first(
        record, "optionType", "instrumentType", "type"
    )

    if not isinstance(symbol, str) or not symbol.strip():
        raise DataParserError("Option symbol is missing.")

    if strike is None or strike < 0:
        raise DataParserError("Invalid option strike.")

    if not isinstance(option_type, str):
        raise DataParserError("Option type is missing.")

    option_type = option_type.strip().upper()

    if option_type not in ("CE", "PE"):
        raise DataParserError("Option type must be CE or PE.")

    expiry = _first(record, "expiry", "expiryDate", "expiry_date")

    if expiry is not None:
        expiry = str(expiry)

    return OptionContract(
        symbol=symbol.strip(),
        strike=strike,
        option_type=option_type,
        expiry=expiry,
        ltp=_number(
            _first(record, "ltp", "lastPrice"),
            "ltp",
        ),
        previous_close=_number(
            _first(record, "previousClose", "prevClose"),
            "previous_close",
        ),
        price_change=_number(
            _first(record, "priceChange", "change", "chg"),
            "price_change",
        ),
        price_change_pct=_number(
            _first(record, "priceChangePct", "changePct", "chgPct"),
            "price_change_pct",
        ),
        volume=_number(
            _first(record, "volume", "tradedVolume", "last_volume"),
            "volume",
        ),
        open_interest=_number(
            _first(record, "openInterest", "oi", "open_int"),
            "open_interest",
        ),
        previous_open_interest=_number(
            _first(record, "previousOpenInterest", "previous_oi"),
            "previous_open_interest",
        ),
        oi_change=_number(
            _first(record, "oiChange", "changeInOI"),
            "oi_change",
        ),
        oi_change_pct=_number(
            _first(record, "oiChangePct", "changePct"),
            "oi_change_pct",
        ),
        bid=_number(
            _first(record, "bid", "bestBid"),
            "bid",
        ),
        ask=_number(
            _first(record, "ask", "bestAsk"),
            "ask",
        ),
    )


def parse_option_chain(payload):
    """
    Normalize Kotak's documented nested CE/PE option-chain format.
    Also supports the earlier flat-list test format.
    """

    data = unwrap_data(payload)

    if isinstance(data, list):
        return [parse_option_contract(item) for item in data]

    if not isinstance(data, dict):
        raise DataParserError("Option chain must be an object or list.")

    if "options" in data:
        records = data["options"]
        if not isinstance(records, list):
            raise DataParserError("Options must be a list.")
        return [parse_option_contract(item) for item in records]

    if "records" in data:
        records = data["records"]
        if not isinstance(records, list):
            raise DataParserError("Records must be a list.")
        return [parse_option_contract(item) for item in records]

    if "call" not in data or "put" not in data:
        raise DataParserError("Option-chain CE/PE records were not found.")

    calls = data["call"]
    puts = data["put"]

    if not isinstance(calls, list) or not isinstance(puts, list):
        raise DataParserError("CE/PE records must be lists.")

    common = data.get("common_data") or {}

    if not isinstance(common, dict):
        raise DataParserError("Invalid option-chain common data.")

    expiry = common.get("expiryDt")
    contracts = []

    for option_type, records in (("CE", calls), ("PE", puts)):
        for item in records:
            if not isinstance(item, dict):
                raise DataParserError("Option contract must be an object.")

            # Support both legacy nested format and actual Kotak format.
            instrument = item.get("instrument", item.get("inst"))
            quote = item.get("quote")
            oi = item.get("openInterest", item.get("oi"))

            if not isinstance(instrument, dict):
                raise DataParserError("Option instrument data is missing.")

            if not isinstance(quote, dict):
                raise DataParserError("Option quote data is missing.")

            if not isinstance(oi, dict):
                raise DataParserError("Option open-interest data is missing.")

            current_oi = _number(
                _first(oi, "current", "cur"), "current_oi"
            )
            previous_oi = _number(
                _first(oi, "previous", "prev"), "previous_oi"
            )
            ltp = _number(quote.get('ltp'), 'ltp')
            previous_close = _number(
                _first(quote, "prevClose", "pc"), "previous_close"
            )

            oi_change = (
                current_oi - previous_oi
                if current_oi is not None and previous_oi is not None
                else None
            )
            oi_change_pct = (
                round(oi_change / previous_oi * 100, 2)
                if oi_change is not None and previous_oi not in (None, 0)
                else None
            )
            price_change = (
                ltp - previous_close
                if ltp is not None and previous_close is not None
                else None
            )
            price_change_pct = (
                round(price_change / previous_close * 100, 2)
                if price_change is not None and previous_close not in (None, 0)
                else None
            )

            record = {
                "symbol": instrument.get("symbol", instrument.get("neoSymbol")),
                "strikePrice": instrument.get("strikePrice", instrument.get("strkPrc")),
                "optionType": instrument.get("optionType", instrument.get("optType", option_type)),
                "expiry": instrument.get("expiry", instrument.get("exp", expiry)),
                "ltp": ltp,
                "previousClose": previous_close,
                "priceChange": price_change,
                "priceChangePct": price_change_pct,
                "volume": _first(quote, "volume", "vol"),
                "openInterest": current_oi,
                "previousOpenInterest": previous_oi,
                "oiChange": oi_change,
                "oiChangePct": oi_change_pct,
            }

            contract = parse_option_contract(record)

            if contract.option_type != option_type:
                raise DataParserError(
                    "Option type does not match its CE/PE collection."
                )

            contracts.append(contract)

    return contracts


@dataclass(frozen=True)
class PositionRecord:
    """Normalized read-only Kotak position record."""

    trading_symbol: Optional[str] = None
    symbol: Optional[str] = None
    exchange_segment: Optional[str] = None
    product: Optional[str] = None
    series: Optional[str] = None
    instrument_type: Optional[str] = None
    option_type: Optional[str] = None
    strike: Optional[float] = None
    expiry: Optional[str] = None

    carry_forward_buy_qty: Optional[float] = None
    carry_forward_sell_qty: Optional[float] = None
    intraday_buy_qty: Optional[float] = None
    intraday_sell_qty: Optional[float] = None

    carry_forward_buy_amount: Optional[float] = None
    carry_forward_sell_amount: Optional[float] = None
    buy_amount: Optional[float] = None
    sell_amount: Optional[float] = None

    lot_size: Optional[float] = None
    multiplier: Optional[float] = None
    uploaded_price: Optional[float] = None
    disclosed_quantity: Optional[float] = None


def parse_position(record):
    """Normalize one Kotak position record without deriving P&L."""

    if not isinstance(record, dict):
        raise DataParserError("Position record must be an object.")

    def number_field(key):
        return _number(record.get(key), key)

    def text_field(key):
        value = record.get(key)
        return str(value) if value is not None else None

    return PositionRecord(
        trading_symbol=text_field("trdSym"),
        symbol=text_field("sym"),
        exchange_segment=text_field("exSeg"),
        product=text_field("prod"),
        series=text_field("series"),
        instrument_type=text_field("type"),
        option_type=text_field("optTp"),
        strike=number_field("stkPrc"),
        expiry=text_field("expDt") or text_field("exp"),

        carry_forward_buy_qty=number_field("cfBuyQty"),
        carry_forward_sell_qty=number_field("cfSellQty"),
        intraday_buy_qty=number_field("flBuyQty"),
        intraday_sell_qty=number_field("flSellQty"),

        carry_forward_buy_amount=number_field("cfBuyAmt"),
        carry_forward_sell_amount=number_field("cfSellAmt"),
        buy_amount=number_field("buyAmt"),
        sell_amount=number_field("sellAmt"),

        lot_size=number_field("lotSz"),
        multiplier=number_field("multiplier"),
        uploaded_price=number_field("upldPrc"),
        disclosed_quantity=number_field("dscQty"),
    )


def parse_positions(payload):
    """Normalize a Kotak positions response."""

    data = unwrap_data(payload)

    if not isinstance(data, list):
        raise DataParserError("Positions response must contain a list.")

    return [parse_position(item) for item in data]
