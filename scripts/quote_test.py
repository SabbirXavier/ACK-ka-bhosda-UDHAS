from getpass import getpass

from config import load_settings
from core.authentication import KotakAuthenticator
from core.api_client import KotakAPIClient, APIClientError
from core.data_parser import parse_quotes


def main():
    settings = load_settings()
    auth = None

    try:
        print("\nMARKET BRAIN — LIVE INDEX QUOTE TEST")

        mpin = getpass("MPIN (hidden): ")
        totp = getpass("Fresh TOTP (hidden): ")

        auth = KotakAuthenticator(
            consumer_key=settings.neo_consumer_key,
            mobile_number=settings.neo_mobile_number,
            ucc=settings.neo_ucc,
            mpin=mpin,
        )

        session = auth.authenticate(totp)

        client = KotakAPIClient(
            access_token=settings.neo_consumer_key,
            session=session,
            access_base_url=session.base_url,
        )

        path = (
            "script-details/1.0/quotes/neosymbol/"
            "nse_cm|Nifty 50/all"
        )

        print("\nRequesting live quotes...")

        payload = client.get(path, auth_type="access")

        quotes = parse_quotes(payload)

        print(f"\nQuote records received: {len(quotes)}")

        for quote in quotes:
            print("\n------------------------------")
            print("Symbol:", quote.symbol)
            print("LTP:", quote.ltp)
            print("Previous Close:", quote.previous_close)
            print("Change:", quote.change)
            print("Change %:", quote.change_pct)
            print("Volume:", quote.volume)
            print("Open Interest:", quote.open_interest)
            print("Bid:", quote.bid)
            print("Ask:", quote.ask)

        print("\nLIVE QUOTE PARSING COMPLETED")

    except APIClientError as exc:
        print("API ERROR:", str(exc))

    except Exception as exc:
        print("ERROR:", type(exc).__name__)

    finally:
        if auth is not None:
            auth.clear_session()
            auth.mpin = ""

        print("Local session references cleared.")


if __name__ == "__main__":
    main()
