from dataclasses import dataclass
from urllib.parse import urlparse

import requests


LOGIN_BASE_URL = "https://mis.kotaksecurities.com"
TOTP_LOGIN_PATH = "/login/1.0/tradeApiLogin"
MPIN_VALIDATE_PATH = "/login/1.0/tradeApiValidate"
NEO_FIN_KEY = "neotradeapi"


class AuthenticationError(Exception):
    """Sanitized authentication failure."""


@dataclass(frozen=True)
class KotakSession:
    auth_token: str
    sid: str
    base_url: str


class KotakAuthenticator:
    """
    Kotak Neo Trade API v3 two-step authentication.

    No order functionality is implemented here.
    """

    def __init__(
        self,
        consumer_key,
        mobile_number,
        ucc,
        mpin,
        http_session=None,
        timeout=(5, 15),
    ):
        self.consumer_key = consumer_key
        self.mobile_number = mobile_number
        self.ucc = ucc
        self.mpin = mpin

        self.http = http_session or requests.Session()
        self.timeout = timeout

        self.session = None
        self._view_token = None
        self._view_sid = None

    def _validate_credentials(self):
        credentials = (
            self.consumer_key,
            self.mobile_number,
            self.ucc,
            self.mpin,
        )

        if not all(
            isinstance(value, str) and value.strip()
            for value in credentials
        ):
            raise AuthenticationError(
                "Required Kotak credentials are missing."
            )

    @staticmethod
    def _extract_data(response):
        if response.status_code not in (200, 201):
            category = "GENERAL_REJECTION"

            try:
                error_payload = response.json()
                if isinstance(error_payload, dict):
                    parts = []

                    for key in ("message", "error", "description", "code"):
                        value = error_payload.get(key)

                        if isinstance(value, str):
                            parts.append(value[:200])

                    data = error_payload.get("data")
                    if isinstance(data, dict):
                        for key in ("message", "error", "description", "code"):
                            value = data.get(key)
                            if isinstance(value, str):
                                parts.append(value[:200])

                    diagnostic = " ".join(parts).lower()

                    if "totp" in diagnostic or "otp" in diagnostic:
                        category = "TOTP_REJECTION"
                    elif "ucc" in diagnostic or "client code" in diagnostic:
                        category = "UCC_REJECTION"
                    elif "mobile" in diagnostic or "phone" in diagnostic:
                        category = "MOBILE_REJECTION"
                    elif "token" in diagnostic or "consumer key" in diagnostic:
                        category = "API_TOKEN_REJECTION"
                    elif "invalid" in diagnostic or "missing" in diagnostic:
                        category = "REQUEST_OR_CREDENTIAL_REJECTION"

            except (ValueError, TypeError, AttributeError):
                pass

            raise AuthenticationError(
                f"Kotak authentication HTTP error: "
                f"{response.status_code} ({category})"
            )

        try:
            payload = response.json()
        except (ValueError, TypeError):
            raise AuthenticationError(
                "Kotak returned invalid JSON."
            ) from None

        if not isinstance(payload, dict):
            raise AuthenticationError(
                "Unexpected authentication response."
            )

        data = payload.get("data")

        if not isinstance(data, dict):
            raise AuthenticationError(
                "Authentication response data is missing."
            )

        if str(data.get("status", "success")).lower() != "success":
            raise AuthenticationError(
                "Kotak authentication was unsuccessful."
            )

        return data

    def _headers(self):
        return {
            "Authorization": self.consumer_key,
            "neo-fin-key": NEO_FIN_KEY,
            "Content-Type": "application/json",
        }

    def login_with_totp(self, totp):
        """Step 1: Obtain temporary view credentials."""

        self._validate_credentials()

        if not isinstance(totp, str) or not (
            len(totp) == 6 and totp.isdigit()
        ):
            raise AuthenticationError(
                "TOTP must contain exactly six digits."
            )

        self.session = None
        self._view_token = None
        self._view_sid = None

        try:
            response = self.http.post(
                LOGIN_BASE_URL + TOTP_LOGIN_PATH,
                headers=self._headers(),
                json={
                    "mobileNumber": self.mobile_number,
                    "ucc": self.ucc,
                    "totp": totp,
                },
                timeout=self.timeout,
            )
        except requests.RequestException:
            raise AuthenticationError(
                "Kotak TOTP login request failed."
            ) from None

        data = self._extract_data(response)

        token = data.get("token")
        sid = data.get("sid")

        if not token or not sid:
            raise AuthenticationError(
                "Kotak view credentials are incomplete."
            )

        self._view_token = token
        self._view_sid = sid

        return True

    def validate_mpin(self):
        """Step 2: Obtain the authenticated trading session."""

        if not self._view_token or not self._view_sid:
            raise AuthenticationError(
                "Complete TOTP login before MPIN validation."
            )

        headers = self._headers()
        headers.update({
            "Auth": self._view_token,
            "sid": self._view_sid,
        })

        try:
            response = self.http.post(
                LOGIN_BASE_URL + MPIN_VALIDATE_PATH,
                headers=headers,
                json={"mpin": self.mpin},
                timeout=self.timeout,
            )
        except requests.RequestException:
            self._view_token = None
            self._view_sid = None

            raise AuthenticationError(
                "Kotak MPIN validation request failed."
            ) from None

        try:
            data = self._extract_data(response)

            token = data.get("token")
            sid = data.get("sid")
            base_url = data.get("baseUrl")

            if not token or not sid or not base_url:
                raise AuthenticationError(
                    "Kotak session credentials are incomplete."
                )

            parsed = urlparse(base_url)

            if (
                parsed.scheme != "https"
                or not parsed.hostname
                or not parsed.hostname.endswith(
                    ".kotaksecurities.com"
                )
            ):
                raise AuthenticationError(
                    "Kotak returned an invalid session base URL."
                )

            self.session = KotakSession(
                auth_token=token,
                sid=sid,
                base_url=base_url.rstrip("/"),
            )

            return self.session

        finally:
            self._view_token = None
            self._view_sid = None

    def authenticate(self, totp):
        """Perform both authentication steps."""

        self.login_with_totp(totp)
        return self.validate_mpin()

    def clear_session(self):
        """Remove locally stored session credentials."""

        self.session = None
        self._view_token = None
        self._view_sid = None
