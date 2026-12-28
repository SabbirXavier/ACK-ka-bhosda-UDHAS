from getpass import getpass

from config import load_settings
from core.authentication import KotakAuthenticator
from core.api_client import KotakAPIClient, APIClientError


def describe(data, depth=0):
    prefix = "  " * depth

    if isinstance(data, dict):
        print(prefix + "Object fields:", list(data.keys()))

        if depth < 3:
            for key, value in data.items():
                print(prefix + f"[{key}]")
                describe(value, depth + 1)

    elif isinstance(data, list):
        print(prefix + f"List records: {len(data)}")

        if data and depth < 3:
            print(prefix + "First record structure:")
            describe(data[0], depth + 1)

    else:
        print(prefix + "Value type:", type(data).__name__)


def main():
    settings = load_settings()
    auth = None

    try:
        print("\nMARKET BRAIN — LIVE POSITIONS TEST")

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

        print("\nRequesting positions...")

        payload = client.get(
            "quick/user/positions",
            auth_type="session",
        )

        print("\nPOSITIONS RESPONSE STRUCTURE")
        describe(payload)

        print("\nLIVE POSITIONS REQUEST COMPLETED")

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
