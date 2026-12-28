import pytest

from core.api_client import KotakAPIClient, APIClientError
from core.authentication import KotakSession


class FakeResponse:
    def __init__(self, status_code=200, payload=None, headers=None):
        self.status_code = status_code
        self.payload = payload or {"status": "success"}
        self.headers = headers or {}

    def json(self):
        return self.payload


class FakeHTTP:
    def __init__(self, response=None):
        self.response = response or FakeResponse()
        self.last_request = None

    def get(self, url, **kwargs):
        self.last_request = (url, kwargs)
        return self.response


class FakeLimiter:
    def __init__(self):
        self.acquired = False
        self.response_status = None

    def acquire(self):
        self.acquired = True

    def notify_response(self, status_code, headers):
        self.response_status = status_code


def make_client(response=None):
    http = FakeHTTP(response)
    limiter = FakeLimiter()

    session = KotakSession(
        auth_token="mock-session-token",
        sid="mock-sid",
        base_url="https://example.kotaksecurities.com",
    )

    client = KotakAPIClient(
        access_token="mock-access-token",
        session=session,
        access_base_url="https://example.kotaksecurities.com",
        http_session=http,
        rate_limiter=limiter,
    )

    return client, http, limiter


def test_session_get_success():
    client, http, limiter = make_client()

    result = client.get("portfolio/v2/positions")

    assert result["status"] == "success"
    assert http.last_request[0].endswith(
        "/portfolio/v2/positions"
    )
    assert limiter.acquired is True
    assert limiter.response_status == 200


def test_session_authentication_headers():
    client, http, _ = make_client()

    client.get("portfolio/v2/positions")

    headers = http.last_request[1]["headers"]

    assert headers["Auth"] == "mock-session-token"
    assert headers["sid"] == "mock-sid"
    assert headers["neo-fin-key"] == "neotradeapi"


def test_access_token_headers():
    client, http, _ = make_client()

    client.get(
        "quotes/test",
        auth_type="access",
    )

    headers = http.last_request[1]["headers"]

    assert headers["Authorization"] == "mock-access-token"


def test_invalid_path_rejected():
    client, _, _ = make_client()

    with pytest.raises(APIClientError):
        client.get("../private")


def test_http_error_rejected():
    client, _, _ = make_client(
        FakeResponse(status_code=500)
    )

    with pytest.raises(APIClientError):
        client.get("portfolio/v2/positions")


def test_rate_limit_rejected():
    client, _, limiter = make_client(
        FakeResponse(status_code=429)
    )

    with pytest.raises(APIClientError):
        client.get("portfolio/v2/positions")

    assert limiter.response_status == 429


def test_invalid_json_rejected():
    class InvalidJSONResponse(FakeResponse):
        def json(self):
            raise ValueError("invalid JSON")

    client, _, _ = make_client(InvalidJSONResponse())

    with pytest.raises(APIClientError):
        client.get("portfolio/v2/positions")


def test_missing_session_rejected():
    client, _, _ = make_client()
    client.session = None

    with pytest.raises(APIClientError):
        client.get("portfolio/v2/positions")


def test_no_write_methods():
    methods = [
        name for name in dir(KotakAPIClient)
        if not name.startswith("_")
    ]

    assert methods == ["get"]
