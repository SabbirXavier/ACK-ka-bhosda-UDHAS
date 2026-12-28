import pytest

from core.data_parser import (
    DataParserError,
    MarketQuote,
    OptionContract,
    parse_quote,
    parse_quotes,
    parse_option_contract,
    parse_option_chain,
    unwrap_data,
)


def test_parse_quote():
    quote = parse_quote({
        "symbol": "NIFTY",
        "ltp": "25000.50",
        "prevClose": "24900",
        "change": "100.50",
        "changePct": "0.40",
        "volume": "150000",
        "openInterest": "50000",
        "oiChange": "2500",
        "bid": "25000",
        "ask": "25001",
    })

    assert isinstance(quote, MarketQuote)
    assert quote.symbol == "NIFTY"
    assert quote.ltp == 25000.50
    assert quote.previous_close == 24900
    assert quote.oi_change == 2500


def test_quote_missing_optional_fields():
    quote = parse_quote({"symbol": "SENSEX"})

    assert quote.ltp is None
    assert quote.open_interest is None


def test_quote_symbol_override():
    quote = parse_quote({"ltp": 100}, symbol="NIFTY")

    assert quote.symbol == "NIFTY"


def test_quote_missing_symbol_rejected():
    with pytest.raises(DataParserError):
        parse_quote({"ltp": 100})


def test_invalid_numeric_value_rejected():
    with pytest.raises(DataParserError):
        parse_quote({
            "symbol": "NIFTY",
            "ltp": "invalid",
        })


def test_boolean_numeric_value_rejected():
    with pytest.raises(DataParserError):
        parse_quote({
            "symbol": "NIFTY",
            "ltp": True,
        })


def test_non_finite_numeric_value_rejected():
    with pytest.raises(DataParserError):
        parse_quote({
            "symbol": "NIFTY",
            "ltp": "NaN",
        })


def test_parse_quotes():
    quotes = parse_quotes({
        "data": {
            "quotes": [
                {"symbol": "NIFTY", "ltp": "25000"},
                {"symbol": "SENSEX", "ltp": "82000"},
            ]
        }
    })

    assert len(quotes) == 2
    assert quotes[0].symbol == "NIFTY"
    assert quotes[1].ltp == 82000


def test_parse_option_contract_ce():
    contract = parse_option_contract({
        "symbol": "NIFTY 25000 CE",
        "strikePrice": "25000",
        "optionType": "CE",
        "expiryDate": "2026-12-31",
        "ltp": "120.50",
        "openInterest": "500000",
        "oiChange": "25000",
        "oiChangePct": "5.0",
    })

    assert isinstance(contract, OptionContract)
    assert contract.option_type == "CE"
    assert contract.strike == 25000
    assert contract.ltp == 120.50
    assert contract.oi_change == 25000


def test_parse_option_contract_pe():
    contract = parse_option_contract({
        "symbol": "NIFTY 25000 PE",
        "strike": 25000,
        "type": "PE",
    })

    assert contract.option_type == "PE"


def test_invalid_option_type_rejected():
    with pytest.raises(DataParserError):
        parse_option_contract({
            "symbol": "NIFTY",
            "strike": 25000,
            "optionType": "FUT",
        })


def test_negative_strike_rejected():
    with pytest.raises(DataParserError):
        parse_option_contract({
            "symbol": "NIFTY",
            "strike": -25000,
            "optionType": "CE",
        })


def test_missing_strike_rejected():
    with pytest.raises(DataParserError):
        parse_option_contract({
            "symbol": "NIFTY",
            "optionType": "CE",
        })


def test_parse_option_chain():
    contracts = parse_option_chain({
        "data": {
            "options": [
                {
                    "symbol": "NIFTY 25000 CE",
                    "strike": 25000,
                    "optionType": "CE",
                },
                {
                    "symbol": "NIFTY 25000 PE",
                    "strike": 25000,
                    "optionType": "PE",
                },
            ]
        }
    })

    assert len(contracts) == 2
    assert contracts[0].option_type == "CE"
    assert contracts[1].option_type == "PE"


def test_option_chain_missing_records_rejected():
    with pytest.raises(DataParserError):
        parse_option_chain({"data": {"unexpected": []}})


def test_unwrap_list():
    result = unwrap_data([{"symbol": "NIFTY"}])

    assert len(result) == 1


def test_unwrap_invalid_response_rejected():
    with pytest.raises(DataParserError):
        unwrap_data("invalid")


def test_empty_optional_values():
    quote = parse_quote({
        "symbol": "NIFTY",
        "ltp": "",
    })

    assert quote.ltp is None


def test_kotak_nested_option_chain():
    payload = {
        "data": {
            "common_data": {
                "mktLot": "65",
                "multiplier": "1",
                "unlSymbol": "NIFTY",
                "exSeg": "nse_fo",
                "expiryDt": "2026-12-31",
            },
            "call": [
                {
                    "instrument": {
                        "neoSymbol": "nse_fo|1001",
                        "symbol": "NIFTY26DEC25000CE",
                        "optionType": "CE",
                        "strikePrice": "25000",
                        "moneyness": "ATM",
                    },
                    "quote": {
                        "ltp": "120.50",
                        "prevClose": "110.00",
                        "volume": 250000,
                    },
                    "openInterest": {
                        "current": 500000,
                        "previous": 475000,
                        "change": 25000,
                        "changePct": 5.26,
                    },
                }
            ],
            "put": [
                {
                    "instrument": {
                        "neoSymbol": "nse_fo|1002",
                        "symbol": "NIFTY26DEC25000PE",
                        "optionType": "PE",
                        "strikePrice": "25000",
                        "moneyness": "ATM",
                    },
                    "quote": {
                        "ltp": "115.25",
                        "prevClose": "120.00",
                        "volume": 300000,
                    },
                    "openInterest": {
                        "current": 600000,
                        "previous": 620000,
                        "change": -20000,
                        "changePct": -3.23,
                    },
                }
            ],
        }
    }

    contracts = parse_option_chain(payload)

    assert len(contracts) == 2

    ce, pe = contracts

    assert ce.symbol == "NIFTY26DEC25000CE"
    assert ce.option_type == "CE"
    assert ce.strike == 25000
    assert ce.ltp == 120.50
    assert ce.previous_close == 110.00
    assert ce.open_interest == 500000
    assert ce.oi_change == 25000
    assert ce.oi_change_pct == 5.26
    assert ce.volume == 250000

    assert pe.symbol == "NIFTY26DEC25000PE"
    assert pe.option_type == "PE"
    assert pe.open_interest == 600000
    assert pe.oi_change == -20000


def test_kotak_nested_option_chain_empty_ce_pe():
    payload = {
        "data": {
            "common_data": {},
            "call": [],
            "put": [],
        }
    }

    assert parse_option_chain(payload) == []


def test_kotak_nested_missing_instrument_rejected():
    payload = {
        "data": {
            "call": [{"quote": {}, "openInterest": {}}],
            "put": [],
        }
    }

    with pytest.raises(DataParserError):
        parse_option_chain(payload)


def test_kotak_nested_missing_quote_rejected():
    payload = {
        "data": {
            "call": [{
                "instrument": {
                    "symbol": "NIFTYCE",
                    "strikePrice": "25000",
                    "optionType": "CE",
                },
                "openInterest": {},
            }],
            "put": [],
        }
    }

    with pytest.raises(DataParserError):
        parse_option_chain(payload)


def test_kotak_nested_ce_pe_mismatch_rejected():
    payload = {
        "data": {
            "call": [{
                "instrument": {
                    "symbol": "NIFTYPE",
                    "strikePrice": "25000",
                    "optionType": "PE",
                },
                "quote": {},
                "openInterest": {},
            }],
            "put": [],
        }
    }

    with pytest.raises(DataParserError):
        parse_option_chain(payload)


def test_parse_kotak_position():
    from core.data_parser import PositionRecord, parse_position

    raw = {
        "trdSym": "NIFTY26DEC25000CE",
        "sym": "NIFTY",
        "exSeg": "nse_fo",
        "prod": "NRML",
        "series": "OPTIDX",
        "type": "OPTIDX",
        "optTp": "CE",
        "stkPrc": "25000",
        "expDt": "2026-12-31",
        "cfBuyQty": "0",
        "cfSellQty": "0",
        "flBuyQty": "65",
        "flSellQty": "0",
        "cfBuyAmt": "0",
        "cfSellAmt": "0",
        "buyAmt": "7800",
        "sellAmt": "0",
        "lotSz": "65",
        "multiplier": "1",
        "upldPrc": "120",
        "dscQty": "0",
    }

    position = parse_position(raw)

    assert isinstance(position, PositionRecord)
    assert position.trading_symbol == "NIFTY26DEC25000CE"
    assert position.exchange_segment == "nse_fo"
    assert position.option_type == "CE"
    assert position.strike == 25000
    assert position.intraday_buy_qty == 65
    assert position.buy_amount == 7800
    assert position.lot_size == 65
    assert position.uploaded_price == 120


def test_parse_positions_kotak_response():
    from core.data_parser import parse_positions

    payload = {
        "stat": "Ok",
        "stCode": 200,
        "data": [
            {
                "trdSym": "NIFTY26DEC25000CE",
                "sym": "NIFTY",
                "flBuyQty": "65",
                "flSellQty": "0",
            },
            {
                "trdSym": "NIFTY26DEC25000PE",
                "sym": "NIFTY",
                "flBuyQty": "0",
                "flSellQty": "65",
            },
        ],
    }

    positions = parse_positions(payload)

    assert len(positions) == 2
    assert positions[0].intraday_buy_qty == 65
    assert positions[1].intraday_sell_qty == 65


def test_parse_positions_empty_response():
    from core.data_parser import parse_positions

    assert parse_positions({"stat": "Ok", "data": []}) == []


def test_parse_positions_invalid_response():
    from core.data_parser import parse_positions

    with pytest.raises(DataParserError):
        parse_positions({"stat": "Ok", "data": {"unexpected": "object"}})


def test_parse_position_invalid_numeric_value():
    from core.data_parser import parse_position

    with pytest.raises(DataParserError):
        parse_position({
            "trdSym": "NIFTY26DEC25000CE",
            "flBuyQty": "invalid",
        })


def test_position_parser_does_not_expose_account_id():
    from dataclasses import asdict
    from core.data_parser import parse_position

    position = parse_position({
        "actId": "SENSITIVE_ACCOUNT_IDENTIFIER",
        "trdSym": "NIFTY26DEC25000CE",
    })

    assert "actId" not in asdict(position)
