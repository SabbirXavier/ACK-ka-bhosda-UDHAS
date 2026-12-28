import pytest

from core.authentication import (
    KotakAuthenticator,
    AuthenticationError,
    LOGIN_BASE_URL,
    TOTP_LOGIN_PATH,
    MPIN_VALIDATE_PATH,
)


class MockResponse:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self.payload = payload

    def json(self):
        return self.payload


class MockHTTP:
    def __init__(self):
        self.calls = []
        self.responses = []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.responses.pop(0)


def create_authenticator():
    http = MockHTTP()

    auth = KotakAuthenticator(
        consumer_key="TEST_KEY",
        mobile_number="9999999999",
        ucc="TEST_UCC",
        mpin="123456",
        http_session=http,
    )

    return auth, http


def test_totp_login():
    auth, http = create_authenticator()

    http.responses.append(
        MockResponse(200, {
            "data": {
                "status": "success",
                "token": "VIEW_TOKEN",
                "sid": "VIEW_SID",
            }
        })
    )

    assert auth.login_with_totp("123456") is True
    assert auth._view_token == "VIEW_TOKEN"
    assert auth._view_sid == "VIEW_SID"

    assert http.calls[0][0] == (
        LOGIN_BASE_URL + TOTP_LOGIN_PATH
    )


def test_mpin_validation():
    auth, http = create_authenticator()

    auth._view_token = "VIEW_TOKEN"
    auth._view_sid = "VIEW_SID"

    http.responses.append(
        MockResponse(200, {
            "data": {
                "status": "success",
                "token": "SESSION_TOKEN",
                "sid": "SESSION_SID",
                "baseUrl": "https://cis.kotaksecurities.com",
            }
        })
    )

    session = auth.validate_mpin()

    assert session.auth_token == "SESSION_TOKEN"
    assert session.sid == "SESSION_SID"
    assert session.base_url == "https://cis.kotaksecurities.com"

    assert auth._view_token is None
    assert auth._view_sid is None


def test_mpin_requires_totp_login():
    auth, _ = create_authenticator()

    with pytest.raises(AuthenticationError):
        auth.validate_mpin()


def test_invalid_totp_rejected():
    auth, http = create_authenticator()

    with pytest.raises(AuthenticationError):
        auth.login_with_totp("123")

    assert len(http.calls) == 0


def test_missing_credentials_rejected():
    auth = KotakAuthenticator(
        consumer_key="",
        mobile_number="9999999999",
        ucc="TEST_UCC",
        mpin="123456",
        http_session=MockHTTP(),
    )

    with pytest.raises(AuthenticationError):
        auth.login_with_totp("123456")


def test_invalid_base_url_rejected():
    auth, http = create_authenticator()

    auth._view_token = "VIEW_TOKEN"
    auth._view_sid = "VIEW_SID"

    http.responses.append(
        MockResponse(200, {
            "data": {
                "status": "success",
                "token": "SESSION_TOKEN",
                "sid": "SESSION_SID",
                "baseUrl": "http://example.com",
            }
        })
    )

    with pytest.raises(AuthenticationError):
        auth.validate_mpin()

    assert auth._view_token is None
    assert auth._view_sid is None


def test_clear_session():
    auth, _ = create_authenticator()

    auth._view_token = "VIEW_TOKEN"
    auth._view_sid = "VIEW_SID"

    auth.clear_session()

    assert auth.session is None
    assert auth._view_token is None
    assert auth._view_sid is None


def test_http_400_totp_error_is_sanitized():
    auth, http = create_authenticator()

    http.responses.append(
        MockResponse(400, {
            "message": "Invalid TOTP provided"
        })
    )

    with pytest.raises(AuthenticationError) as exc:
        auth.login_with_totp("123456")

    assert "400" in str(exc.value)
    assert "TOTP_REJECTION" in str(exc.value)
    assert "Invalid TOTP provided" not in str(exc.value)
