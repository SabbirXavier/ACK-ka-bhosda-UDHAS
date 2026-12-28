import getpass
from config import load_settings
from core.authentication import KotakAuthenticator
from core.api_client import KotakAPIClient


def main():
    auth = None
    api = None

    try:
        settings = load_settings()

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
        )

        params = {
            "neosymbol": "nse_cm|Nifty 50",
            "fromdate": "2026-12-23",
            "todate": "2026-12-23",
            "interval": "1min",
        }

        print("\nRequesting historical candles...")
        result = api.get(
            "market-data/1.0/historical/details",
            auth_type="access",
            params=params,
        )

        print("\nRESPONSE TYPE:", type(result).__name__)

        if not isinstance(result, dict):
            print("Unexpected response structure.")
            return

        print("TOP-LEVEL KEYS:", list(result.keys()))

        data = result.get("data")

        if isinstance(data, dict):
            print("DATA KEYS:", list(data.keys()))
            candles = data.get("candles", [])
        else:
            candles = []

        print("CANDLE COUNT:", len(candles))

        if candles:
            print("\nFIRST THREE CANDLES:")
            for candle in candles[:3]:
                print(candle)

            print("\nLAST THREE CANDLES:")
            for candle in candles[-3:]:
                print(candle)

        print("\nREQUEST DURATION:")
        print(api.last_request_timing)

    except Exception as exc:
        print("\nPROBE FAILED:", type(exc).__name__, str(exc))

    finally:
        if api:
            api.http.close()

        if auth:
            auth.clear_session()
            auth.mpin = ""
            auth.http.close()


if __name__ == "__main__":
    main()
