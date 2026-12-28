import argparse
import getpass
import sys
from datetime import date

from config import load_settings
from core.authentication import KotakAuthenticator
from core.api_client import KotakAPIClient
from database.db import (
    init_database,
    save_historical_spot_candles,
    get_historical_spot_candles,
)


def main():
    parser = argparse.ArgumentParser(
        description="Recover historical NIFTY 50 spot candles."
    )
    parser.add_argument(
        "--date",
        default="2026-12-23",
        help="Trading date in YYYY-MM-DD format.",
    )
    parser.add_argument(
        "--interval",
        default="1min",
        choices=["1min", "3min", "5min", "10min", "15min",
                 "30min", "60min", "D", "W"],
    )
    args = parser.parse_args()

    try:
        date.fromisoformat(args.date)
    except ValueError:
        print("ERROR: Invalid date. Use YYYY-MM-DD.")
        return 2

    auth = None
    api = None
    mpin = ""

    try:
        init_database()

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
            "fromdate": args.date,
            "todate": args.date,
            "interval": args.interval,
        }

        print("\nRequesting NIFTY 50 historical candles...")
        print("Date:", args.date)
        print("Interval:", args.interval)

        result = api.get(
            "market-data/1.0/historical/details",
            auth_type="access",
            params=params,
        )

        if not isinstance(result, dict):
            raise ValueError("Unexpected API response type.")

        data = result.get("data")
        if not isinstance(data, dict):
            raise ValueError(
                f"Missing response data. Status: {result.get('status')}"
            )

        candles = data.get("candles")

        if not isinstance(candles, list):
            raise ValueError("Historical candles are missing or invalid.")

        if not candles:
            print("No candles returned. Nothing saved.")
            return 1

        print("Provider candles received:", len(candles))

        inserted = save_historical_spot_candles(
            candles=candles,
            trade_date=args.date,
            symbol="Nifty 50",
            interval=args.interval,
            source="KOTAK_NEO_REST",
        )

        saved = get_historical_spot_candles(
            trade_date=args.date,
            symbol="Nifty 50",
            interval=args.interval,
        )

        print("\n========== RECOVERY SUMMARY ==========")
        print("Trade date:", args.date)
        print("Symbol: Nifty 50")
        print("Interval:", args.interval)
        print("Provider candles:", len(candles))
        print("New records inserted:", inserted)
        print("Already stored/skipped:", len(candles) - inserted)
        print("Total records in database:", len(saved))

        if saved:
            print("\nFIRST CANDLE:")
            print(saved[0])

            print("\nLAST CANDLE:")
            print(saved[-1])

        print("\nAPI REQUEST TIMING:")
        print(api.last_request_timing)

        print("\nRECOVERY COMPLETED.")

        return 0

    except Exception as exc:
        print(
            "\nRECOVERY FAILED:",
            type(exc).__name__,
            str(exc),
        )
        return 1

    finally:
        if api:
            api.http.close()

        if auth:
            auth.clear_session()
            auth.mpin = ""
            auth.http.close()

        mpin = ""


if __name__ == "__main__":
    sys.exit(main())
