import pytest

from core.api_client import KotakAPIClient
from core.data_fetcher import KotakDataFetcher, DataFetchError
from core.data_parser import MarketQuote, OptionContract


class FakeAPI:
    def __init__(self, responses=None, failures=None):
        self.responses = responses or {}
        self.failures = failures or {}
        self.calls = []

    def get(self, path, auth_type="session", params=None):
        self.calls.append((path, auth_type, params))

        if path in self.failures:
            from core.api_client import APIClientError
            raise APIClientError(self.failures[path])

        return self.responses[path]


def make_fetcher():
    api = FakeAPI(
        responses={
            "quotes/test": {
                "data": {
                    "quotes": [
                        {"symbol": "NIFTY", "ltp": "25000"}
                    ]
                }
            },
            "options/test": {
                "data": {
                    "options": [
                        {
                            "symbol": "NIFTY 25000 CE",
                            "strike": 25000,
                            "optionType": "CE",
                        }
                    ]
                }
            },
            "positions/test": {
                "stat": "Ok",
                "stCode": 200,
                "data": [
                    {
                        "trdSym": "NIFTY26DEC25000CE",
                        "sym": "NIFTY",
                        "exSeg": "nse_fo",
                        "flBuyQty": "65",
                        "flSellQty": "0",
                        "lotSz": "65",
                    }
                ],
            },
        }
    )

    # The production constructor requires KotakAPIClient.
    fetcher = KotakDataFetcher.__new__(KotakDataFetcher)
    fetcher.api = api
    fetcher.endpoints = {
        "quotes": "quotes/test",
        "option_chain": "options/test",
        "positions": "positions/test",
    }
    fetcher.auth_types = {}

    return fetcher, api


def test_fetch_quotes():
    fetcher, api = make_fetcher()

    result = fetcher.fetch_quotes()

    assert result.success is True
    assert result.source == "quotes"
    assert isinstance(result.data[0], MarketQuote)
    assert result.data[0].symbol == "NIFTY"
    assert result.data[0].ltp == 25000
    assert len(api.calls) == 1


def test_fetch_option_chain():
    fetcher, _ = make_fetcher()

    result = fetcher.fetch_option_chain()

    assert isinstance(result.data[0], OptionContract)
    assert result.data[0].option_type == "CE"


def test_fetch_positions():
    fetcher, _ = make_fetcher()

    result = fetcher.fetch_positions()

    assert result.source == "positions"
    from core.data_parser import PositionRecord

    assert isinstance(result.data[0], PositionRecord)
    assert result.data[0].trading_symbol == "NIFTY26DEC25000CE"
    assert result.data[0].intraday_buy_qty == 65


def test_missing_endpoint_rejected():
    fetcher, _ = make_fetcher()
    fetcher.endpoints.pop("quotes")

    with pytest.raises(DataFetchError):
        fetcher.fetch_quotes()


def test_api_failure_converted():
    fetcher, api = make_fetcher()
    api.failures["quotes/test"] = "Mock network failure"

    with pytest.raises(DataFetchError):
        fetcher.fetch_quotes()


def test_fetch_all_preserves_partial_success():
    fetcher, api = make_fetcher()
    api.failures["options/test"] = "Mock option API failure"

    results = fetcher.fetch_all()

    assert results["quotes"].success is True
    assert results["positions"].success is True
    assert results["option_chain"]["success"] is False


def test_fetch_result_has_timestamp():
    fetcher, _ = make_fetcher()

    result = fetcher.fetch_quotes()

    assert result.fetched_at.endswith("+00:00")


def test_invalid_auth_type_rejected():
    api = FakeAPI()

    fetcher = KotakDataFetcher.__new__(KotakDataFetcher)
    fetcher.api = api
    fetcher.endpoints = {"quotes": "quotes/test"}
    fetcher.auth_types = {"quotes": "invalid"}

    # Configuration validation is performed by the constructor.
    with pytest.raises(ValueError):
        KotakDataFetcher(
            api_client=KotakAPIClient.__new__(KotakAPIClient),
            endpoints={"quotes": "quotes/test"},
            auth_types={"quotes": "invalid"},
        )


def test_unsupported_endpoint_name_rejected():
    api = KotakAPIClient.__new__(KotakAPIClient)

    with pytest.raises(ValueError):
        KotakDataFetcher(
            api_client=api,
            endpoints={"unknown": "test"},
            auth_types={"unknown": "session"},
        )
