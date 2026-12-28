from getpass import getpass

from config import load_settings
from core.authentication import (
    KotakAuthenticator,
    AuthenticationError,
)


def main():
    auth = None

    try:
        settings = load_settings()

        if not all([
            settings.neo_consumer_key,
            settings.neo_mobile_number,
            settings.neo_ucc,
        ]):
            print("ERROR: Required API credentials are missing.")
            return

        print("\nMARKET BRAIN — KOTAK AUTHENTICATION TEST")
        print("Read-only authentication test. No orders will be placed.\n")

        mpin = getpass("Enter Kotak MPIN (hidden): ")

        if len(mpin) != 6 or not mpin.isdigit():
            print("ERROR: MPIN must contain exactly 6 digits.")
            return

        totp = getpass("Enter current 6-digit TOTP (hidden): ")

        if len(totp) != 6 or not totp.isdigit():
            print("ERROR: TOTP must contain exactly 6 digits.")
            return

        auth = KotakAuthenticator(
            consumer_key=settings.neo_consumer_key,
            mobile_number=settings.neo_mobile_number,
            ucc=settings.neo_ucc,
            mpin=mpin,
        )

        print("\nContacting Kotak authentication service...")

        session = auth.authenticate(totp)

        print("\nAUTHENTICATION SUCCESSFUL")
        print("Session token: Received")
        print("Session SID: Received")
        print("Dynamic base URL: Received")
        print("Credentials displayed: No")
        print("Orders placed: No")

    except AuthenticationError as exc:
        print(f"\nAUTHENTICATION FAILED: {exc}")

    except Exception as exc:
        print(f"\nUNEXPECTED ERROR: {type(exc).__name__}")

    finally:
        if auth is not None:
            auth.clear_session()
            auth.mpin = ""

        print("\nLocal session references cleared.")


if __name__ == "__main__":
    main()
