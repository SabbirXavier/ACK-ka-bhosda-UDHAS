from getpass import getpass

from config import load_settings
from core.authentication import KotakAuthenticator
from core.api_client import KotakAPIClient, APIClientError
from core.data_parser import parse_option_chain


def main():
    settings = load_settings()
    auth = None

    try:
        print("\nMARKET BRAIN — LIVE NIFTY OPTION CHAIN TEST")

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

        path = "market-data/1.0/watchlist/option-chain"

        params = {
            "exchange": "nse_fo",
            "underlying": "NIFTY",
            "instrument_type": "option",
            "count": 40,
        }

        print("\nRequesting NIFTY option chain...")

        payload = client.get(
            path,
            auth_type="access",
            params=params,
        )

        print("\nSAFE RESPONSE STRUCTURE")
        print("Top-level type:", type(payload).__name__)

        if isinstance(payload, dict):
            print("Top-level keys:", list(payload.keys()))
            for key, value in payload.items():
                print(f"Field '{key}' type:", type(value).__name__)

        data = payload
        print("Data field type:", type(data).__name__)

        if isinstance(data, dict):
            print("Data keys:", list(data.keys()))

            for side in ("call", "put"):
                records = data.get(side)

                if isinstance(records, list):
                    print(f"{side.upper()} count:", len(records))

                    if records and isinstance(records[0], dict):
                        print(
                            f"{side.upper()} first-record keys:",
                            list(records[0].keys())
                        )

                        for key in ("instrument", "inst", "quote",
                                    "openInterest", "oi"):
                            value = records[0].get(key)
                            if isinstance(value, dict):
                                print(f"\n{side.upper()} RAW {key}:")
                                for field, field_value in value.items():
                                    if field in (
                                        "ltp", "prevClose", "pc",
                                        "volume", "vol",
                                        "current", "cur",
                                        "previous", "prev",
                                        "change", "chg",
                                        "changePct", "chgPct",
                                    ):
                                        print(f"  {field}: {field_value}")

            common = data.get("common_data")
            if isinstance(common, dict):
                print("Common data keys:", list(common.keys()))

        contracts = parse_option_chain(payload)

        calls = [c for c in contracts if c.option_type == "CE"]
        puts = [c for c in contracts if c.option_type == "PE"]

        print("\\nNORMALIZED OPTION CHAIN")
        print("Total contracts:", len(contracts))
        print("CE contracts:", len(calls))
        print("PE contracts:", len(puts))

        for label, collection in (("CE", calls), ("PE", puts)):
            if collection:
                contract = collection[0]
                print(f"\\n{label} SAMPLE")
                print("Symbol:", contract.symbol)
                print("Strike:", contract.strike)
                print("Expiry:", contract.expiry)
                print("LTP:", contract.ltp)
                print("Previous Close:", contract.previous_close)
                print("Price Change:", contract.price_change)
                print("Price Change %:", contract.price_change_pct)
                print("Volume:", contract.volume)
                print("Current OI:", contract.open_interest)
                print("Previous OI:", contract.previous_open_interest)
                print("OI Change:", contract.oi_change)
                print("OI Change %:", contract.oi_change_pct)

        print("\\nLIVE OPTION CHAIN PARSING COMPLETED")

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
